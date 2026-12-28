#!/usr/bin/env python3
"""Compile and compare DeviceIdleController stationary alarm behavior from three snapshots."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path


PRODUCTION_FILE = Path("apex/jobscheduler/service/java/com/android/server/DeviceIdleController.java")
STATIONARY_METHODS = (
    "isStationaryLocked",
    "registerStationaryListener",
    "unregisterStationaryListener",
    "motionLocked",
    "handleMotionDetectedLocked",
    "startMonitoringMotionLocked",
    "maybeStopMonitoringMotionLocked",
    "cancelMotionTimeoutAlarmLocked",
    "cancelMotionRegistrationAlarmLocked",
    "scheduleMotionRegistrationAlarmLocked",
    "scheduleMotionTimeoutAlarmLocked",
)
# Exact edits in the later accelerometer gap change, allowed only in the candidate.
GAP_CONTROL_EDITS = (
    (
        "                mIdlePendingStartSuspendTime = delay > 0 ? getTotalSuspendTimeMillis() : -1;\n",
        "",
    ),
    (
        "                final boolean allowSuspend = canSuspendDuringMotionCheckLocked();\n"
        "                mIdlePendingStartSuspendTime = -1;\n",
        "",
    ),
    (
        "                    mAnyMotionDetector.checkForAnyMotion(allowSuspend);",
        "                    mAnyMotionDetector.checkForAnyMotion();",
    ),
)
IDLE_CONTROLS = (
    "stepIdleStateLocked",
    "stepLightIdleStateLocked",
    "exitMaintenanceEarlyIfNeededLocked",
    "isOpsInactiveLocked",
    "scheduleAlarmLocked",
    "scheduleLightAlarmLocked",
    "scheduleSensingTimeoutAlarmLocked",
    "cancelSensingTimeoutAlarmLocked",
    "onAnyMotionResult",
)


def declaration(source, pattern):
    match = re.search(r"^    " + pattern, source, re.MULTILINE)
    if not match:
        raise ValueError(f"Missing production declaration: {pattern}")
    closing = re.search(r"^    };?$", source[match.end():], re.MULTILINE)
    if not closing:
        raise ValueError(f"Missing closing brace for: {pattern}")
    return source[match.start():match.end() + closing.end()]


def method(source, name):
    return declaration(source, rf"(?:private |public )?\w+ {name}\([^\n]*\) \{{")


def snapshot(path, candidate):
    if candidate or not (path / ".git").exists():
        return (path / PRODUCTION_FILE).read_text()
    return subprocess.check_output(
        ["git", "-C", str(path), "show", f"HEAD:{PRODUCTION_FILE}"], text=True
    )


def replay(source, label):
    declarations = [method(source, name) for name in STATIONARY_METHODS]
    declarations.append(declaration(source, r"final class MotionListener extends TriggerEventListener"))
    for kind in ("Registration", "Timeout"):
        declarations.append(declaration(source, rf"private final AlarmManager.OnAlarmListener "
                                        rf"mMotion{kind}AlarmListener = \(\) -> \{{"))
    fixture = Path(__file__).with_name("Replay.java").read_text()
    with tempfile.TemporaryDirectory(prefix="idlealarms-") as temp:
        root = Path(temp)
        java_file = root / "Replay.java"
        java_file.write_text(fixture.replace("    // INSERT_PRODUCTION", "\n\n".join(declarations)))
        subprocess.run(["javac", "-d", temp, str(java_file)], check=True)
        subprocess.run(["java", "-cp", temp, "Replay", label], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path, help="Frameworks/base checkout")
    args = parser.parse_args()
    upstream = snapshot(args.upstream, False)
    print("snapshot,mode,scenario,sets,alarm_deliveries,status", flush=True)
    for label, path in vars(args).items():
        source = snapshot(path, label == "candidate")
        for name in IDLE_CONTROLS:
            current = method(source, name)
            if label == "candidate" and name == "stepIdleStateLocked":
                if all(current.count(new) == 1 for new, _ in GAP_CONTROL_EDITS):
                    for new, original in GAP_CONTROL_EDITS:
                        current = current.replace(new, original, 1)
            if current != method(upstream, name):
                raise ValueError(f"{label} differs from upstream in Doze control {name}")
        replay(source, label)
    print(f"Verified {len(IDLE_CONTROLS)} deep/light Doze and sensing controls, "
          "allowing the exact idle-pending history and accelerometer call edits.")


if __name__ == "__main__":
    main()
