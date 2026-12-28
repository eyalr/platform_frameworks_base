#!/usr/bin/env python3
"""Replay the production schedule decisions against epoll and Linux timerfds."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAVA = Path("apex/jobscheduler/service/java/com/android/server/alarm/AlarmManagerService.java")
NATIVE = Path("apex/jobscheduler/service/jni/com_android_server_alarm_AlarmManagerService.cpp")


def definition(source, signature, indent="    "):
    match = re.search(rf"^{indent}{signature}.*?^{indent}}}", source, re.M | re.S)
    if not match:
        raise ValueError(f"Could not extract {signature}")
    return match[0]


def reschedule_methods(source):
    methods = [definition(source, r"void rescheduleKernelAlarmsLocked\(\) \{")]
    if "private void rescheduleKernelAlarmsLocked(boolean" in source:
        methods.append(definition(source, r"private void rescheduleKernelAlarmsLocked\(boolean"))
    if "private void updateWakeupTimerLocked(" in source:
        for helper in ("updateWakeupTimerLocked", "updateNonWakeupTimerLocked"):
            methods.append(definition(source, rf"private void {helper}\("))
    return "\n".join(methods)


def generate(source, native, root):
    reschedule = reschedule_methods(source)
    candidate = "hasUserWakeupByLocked" in reschedule
    java_helpers = (
        definition(source, r"private boolean hasUserWakeupByLocked\(") if candidate else ""
    )
    if "private boolean isKernelAlarmAlreadySetLocked(" in source:
        java_helpers += "\n" + definition(source, r"private boolean isKernelAlarmAlreadySetLocked\(")
    if "private boolean shouldKeepNonWakeupAlarmLocked(" in source:
        java_helpers += "\n" + definition(source, r"private boolean shouldKeepNonWakeupAlarmLocked\(")
    java_helpers += """
    private %s setLocked(int type, long millis%s) {
        %smInjector.emitSet(type, millis);
    }
    """ % ("boolean" if candidate else "void",
           ", boolean retry" if "setLocked(int type, long when, boolean retry)" in source else "",
           "return " if candidate else "")
    java = (HERE / "AlarmReplay.java.in").read_text()
    (root / "AlarmReplay.java").write_text(java.replace("@RESCHEDULE@", reschedule)
            .replace("@JAVA_HELPERS@", java_helpers))

    (root / "timer_replay.cpp").write_text(native_replay(native,
            HERE / "timer_replay.cpp.in"))


def native_replay(native, template):
    declarations = native[native.index("class AlarmImpl"):native.index("AlarmImpl::~AlarmImpl")]
    methods = [
        definition(native, r"AlarmImpl::~AlarmImpl\(\)", indent=""),
        definition(native, r"int AlarmImpl::set\(", indent=""),
        definition(native, r"int AlarmImpl::waitForAlarm\(", indent=""),
    ]
    disarm_operation = 'check(false, "baseline received a disarm");'
    if "int AlarmImpl::disarm(" in native:
        methods.append(definition(native, r"int AlarmImpl::disarm\(", indent=""))
        disarm_operation = (
            'check(alarm.disarm(type) == 0, "AlarmImpl::disarm"); ++disarms;'
        )
    return template.read_text().replace("@NATIVE_METHODS@",
            "\n".join([declarations, *methods])).replace("@DISARM_OPERATION@", disarm_operation)


EXPECTED = {
    "cancel-last": ((1, 0, 0, 1, 0), (1, 1, 0, 0, 0)),
    "cancel-last-keep-nonwakeup": ((2, 0, 0, 1, 1), (2, 1, 0, 0, 1)),
    "cancel-one-of-two": ((2, 0, 0, 1, 0), (2, 0, 0, 1, 0)),
    "preserve-armed-user-start": ((2, 0, 0, 1, 1), (2, 0, 0, 1, 1)),
    "already-elapsed-and-queued": ((1, 0, 0, 1, 0), (1, 0, 0, 1, 0)),
    "no-driver": ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
    "failed-replacement-keeps-old-deadline": ((1, 0, 0, 1, 0), (1, 1, 0, 0, 0)),
    "failed-disarm-can-retry": ((1, 0, 0, 1, 0), (1, 1, 1, 0, 0)),
}


def benchmark(label, source, root, rounds):
    root.mkdir()
    generate((source / JAVA).read_text(), (source / NATIVE).read_text(), root)
    subprocess.run(["javac", "AlarmReplay.java"], cwd=root, check=True)
    subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                    "timer_replay.cpp", "-o", "timer_replay"], cwd=root, check=True)
    operations = subprocess.check_output(["java", "AlarmReplay"], cwd=root, text=True)
    operations = operations.replace("\nCASE ", "\nEND\nCASE ") + "END\n"
    results = subprocess.check_output(["./timer_replay"], cwd=root, text=True,
                                      input=operations * rounds)
    totals = {name: [0] * 5 for name in EXPECTED}
    counts = {name: 0 for name in EXPECTED}
    for line in results.splitlines():
        name, *values = line.split(",")
        actual = tuple(map(int, values))
        expected = EXPECTED[name][label == "candidate"]
        if actual != expected:
            raise ValueError(f"{label}/{name}: expected {expected}, got {actual}")
        counts[name] += 1
        totals[name] = [total + value for total, value in zip(totals[name], actual)]
    if any(count != rounds for count in counts.values()):
        raise ValueError(f"Incomplete replay for {label}: {counts}")
    for name, totals in totals.items():
        print(label, name, rounds, *totals, sep=",")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    print("version,scenario,rounds,sets,disarms,failed_disarms,wakeup_expiries,nonwakeup_expiries")
    with tempfile.TemporaryDirectory(prefix="alarm-disarm-") as temp:
        for label in ("upstream", "prior", "candidate"):
            benchmark(label, getattr(args, label), Path(temp) / label, args.rounds)


if __name__ == "__main__":
    main()
