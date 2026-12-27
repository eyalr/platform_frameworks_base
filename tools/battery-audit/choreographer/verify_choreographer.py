#!/usr/bin/env python3
"""Verify the patch and run pinned callback queue methods on a host JVM."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PATCH = HERE / "0006-choreographer-resume-callback-insertion.patch"
SOURCE_PATH = Path("core/java/android/view/Choreographer.java")
SOURCE_BLOB = "7e583c5814eb8aeb13739ca001432ad23b1031fe"


def assert_blob(path, expected):
    actual = subprocess.check_output(["git", "hash-object", path], text=True).strip()
    if actual != expected:
        raise SystemExit(f"{path}: expected {expected}, found {actual}")


def engine(name, source):
    template = (HERE / "QueueEngine.java.in").read_text().replace("ENGINE_NAME", name)
    record = source.index("    private static final class CallbackRecord")
    queue = source.index("    private final class CallbackQueue")
    pool = source.index("    private CallbackRecord obtainCallbackLocked(")
    pool_end = source.index("    // Used in robolectric tests.", pool)
    edits = {
        "RECORD": source[record:queue],
        "QUEUE": source[queue:source.rfind("}")],
        "POOL": source[pool:pool_end],
        "INVARIANT": (
            'if (owner.queue.mLastInserted != null && !seen.contains(owner.queue.mLastInserted)) '
            'throw new AssertionError("cursor points outside the live queue");'
            if name == "Patched" else ""
        ),
    }
    for key, value in edits.items():
        template = template.replace(f"// INSERT_{key}", value)
    return template


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--patch", type=Path, default=PATCH, help="alternative patch to verify")
    parser.add_argument("--forks", type=int, default=1)
    args = parser.parse_args()
    assert_blob(args.source, SOURCE_BLOB)
    after = re.search(rf"^index {SOURCE_BLOB}\.\.([0-9a-f]{{40}}) ", args.patch.read_text(), re.M)
    if not after:
        raise SystemExit("Missing full Git blob indexes in patch")

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        target = root / SOURCE_PATH
        target.parent.mkdir(parents=True)
        target.write_bytes(args.source.read_bytes())
        patch = args.patch.resolve()
        subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
        subprocess.run(["git", "apply", patch], cwd=root, check=True)
        assert_blob(target, after[1])
        print("PASS stock and patched source blobs and git apply --check", flush=True)

        java = root / "CallbackQueueFixture.java"
        template = (HERE / "CallbackQueueFixture.java.in").read_text()
        java.write_text(template.replace("// INSERT_STOCK", engine("Stock", args.source.read_text()))
                        .replace("// INSERT_PATCHED", engine("Patched", target.read_text()))
                        .replace("// INSERT_BENCHMARK", (HERE / "QueueBenchmark.java.in").read_text()))
        subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", root, java],
                       check=True)
        command = ["java", "-Xms256m", "-Xmx256m", "-Xbatch", "-cp", root, "CallbackQueueFixture"]
        if args.benchmark:
            if args.forks < 1:
                parser.error("--forks must be positive")
            command.append("--benchmark")
            for fork in range(args.forks):
                print(f"JVM {fork + 1}/{args.forks}", flush=True)
                subprocess.run(command, check=True)
        else:
            subprocess.run(command, check=True)
