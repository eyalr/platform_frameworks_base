#!/usr/bin/env python3
"""Replay non-wakeup deadlines through AlarmManager source and Linux timerfds."""

import argparse
import collections
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from replay import HERE, JAVA, NATIVE, definition, native_replay, reschedule_methods


def generate(source, store, native, root):
    service_methods = [reschedule_methods(source)]
    for signature in (
        r"private (?:boolean|void) setLocked\(",
        r"private void removeAlarmsInternalLocked\(Predicate<Alarm> whichAlarms, int reason\) \{",
        r"void interactiveStateChangedLocked\(",
        r"private void deliverPendingBackgroundAlarmsLocked\(",
        r"int triggerAlarmsLocked\(",
        r"long currentNonWakeupFuzzLocked\(",
        r"boolean checkAllowNonWakeupDelayLocked\(",
    ):
        service_methods.append(definition(source, signature))
    for signature in (
        r"private void removeAlarmsInternalLocked\(Predicate<Alarm> whichAlarms, int reason,",
        r"private boolean hasUserWakeupByLocked\(",
        r"private boolean isKernelAlarmAlreadySetLocked\(",
        r"private boolean shouldKeepNonWakeupAlarmLocked\(",
    ):
        if re.search(rf"^    {signature}", source, re.M):
            service_methods.append(definition(source, signature))

    trigger_start = source.index("final int wakeUps = triggerAlarmsLocked(triggerList, nowELAPSED);")
    trigger_end = source.index("\n                    }\n", trigger_start)
    service_methods.append(
        "    void evaluateKernelAlarm(ArrayList<Alarm> triggerList, long nowELAPSED) {\n"
        + source[trigger_start:trigger_end] + "\n    }"
    )

    kernel_set = definition(source, r"(?:boolean|void) setAlarm\(", indent="        ")
    # Keep the actual replacement sequence from setImpl. The fixture supplies matching alarms.
    if "private boolean setImplLocked(Alarm alarm, boolean reschedule)" in source:
        service_methods.append(definition(source, r"private boolean setImplLocked\(Alarm alarm,"))
        service_methods.append(definition(source, r"private void addAlarmLocked\(Alarm a\)"))
        replacement = "setImplLocked(a, true);"
        insert = "setImplLocked(alarm, true);"
    else:
        service_methods.append(definition(source, r"private void setImplLocked\(Alarm a\)"))
        insert = "setImplLocked(alarm);"
        replacement = re.search(
            r"^        (?:removeLocked\(operation, directReceiver, REMOVE_REASON_UNDEFINED\);"
            r"|removeAlarmsInternalLocked\(b -> b.matches\(operation, directReceiver\),\n"
            r"\s+REMOVE_REASON_UNDEFINED, false /\* reschedule \*/\);)"
            r"\n        incrementAlarmCount\(a.uid\);\n        setImplLocked\(a\);$",
            source,
            re.M,
        )
        if replacement is None:
            raise ValueError("Could not extract AlarmManager's replacement sequence")
        replacement = replacement[0]

    store_methods = [definition(store, signature) for signature in (
        r"public void add\(Alarm a\)",
        r"public void addAll\(",
        r"public ArrayList<Alarm> remove\(Predicate<Alarm>",
        r"public int size\(",
        r"public long getNextWakeupDeliveryTime\(",
        r"public long getNextDeliveryTime\(",
        r"public ArrayList<Alarm> removePendingAlarms\(",
        r"public boolean updateAlarmDeliveries\(",
        r"public Alarm getNextWakeFromIdleAlarm\(",
    )]
    if "public boolean hasAlarmDueBy(" in store:
        store_methods.append(definition(store, r"public boolean hasAlarmDueBy\("))
    store_constants = re.findall(
        r"^    private static final (?:long ALARM_DEADLINE_SLOP|Comparator<Alarm> sDecreasingTimeOrder)"
        r"\s*=\s*[^;]+;", store, re.M
    )
    if len(store_constants) != 2:
        raise ValueError("Could not extract alarm store ordering and deadline slop")

    java = (HERE / "NonWakeupReplay.java.in").read_text()
    (root / "NonWakeupReplay.java").write_text(java
            .replace("@SERVICE_METHODS@", "\n".join(service_methods))
            .replace("@STORE_METHODS@", "\n".join([*store_constants, *store_methods]))
            .replace("@INJECTOR_SET@", kernel_set.replace("AlarmManagerService.set(", "NonWakeupReplay.set("))
            .replace("@INSERT@", insert)
            .replace("@REPLACEMENT@", replacement))
    (root / "nonwakeup_timer_replay.cpp").write_text(
        native_replay(native, HERE / "nonwakeup_timer_replay.cpp.in")
    )


