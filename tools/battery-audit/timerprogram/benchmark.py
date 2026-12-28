#!/usr/bin/env python3
"""Measure AlarmManager timer programming on Linux with synthetic alarm batches."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "disarm"))
from replay import JAVA, NATIVE, definition, reschedule_methods

VERSIONS = ("Upstream", "Prior", "Candidate")


def generate(version, tree, out):
    source = (tree / JAVA).read_text()
    native = (tree / NATIVE).read_text()
    methods = [
        reschedule_methods(source),
        definition(source, r"private (?:boolean|void) setLocked\("),
    ]
    for signature in (
        r"private boolean hasUserWakeupByLocked\(",
        r"private boolean isKernelAlarmAlreadySetLocked\(",
        r"private boolean shouldKeepNonWakeupAlarmLocked\(",
    ):
        if re.search(rf"^    {signature}", source, re.M):
            methods.append(definition(source, signature))
    injector = [definition(source, r"(?:boolean|void) setAlarm\(", indent="        ")]
    if "boolean disarmAlarm(" in source:
        injector.append(definition(source, r"boolean disarmAlarm\(", indent="        "))
    interactive = definition(source, r"void interactiveStateChangedLocked\(")
    drain = re.search(r"rescheduleKernelAlarmsLocked\(true[^;]+;", interactive)
    fixture = (HERE / "Version.java.in").read_text()
    (out / f"{version}.java").write_text(
        fixture.replace("@VERSION@", version)
        .replace("@DRAIN@", drain[0] if drain else "")
        .replace("@METHODS@", "\n".join(methods))
        .replace("@INJECTOR@", "\n".join(injector).replace("AlarmManagerService.", f"{version}."))
    )

    declarations = native[native.index("class AlarmImpl"):native.index("AlarmImpl::~AlarmImpl")]
    native_methods = [
        declarations,
        definition(native, r"AlarmImpl::~AlarmImpl\(\)", indent=""),
        definition(native, r"int AlarmImpl::set\(", indent=""),
    ]
    disarm = "return ENOSYS;"
    if "int AlarmImpl::disarm(" in native:
        native_methods.append(definition(native, r"int AlarmImpl::disarm\(", indent=""))
        disarm = "return context->alarm.disarm(type) == 0 ? 0 : errno;"
    fixture = (HERE / "version.cpp.in").read_text()
    (out / f"{version}.cpp").write_text(
        fixture.replace("@VERSION@", version)
        .replace("@METHODS@", "\n".join(native_methods))
        .replace("@DISARM@", disarm)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for version in VERSIONS:
        parser.add_argument(version.lower(), type=Path)
    parser.add_argument("--updates", type=int, default=131072)
    parser.add_argument("--trials", type=int, default=9)
    args = parser.parse_args()
    if args.updates < 64 or args.updates % 64 or args.trials < 1:
        parser.error("updates must be a positive multiple of 64 and trials must be positive")
    java = Path(shutil.which("java")).resolve()
    with tempfile.TemporaryDirectory(prefix="alarm-timer-cpu-") as directory:
        out = Path(directory)
        for version in VERSIONS:
            generate(version, getattr(args, version.lower()), out)
        shutil.copy(HERE / "TimerProgramming.java", out)
        subprocess.run(["javac", *[p.name for p in sorted(out.glob("*.java"))]], check=True, cwd=out)
        subprocess.run([
            "c++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
            f"-I{HERE}", *[p.name for p in sorted(out.glob("*.cpp"))], str(HERE / "timing.cpp"),
            "-o", "libtimerprogram.so",
        ], check=True, cwd=out)
        subprocess.run([
            str(java), f"-Djava.library.path={out}", "TimerProgramming",
            str(args.updates), str(args.trials),
        ], check=True, cwd=out)


if __name__ == "__main__":
    main()
