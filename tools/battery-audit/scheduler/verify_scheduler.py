#!/usr/bin/env python3
"""Compile pinned scheduler fragments alongside inert host-side fakes."""

import argparse
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
FRAMEWORK_PATH = Path("apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java")
SOURCE_BLOB = "09163e550b4b3d660e5b0b0f31faf7656bd00ce2"
PATCHED_BLOB = "fc00dfced7d5a710cd648819b4268cfddb9b37c9"
PARSER_BLOB = "7e7a5e451a5b0b04b3dfe55a8f4f9025972e9d9d"
SPARSE_BLOB = "e900c6b439735d416ee758046a58bf6cab328286"
PATCH = HERE / "0004-jobscheduler-keep-default-cellular-threshold.patch"
SLICES = {
    "IMMEDIATE": (2037, 2043),
    "DISPATCH": (3648, 3657),
    "DOZE": (2604, 2615),
    "ACTIVE": (2702, 2724),
    "CLASSIFY": (3949, 4002),
    "ADD_BATCH": (4004, 4028),
    "SELECT_NETWORKS": (4073, 4129),
    "SELECT_CPU": (4131, 4153),
    "MAX_DELAY": (3923, 3928),
    "CONFIG_DISPATCH": (618, 626),
    "KEYS": (725, 736),
    "DEFAULTS": (798, 811),
    "CONSTANT_FIELDS": (919, 925),
    "CONFIG_CONSTRUCTOR": (1083, 1086),
}


def read_blob(file, expected):
    blob = subprocess.check_output(["git", "hash-object", file], text=True).strip()
    if blob != expected:
        raise SystemExit(f"{file}: expected {expected}, found {blob}")
    return file.read_text()


def excerpt(source, first, last):
    return "\n".join(source.splitlines()[first - 1:last])


def substitute(fixture, name, source):
    marker = f"// INSERT_{name}"
    if fixture.count(marker) != 1:
        raise SystemExit(f"Missing or duplicate fixture marker {marker}")
    return fixture.replace(marker, source)


def config_methods(source):
    start = source.index("        private void updateConnectivityConstantsLocked() {")
    stop = source.index("        private void updatePersistingConstantsLocked()", start)
    return source[start:stop]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scheduler_source", type=Path)
    parser.add_argument("parser_source", type=Path)
    parser.add_argument("sparse_source", type=Path)
    args = parser.parse_args()
    baseline = read_blob(args.scheduler_source, SOURCE_BLOB)
    parser_source = read_blob(args.parser_source, PARSER_BLOB)
    sparse_source = read_blob(args.sparse_source, SPARSE_BLOB)

    fixture = (HERE / "SchedulerChoices.java.in").read_text()
    for name, (first, last) in SLICES.items():
        fixture = substitute(fixture, name, excerpt(baseline, first, last))
    fixture = substitute(
        fixture, "PARSER", excerpt(parser_source, 42, 88) + "\n" + excerpt(parser_source, 189, 198)
    )
    fixture = substitute(fixture, "SPARSE_LOOKUP", excerpt(sparse_source, 102, 118))
    print("PASS exact pinned scheduler, parser and sparse-array source blobs", flush=True)
    with tempfile.TemporaryDirectory() as directory:
        directory = Path(directory)
        source_file = directory / FRAMEWORK_PATH
        source_file.parent.mkdir(parents=True)
        source_file.write_bytes(args.scheduler_source.read_bytes())
        subprocess.run(["git", "apply", "--check", PATCH], cwd=directory, check=True)
        subprocess.run(["git", "apply", PATCH], cwd=directory, check=True)
        patched = read_blob(source_file, PATCHED_BLOB)
        print("PASS git apply --check and exact patched scheduler source blob", flush=True)

        java_file = directory / "SchedulerChoices.java"
        for name, source in (("baseline", baseline), ("patched", patched)):
            print(f"\n{name}", flush=True)
            java_file.write_text(substitute(fixture, "CONFIG_METHODS", config_methods(source)))
            subprocess.run(["java", java_file, name], check=True)
