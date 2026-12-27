#!/usr/bin/env python3
"""Verify the patch and replay exact private width methods and gesture entry points."""
from pathlib import Path
import argparse
import hashlib
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
RELATIVE = Path("src/com/android/launcher3/views/RecyclerViewFastScroller.java")
PATCH = HERE / "fast-scroll-skip-constant-width.patch"
BLOB = "66ce703964db82d16806b67231c3b84677de5105"


def git_blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def methods(java):
    sections = []
    for signature in ("private void showActiveScrollbar(", "private void setTrackWidth(",
                      "private void calcTouchOffsetAndPrepToFastScroll(",
                      "public void endFastScrolling()"):
        start = java.index("    " + signature)
        sections.append(java[start:java.index("\n    }\n", start) + 6])
    return "\n".join(sections)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pinned Java file or Launcher3 source root")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--stock-control", action="store_true")
    args = parser.parse_args()
    source = args.source / RELATIVE if args.source.is_dir() else args.source
    original = source.read_bytes()
    if git_blob(original) != BLOB:
        raise SystemExit("Source blob differs from the pinned AOSP and fork source.")
    with tempfile.TemporaryDirectory(prefix="launcher-fast-scroll-") as tmp:
        root = Path(tmp)
        path = root / RELATIVE
        path.parent.mkdir(parents=True)
        path.write_bytes(original)
        subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=root, check=True)
        subprocess.run(["git", "apply", str(PATCH)], cwd=root, check=True)
        patched = path.read_bytes()
        before, after = PATCH.read_text().splitlines()[1].split()[1].split("..")
        if before != BLOB or git_blob(patched) != after:
            raise SystemExit("Patch output differs from its full Git blob index.")
        if args.stock_control:
            patched = original
        template = (HERE / "FastScrollReplay.java.in").read_text()
        java = root / "FastScrollReplay.java"
        java.write_text(template.replace("/* BEFORE */", methods(original.decode()))
                        .replace("/* AFTER */", methods(patched.decode())))
        command = ["java", "-Xbatch", "-XX:-TieredCompilation", "-XX:CompileThreshold=2500", str(java)]
        if args.verify_only:
            command.append("--verify-only")
        if args.stock_control:
            command.append("--stock-control")
        subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
