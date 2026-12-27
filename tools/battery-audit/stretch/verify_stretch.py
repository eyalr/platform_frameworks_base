#!/usr/bin/env python3
"""Check pinned patch and replay exact EdgeEffect/ScrollView logic on a host JVM."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PATCH = HERE / "0008-scroll-view-stop-reinvalidating-held-stretch.patch"
PACKAGE = Path("core/java/android/widget")
BLOBS = {
    "EdgeEffect.java": "89b720fc19cd5648e52c411526fb9f66918b0da0",
    "ScrollView.java": "e887fba176c32be1c434de5a76e0303c3d4ffa37",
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
        "    private boolean drawEdgeEffect(",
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
        "POLICY": fragment(scroll, "        mCanSuppressHeldStretch = ", "        mEdgeGlowTop =")
            if "        mCanSuppressHeldStretch = " in scroll else "",
        "MOVE": fragment(scroll[move_start:], "                    final int oldY = mScrollY;",
                        "\n                }\n\n                // TODO: b/360198915"),
        "WHEEL": fragment(scroll[scroll.index("public boolean onGenericMotionEvent"):],
                          "                    if (newScrollY < 0) {",
                          "                    if (newScrollY != oldScrollY) {"),
        "CATCH": fragment(scroll, "                // Catch the edge effect if it is active.",
                         "                if (mIsBeingDragged && mScrollStrictSpan == null)"),
        "SCROLL_METHODS": "\n".join(method(scroll, signature) for signature in signatures),
    }
    for marker, code in snippets.items():
        template = template.replace(f"// INSERT_{marker}", code)
    return template


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory holding both unmodified pinned Java files")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--forks", type=int, default=1)
    args = parser.parse_args()
    before = {name: read_blob(args.source / name, digest) for name, digest in BLOBS.items()}
    patch_text = PATCH.read_text()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        source_dir = work / PACKAGE
        source_dir.mkdir(parents=True)
        for name in BLOBS:
            (source_dir / name).write_bytes((args.source / name).read_bytes())
        subprocess.run(["git", "apply", "--check", PATCH], cwd=work, check=True)
        subprocess.run(["git", "apply", PATCH], cwd=work, check=True)
        after = {}
        for name, digest in BLOBS.items():
            match = re.search(rf"^index {digest}\.\.([0-9a-f]{{40}}) ", patch_text, re.M)
            if not match:
                raise SystemExit(f"No full blob index for {name}")
            after[name] = read_blob(source_dir / name, match[1])
        print("PASS exact original and patched blobs and git apply --check", flush=True)

        java = work / "StretchFixture.java"
        java.write_text((HERE / "StretchFixture.java.in").read_text()
                        .replace("// INSERT_MODELS", (HERE / "StretchModels.java.in").read_text())
                        .replace("// INSERT_BENCHMARK", (HERE / "StretchBenchmark.java.in").read_text())
                        .replace("// INSERT_STOCK", engine("Stock", before["EdgeEffect.java"],
                                                          before["ScrollView.java"]))
                        .replace("// INSERT_PATCHED", engine("Patched", after["EdgeEffect.java"],
                                                            after["ScrollView.java"])))
        subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", work, java],
                       check=True)
        command = ["java", "-Xms256m", "-Xmx256m", "-Xbatch", "-cp", work, "StretchFixture"]
        if args.benchmark:
            command.append("--benchmark")
        if args.forks < 1:
            parser.error("--forks must be positive")
        for fork in range(args.forks):
            if args.benchmark:
                print(f"JVM {fork + 1}/{args.forks}", flush=True)
            subprocess.run(command, check=True)