FIELDS = (
    "wakeup_sets", "nonwakeup_sets", "nonwakeup_disarms", "failed_sets", "failed_disarms",
    "wakeup_ready", "nonwakeup_ready", "logged_empty_evaluations", "deliveries",
    "fallback_posts",
)

# Each tuple is ordered as FIELDS. Baseline comes first and candidate second.
EXPECTED = {
    "cancel-last": ((0, 1, 0, 0, 0, 0, 1, 1, 0, 0), (0, 1, 0, 0, 0, 0, 1, 1, 0, 0)),
    "reuse-canceled-deadline": ((0, 2, 0, 0, 0, 0, 1, 0, 1, 0), (0, 1, 0, 0, 0, 0, 1, 0, 1, 0)),
    "cancel-last-keep-wakeup": ((3, 2, 0, 0, 0, 1, 1, 1, 1, 0), (1, 1, 0, 0, 0, 1, 1, 1, 1, 0)),
    "wake-and-nonwakeup-share-deadline": ((1, 1, 0, 0, 0, 1, 1, 0, 2, 0), (1, 1, 0, 0, 0, 1, 1, 0, 2, 0)),
    "cancel-with-inexact-window-open": ((3, 3, 0, 0, 0, 1, 1, 0, 2, 0), (1, 1, 0, 0, 0, 1, 1, 0, 2, 0)),
    "drain-on-wakeup": ((1, 3, 0, 0, 0, 1, 2, 1, 2, 0), (1, 2, 1, 0, 0, 1, 1, 0, 2, 0)),
    "drain-on-screen-on": ((0, 2, 0, 0, 0, 0, 2, 1, 1, 0), (0, 2, 1, 0, 0, 0, 1, 0, 1, 0)),
    "drain-with-inexact-window-open": ((0, 3, 0, 0, 0, 0, 2, 0, 2, 0), (0, 2, 0, 0, 0, 0, 2, 0, 2, 0)),
    "drain-with-wakeup-slop": ((3, 4, 0, 0, 0, 1, 2, 0, 3, 0), (1, 2, 0, 0, 0, 1, 2, 0, 3, 0)),
    "drain-with-inexact-window-later": ((0, 4, 0, 0, 0, 0, 3, 1, 2, 0), (0, 3, 0, 0, 0, 0, 2, 0, 2, 0)),
    "cancel-one-deferred": ((0, 4, 0, 0, 0, 0, 3, 0, 1, 0), (0, 4, 0, 0, 0, 0, 3, 0, 1, 0)),
    "deferred-and-store-share-deadline": ((0, 3, 0, 0, 0, 0, 2, 0, 1, 0), (0, 2, 0, 0, 0, 0, 2, 0, 1, 0)),
    "cancel-last-deferred": ((0, 2, 0, 0, 0, 0, 2, 1, 0, 0), (0, 2, 1, 0, 0, 0, 1, 0, 0, 0)),
    "replace-last-with-wakeup": ((2, 1, 0, 0, 0, 1, 1, 1, 1, 0), (1, 1, 0, 0, 0, 1, 1, 1, 1, 0)),
    "replace-deferred-with-nonwakeup": ((0, 3, 0, 0, 0, 0, 2, 0, 1, 0), (0, 3, 0, 0, 0, 0, 2, 0, 1, 0)),
    "background-deferral": ((0, 2, 0, 0, 0, 0, 2, 0, 1, 0), (0, 2, 0, 0, 0, 0, 2, 0, 1, 0)),
    "background-drain": ((3, 3, 0, 0, 0, 1, 2, 1, 2, 0), (1, 2, 1, 0, 0, 1, 1, 0, 2, 0)),
    "drain-reentry": ((0, 4, 0, 0, 0, 0, 3, 1, 2, 0), (0, 3, 0, 0, 0, 0, 2, 0, 2, 0)),
    "failed-earlier-set": ((0, 2, 0, 1, 0, 0, 2, 1, 0, 0), (0, 2, 1, 1, 0, 0, 1, 0, 0, 0)),
    "failed-disarm": ((0, 2, 0, 0, 0, 0, 2, 1, 0, 0), (0, 2, 1, 0, 1, 0, 1, 0, 0, 0)),
    "cancel-already-due": ((0, 2, 0, 0, 0, 0, 2, 1, 0, 0), (0, 2, 0, 0, 0, 0, 2, 1, 0, 0)),
    "natural-expiry": ((0, 1, 0, 0, 0, 0, 1, 0, 1, 0), (0, 1, 0, 0, 0, 0, 1, 0, 1, 0)),
    "unchanged-deadlines": ((6, 5, 0, 0, 0, 1, 1, 0, 2, 0), (2, 2, 0, 0, 0, 1, 1, 0, 2, 0)),
    "retry-same-deadline-after-failed-set": ((0, 1, 0, 1, 0, 0, 1, 0, 1, 0), (0, 1, 0, 1, 0, 0, 1, 0, 1, 0)),
    "no-driver": ((0, 0, 0, 0, 0, 0, 0, 0, 0, 2), (0, 0, 0, 0, 0, 0, 0, 0, 0, 2)),
}


