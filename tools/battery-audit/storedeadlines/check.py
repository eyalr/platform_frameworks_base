#!/usr/bin/env python3
"""Check real LazyAlarmStore implementations against a host deadline oracle."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ALARM = Path("apex/jobscheduler/service/java/com/android/server/alarm")
HERE = Path(__file__).resolve().parent

STUBS = {
    "android.app.AlarmManager": """
        public static final int FLAG_STANDALONE = 1;
        public static final int FLAG_WAKE_FROM_IDLE = 2;
    """,
    "android.os.SystemClock": "",
    "android.util.IndentingPrintWriter": """
        public void println(String s) {}
        public void increaseIndent() {}
        public void decreaseIndent() {}
    """,
    "android.util.proto.ProtoOutputStream": "",
    "com.android.internal.annotations.VisibleForTesting": "",
    "com.android.internal.util.StatLogger": """
        public StatLogger(String tag, String[] labels) {}
        public long getTime() { return 0; }
        public void logDurationStat(int id, long start) {}
        public void dump(Object writer) {}
    """,
    "com.android.server.alarm.AlarmManagerService": """
        static void dumpAlarmList(Object... args) {}
    """,
    "com.android.server.alarm.AlarmManagerServiceDumpProto": """
        static final int PENDING_ALARMS = 1;
    """,
    "com.android.server.alarm.Alarm": """
        static long whenReads, maxReads;
        final int id;
        long first, last;
        final boolean wakeup;
        final int flags;
        final Object alarmClock;

        Alarm(int id, long first, long last, boolean wakeup, int flags) {
            this(id, first, last, wakeup, flags, false);
        }
        Alarm(int id, long first, long last, boolean wakeup, int flags, boolean clock) {
            this.id = id;
            this.first = first;
            this.last = last;
            this.wakeup = wakeup;
            this.flags = flags;
            alarmClock = clock ? new Object() : null;
        }
        long getWhenElapsed() { @WHEN_READ@return first; }
        long getMaxWhenElapsed() { @MAX_READ@return last; }
        void dumpDebug(Object out, int tag, long now) {}
    """,
}


def write_stubs(output, *, alarm_reads=False):
    """Write the Android dependencies used by the full stores and host harnesses."""
    output.mkdir(parents=True, exist_ok=True)
    for name, body in STUBS.items():
        package, simple = name.rsplit(".", 1)
        kind = "@interface" if simple == "VisibleForTesting" else "class"
        body = (body.replace("@WHEN_READ@", "whenReads++; " if alarm_reads else "")
                .replace("@MAX_READ@", "maxReads++; " if alarm_reads else ""))
        (output / (simple + ".java")).write_text(
            f"package {package};\npublic {kind} {simple} {{{body}}}\n")


def compile_store(root, output, harnesses, *, alarm_reads=False):
    """Compile the checkout's complete store and interface, and return the classpath."""
    write_stubs(output, alarm_reads=alarm_reads)
    for filename in ("LazyAlarmStore.java", "AlarmStore.java"):
        shutil.copyfile(root / ALARM / filename, output / filename)
    for harness in harnesses:
        shutil.copyfile(harness, output / harness.name)
    subprocess.run(["javac", "-d", str(output), *sorted(output.glob("*.java"))], check=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--seed", type=int, default=824603)
    parser.add_argument("--steps", type=int, default=30_000)
    args = parser.parse_args()
    for label in ("upstream", "prior", "candidate"):
        with tempfile.TemporaryDirectory(prefix="store-deadline-check-", dir="/tmp") as directory:
            classpath = compile_store(getattr(args, label), Path(directory),
                                      [HERE / "StoreDeadlineCheck.java"])
            print(label, flush=True)
            subprocess.run(["java", "-cp", str(classpath),
                            "com.android.server.alarm.StoreDeadlineCheck",
                            str(args.seed), str(args.steps)], check=True)


if __name__ == "__main__":
    main()
