#!/usr/bin/env python3
"""Compile and compare repeat scheduling from three AlarmManagerService trees."""
import argparse
import re
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "disarm"))
from replay import JAVA, definition, reschedule_methods
sys.path.insert(0, str(HERE.parent / "alarms"))
from store_source import replay_store


def count_deadline_reads(store):
    # Instrument only the behavioral replay. Keep timings free of counters.
    for prefix, suffix in (("wake", "Wakeup"), ("all", "")):
        getter = definition(store, rf"public long getNext{suffix}DeliveryTime\(")
        entry = "final long start = mStatLogger.getTime();"
        if entry not in getter or "mAlarms.get(" not in getter:
            raise ValueError("Deadline counter targets changed")
        counted = getter.replace(entry, f"{prefix}Scans++; {entry}").replace(
            "mAlarms.get(", f"{prefix}Read(")
        store = store.replace(getter, counted)
        store += f"""
    int {prefix}Scans, {prefix}Visits;
    Alarm {prefix}Read(int index) {{
        {prefix}Visits++;
        return mAlarms.get(index);
    }}
"""
    return store


def compile_replay(tree, target, *, count_reads=False):
    source = (tree / JAVA).read_text()
    store = (tree / JAVA.with_name("LazyAlarmStore.java")).read_text()
    methods = replay_store(store)
    if count_reads:
        methods = count_deadline_reads(methods)
    service = [reschedule_methods(source)]
    for signature in (
        r"(?:boolean|void) setLocked\(",
        r"(?:boolean|void) setImplLocked\(",
        r"void removeAlarmsInternalLocked\(",
        r"void removeLocked\(PendingIntent",
        r"boolean hasUserWakeupByLocked\(",
        r"boolean isKernelAlarmAlreadySetLocked\(",
        r"boolean shouldKeepNonWakeupAlarmLocked\(",
        r"boolean rearmRepeatingAlarmLocked\(",
        r"void addAlarmLocked\(",
        r"void deliverPendingBackgroundAlarmsLocked\(",
        r"void sendPendingBackgroundAlarmsLocked\(",
        r"void interactiveStateChangedLocked\(",
        r"int triggerAlarmsLocked\(",
        r"long currentNonWakeupFuzzLocked\(",
        r"boolean checkAllowNonWakeupDelayLocked\(",
        r"void deliverAlarmsLocked\(",
        r"static long (?:maxTriggerTime|addClampPositive)\(",
        r"void calculateDeliveryPriorities\(",
    ):
        for match in re.finditer(rf"^    (?:private )?{signature}", source, re.M):
            service.append(definition(source[match.start():], re.escape(match[0][4:])))
    comparator = re.search(r"^    final Comparator<Alarm> mAlarmDispatchComparator = .*?^    };",
                           source, re.M | re.S)
    service.append(comparator[0])

    # Timer evaluation after platform clock-change handling and user-start work.
    start = source.index("                        mLastTrigger = nowELAPSED;")
    end = source.index("\n                    }\n\n                } else {", start)
    service.append("void evaluateKernelAlarm(ArrayList<Alarm> triggerList, long nowELAPSED) {"
                   "\n" + source[start:end] + "\n}")
    fallback = definition(source, r"case ALARM_EVENT: \{", indent="                ")
    service.append("void evaluateHandlerAlarm() {"
                   + fallback.split("{", 1)[1].replace("                    break;\n", ""))

    injector = [definition(source, r"(?:boolean|void) setAlarm\(", indent="        ")]
    if "        boolean disarmAlarm(" in source:
        injector.append(definition(source, r"boolean disarmAlarm\(", indent="        "))
    target.mkdir()
    window = tree / JAVA.with_name("AlarmDeliveryWindow.java")
    if window.is_file():
        (target / window.name).write_text(window.read_text()
                .replace("package com.android.server.alarm;", "")
                .replace("import static android.app.AlarmManager.INTERVAL_HOUR;", "")
                .replace("    static final long MIN_FUZZABLE_INTERVAL",
                         "    static final long INTERVAL_HOUR = 3_600_000;\n"
                         "    static final long MIN_FUZZABLE_INTERVAL"))
    fixture = ((HERE / "RecurrenceReplay.java.in").read_text()
               .replace("@SERVICE_METHODS@", "\n".join(service))
               .replace("@STORE_METHODS@", methods)
               .replace("@INJECTOR_METHODS@", "\n".join(injector)
                        .replace("AlarmManagerService.set(", "nativeSet(")
                        .replace("AlarmManagerService.disarm(", "nativeDisarm(")))
    # Candidate moved Alarm construction to the two callers of the insertion helper.
    if "private void addAlarmLocked(" in source:
        fixture = fixture.replace("@ADD_ALARM@", """
        Alarm alarm = new Alarm(type, NOW + offset, NOW + offset, window, interval,
                op, null, null, op.pkg, null, 0, null, op.uid, op.pkg, null,
                EXACT_ALLOW_REASON_NOT_APPLICABLE);
        setImplLocked(alarm, true);""")
    else:
        fixture = fixture.replace("@ADD_ALARM@", """
        setImplLocked(type, NOW + offset, NOW + offset, window, interval, op, null,
                null, op.pkg, 0, null, null, op.uid, op.pkg, null, EXACT_ALLOW_REASON_NOT_APPLICABLE);""")
    args = r"boolean nonWakeupOnly(?:, boolean retry)?" if "boolean nonWakeupOnly" in source else ""
    counters = {
        rf"(void rescheduleKernelAlarmsLocked\({args}\) \{{)": "reschedules",
        r"(public void add\(Alarm a\) \{)": "insertions",
        r"(public ArrayList<Alarm> remove\(Predicate<Alarm> whichAlarms\) \{)": "removals",
        r"(public (?:long getNext\w+DeliveryTime|boolean hasAlarmDueBy)\([^)]*\) \{)": "queries",
        r"(public ArrayList<Alarm> removePendingAlarms\(long nowElapsed\) \{)": "dueScans",
        r"(void deliverAlarmsLocked\([^)]*\) \{)": "dispatchCalls",
    }
    for pattern, counter in counters.items():
        fixture, hits = re.subn(pattern, rf"\1\n        if (TRACK) {counter}++;", fixture)
        if hits == 0:
            raise ValueError(f"Counter had no target: {pattern}")
    for method in re.finditer(r"^    private void removeAlarmsInternalLocked\([^\{]+\{",
                              fixture, re.M):
        original = definition(fixture[method.start():], re.escape(method[0][4:]))
        counted = re.sub(r"mInjector.get(CurrentTime|ElapsedRealtime)Millis\(\)",
                         r"mInjector.getRemoval\1Millis()", original)
        fixture = fixture.replace(original, counted)
    (target / "RecurrenceReplay.java").write_text(fixture)
    subprocess.run(["javac", "RecurrenceReplay.java"], cwd=target, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--cpu", type=int, help="Run the optional host timing pinned to this CPU")
    parser.add_argument("--samples", type=int, default=5, help="Fresh JVMs for each timing sample")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    trees = {label: getattr(args, label) for label in ("upstream", "prior", "candidate")}
    with tempfile.TemporaryDirectory(prefix="alarm-recurrence-") as temp:
        classes = {label: Path(temp) / label for label in trees}
        print("version,scenario,reschedules,store_queries,insertions,remove_calls,match_visits,"
              "removal_wall_reads,removal_elapsed_reads,due_scans,wakeup_sets,nonwakeup_sets,"
              "disarms,failed_sets,handler_posts,dispatch_calls,sends,deliveries", flush=True)
        for label, tree in trees.items():
            compile_replay(tree, classes[label])
            subprocess.run(["java", "RecurrenceReplay", label], cwd=classes[label], check=True)
        if args.cpu is not None:
            print("version,scenario,sample,iterations,thread_cpu_ns", flush=True)
            for sample in range(args.samples):
                order = list(trees)
                for label in order[sample % 3:] + order[:sample % 3]:
                    subprocess.run(["taskset", "-c", str(args.cpu), "java", "-Xbatch",
                                    "-XX:-TieredCompilation", "-Dtiming=true",
                                    "RecurrenceReplay", label, str(sample + 1)],
                                   cwd=classes[label], check=True)


if __name__ == "__main__":
    main()
