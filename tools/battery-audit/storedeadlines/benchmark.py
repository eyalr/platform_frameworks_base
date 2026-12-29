#!/usr/bin/env python3
"""Compare production LazyAlarmStore implementations on a host JVM."""

import argparse
import csv
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

from check import ALARM, write_stubs

HERE = Path(__file__).resolve().parent
VERSIONS = ("Upstream", "Prior", "Candidate")


def compile_benchmark(roots, work, *, instrument):
    write_stubs(work, alarm_reads=instrument)
    # Upstream predates this method. All three stores can share the newer interface.
    for root in reversed(roots):
        interface = (root / ALARM / "AlarmStore.java").read_text()
        if "boolean hasAlarmDueBy(" in interface:
            break
    interface = interface.replace(
        "boolean hasAlarmDueBy(long elapsedDeadline);",
        "default boolean hasAlarmDueBy(long elapsedDeadline) {\n"
        "        throw new UnsupportedOperationException();\n"
        "    }",
    )
    (work / "AlarmStore.java").write_text(interface)
    for version, root in zip(VERSIONS, roots):
        source = (root / ALARM / "LazyAlarmStore.java").read_text()
        name = f"{version}Store"
        source = re.sub(r"\bLazyAlarmStore\b", name, source)
        if instrument:
            # Count indexed visits even when a non-wakeup alarm calls neither getter.
            source, visits = re.subn(r"\bmAlarms\.get\(", "readAlarm(", source)
            if visits == 0:
                raise ValueError(f"{root}: no indexed alarm reads to count")
            body, closing, tail = source.rpartition("}")
            source = body + """
    private Alarm readAlarm(int index) {
        StoreBenchmark.alarmVisits++;
        return mAlarms.get(index);
    }
""" + closing + tail
        (work / f"{name}.java").write_text(source)

    subprocess.run(
        ["javac", "-d", str(work), str(HERE / "StoreBenchmark.java"),
         *map(str, sorted(work.glob("*.java")))],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for version in VERSIONS:
        parser.add_argument(version.lower(), type=Path)
    parser.add_argument("--trials", type=int, default=12, help="timed trials per scenario")
    parser.add_argument("--updates", type=int, default=8192, help="maximum operations per trial")
    parser.add_argument("--rotate", action="store_true",
                        help="run the trials in three JVMs, rotating the generated class names")
    parser.add_argument("--counts-only", action="store_true", help="skip the timing pass")
    args = parser.parse_args()
    if args.trials < 1 or args.updates < 1:
        parser.error("trials and updates must be positive")
    roots = [getattr(args, version.lower()) for version in VERSIONS]
    print("mode,scenario,queue_size,trial,position,version,operations,cpu_ns,"
          "alarm_visits,when_reads,max_reads,checksum", flush=True)
    with tempfile.TemporaryDirectory(prefix="alarm-store-cpu-", dir="/tmp") as directory:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        runs = 0 if args.counts_only else (len(roots) if args.rotate else 1)
        # Count only once. Rotating the class assigned to each checkout across independent
        # timing JVMs complements the six invocation orders inside each JVM.
        for run in range(-1, runs):
            instrument = run < 0
            shift = max(0, run)
            work = Path(directory) / ("counts" if instrument else f"timing-{run}")
            work.mkdir()
            compile_benchmark(roots[shift:] + roots[:shift], work, instrument=instrument)
            result = subprocess.run(
                ["java", "-cp", str(work), "com.android.server.alarm.StoreBenchmark",
                 str(args.updates), str(args.trials), str(instrument).lower()],
                check=True, text=True, stdout=subprocess.PIPE,
            )
            for row in csv.reader(result.stdout.splitlines()):
                if shift:
                    row[3] = int(row[3]) + shift * args.trials
                    slot = VERSIONS.index(row[5].capitalize())
                    row[5] = VERSIONS[(slot + shift) % len(roots)].lower()
                writer.writerow(row)
            sys.stdout.flush()


if __name__ == "__main__":
    main()
