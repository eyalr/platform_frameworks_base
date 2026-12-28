#!/usr/bin/env python3
"""Replay proximity checks and dual-sensor retries against three source snapshots."""

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

PACKAGE = "com.android.systemui.util.sensors"
SOURCE = Path("packages/SystemUI/src") / PACKAGE.replace(".", "/")
DOZE_TRIGGERS = Path("packages/SystemUI/src/com/android/systemui/doze/DozeTriggers.java")
CLASSES = (
    "ProximityCheck", "ProximitySensor", "ProximitySensorImpl",
    "PrimaryProxSensor", "SecondaryProxSensor", "ThresholdSensor", "ThresholdSensorEvent",
)

# The fixture compiles the production classes verbatim. These stubs replace platform types
# that are irrelevant to the scheduling and sensor registration paths under test.
STUBS = {
    "android.hardware.SensorManager": "public class SensorManager {}",
    "android.os.Build": "public class Build { public static final boolean IS_DEBUGGABLE = false; }",
    "android.util.Log": """public class Log {
        public static final int DEBUG = 3;
        public static boolean isLoggable(String tag, int level) { return false; }
        public static int d(String tag, String message) { return 0; }
    }""",
    "com.android.internal.annotations.VisibleForTesting": "public @interface VisibleForTesting {}",
    "com.android.systemui.dagger.qualifiers.Main": "public @interface Main {}",
    "com.android.systemui.statusbar.policy.DevicePostureController": """public interface
        DevicePostureController { @interface DevicePostureInt {} }""",
    "com.android.systemui.util.concurrency.DelayableExecutor": """public interface
        DelayableExecutor { Runnable executeDelayed(Runnable task, long millis); }""",
    "com.android.systemui.util.concurrency.Execution": """public interface
        Execution { void assertIsMainThread(); }""",
    "javax.inject.Inject": "public @interface Inject {}",
    "javax.inject.Qualifier": "public @interface Qualifier {}",
}


def read(root, path, candidate):
    if candidate or not (root / ".git").exists():
        return (root / path).read_text()
    return subprocess.check_output(
        ["git", "-C", str(root), "show", f"HEAD:{path}"], text=True
    )


def replay(label, root):
    candidate = label == "candidate"
    timeout = re.search(r"\bPROXIMITY_TIMEOUT_DELAY_MS\s*=\s*(\d+)\s*;",
                        read(root, DOZE_TRIGGERS, candidate))
    if not timeout:
        raise ValueError(f"Doze proximity timeout missing from {root / DOZE_TRIGGERS}")
    with tempfile.TemporaryDirectory(prefix="proximity-") as directory:
        work = Path(directory)
        for qualified_name, declaration in STUBS.items():
            package, _, _ = qualified_name.rpartition(".")
            path = work / (qualified_name.replace(".", "/") + ".java")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"package {package};\n{declaration}\n")
        for name in CLASSES:
            (work / f"{name}.java").write_text(read(root, SOURCE / f"{name}.java", candidate))
        shutil.copyfile(Path(__file__).with_name("Replay.java"), work / "Replay.java")
        sources = sorted(str(path) for path in work.rglob("*.java"))
        subprocess.run(["javac", "-d", directory, *sources], check=True)
        subprocess.run(["java", "-cp", directory, f"{PACKAGE}.Replay", label, timeout.group(1)],
                       check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path, help="Frameworks/base checkout or exported snapshot")
    args = parser.parse_args()
    print("snapshot,scenario,timer_callbacks,primary_arms,secondary_arms,event_callbacks",
          flush=True)
    for label, root in vars(args).items():
        replay(label, root)


if __name__ == "__main__":
    main()
