#!/usr/bin/env python3
"""Replay extracted scheduler code against host alarm and clock fixtures."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SERVICE = Path("apex/jobscheduler/service/java/com/android/server/job")


def member(source, signature):
    return re.search(r"^    " + signature + r" \{.*?^    }$", source, re.M | re.S)[0]


def extract(root, out, alarm):
    controllers = root / SERVICE / "controllers"
    time = (controllers / "TimeController.java").read_text()
    time = time[:time.index("    @Override\n    public void dumpControllerStateLocked")]
    time = re.sub(r"^(?:package|import (?!java\.))[^\n]*\n", "", time, flags=re.M)
    time = time.replace("@VisibleForTesting", "").replace("@AlarmManager.AlarmType ", "")
    time = time.replace("OnAlarmListener", "AlarmManager.OnAlarmListener")
    time = time.replace("sElapsedRealtimeClock", "JobSchedulerService.sElapsedRealtimeClock")
    invalidate = ("invalidateEarliestDeadlineJobsLocked();"
                  if "private void invalidateEarliestDeadlineJobsLocked()" in time else "")
    (out / "TimeController.java").write_text(
        time + f"    void invalidateFixtureOrdering() {{ {invalidate} }}\n}}\n")

    status = (controllers / "JobStatus.java").read_text()
    state = (controllers / "StateController.java").read_text()
    service = (root / SERVICE / "JobSchedulerService.java").read_text()
    batch = re.search(r"if \(shouldForceBatchJob\) \{\s*(if \(!isRunning\) \{\s*"
                      r"mTimeController\.evaluateReadyPeriodicJobDeadlineLocked\(job\);\s*})",
                      service)
    state_predicate = member(
        state, r"protected boolean wouldBeReadyWithConstraintLocked\(JobStatus jobStatus, int constraint\)")
    predicates = [
        member(status, signature) for signature in [
            r"boolean setDeadlineConstraintSatisfied\(final long nowElapsed, boolean state\)",
            r"public boolean isReady\(\)",
            r"public boolean wouldBeReadyWithConstraint\(int constraint\)",
            r"boolean readinessStatusWithConstraint\(int constraint, boolean value\)",
            r"private boolean isReady\(int satisfiedConstraints\)",
            r"private boolean isConstraintsSatisfied\(int satisfiedConstraints\)",
        ]
    ]
    fixture = (HERE / "DeadlineReplay.java.in").read_text()
    fixture = fixture.replace("/* STATE_PREDICATE */", state_predicate)
    fixture = fixture.replace("/* JOB_PREDICATES */", "\n".join(predicates))
    fixture = fixture.replace("/* BATCH_DEADLINE */", batch[1] if batch else "")
    (out / "DeadlineReplay.java").write_text(fixture)
    helper = root / SERVICE.parent / "alarm/AlarmDeliveryWindow.java"
    if "AlarmDeliveryWindow.maxTriggerTime(" in time and not helper.is_file():
        raise FileNotFoundError(helper)
    if helper.is_file():
        alarm = helper.read_text()
    (out / "AlarmDeliveryWindow.java").write_text("\n".join([
        "final class AlarmDeliveryWindow {",
        "    static final long INTERVAL_HOUR = 3_600_000;",
        re.search(r"^    static final long MIN_FUZZABLE_INTERVAL = [\d_]+;$", alarm, re.M)[0],
        member(alarm, r"(?:public )?static long maxTriggerTime\(long now, long triggerAtTime, long interval\)"),
        member(alarm, r"static long addClampPositive\(long val1, long val2\)"),
        "}",
    ]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("branch", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    alarm = (args.branch / SERVICE.parent / "alarm/AlarmManagerService.java").read_text()
    trace = None
    for label, root in (("upstream", args.stock), ("branch", args.branch),
                        ("candidate", args.candidate)):
        with tempfile.TemporaryDirectory(prefix="deadline-replay-") as directory:
            out = Path(directory)
            extract(root, out, alarm)
            subprocess.run(["javac", "DeadlineReplay.java", "TimeController.java",
                            "AlarmDeliveryWindow.java"], cwd=out, check=True)
            result = subprocess.check_output(
                ["java", "-Xbatch", "-XX:ActiveProcessorCount=1", "DeadlineReplay", label],
                cwd=out, text=True)
        print(result, end="")
        current = re.search(r"^Completion times \(ms\) (.*)$", result, re.M)[1]
        if trace is not None and trace != current:
            raise AssertionError("Completion IDs or times differ between controls and candidate")
        trace = current


if __name__ == "__main__":
    main()
