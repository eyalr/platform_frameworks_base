#!/usr/bin/env python3
"""Check pinned patch and replay exact EdgeEffect/ScrollView logic on a host JVM."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PATCH = HERE / "0008-scroll-view-park-held-stretch-off-hot-path.patch"
UPDATE = HERE / "update-from-67211ed-held-stretch.patch"
PACKAGE = Path("core/java/android/widget")
VIEW_PACKAGE = Path("core/java/android/view")
VIEW_BLOB = "4e910b69d1be763d9a990a62428a9b868d748860"
BLOBS = {
    "EdgeEffect.java": "89b720fc19cd5648e52c411526fb9f66918b0da0",
    "ScrollView.java": "e887fba176c32be1c434de5a76e0303c3d4ffa37",
}
OLD_BLOBS = {
    "EdgeEffect.java": "a2368a89527381e2fb3a51099c1d241deb560773",
    "ScrollView.java": "683ceaa952ad10f97dccfe5d75ac76a85d01d5bb",
}


def read_blob(path, expected):
    actual = subprocess.check_output(["git", "hash-object", path], text=True).strip()
    if actual != expected:
        raise SystemExit(f"{path}: expected {expected}, found {actual}")
    return path.read_text()


def fragment(source, start, stop):
    index = source.index(start)
    return source[index:source.index(stop, index)]


def method(source, start):
    if start not in source:
        return ""
    return fragment(source, start, "\n    }") + "\n    }\n"


def engine(name, edge, scroll):
    template = (HERE / "StretchEngine.java.in").read_text().replace("ENGINE_NAME", name)
    signatures = (
        "    private boolean shouldDisplayEdgeEffects()",
        "    public void setOverScrollMode(",
        "    protected void onDetachedFromWindow()",
        "    public void onVisibilityAggregated(",
        "    private void flingWithNestedDispatch(",
        "    private boolean shouldAbsorb(",
        "    private void endDrag()",
        "    public void draw(Canvas canvas)",
        "    private void drawEdgeEffects(",
        "    private void finishStretchDraw(",
        "    private void pullAndReleaseEdgeEffect(",
        "    private boolean drawEdgeEffect(",
        "    private boolean stopHeldStretchObserving(",
        "    private void postInvalidateForEdgeEffect()",
        "    private void invalidateSuppressedStretch()",
        "    private void updateStretchInvalidation(",
    )
    move_start = scroll.index("case MotionEvent.ACTION_MOVE:", scroll.index("public boolean onTouchEvent"))
    snippets = {
        "EDGE_EFFECT": edge[edge.index("public class EdgeEffect"):].replace(
            "public class EdgeEffect", "public static class EdgeEffect", 1
        ),
        "FIELDS": "\n".join(re.findall(
            r"^    private [^\n]+ (?:mStretchInvalidationSuppressed|mStretchDurationScaleListener|"
            r"mRedrawStretchOnVisible|mCanSuppressHeldStretch|mStretchPulledSinceDraw);$", scroll, re.M)),
        "CONSTRUCTION": fragment(scroll,
            "        final boolean canParkStretch =" if "final boolean canParkStretch =" in scroll else
            "        mCanSuppressHeldStretch = " if "        mCanSuppressHeldStretch = " in scroll else
            "        mEdgeGlowTop =", "        initScrollView();"),
        "EDGE_POLICY": fragment(scroll, "    private final class ScrollViewEdgeEffect",
                                "    private static int clamp(")
            if "    private final class ScrollViewEdgeEffect" in scroll else "",
        "MOVE": fragment(scroll[move_start:], "                    final int oldY = mScrollY;",
                        "\n                }\n\n                // TODO: b/360198915"),
        "WHEEL": fragment(scroll[scroll.index("public boolean onGenericMotionEvent"):],
                          "                    if (newScrollY < 0) {",
                          "                    if (newScrollY != oldScrollY) {"),
        "INTERCEPT_RELEASE": fragment(scroll, "                /* Release the drag */",
                                      "                break;"),
        "CATCH": fragment(scroll, "                // Catch the edge effect if it is active.",
                         "                if (mIsBeingDragged && mScrollStrictSpan == null)"),
        "SCROLL_METHODS": "\n".join(method(scroll, signature) for signature in signatures),
    }
    for marker, code in snippets.items():
        template = template.replace(f"// INSERT_{marker}", code)
    return template


def locate(directory, name):
    file = directory / name
    return file if file.is_file() else directory / source_package(name) / name


def source_package(name):
    return VIEW_PACKAGE if name == "View.java" else PACKAGE


def apply(directory, files, digests, patch):
    for name, text in files.items():
        path = directory / source_package(name) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "apply", "--check", patch], cwd=directory, check=True)
    subprocess.run(["git", "apply", patch], cwd=directory, check=True)
    result = {}
    for name, digest in digests.items():
        match = re.search(rf"^index {digest}\.\.([0-9a-f]{{40}}) ", patch.read_text(), re.M)
        if not match:
            raise SystemExit(f"No full blob index for {name}")
        result[name] = read_blob(directory / source_package(name) / name, match[1])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="original pinned Java files")
    parser.add_argument("old", type=Path, help="Java files at experiment commit 67211ed")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--forks", type=int, default=4)
    parser.add_argument("--cpu", type=int, default=6)
    parser.add_argument("--jvm", choices=["tiered", "c2", "int"], default="tiered")
    parser.add_argument("--only", default="", help="comma-separated benchmark workloads")
    args = parser.parse_args()
    before = {name: read_blob(locate(args.source, name), digest) for name, digest in BLOBS.items()}
    old = {name: read_blob(locate(args.old, name), digest) for name, digest in OLD_BLOBS.items()}
    view = read_blob(locate(args.source, "View.java"), VIEW_BLOB)
    before["View.java"] = view
    old_view = locate(args.old, "View.java")
    old["View.java"] = read_blob(old_view, VIEW_BLOB) if old_view.is_file() else view
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        after = apply(work / "base", before, {**BLOBS, "View.java": VIEW_BLOB}, PATCH)
        also_after = apply(work / "old", old, {**OLD_BLOBS, "View.java": VIEW_BLOB}, UPDATE)
        assert after == also_after
        print("PASS exact original and published experiment blobs; both patches pass git apply --check and produce identical blobs",
              flush=True)

        start = "    public boolean onTouchEvent(MotionEvent ev) {"
        stop = "\n    private void onSecondaryPointerUp("
        assert fragment(before["ScrollView.java"], start, stop) == fragment(after["ScrollView.java"], start, stop)
        stock_draw = method(before["ScrollView.java"], "    public void draw(Canvas canvas)")
        new_draw = method(after["ScrollView.java"], "    public void draw(Canvas canvas)")
        assert stock_draw == new_draw
        print("PASS byte-for-byte complete stock ScrollView.onTouchEvent and ScrollView.draw",
              flush=True)

        models = (HERE / "StretchModels.java.in").read_text().replace(
            "// INSERT_OWNERSHIP_CHECK",
            method(after["View.java"], "    protected final boolean isRecordingOwnDisplayList("))
        java = work / "StretchFixture.java"
        fixture = ((HERE / "StretchFixture.java.in").read_text()
                   .replace("// INSERT_MODELS", models)
                   .replace("// INSERT_BENCHMARK", (HERE / "StretchBenchmark.java.in").read_text()))
        for name, label, sources in (("Stock", "STOCK", before), ("Old", "OLD", old),
                                     ("Patched", "PATCHED", after), ("Repeat", "REPEAT", before)):
            fixture = fixture.replace(f"// INSERT_{label}", engine(name, sources["EdgeEffect.java"],
                                                                  sources["ScrollView.java"]))
        java.write_text(fixture)
        subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", work, java],
                       check=True)
        command = ["java", "-Xms256m", "-Xmx256m", "-Xbatch", "-cp", work, "StretchFixture"]
        subprocess.run(command, check=True)
        if args.benchmark:
            if args.forks < 1:
                parser.error("--forks must be positive")
            # Use the same binary names and benchmark driver in all four JVMs. The
            # repeat runs the exact same compiled classes as stock.
            template = (HERE / "StretchFixture.java.in").read_text().split("    static void equal(", 1)[0]
            common = template.replace("// INSERT_MODELS", models)
            for marker in ("STOCK", "OLD", "PATCHED", "REPEAT"):
                common = common.replace(f"// INSERT_{marker}", "")
            core = (HERE / "StretchBenchmark.java.in").read_text()
            dirs = {}
            for variant, sources in (("stock", before), ("old", old), ("new", after)):
                output = work / ("isolated-" + variant)
                output.mkdir()
                java = output / "StretchFixture.java"
                subject = engine("Subject", sources["EdgeEffect.java"], sources["ScrollView.java"])
                java.write_text(common + subject + core + """
                    static Engine view(String ignored, boolean stretch, boolean bottom) {
                        return new Subject.ScrollView(stretch, bottom);
                    }

                    public static void main(String[] args) {
                        benchmark(args[0], args.length > 1 ? args[1] : "");
                    }
                }
                """)
                subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main",
                                "-d", output, java], check=True)
                dirs[variant] = output
            dirs["repeat"] = dirs["stock"]
            extra_vm_args = {"tiered": [], "c2": ["-XX:-TieredCompilation"], "int": ["-Xint"]}[args.jvm]
            order = ("stock", "old", "new", "repeat")
            for fork in range(args.forks):
                rotated = order[fork % len(order):] + order[:fork % len(order)]
                for key in rotated:
                    print(f"fork,{fork + 1},{key},cpu{args.cpu}", flush=True)
                    subprocess.run(["taskset", "-c", str(args.cpu), "java", "-Xms256m", "-Xmx256m",
                                    "-Xbatch", *extra_vm_args, "-cp", dirs[key], "StretchFixture",
                                    key, args.only], check=True)
