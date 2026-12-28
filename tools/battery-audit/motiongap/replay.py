#!/usr/bin/env python3
"""Compile the real AnyMotionDetector at three revisions and replay elapsed/uptime schedules."""

import argparse
import csv
import io
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "stationary"))
from replay import SOURCE, replay


HEADER = (
    "snapshot,scenario,registration_attempt_ms,registered_intervals,sensor_callbacks,"
    "handler_posts,handler_deliveries,alarm_arm_attempts,alarm_arms,alarm_cancellations,"
    "alarm_deliveries,alarm_delivery_ms,resumes,sleep_ms,wakelock_ms,held_intervals,result"
)
SWEEP_HEADER = "input,registration_attempt_ms,registered_intervals,sample_elapsed_ms,result"


def verify_wiring(path):
    """Check production call sites and compile the eligibility argument from sensing."""
    source = (path / SOURCE.with_name("DeviceIdleController.java")).read_text()
    required = (
        "newAnyMotionDetector(getPowerManager(),handler,sm,callback,angleThreshold,"
        "getAlarmManager())",
        "mAnyMotionDetector=mInjector.getAnyMotionDetector(mHandler,mSensorManager,this,"
        "angleThreshold)",
        "maybeStopMonitoringMotionLocked();mAnyMotionDetector.stop();",
        "caseSTATE_LOCATING:cancelAlarmLocked();cancelLocatingLocked();mAnyMotionDetector.stop();",
    )
    compact = "".join(re.sub(r"^\s*//.*$", "", source, flags=re.MULTILINE).split())
    required += (
        "startMonitoringMotionLocked();longdelay=mConstants.IDLE_AFTER_INACTIVE_TIMEOUT;"
        "mIdlePendingStartSuspendTime=delay>0?getTotalSuspendTimeMillis():-1;",
        "caseSTATE_IDLE_PENDING:finalbooleanallowSuspend=canSuspendDuringMotionCheckLocked();"
        "mIdlePendingStartSuspendTime=-1;cancelLocatingLocked();",
        "moveToStateLocked(STATE_SENSING,reason);"
        "if(mUseMotionSensor&&mAnyMotionDetector.hasSensor()){"
        "scheduleSensingTimeoutAlarmLocked(mConstants.SENSING_TIMEOUT);mNotMoving=false;"
        "mAnyMotionDetector.checkForAnyMotion(allowSuspend);break;}",
    )
    for call in required:
        if call not in compact:
            raise AssertionError(f"Missing expected DeviceIdleController path: {call}")

    def extract(pattern, code=source):
        matches = re.findall(pattern, code, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected one matching DeviceIdleController fragment: {pattern}")
        return matches[0]

    reset = extract(r"^    private void resetIdleManagementLocked\(\) \{[\s\S]*?^    \}")
    if "mAnyMotionDetector.stop();" not in reset:
        raise AssertionError("Missing detector stop in resetIdleManagementLocked")
    snippets = {
        "MINIMUM": extract(r"^    private static final long MIN_IDLE_PENDING_SUSPEND_MILLIS = .*;"),
        "HISTORY_FIELD": extract(r"^    private long mIdlePendingStartSuspendTime = .*;"),
        "CONTROLLER_METHODS": "\n".join(
            extract(rf"^    private (?:long|boolean) {name}\(\) \{{[\s\S]*?^    \}}")
            for name in ("getTotalSuspendTimeMillis", "canSuspendDuringMotionCheckLocked")
        ),
        "SNAPSHOT": extract(r"mIdlePendingStartSuspendTime = delay[^;]+;"),
        "CHECK_AND_CLEAR": extract(
            r"final boolean allowSuspend = canSuspendDuringMotionCheckLocked\(\);\s*"
            r"mIdlePendingStartSuspendTime = -1;"
        ),
        "RESET": extract(r"mIdlePendingStartSuspendTime = -1;", reset),
    }
    fixture = Path(__file__).with_name("Eligibility.java").read_text()
    for name, snippet in snippets.items():
        fixture = fixture.replace(f"// INSERT {name}", snippet)
    with tempfile.TemporaryDirectory(prefix="dic-eligibility-") as temp:
        test = Path(temp) / "Eligibility.java"
        test.write_text(fixture)
        subprocess.run(["java", str(test)], check=True)
    print("Verified 128 eligibility combinations using DeviceIdleController source.", file=sys.stderr)


SWEEP_CASES = 256
COMMON_SCENARIOS = set("""
    stationary rotated noisy angle_under_threshold angle_over_threshold energy_under_threshold
    energy_over_threshold already_awake stop_during_gap partial_windows no_data full_then_no_data
    zero_first_vector initial_registration_failure second_registration_failure
""".split())
ALARM_SCENARIOS = set("""
    alarm_arm_failure alarm_delayed_80ms late_alarm expired_alarm missed_alarm_while_awake
    canceled_alarm_after_restart dequeued_alarm_after_restart suspend_disallowed
    stale_sensor_after_restart
""".split())


def verify_report(report, label):
    scenarios = set()
    for row in csv.reader(io.StringIO(report)):
        if len(row) != len(HEADER.split(",")) or row[0] != label or row[1] in scenarios:
            raise AssertionError(f"Invalid or duplicate scenario row: {row}")
        scenarios.add(row[1])
    expected = COMMON_SCENARIOS | ALARM_SCENARIOS if label == "candidate" else COMMON_SCENARIOS
    if scenarios != expected:
        raise AssertionError(f"{label} scenario mismatch: {scenarios ^ expected}")


def verify_sweep(reference, actual, label):
    if len(actual) != SWEEP_CASES:
        raise AssertionError(f"{label} produced {len(actual)} sweep rows, expected {SWEEP_CASES}")
    for index, row in enumerate(actual):
        if (len(row) != 5 or row[0] != str(index) or not row[1] or not row[2]
                or len(row[3].split("|")) != 126 or row[4] not in ("0@10040", "1@10040")):
            raise AssertionError(f"{label} has an invalid or duplicate sweep row for input {index}")
    if reference is not None:
        for baseline, candidate in zip(reference, actual, strict=True):
            if baseline != candidate:
                raise AssertionError(f"{label} disagrees with upstream: {baseline} vs {candidate}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for snapshot in ("upstream", "prior", "candidate"):
        parser.add_argument(snapshot, type=Path, help="Checkout or extracted source tree")
    args = parser.parse_args()
    verify_wiring(args.candidate)
    fixture = Path(__file__).with_name("MotionGapReplay.java")
    reference = None
    reports = []
    for label, path in vars(args).items():
        try:
            output = replay((path / SOURCE).read_text(), label, fixture, capture_output=True)
        except subprocess.CalledProcessError as error:
            if error.stderr:
                print(error.stderr, file=sys.stderr, end="")
            raise
        report, sweep = output.split(SWEEP_HEADER + "\n")
        verify_report(report, label)
        reports.append(report)
        rows = list(csv.reader(io.StringIO(sweep)))
        verify_sweep(reference, rows, label)
        if reference is None:
            reference = rows
    print(HEADER)
    print("".join(reports), end="")
    print(f"Compared {len(reference)} generated inputs across all snapshots "
          "(registration, sampled timestamps, result and elapsed decision time).", file=sys.stderr)


if __name__ == "__main__":
    main()
