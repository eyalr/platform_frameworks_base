#!/usr/bin/env python3
"""Compare the pinned AOSP alarm store with the historical patch or a candidate file."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from store_source import extract_field, store_members

HERE = Path(__file__).resolve().parent
SOURCE_PATH = Path(
    "apex/jobscheduler/service/java/com/android/server/alarm/LazyAlarmStore.java"
)
SOURCE_BLOB = "020b510269f8e5c9af3de756931e836028956cb3"


def host_class(name, java):
    members = [extract_field(java, "private final ArrayList<Alarm> mAlarms")]
    definitions = "\n\n".join(members + store_members(java))
    definitions += "\n\n    public List<Alarm> contents() { return mAlarms; }"
    return (
        f"    private static final class {name} implements Store {{\n"
        + "\n".join("    " + line if line else "" for line in definitions.splitlines())
        + "\n    }"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp_file", type=Path, help="original LazyAlarmStore.java")
    parser.add_argument("--candidate", type=Path,
                        help="compare this LazyAlarmStore.java directly")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    blob = subprocess.check_output(
        ["git", "hash-object", str(args.aosp_file.resolve())], text=True
    ).strip()
    if blob != SOURCE_BLOB:
        parser.error("source file does not match the pinned AOSP revision")
    before = args.aosp_file.read_text()
    template = (HERE / "AlarmHarness.java.in").read_text()
    with tempfile.TemporaryDirectory(prefix="lazy-alarm-store-") as working:
        root = Path(working)
        if args.candidate is None:
            source = root / SOURCE_PATH
            source.parent.mkdir(parents=True)
            source.write_text(before)
            patch = str(HERE / "lazy_alarm_store.patch")
            subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
            subprocess.run(["git", "apply", patch], cwd=root, check=True)
            after = source.read_text()
        else:
            after = args.candidate.read_text()
        harness = root / "AlarmHarness.java"
        harness.write_text(
            template.replace("/* GENERATED_BEFORE */", host_class("Before", before))
            .replace("/* GENERATED_AFTER */", host_class("After", after))
        )
        command = ["java", "-Xms128m", "-Xmx256m", str(harness)]
        if args.verify_only:
            command.append("--verify-only")
        subprocess.run(command, cwd=root, check=True)


if __name__ == "__main__":
    main()
