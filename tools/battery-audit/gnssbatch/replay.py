#!/usr/bin/env python3
"""Replay GNSS batching from three GnssLocationProvider.java revisions."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
SOURCE_PATH = Path("services/core/java/com/android/server/location/gnss/GnssLocationProvider.java")

METHODS = (
    r"public int getBatchSize\(\)",
    r"protected void onFlush\(Runnable listener\)",
    r"public void onSetRequest\(ProviderRequest request\)",
    r"private void updateRequirements\(\)",
    r"private void startBatching\(long batchLengthMs\)",
    r"private void stopBatching\(\)",
    r"public void onReportLocations\(Location\[\] locations\)",
)
ALARM_MEMBERS = (
    r"private void updateBatchingAlarm\(long intervalMs\)",
    r"private void cancelBatchingAlarm\(\)",
    r"private final class BatchingAlarm implements AlarmManager.OnAlarmListener",
)
CONSTANTS = ("MIN_BATCH_INTERVAL_MS", "MAX_BATCH_LENGTH_MS", "MAX_BATCH_TIMESTAMP_DELTA_MS")


def extract(source, name):
    parts = []
    for constant in CONSTANTS:
        match = re.search(rf"^    private static final (?:int|long) {constant} = [^;]+;", source,
                          re.M)
        if match is None:
            raise ValueError(f"{name}: missing constant {constant}")
        parts.append(match[0])
    alarm = re.search(r"^    private [\w.]+ mBatchingAlarm;", source, re.M)
    if alarm is None:
        raise ValueError(f"{name}: missing batching alarm field")
    parts.append(alarm[0])
    for member in (*METHODS, *(ALARM_MEMBERS if "private BatchingAlarm mBatchingAlarm;" in source
                               else ())):
        match = re.search(rf"^    {member} \{{.*?^    }}$", source, re.M | re.S)
        if match is None:
            raise ValueError(f"{name}: missing source member {member}")
        parts.append(match[0])
    return ("import static java.lang.Math.abs;\n"
            "import static java.lang.Math.max;\n"
            "import static java.util.concurrent.TimeUnit.MILLISECONDS;\n"
            "import java.util.Arrays;\n"
            "import java.util.Comparator;\n\n"
            f"final class {name} extends Fixture {{\n"
            + "\n\n".join(parts) + "\n}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("upstream", "prior", "candidate"):
        parser.add_argument(name, type=Path, help=f"Source tree or provider file for {name}")
    args = parser.parse_args()
    java = shutil.which("java")
    javac = shutil.which("javac")
    if java is None:
        raise SystemExit("OpenJDK is required")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]

    with tempfile.TemporaryDirectory(prefix="gnss-batching-replay-") as directory:
        root = Path(directory)
        sources = []
        for name in ("Upstream", "Prior", "Candidate"):
            path = getattr(args, name.lower())
            data = (path / SOURCE_PATH if path.is_dir() else path).read_bytes()
            print(f"{name} GNSS provider SHA-256: {hashlib.sha256(data).hexdigest()}", flush=True)
            generated = root / f"{name}.java"
            generated.write_text(extract(data.decode(), name), encoding="utf-8")
            sources.append(generated)
        subprocess.run([*compiler, "-d", root, HERE / "GnssBatchReplay.java", *sources],
                       check=True)
        subprocess.run([java, "-cp", root, "GnssBatchReplay"], check=True)


if __name__ == "__main__":
    main()
