#!/usr/bin/env python3
"""Run recurring-alarm traces against each revision's AlarmManager source."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ALARM = Path("apex/jobscheduler/service/java/com/android/server/alarm")


STUBS = {
    "android.app.AlarmManager": """
        public static final int RTC_WAKEUP = 0, RTC = 1;
        public static final int ELAPSED_REALTIME_WAKEUP = 2, ELAPSED_REALTIME = 3;
        public static final int FLAG_STANDALONE = 1, FLAG_WAKE_FROM_IDLE = 2;
        public static final long INTERVAL_HOUR = 3_600_000;
        public static class AlarmClockInfo {
            public long getTriggerTime() { return 0; }
            public Object getShowIntent() { return null; }
            public void dumpDebug(android.util.proto.ProtoOutputStream out, long id) {}
        }
    """,
    "android.app.PendingIntent": """
        private final String name;
        private final int uid;
        public PendingIntent(String name, int uid) { this.name = name; this.uid = uid; }
        public String getCreatorPackage() { return name; }
        public int getCreatorUid() { return uid; }
        public String getTag(String prefix) { return prefix + name; }
        public void dumpDebug(android.util.proto.ProtoOutputStream out, long id) {}
    """,
    "android.app.IAlarmListener": "Object asBinder();",
    "android.os.Bundle": "",
    "android.os.SystemClock": "public static long elapsedRealtime() { return 0; }",
    "android.os.WorkSource": "",
    "android.util.IndentingPrintWriter": """
        public void print(Object o) {}
        public void print(String k, Object v) {}
        public void println() {}
        public void println(Object o) {}
        public void increaseIndent() {}
        public void decreaseIndent() {}
    """,
    "android.util.TimeUtils": """
        public static void formatDuration(long t, long now, IndentingPrintWriter out) {}
        public static void formatDuration(long t, IndentingPrintWriter out) {}
    """,
    "android.util.proto.ProtoOutputStream": """
        public long start(long field) { return 0; }
        public void end(long token) {}
        public void write(long field, long value) {}
        public void write(long field, String value) {}
    """,
    "com.android.internal.annotations.VisibleForTesting": "",
    "com.android.internal.util.StatLogger": """
        public StatLogger(String tag, String[] names) {}
        public long getTime() { return 0; }
        public void logDurationStat(int index, long start) {}
        public void dump(android.util.IndentingPrintWriter writer) {}
    """,
    "com.android.server.alarm.AlarmManagerServiceDumpProto": """
        static final long PENDING_ALARMS = 0;
    """,
    "com.android.server.alarm.AlarmProto": """
        static final long TAG = 0, TYPE = 1, TIME_UNTIL_WHEN_ELAPSED_MS = 2,
                WINDOW_LENGTH_MS = 3, REPEAT_INTERVAL_MS = 4, COUNT = 5,
                FLAGS = 6, ALARM_CLOCK = 7, OPERATION = 8, LISTENER = 9;
    """,
}


def definition(source, signature):
    match = re.search(r"^    " + signature + r".*?^    }", source, re.M | re.S)
    if not match:
        raise ValueError(f"Could not extract source method {signature}")
    return match[0]


def compile_source(source, root):
    alarm = source / ALARM
    service = (alarm / "AlarmManagerService.java").read_text()
    root.mkdir()
    for name, body in STUBS.items():
        package, _, symbol = name.rpartition(".")
        kind = {"VisibleForTesting": "@interface", "IAlarmListener": "interface"}.get(
            symbol, "class")
        (root / (symbol + ".java")).write_text(
            f"package {package}; public {kind} {symbol} {{ {body} }}\n")
    names = ("Alarm.java", "AlarmStore.java", "LazyAlarmStore.java")
    for name in names:
        (root / name).write_bytes((alarm / name).read_bytes())
    delivery = alarm / "AlarmDeliveryWindow.java"
    if delivery.exists():
        (root / delivery.name).write_bytes(delivery.read_bytes())
    sections = [
        definition(service, r"void rescheduleKernelAlarmsLocked\("),
        definition(service, r"static long maxTriggerTime\("),
        definition(service, r"static long addClampPositive\("),
    ]
    if "private void rescheduleKernelAlarmsLocked(boolean" in service:
        sections.append(definition(service, r"private void rescheduleKernelAlarmsLocked\(boolean"))
    if "private void updateWakeupTimerLocked(" in service:
        for helper in ("updateWakeupTimerLocked", "updateNonWakeupTimerLocked"):
            sections.append(definition(service, rf"private void {helper}\("))
    for helper in ("hasUserWakeupByLocked", "isKernelAlarmAlreadySetLocked",
                   "shouldKeepNonWakeupAlarmLocked"):
        if f"private boolean {helper}(" in service:
            sections.append(definition(service, rf"private boolean {helper}\("))
    if "private boolean rearmRepeatingAlarmLocked(" in service:
        sections.append(definition(service, r"private boolean rearmRepeatingAlarmLocked\("))
    selection = definition(service, r"int triggerAlarmsLocked\(")
    call = "mAlarmStore.removePendingAlarms(nowELAPSED)"
    if selection.count(call) != 1:
        raise ValueError("Expected one production delivery selection call")
    sections.append(selection.replace(call, "selectPendingAlarms(nowELAPSED)"))
    fixture = (HERE / "AlarmReplay.java.in").read_text()
    (root / "AlarmManagerService.java").write_text(
        fixture.replace("@PRODUCTION_METHODS@", "\n\n".join(sections)))
    subprocess.run(["javac", "-d", "classes", *sorted(p.name for p in root.glob("*.java"))],
                   cwd=root, check=True)


def run(root, experiment):
    return subprocess.check_output(
        ["java", "-cp", "classes", "com.android.server.alarm.AlarmManagerService",
         str(experiment).lower()], cwd=root, text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("prior", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="recurring-heartbeats-") as tmp:
        root = Path(tmp)
        print("version,scenario,wakeup_expiries,nonwakeup_expiries,modeled_resumes,"
              "completed,interval_count,max_advance_from_baseline_ms,radio_active_ms,"
              "incremental_radio_mj")
        compile_source(args.upstream, root / "upstream")
        compile_source(args.prior, root / "prior")
        upstream = run(root / "upstream", False)
        prior = run(root / "prior", False)
        if upstream != prior:
            raise RuntimeError("Upstream and prior differ in these traces")
        experiment = run(root / "prior", True)
        for version, results in (("aosp", upstream), ("fork", prior),
                                 ("fork-plus-experiment", experiment)):
            for row in results.splitlines():
                print(f"{version},{row}")


if __name__ == "__main__":
    main()
