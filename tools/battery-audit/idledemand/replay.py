#!/usr/bin/env python3
"""Compile the idle controllers and replay alarm events against three source snapshots."""

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

CONTROLLERS = Path("apex/jobscheduler/service/java/com/android/server/job/controllers")
PACKAGE = "com.android.server.job.controllers"
PRODUCTION = (
    "IdleController.java",
    "idle/DeviceIdlenessTracker.java",
    "idle/IdlenessListener.java",
    "idle/IdlenessTracker.java",
)


def method(source, name, optional=False):
    """Copy a production method verbatim into the FlexibilityController dependency shell."""
    match = re.search(r"^    (?:private )?(?:void|boolean) " + name + r"\([^\n]*\) \{",
                      source, re.MULTILINE)
    if match is None:
        if optional:
            return ""
        raise ValueError(f"Missing platform method {name}")
    end = source.index("\n    }", match.end()) + len("\n    }")
    return source[match.start():end]


def java_file(directory, name, source):
    package, cls = name.rsplit(".", 1)
    path = directory / package.replace(".", "/") / (cls + ".java")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"package {package};\n\n{source.strip()}\n")


def write_stubs(directory, source):
    # Each section of stubs.txt contains a qualified class name and its Java body.
    for section in Path(__file__).with_name("stubs.txt").read_text().split("\n===\n"):
        name, body = section.split("\n", 1)
        if name.endswith(".FlexibilityController"):
            setter = method(source, "setIdleStateUpdater", optional=True)
            field = "private LongConsumer mIdleStateUpdater;" if setter else ""
            methods = [field, setter, *(method(source, n) for n in (
                "isEnabled", "updateAppliedConstraintsLocked", "setConstraintSatisfied"))]
            body = body.replace("INSERT_PRODUCTION", "\n".join(methods))
        java_file(directory, name, body)


def replay(root, version):
    with tempfile.TemporaryDirectory(prefix="idledemand-") as directory:
        source_dir = Path(directory) / "src"
        output_dir = Path(directory) / "classes"
        write_stubs(source_dir, (root / CONTROLLERS / "FlexibilityController.java").read_text())
        controller_folder = source_dir / PACKAGE.replace(".", "/")
        for name in PRODUCTION:
            destination = controller_folder / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / CONTROLLERS / name, destination)
        scenario = Path(__file__).with_name("Replay.java")
        subprocess.run(["javac", "-d", str(output_dir), str(scenario),
                        *map(str, sorted(source_dir.rglob("*.java")))], check=True)
        subprocess.run(["java", "-cp", str(output_dir), PACKAGE + ".Replay", version], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for version in ("upstream", "prior", "candidate"):
        parser.add_argument(version, type=Path, help="Frameworks/base snapshot to replay")
    args = parser.parse_args()
    for version, root in vars(args).items():
        replay(root, version)


if __name__ == "__main__":
    main()
