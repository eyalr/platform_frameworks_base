#!/usr/bin/env python3
"""Apply existing production patches to pinned release files and run host replays."""

import argparse
from pathlib import Path
import runpy
import subprocess
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent

PINS = {
    "android17-release": {
        "Editor.java": "c34a1af376448d7b099c6f90c47f3e04ae48b4b0",
        "Handler.java": "f0e28f150fb6e0a7c1b52c6ec426c0a481adbac7",
        "ViewConfiguration.java": "147c61884a4faeb3b91160fea1b25a6a0c42c399",
        "integers.xml": "eb92c941167ebb0b9d22ba7dc07d10c42e15f03c",
        "arrays.xml": "218b628f7caac4ab2f37d6fff5ea9a92d856b914",
        "RecyclerViewFastScroller.java": "66ce703964db82d16806b67231c3b84677de5105",
    },
    "android16-qpr2-release": {
        "Editor.java": "06b0c1a4e8ee92c9d43ba36e58606c32f7d076cf",
        "Handler.java": "84f1f051b911599b969f9fb2e3cdbb1095b88378",
        "ViewConfiguration.java": "f070d87ef354cd9cdd78ad2bf9a413ec0d1cb383",
        "integers.xml": "fd788fca47352211e32c87c95bef1fb52df466f5",
        "arrays.xml": "655c4637b7063681bd1f61b54f39063f7e0afd15",
        "RecyclerViewFastScroller.java": "4acdf198a8a3a8dee9366d81a12434f27133b126",
    },
}
EDITOR = "core/java/android/widget/Editor.java"
FAST_SCROLL = "src/com/android/launcher3/views/RecyclerViewFastScroller.java"


def git_blob(path):
    return subprocess.check_output(["git", "hash-object", path], text=True).strip()


def apply(root, relative, source, patch):
    dest = root / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(source.read_bytes())
    command = ["git", "apply", f"--include={relative}", str(patch)]
    subprocess.run([*command[:2], "--check", "--verbose", *command[2:]], cwd=root, check=True)
    subprocess.run(command, cwd=root, check=True)
    print(f"Patched {dest.name}: {git_blob(dest)}", flush=True)
    return dest.read_text()


def member(java, prefix):
    start = java.index("    " + prefix)
    return java[start:java.index("\n    }\n", start) + 6]


def editor(java, name):
    methods = ("private boolean isCursorVisible()", "public boolean shouldRenderCursor()",
               "private boolean shouldBlink()", "void makeBlink()", "public boolean isBlinking()",
               "private class Blink implements Runnable", "private void suspendBlink()",
               "private void resumeBlink()", "void onScreenStateChanged(",
               "public void setTextCursorBlinkIntervalMs(")
    methods = "\n".join(member(java, method) for method in methods)
    return f"static final class {name} extends Editor {{\nprivate Blink mBlink;\n{methods}\n}}"


def cursor_replay(root, files, deliver):
    patched = apply(root, EDITOR, files["Editor.java"], deliver / "stop-solid-cursor-blink-loop.patch")
    integers = ET.parse(files["integers.xml"])
    arrays = ET.parse(files["arrays.xml"])
    substitutions = {
        "/* STOCK */": editor(files["Editor.java"].read_text(), "Stock"),
        "/* PATCHED */": editor(patched, "Patched"),
        "/* HANDLER */": "\n".join(member(files["Handler.java"].read_text(), method) for method in (
            "public final boolean postDelayed(@NonNull Runnable r, long delayMillis)",
            "public final boolean sendMessageDelayed(@NonNull Message msg, long delayMillis)")),
        "/* SETTINGS */": member(files["ViewConfiguration.java"].read_text(),
                                 "public int getTextCursorBlinkIntervalMillis()"),
        "DEFAULT_RESOURCE": integers.find("./integer[@name='def_accessibility_text_cursor_blink_interval_ms']").text,
        "SOLID_RESOURCE": integers.find("./integer[@name='no_blink_accessibility_text_cursor_blink_interval_ms']").text,
        "MIN_RESOURCE": arrays.find("./integer-array[@name='accessibility_text_cursor_blink_intervals']/item").text,
    }
    java = (deliver / "CursorReplay.java.in").read_text()
    for marker, fragment in substitutions.items():
        java = java.replace(marker, fragment)
    harness = root / "CursorReplay.java"
    harness.write_text(java)
    # Android 16 QPR2 still guards the resource-selected interval behind this
    # flag. Enable it to replay the accessible solid-cursor setting.
    flag = root / "android/view/accessibility/Flags.java"
    flag.parent.mkdir(parents=True)
    flag.write_text("package android.view.accessibility; public final class Flags {"
                    " public static boolean textCursorBlinkInterval() { return true; } }")
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", root, harness, flag], check=True)
    subprocess.run(["java", "-cp", root, "CursorReplay"], check=True)


def fast_scroll_replay(root, source, deliver):
    patched = apply(root, FAST_SCROLL, source, deliver / "fast-scroll-skip-constant-width.patch")
    methods = runpy.run_path(str(deliver / "verify_fast_scroll.py"))["methods"]
    java = (deliver / "FastScrollReplay.java.in").read_text()
    harness = root / "FastScrollReplay.java"
    harness.write_text(java.replace("/* BEFORE */", methods(source.read_text()))
                       .replace("/* AFTER */", methods(patched)))
    subprocess.run(["java", str(harness), "--verify-only"], check=True)


def fixture_path(sibling, template):
    root = HERE.parent.parent if HERE.name == "deliver" else HERE.parent
    directory = root / sibling
    return directory if (directory / template).is_file() else directory / "deliver"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_root", type=Path,
                        help="directory containing the two named release snapshots")
    parser.add_argument("--cursor", type=Path, default=fixture_path("cursor3", "CursorReplay.java.in"))
    parser.add_argument("--fast-scroll", type=Path,
                        default=fixture_path("everydayframes", "FastScrollReplay.java.in"))
    args = parser.parse_args()
    for release, pins in PINS.items():
        print(release, flush=True)
        files = {}
        for name, expected in pins.items():
            file = args.release_root / release / name
            if release == "android17-release" and name == "RecyclerViewFastScroller.java" and not file.exists():
                file = args.fast_scroll.parent / "source" / name
            actual = git_blob(file)
            if actual != expected:
                raise SystemExit(f"{file}: expected {expected}, got {actual}")
            print(f"{name}: {actual}", flush=True)
            files[name] = file
        with tempfile.TemporaryDirectory(prefix="release-replay-") as temp:
            root = Path(temp)
            cursor_replay(root, files, args.cursor)
            fast_scroll_replay(root, files["RecyclerViewFastScroller.java"], args.fast_scroll)


if __name__ == "__main__":
    main()