# Each pair is (alarm ID, elapsed time since the scenario began), in dispatch order.
DELIVERIES = {
    "reuse-canceled-deadline": [(2, 10_000)],
    "cancel-last-keep-wakeup": [(2, 20_000)],
    "wake-and-nonwakeup-share-deadline": [(2, 10_000), (1, 10_000)],
    "cancel-with-inexact-window-open": [(2, 10_000), (3, 20_000)],
    "drain-on-wakeup": [(2, 20_000), (1, 20_000)],
    "drain-on-screen-on": [(1, 2_000)],
    "drain-with-inexact-window-open": [(1, 2_000), (2, 181_000)],
    "drain-with-wakeup-slop": [(1, 2_000), (3, 181_000), (2, 181_300)],
    "drain-with-inexact-window-later": [(1, 2_000), (2, 191_000)],
    "cancel-one-deferred": [(2, 181_001)],
    "deferred-and-store-share-deadline": [(2, 181_000)],
    "replace-last-with-wakeup": [(2, 20_000)],
    "replace-deferred-with-nonwakeup": [(2, 191_000)],
    "background-deferral": [(1, 181_001)],
    "background-drain": [(2, 20_000), (1, 20_000)],
    "drain-reentry": [(1, 2_000), (2, 191_000)],
    "natural-expiry": [(1, 1_000)],
    "unchanged-deadlines": [(1, 1_000), (2, 8_000)],
    "retry-same-deadline-after-failed-set": [(1, 1_000)],
}


def check_deliveries(operations, label):
    for case, transcript in re.findall(r"^CASE ([^\n]+)\n(.*?)^END$", operations, re.M | re.S):
        deliveries = [
            (int(alarm), int(elapsed))
            for alarm, elapsed in re.findall(r"^L (\d+) (\d+)$", transcript, re.M)
        ]
        expected = DELIVERIES.get(case, [])
        if deliveries != expected:
            raise ValueError(f"{label}/{case}: expected deliveries {expected}, got {deliveries}")


def benchmark(source, root, label, rounds):
    root.mkdir()
    generate((source / JAVA).read_text(), (source / JAVA.with_name("LazyAlarmStore.java")).read_text(),
             (source / NATIVE).read_text(), root)
    subprocess.run(["javac", "NonWakeupReplay.java"], cwd=root, check=True)
    subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                    "nonwakeup_timer_replay.cpp", "-o", "nonwakeup_timer_replay"],
                   cwd=root, check=True)
    operations = subprocess.check_output(["java", "NonWakeupReplay"], cwd=root, text=True)
    check_deliveries(operations, label)
    results = subprocess.check_output(["./nonwakeup_timer_replay"], cwd=root, text=True,
                                      input=operations * rounds, timeout=60)
    counts = collections.Counter()
    totals = {}
    for row in results.splitlines():
        scenario, *values = row.split(",")
        actual = tuple(map(int, values))
        expected = EXPECTED[scenario][label == "candidate"]
        if actual != expected:
            raise ValueError(f"{label}/{scenario}: expected {expected}, got {actual}")
        counts[scenario] += 1
        totals[scenario] = [a + b for a, b in zip(totals.get(scenario, [0] * len(FIELDS)), actual)]
    if set(counts) != set(EXPECTED) or any(count != rounds for count in counts.values()):
        raise ValueError(f"Incomplete replay for {label}: {counts}")
    for scenario, values in totals.items():
        print(label, scenario, rounds, *values, sep=",")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    print("version,scenario,rounds", *FIELDS, sep=",")
    with tempfile.TemporaryDirectory(prefix="nonwakeup-timer-") as temp:
        for label in ("upstream", "prior", "candidate"):
            benchmark(getattr(args, label), Path(temp) / label, label, args.rounds)


if __name__ == "__main__":
    main()
