#!/usr/bin/env python3
"""Compile real network handoff and time-controller methods in the periodic host fixture."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ACTIVATION = HERE.parent / "activation"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ACTIVATION))
from replay import CONTROLLER, SERVICE, TIME, build_fixture, member  # noqa: E402

PINNED_FORK = "cadb712a12921e4c1fc138ba8f44f475a4c9bf62"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="pinned Android 17 QPR2 source export")
    parser.add_argument("--framework", type=Path, default=HERE.parents[2])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    service = (args.framework / SERVICE / "JobSchedulerService.java").read_text()
    time = (args.framework / TIME).read_text()
    fork = subprocess.check_output(
        ["git", "-C", str(args.framework), "show", f"{PINNED_FORK}:{CONTROLLER}"], text=True
    )
    template = (ACTIVATION / "ActivationReplay.java.in").read_text()
    template = template.replace("/* TIME METHODS */", (
        "/* TIME METHODS */\n"
        + member(time, "public void maybeStopTrackingJobLocked(")
        + "\n"
        + member(time, "void checkExpiredDelaysAndResetAlarm()")
    )).replace(
        "        void checkExpiredDeadlinesAndResetAlarm() { throw new AssertionError(); }",
        """        void checkExpiredDeadlinesAndResetAlarm() {
            // Model deadline alarm reset after removal. Deadline delivery is tested separately.
            mNextDeadlineJob = mTrackedJobs.stream().filter(JobStatus::hasDeadlineConstraint)
                    .min(Comparator.comparingLong(JobStatus::getLatestRunTimeElapsed)).orElse(null);
            mNextJobExpiredElapsedMillis = mNextDeadlineJob == null ? Long.MAX_VALUE
                    : mNextDeadlineJob.getLatestRunTimeElapsed();
        }""",
    ).replace(
        "        boolean wouldBeReadyWithDeadlineLocked(JobStatus job) { return false; }",
        """        boolean wouldBeReadyWithDeadlineLocked(JobStatus job) {
            return job.periodic && job.wouldBeReadyWithConstraint(CONSTRAINT_TIMING_DELAY);
        }""",
    ).replace(
        "        void setDeadlineExpiredAlarmLocked(JobStatus job) { throw new AssertionError(); }",
        """        void setDeadlineExpiredAlarmLocked(JobStatus job) {
            mNextDeadlineJob = job;
            mNextJobExpiredElapsedMillis = job.getLatestRunTimeElapsed();
        }""",
    )
    fixture = build_fixture((args.upstream / CONTROLLER).read_text(), fork,
                            (args.framework / CONTROLLER).read_text(), service, time, template)
    periodic = (HERE / "PeriodicActivityReplay.java.in").read_text().replace(
        "/* PERIODIC RESCHEDULE */", member(service, "JobStatus getRescheduleJobForPeriodic("))

    with tempfile.TemporaryDirectory(prefix="periodic-network-activity-") as tmp:
        out = Path(tmp)
        (out / "ActivationReplay.java").write_text(fixture)
        (out / "PeriodicActivityReplay.java").write_text(periodic)
        subprocess.run(["javac", "-d", tmp, "ActivationReplay.java", "PeriodicActivityReplay.java"],
                       cwd=out, check=True)
        output = subprocess.check_output(
            ["java", "-cp", tmp, "PeriodicActivityReplay"], text=True
        )
    if args.output:
        args.output.write_text(output)
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
