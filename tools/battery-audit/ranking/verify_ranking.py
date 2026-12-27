#!/usr/bin/env python3
"""Verify the patch against exact source blobs and run stock/patched rankings on a JDK."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
PACKAGE = Path("services/core/java/com/android/server/notification")
TEST_PACKAGE = Path("services/tests/uiservicestests/src/com/android/server/notification")
PATCH = HERE / "0005-notification-ranking-compact-sort-key.patch"
PINNED = {
    "GlobalSortKeyComparator.java": "acedafc4025cb9f5dca9b7e99a396a44b9bce05a",
    "GlobalSortKeyComparatorTest.java": "d3e1b902cea0d028720c4bf8f6e9d04d789ef010",
    "NotificationRecord.java": "9254d16d56cccd5efb961f61040ef8c77b68b137",
    "RankingHelper.java": "5b005a02560e0262608e3b99856e88ea431f973e",
}


def read_blobs(directory, expected, checkout=False):
    files = {}
    for name, sha in expected.items():
        path = directory / (project_path(name) if checkout else name)
        actual = subprocess.check_output(["git", "hash-object", path], text=True).strip()
        if actual != sha:
            raise SystemExit(f"{path}: expected {sha}, found {actual}")
        files[name] = path.read_text()
    return files


def project_path(name):
    package = TEST_PACKAGE if name.endswith("Test.java") else PACKAGE
    return package / name


def capture(source, start, end):
    return source[source.index(start):source.index(end, source.index(start) + len(start))]


def fixture_engine(name, sources):
    template = (HERE / "RankingEngine.java.in").read_text().replace("ENGINE_NAME", name)
    comparator = sources["GlobalSortKeyComparator.java"]
    record = sources["NotificationRecord.java"]
    ranking = sources["RankingHelper.java"]
    fields_start = "    static final long NO_GLOBAL_SORT_KEY_ORDER"
    fields = (
        capture(record, fields_start, "    private int mPackageVisibility")
        if fields_start in record else "    private String mGlobalSortKey;\n"
    )
    extras = (
        ranking[ranking.index("    private static void appendLowHexDigits"):ranking.rindex("}")]
        if "    private static void appendLowHexDigits" in ranking else ""
    )
    sections = {
        "FIELDS": fields,
        "ACCESSORS": capture(record, "    public void setGlobalSortKey(String",
                             "    /** Check if any of the listeners"),
        "COMPARATOR": comparator[comparator.index("public class GlobalSortKeyComparator"):],
        "SORT": capture(ranking, "    public void sort(", "    public int indexOf("),
        "INDEX": capture(ranking, "    public int indexOf(", "    public void dump("),
        "FORMAT": extras,
    }
    sections["COMPARATOR"] = sections["COMPARATOR"].replace("public class ", "public static class ", 1)
    for marker, contents in sections.items():
        template = template.replace(f"// INSERT_{marker}", contents)
    return template


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory containing the four pinned Java files")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--forks", type=int, default=1, help="independent benchmark JVMs")
    args = parser.parse_args()

    before = read_blobs(args.source, PINNED)
    patch_text = PATCH.read_text()
    next_shas = {}
    for name, pin in PINNED.items():
        match = re.search(rf"^index {pin}\.\.([0-9a-f]{{40}}) ", patch_text, re.M)
        if not match:
            raise SystemExit(f"Missing expected patch blob header for {name}")
        next_shas[name] = match[1]

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name in PINNED:
            destination = root / project_path(name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((args.source / name).read_bytes())
        subprocess.run(["git", "apply", "--check", PATCH], cwd=root, check=True)
        subprocess.run(["git", "apply", PATCH], cwd=root, check=True)
        after = read_blobs(root, next_shas, checkout=True)
        print("PASS pinned original and patched blobs and git apply --check", flush=True)

        harness = (HERE / "RankingFixture.java.in").read_text()
        for name, sources in (("Baseline", before), ("Patched", after)):
            harness = harness.replace(f"// INSERT_{name.upper()}", fixture_engine(name, sources))
        source = root / "RankingFixture.java"
        source.write_text(harness)
        subprocess.run([
            "java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", root, source
        ], check=True)
        command = ["java", "-Xms512m", "-Xmx512m", "-Xbatch", "-cp", root, "RankingFixture"]
        if args.benchmark:
            if args.forks < 1:
                parser.error("--forks must be positive")
            command.append("--benchmark")
            for fork in range(args.forks):
                print(f"JVM {fork + 1}/{args.forks}", flush=True)
                subprocess.run(command, check=True)
        else:
            subprocess.run(command, check=True)
