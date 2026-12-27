#!/usr/bin/env python3
"""Check the pinned patch and compare Launcher dot methods in a host fixture."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PATCH = HERE / "0007-launcher-skip-unchanged-notification-dot-scale.patch"
FILES = {
    Path("src/com/android/launcher3/BubbleTextView.java"):
        "454c650ec8ed875332dbed9d69bc4188e302d7f9",
    Path("src/com/android/launcher3/folder/FolderIcon.java"):
        "eb8ff6b90028a597ee45e7ae7023714c427aca5d",
}


def blob(file, expected):
    actual = subprocess.check_output(["git", "hash-object", file], text=True).strip()
    if actual != expected:
        raise SystemExit(f"{file}: expected {expected}, found {actual}")


def method(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n    }", start) + len("\n    }")]


def engine(name, sources):
    content = (HERE / "DotEngine.java.in").read_text().replace("ENGINE_NAME", name)
    for label, source in zip(("BUBBLE", "FOLDER"), sources):
        prop = source.index("    private static final Property<", source.index("public class "))
        m = re.search(r"^    private static final Property<[^\n]+, Float>\s+DOT_SCALE_PROPERTY",
                      source[prop:], re.M)
        start = prop + m.start()
        prop_end = source.index("\n    };", start) + len("\n    };")
        functions = [
            "    private void cancelDotScaleAnim(",
            "    public void animateDotScale(",
            "    public boolean hasDot(",
            "    public void setForceHideDot(",
        ]
        functions.append("    public void applyDotState(" if label == "BUBBLE"
                         else "    public void updateDotInfo(")
        content = content.replace(f"// INSERT_{label}_PROPERTY", source[start:prop_end])
        content = content.replace(f"// INSERT_{label}_METHODS",
                                  "\n\n".join(method(source, entry) for entry in functions))
    return content


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory holding both pinned Java files")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--forks", type=int, default=1)
    parser.add_argument("--stock-control", action="store_true",
                        help="benchmark two independently named stock engines as a timing control")
    args = parser.parse_args()
    if args.stock_control and not args.benchmark:
        parser.error("--stock-control requires --benchmark")
    patch_text = PATCH.read_text()
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder)
        before = []
        for path, expected in FILES.items():
            source = args.source / path.name
            blob(source, expected)
            before.append(source.read_text())
            output = scratch / path
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(source.read_bytes())

        subprocess.run(["git", "apply", "--check", PATCH], cwd=scratch, check=True)
        subprocess.run(["git", "apply", PATCH], cwd=scratch, check=True)
        after = []
        for path, expected in FILES.items():
            changed = re.search(rf"^index {expected}\.\.([0-9a-f]{{40}}) ", patch_text, re.M)
            if changed is None:
                raise SystemExit(f"no full Git blob index for {path}")
            blob(scratch / path, changed[1])
            after.append((scratch / path).read_text())
        print("PASS original and patched Git blobs and git apply --check", flush=True)

        java = scratch / "LauncherDotFixture.java"
        fixture = (HERE / "LauncherDotFixture.java.in").read_text()
        java.write_text(
            fixture.replace("// INSERT_STOCK", engine("Stock", before))
            .replace("// INSERT_PATCHED", engine("Patched", before if args.stock_control else after))
            .replace("// INSERT_MODEL", (HERE / "AnimatorModel.java.in").read_text())
            .replace("// INSERT_BENCHMARK", (HERE / "DotBenchmark.java.in").read_text())
        )
        subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", scratch, java],
                       check=True)
        command = ["java", "-Xms256m", "-Xmx256m", "-Xbatch", "-XX:-TieredCompilation",
                   "-XX:CompileThreshold=2500", "-cp", scratch, "LauncherDotFixture"]
        if args.benchmark:
            command.append("--benchmark")
            if args.stock_control:
                command.append("--stock-control")
            for fork in range(args.forks):
                print(f"JVM {fork + 1}/{args.forks}", flush=True)
                subprocess.run(command, check=True)
        else:
            subprocess.run(command, check=True)
