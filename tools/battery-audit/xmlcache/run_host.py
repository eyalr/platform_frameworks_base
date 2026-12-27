#!/usr/bin/env python3
"""Exercise the original and patched AOSP method bodies on the host."""

import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent
RELATIVE = Path("core/java/android/content/res/ResourcesImpl.java")
PATCH = HERE / "resources-xml-sieve.patch"
SOURCE_DIGEST = "f00e38ae8dd0fc9f6f9dc2c628e6c66683e818718d9f1263d141e91bfdaf592a"


def method(source, name, optional=False):
    found = re.findall(rf"^    (?:public |private )?\w+ {name}\(.*?^    }}$", source,
                       flags=re.MULTILINE | re.DOTALL)
    if optional and not found:
        return ""
    if len(found) != 1:
        raise ValueError(f"Expected one method named {name}, found {len(found)}")
    return found[0]


def extract(source, name):
    fields = [
        line for line in source.splitlines()
        if re.match(r"^    private .*\b(?:XML_BLOCK_CACHE_SIZE|mLastCachedXmlBlockIndex|"
                    r"mCachedXmlBlock\w+|mVisitedXmlBlocks|mXmlBlockCacheHand)\b", line)
    ]
    methods = [
        method(source, "flushLayoutCache"),
        method(source, "loadXmlResourceParser").replace(
            "    XmlResourceParser loadXmlResourceParser(", "    public XmlResourceParser loadXmlResourceParser("
        ),
        method(source, "nextXmlBlockCacheSlot", optional=True),
    ]
    if len(fields) != (5 if name == "StockCache" else 8):
        raise ValueError(f"Unexpected cache fields for {name}: {len(fields)}")

    return "\n".join([
        "import java.util.Arrays;", f"final class {name} implements ResourceCache {{",
        "    private final TestAssets mAssets;",
        f"    {name}(TestAssets assets) {{ mAssets = assets; }}",
        *fields, *methods, "}",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Pinned ResourcesImpl.java before applying the patch")
    parser.add_argument("--trace", action="append", type=Path, default=[])
    parser.add_argument("--no-timing", action="store_true")
    args = parser.parse_args()
    original = args.source.read_bytes()
    if hashlib.sha256(original).hexdigest() != SOURCE_DIGEST:
        raise SystemExit("Source hash mismatch: use the unmodified pinned ResourcesImpl.java.")
    java = shutil.which("java")
    if not java:
        raise SystemExit("OpenJDK 21+ is required.")
    compiler = shutil.which("javac")
    compiler_command = [compiler] if compiler else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]

    with tempfile.TemporaryDirectory(prefix="xml-cache-aosp-") as temporary:
        work = Path(temporary)
        target = work / RELATIVE
        target.parent.mkdir(parents=True)
        target.write_bytes(original)
        subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=work, check=True)
        subprocess.run(["git", "apply", str(PATCH)], cwd=work, check=True)

        for name, source in (
            ("StockCache", original.decode("utf-8")),
            ("SieveCache", target.read_text(encoding="utf-8")),
        ):
            (work / f"{name}.java").write_text(extract(source, name), encoding="utf-8")
        subprocess.run([
            *compiler_command, "-d", str(work), str(HERE / "XmlCacheHost.java"),
            "StockCache.java", "SieveCache.java",
        ], cwd=work, check=True)
        subprocess.run([
            java, "-cp", str(work), "XmlCacheHost", "no-timing" if args.no_timing else "timing",
            *(str(path.resolve()) for path in args.trace),
        ], cwd=work, check=True)


if __name__ == "__main__":
    main()
