#!/usr/bin/env python3
"""Generate and replay release-specific patches from the shared QPR2 patch."""

import argparse
import hashlib
import re
from pathlib import Path
import runpy
import subprocess
import tempfile

PINS = {
    "android17-release": {
        "View.java": "a250d4945bfed7f0f0ec81b83441ffcb589a786a",
        "EdgeEffect.java": "c110ab9560303925151a81aee018afc97a683d5e",
        "ScrollView.java": "25aa50c4361d9d109864eeb8c29c0544044d6951",
        "HorizontalScrollView.java": "0b99df323b0937f360936f4e313b67cd4a965ffb",
    },
    "android16-qpr2-release": {
        "View.java": "959a4f39d7532f06b8a22f3f731cdb592e5b360f",
        "EdgeEffect.java": "c110ab9560303925151a81aee018afc97a683d5e",
        "ScrollView.java": "184933fb8288bb081e863a5883702ee49fe7d46c",
        "HorizontalScrollView.java": "0b99df323b0937f360936f4e313b67cd4a965ffb",
    },
}
CANONICAL = "0011-standalone-park-held-stretch-both-scroll-views.patch"
EXPECTED_SHA256 = "c6f867019fb25502cd2424efe9a5e472e0e48ca5d3f3f4c7f05e50170909affb"
SHARED = "ScrollStretchEdgeEffect.java"
HERE = Path(__file__).resolve().parent
SIBLINGS = HERE.parent.parent if HERE.name == "deliver" else HERE.parent


def command(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, check=True).stdout


def replace_exactly_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected canonical patch fragment: {old!r}")
    return text.replace(old, new)


def release_patch(canonical, release):
    # Both older View versions still use the Javadoc @hide marker.
    substitutions = (
        ("@@ -24669,6 +24669,12 @@", "@@ -24669,6 +24669,14 @@"),
        ("+    /** Returns whether this canvas records this view's own display list. */\n+    @Hide",
         "+    /**\n+     * Returns whether this canvas records this view's own display list.\n+     * @hide\n+     */"),
        ("      * Gets the RenderNode for the view, and updates its DisplayList (if needed and supported)\n      */",
         "      * Gets the RenderNode for the view, and updates its DisplayList (if needed and supported)\n      * @hide"),
        ("                     mIsBeingDragged = false;\n                     endDragTrace();\n                     recycleVelocityTracker();",
         "                     mIsBeingDragged = false;\n                     recycleVelocityTracker();\n                     break;"),
        ("                 mIsBeingDragged = false;\n                 endDragTrace();\n                 mActivePointerId = INVALID_POINTER;",
         "                 mIsBeingDragged = false;\n                 mActivePointerId = INVALID_POINTER;\n                 recycleVelocityTracker();"),
    )
    for old, new in substitutions:
        canonical = replace_exactly_once(canonical, old, new)
    if release == "android16-qpr2-release":
        canonical = replace_exactly_once(
            canonical, "     // The view is currently not scrolling\n     private static final int SCROLL_STATE_NONE = 0;",
            "     @UnsupportedAppUsage\n     private long mLastScroll;")
    return canonical


def locate(source, name, package):
    candidates = (source / name, source / package(name) / name)
    return next(path for path in candidates if path.is_file())


def select_deliver(directory):
    return directory if (directory / "verify_stretch.py").is_file() else directory / "deliver"


