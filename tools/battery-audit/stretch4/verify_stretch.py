#!/usr/bin/env python3
"""Check pinned patch and replay exact EdgeEffect/ScrollView logic on a host JVM."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PATCH = HERE / "0011-share-held-stretch-with-horizontal-scroll-view.patch"
STANDALONE = HERE / "0011-standalone-park-held-stretch-both-scroll-views.patch"
PACKAGE = Path("core/java/android/widget")
VIEW_PACKAGE = Path("core/java/android/view")
BLOBS = {
    "EdgeEffect.java": "89b720fc19cd5648e52c411526fb9f66918b0da0",
    "ScrollView.java": "e887fba176c32be1c434de5a76e0303c3d4ffa37",
    "HorizontalScrollView.java": "ee5c2941376abed76b73ef409661066e3bd700bd",
    "View.java": "4e910b69d1be763d9a990a62428a9b868d748860",
}
OLD_BLOBS = {
    **BLOBS,
    "EdgeEffect.java": "939a72c19de7857aff8926a5e0cffd51dc1a34bb",
    "ScrollView.java": "dd75bef3e0c887bdaf61ef0637b048890f70ff55",
    "View.java": "89cc773136c4f93cb12b66a3e8c65a1a68ea7cbc",
}
SHARED = "ScrollStretchEdgeEffect.java"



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


def engine(name, edge, scroll, shared, horizontal):
    template = (HERE / "StretchEngine.java.in").read_text().replace("ENGINE_NAME", name)
    if horizontal:
        axis_names = {
            "ScrollView": "HorizontalScrollView", "mEdgeGlowTop": "mEdgeGlowLeft",
            "mEdgeGlowBottom": "mEdgeGlowRight", "deltaY": "deltaX",
            "mScrollX": "mScrollY", "mScrollY": "mScrollX", "mLastMotionY": "mLastMotionX",
            "newScrollY": "newScrollX",
        }
        template = re.sub(r"\b(" + "|".join(axis_names) + r")\b",
                          lambda m: axis_names[m[0]], template)
        template = template.replace("int x, int delta, int scrollX, int current, int maxX, int range,",
                                    "int delta, int y, int current, int scrollY, int range, int maxY,")
        template = template.replace("Compatibility.stretch = stretch;",
                                    "Compatibility.stretch = stretch; width = 200; height = 100;")
        template = template.replace("this.height = height", "this.width = height").replace("Snapshot(node.y,", "Snapshot(node.x,")
        template = template.replace("flingWithNestedDispatch(velocity);", "absorbAtBound(velocity);")
        template = template.replace("        // INSERT_SCROLL_METHODS",
            """        void endDrag() {
            // INSERT_CANCEL
        }
        void absorbAtBound(int velocityX) {
            int maxScroll = getScrollRange();
            boolean shouldFling = false;
            // INSERT_ABSORB
        }
        // INSERT_SCROLL_METHODS""")
    first = "Left" if horizontal else "Top"
    axis = "X" if horizontal else "Y"
    signatures = (
        "    private boolean shouldDisplayEdgeEffects()",
        "    public void setOverScrollMode(",
        "    protected void onDetachedFromWindow()",
        "    public void onViewRemoved(",
        "    protected void onChildVisibilityChanged(",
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
            f"        mEdgeGlow{first} =", "        initScrollView();"),
        "EDGE_POLICY": method(scroll, "    private final class ScrollViewEdgeEffect") +
            method(scroll, "    private final class OwnedEdgeEffect").replace("View getOwner()", "FrameLayout getOwner()"),
        "MOVE": fragment(scroll[move_start:], f"                    final int old{axis} = mScroll{axis};",
                         "\n                }\n                break;" if horizontal else
                         "\n                }\n\n                // TODO: b/360198915"),
        "WHEEL": fragment(scroll[scroll.index("public boolean onGenericMotionEvent"):],
                          f"if (newScroll{axis} < 0) {{",
                          f"if (newScroll{axis} != oldScroll{axis}) {{"),
        "INTERCEPT_RELEASE": fragment(scroll, "                /* Release the drag */",
                                      "                break;"),
        "CATCH": fragment(scroll, "                // Catch the edge effect if it is active.",
                         "                break;" if horizontal else
                         "                if (mIsBeingDragged && mScrollStrictSpan == null)"),
        "SCROLL_METHODS": "\n".join(method(scroll, signature) for signature in signatures),
    }
    if horizontal:
        snippets["CANCEL"] = fragment(scroll[move_start:], "                if (mIsBeingDragged && getChildCount() > 0)", "                break;")
        snippets["ABSORB"] = fragment(scroll, "            if (mScrollX == 0 && !mEdgeGlowLeft.isFinished())", "            if (shouldFling)")
    if shared:
        extracted = shared[shared.index("abstract class ScrollStretchEdgeEffect"):]
        snippets["EDGE_EFFECT"] += extracted.replace("abstract class", "abstract static class", 1).replace("View owner", "FrameLayout owner").replace("View getOwner()", "FrameLayout getOwner()")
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
        match = re.search(rf"^index {digest}\.\.([0-9a-f]{{40}})(?: |$)", patch.read_text(), re.M)
        result[name] = read_blob(directory / source_package(name) / name, match[1] if match else digest)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="original pinned Java files")
    parser.add_argument("old", type=Path, help="Java files at published perf commit e4383d5")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--forks", type=int, default=4)
    parser.add_argument("--cpu", type=int, default=4)
    parser.add_argument("--axis", choices=["horizontal", "vertical"], default="horizontal")
    parser.add_argument("--jvm", choices=["tiered", "c2", "int"], default="tiered")
    parser.add_argument("--only", default="", help="comma-separated benchmark workloads")
    args = parser.parse_args()
    before = {name: read_blob(locate(args.source, name), digest) for name, digest in BLOBS.items()}
    old = {name: read_blob(locate(args.source if name == "HorizontalScrollView.java" else args.old,
                                  name), digest) for name, digest in OLD_BLOBS.items()}
    h = args.axis == "horizontal"
    view_name = "HorizontalScrollView" if h else "ScrollView"
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        after = apply(work / "perf", old, {**OLD_BLOBS, SHARED: "0" * 40}, PATCH)
        direct = apply(work / "stock", before, {**BLOBS, SHARED: "0" * 40}, STANDALONE)
        assert direct == after, "standalone and incremental sources differ"
        print("PASS pinned stock and perf patches apply and converge to identical blobs", flush=True)
        for name in ("HorizontalScrollView.java", "ScrollView.java"):
            for signature in ("    public boolean onTouchEvent(", "    public void draw(Canvas canvas)"):
                assert method(before[name], signature) == method(after[name], signature)
        print("PASS complete stock draw and onTouchEvent retained on both axes", flush=True)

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
                                                                  sources[view_name + ".java"], sources.get(SHARED), h))
        if h:
            fixture = re.sub(r"\bScrollView\b", view_name, fixture)
        java.write_text(fixture.replace("AXIS_HORIZONTAL", str(h).lower()))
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
                subject = engine("Subject", sources["EdgeEffect.java"], sources[view_name + ".java"], sources.get(SHARED), h)
                java.write_text(common + subject + core + """
                    static Engine view(String ignored, boolean stretch, boolean bottom) {
                        return new Subject.ScrollView(stretch, bottom);
                    }

                    public static void main(String[] args) {
                        benchmark(args[0], args.length > 1 ? args[1] : "");
                    }
                }
                """)
                if h:
                    java.write_text(re.sub(r"\bScrollView\b", view_name, java.read_text()))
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
