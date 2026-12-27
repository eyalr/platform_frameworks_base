#!/usr/bin/env python3
"""Replay exact AOSP list drawing and stretch helpers using pinned source blobs."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ABS = "core/java/android/widget/AbsListView.java"
PATCH = HERE / "0012-park-held-stretch-in-list-and-grid.patch"
PATCHED_BLOB = "62c2089a44b435462013f026e2aece9db8c0d188"

def read(path, expected):
    data = path.read_bytes()
    blob = hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
    if blob != expected:
        raise ValueError(f"Unexpected source blob for {path}: {blob}")
    return data.decode()

def method(java, signature):
    a = java.index("    "+signature)
    return java[a:java.index("\n    }\n",a)+6]

def engine(java, name, *, patched=False):
    signatures = ["public void draw(Canvas canvas)", "private int releaseGlow(",
                  "private int consumeFlingInStretch(", "private boolean shouldDisplayEdgeEffects()",
                  "private void invalidateEdgeEffects()", "private void onTouchCancel()",
                  "private void finishGlows()"]
    if patched:
        signatures += ["private void initEdgeEffects(", "public void setOverScrollMode(",
                       "public void onVisibilityAggregated(", "private boolean stopHeldStretchObserving()",
                       "private final class OwnedEdgeEffect"]
    parts = "\n\n".join(method(java, signature) for signature in signatures)
    generic = java.index("    public boolean onGenericMotionEvent(")
    feedback = java.index("                        if (scrollFeedbackApi()) {", generic)
    start = java.index("                        if (hitTopLimit) {", feedback)
    end = java.index("                        return true;", start)
    parts += ("\n@Override void wheel(boolean hitTopLimit, float overscroll) {\n"
              + java[start:end] + "\n}\n")
    scrolling = method(java, "private void scrollIfNeeded(")
    start = scrolling.index("                                if (incrementalDeltaY > 0) {")
    end = scrolling.index("\n                            }", start)
    parts += ("\n@Override void moveAtScrollEdge(int incrementalDeltaY, int x, int overscroll) {\n"
              + scrolling[start:end] + "\n}\n")
    ctor = "initEdgeEffects(new Context(), null);" if patched else (
        java[java.index("        mEdgeGlowBottom = new EdgeEffect(context);"):
             java.index("\n        initAbsListView();", java.index("        mEdgeGlowBottom = new EdgeEffect(context);"))]
    )
    template = (HERE / "ListEngine.java.in").read_text()
    return (template.replace("ENGINE_NAME", name).replace("/* CONSTRUCTOR */", ctor)
            .replace("/* METHODS */", parts.replace("AbsListView.this", name+".this")))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("abs_list_view",type=Path)
    p.add_argument("widget_helper_root",type=Path,help="directory containing final EdgeEffect and ScrollStretchEdgeEffect")
    p.add_argument("--benchmark",action="store_true")
    p.add_argument("--cpu", type=int, default=3)
    p.add_argument("--rounds", type=int, default=12)
    args = p.parse_args()
    source = read(args.abs_list_view,"3a046aac61ec8ecf93860f7e53768973ed46957b")
    edge = read(args.widget_helper_root/"EdgeEffect.java","939a72c19de7857aff8926a5e0cffd51dc1a34bb")
    shared = read(args.widget_helper_root/"ScrollStretchEdgeEffect.java",
                  "81f3e3e298254a3e48e6b1fc9b06184f8937e5ee")
    edge = edge[edge.index("public class EdgeEffect"):].replace("public class EdgeEffect",
                                                               "public static class EdgeEffect",1)
    shared = shared[shared.index("abstract class ScrollStretchEdgeEffect"):]
    with tempfile.TemporaryDirectory(prefix="abs-list-stretch-") as tmp:
        root = Path(tmp)
        target = root/ABS
        target.parent.mkdir(parents=True)
        target.write_text(source)
        subprocess.run(["git","apply","--check",str(PATCH)],cwd=root,check=True)
        subprocess.run(["git","apply",str(PATCH)],cwd=root,check=True)
        after = read(target, PATCHED_BLOB)
        for signature in ("public boolean onTouchEvent(", "private void scrollIfNeeded(",
                          "public void draw(Canvas canvas)", "private int releaseGlow(",
                          "private int consumeFlingInStretch("):
            assert method(source, signature) == method(after, signature), signature
        models = (HERE / "ListModels.java.in").read_text().replace("// INSERT_OWNERSHIP_CHECK", "")
        replay = (HERE / "ListReplay.java.in").read_text()
        common = (replay.replace("/* MODELS */", models).replace("/* EDGE */", edge)
                 .replace("/* SHARED */", "static " + shared))
        java = root / "ListReplay.java"
        java.write_text(common.replace("/* STOCK */", engine(source, "Stock"))
                        .replace("/* PATCHED */", engine(after, "Patched", patched=True)))
        vm = ["java", "-Xms128m", "-Xmx128m", "-Xbatch",
              "-XX:ActiveProcessorCount=1", "-XX:-TieredCompilation", "-XX:CompileThreshold=2500"]
        if not args.benchmark:
            subprocess.run([*vm, str(java)], check=True)
            return

        if args.rounds < 1:
            p.error("--rounds must be positive")
        # Each VM sees one implementation under the same class names. Stock A/A
        # reuses exactly the same compiled classes in two independent processes.
        bench = (HERE / "ListBenchmark.java.in").read_text()
        prefix = common.split("    /* STOCK */", 1)[0].replace(
            "class ListReplay {", "class ListBenchmark {")
        dirs = {}
        for key, java_source in (("stock", source), ("patched", after)):
            output = root / key
            output.mkdir()
            bench_source = output / "ListBenchmark.java"
            bench_source.write_text("import com.sun.management.ThreadMXBean;\n"
                                   + prefix + engine(java_source, "Subject", patched=key == "patched")
                                   + bench + "\n}\n")
            subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main",
                            "-d", output, bench_source], check=True)
            dirs[key] = output
        dirs["repeat"] = dirs["stock"]
        order = ("stock", "patched", "repeat")
        print("round,variant,workload,sample,cpu_ns_per_gesture,allocated_bytes_per_gesture,"
              "recordings_per_gesture,stretch_checksum", flush=True)
        for index in range(args.rounds):
            rotated = order[index % 3:] + order[:index % 3]
            if index % 2:
                rotated = rotated[::-1]
            for key in rotated:
                subprocess.run(["taskset", "-c", str(args.cpu), *vm, "-cp", dirs[key],
                                "ListBenchmark", str(index + 1), key], check=True)


if __name__ == "__main__":
    main()