def replay(work, harness, before, after, horizontal):
    axis = "HorizontalScrollView" if horizontal else "ScrollView"
    directory = harness["HERE"]
    method = harness["method"]
    models = (directory / "StretchModels.java.in").read_text()
    models = models.replace("// INSERT_OWNERSHIP_CHECK",
                           method(after["View.java"], "    protected final boolean isRecordingOwnDisplayList("))
    java = work / "StretchFixture.java"
    fixture = ((directory / "StretchFixture.java.in").read_text()
               .replace("// INSERT_MODELS", models)
               .replace("// INSERT_BENCHMARK", (directory / "StretchBenchmark.java.in").read_text()))
    for name, label, sources in (("Stock", "STOCK", before), ("Old", "OLD", before),
                                 ("Patched", "PATCHED", after), ("Repeat", "REPEAT", before)):
        fragment = harness["engine"](name, sources["EdgeEffect.java"], sources[f"{axis}.java"],
                                     sources.get(SHARED), horizontal)
        fixture = fixture.replace(f"// INSERT_{label}", fragment)
    if horizontal:
        fixture = re.sub(r"\bScrollView\b", axis, fixture)
    fixture = replace_exactly_once(fixture, 'List.of("old", "new")', 'List.of("new")')
    java.write_text(fixture.replace("AXIS_HORIZONTAL", str(horizontal).lower()))
    command("java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", work, java)
    output = command("java", "-Xms256m", "-Xmx256m", "-Xbatch", "-cp", work, "StretchFixture")
    results = output.decode().replace("PASS both candidates match stock", "PASS port matches stock")
    print(f"{axis} replay\n{results}", end="", flush=True)


def verify_release(root, pins, release, canonical, output, harness, replay_enabled):
    package = harness["source_package"]
    before = {}
    with tempfile.TemporaryDirectory(prefix="held-stretch-port-") as temp:
        work = Path(temp)
        stage = work / "stage"
        stage.mkdir()
        command("git", "init", "-q", cwd=stage)
        for name, expected in pins.items():
            source = locate(root / release, name, package)
            before[name] = harness["read_blob"](source, expected)
            destination = stage / package(name) / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(before[name])
            print(f"{name}: {expected}", flush=True)
        command("git", "add", "core", cwd=stage)
        adapted = work / "adapted.patch"
        adapted.write_text(release_patch(canonical, release))
        command("git", "apply", "--check", adapted, cwd=stage)
        command("git", "apply", adapted, cwd=stage)
        # Add only the new file to produce a diff from the real old blobs.
        command("git", "add", "--intent-to-add", package(SHARED) / SHARED, cwd=stage)
        patch_data = command("git", "diff", "--full-index", "--binary", "--", "core", cwd=stage)
        patch = work / "release.patch"
        patch.write_bytes(patch_data)
        command("git", "apply", "--check", "--cached", patch, cwd=stage)
        command("git", "apply", "--cached", patch, cwd=stage)
        command("git", "diff", "--exit-code", cwd=stage)
        after = {name: (stage / package(name) / name).read_text() for name in (*before, SHARED)}
        for name in ("HorizontalScrollView.java", "ScrollView.java"):
            for signature in ("    public boolean onTouchEvent(", "    public void draw(Canvas canvas)"):
                method = harness["method"]
                assert method(before[name], signature) == method(after[name], signature)
        print("PASS generated full-index patch and preserved stock draw and onTouchEvent", flush=True)
        for line in patch_data.decode().splitlines():
            if line.startswith(("diff --git ", "index ")):
                print(line, flush=True)
        if replay_enabled:
            for horizontal in (True, False):
                replay(work, harness, before, after, horizontal)
        if output:
            output.mkdir(parents=True, exist_ok=True)
            (output / f"held-stretch-{release}.patch").write_bytes(patch_data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_root", type=Path, help="directory containing the two named release snapshots")
    parser.add_argument("--stretch", type=Path, default=SIBLINGS / "stretch4",
                        help="directory with shared QPR2 patch and replay fixture")
    parser.add_argument("--release", choices=PINS)
    parser.add_argument("--emit-patches", type=Path, help="write application-ready full-index patches here")
    parser.add_argument("--patch-only", action="store_true", help="skip host replay after checking patch")
    args = parser.parse_args()
    deliver = select_deliver(args.stretch)
    canonical = (deliver / CANONICAL).read_bytes()
    if hashlib.sha256(canonical).hexdigest() != EXPECTED_SHA256:
        raise SystemExit("Canonical two-axis patch does not match the tested QPR2 patch.")
    harness = runpy.run_path(str(deliver / "verify_stretch.py"))
    for release, pins in PINS.items():
        if args.release is None or args.release == release:
            print(release, flush=True)
            verify_release(args.release_root, pins, release, canonical.decode(),
                           args.emit_patches, harness, not args.patch_only)


if __name__ == "__main__":
    main()
