#!/usr/bin/env python3
"""Compile and compare pinned AOSP ambient-lux code with experimental scheduling."""

import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RELATIVE = Path("services/core/java/com/android/server/display/AutomaticBrightnessController.java")
SOURCE_SHA256 = "b7cc54c6e80e7071d5a59eb0201f639dbaa425e5df7da3ff51021e22cbb7197c"


def extract(source, name):
    signatures = (
        r"public boolean setLoggingEnabled\(boolean loggingEnabled\)",
        r"public long\[\] getLastSensorTimestamps\(\)",
        r"private boolean setLightSensorEnabled\(boolean enable\)",
        r"private void handleLightSensorEvent\(long time, float lux\)",
        r"private void applyLightSensorMeasurement\(long time, float lux\)",
        r"private void adjustLightSensorRate\(int lightSensorRate\)",
        r"private void setAmbientLux\(float lux\)",
        r"private float calculateAmbientLux\(long now, long horizon\)",
        r"private float calculateWeight\(long startDelta, long endDelta\)",
        r"private float weightIntegral\(long x\)",
        r"private long nextAmbientLightBrighteningTransition\(long time\)",
        r"private long nextAmbientLightDarkeningTransition\(long time\)",
        r"private void updateAmbientLux\(\)",
        r"private void updateAmbientLux\(long time\)",
        r"private long convertToUptime\(long time\)",
        r"private void updateAutoBrightness\(boolean sendUpdate, boolean isManuallySet\)",
        r"public void switchMode\(@AutomaticBrightnessMode int mode, boolean sendUpdate\)",
        r"private static final class AmbientLightRingBuffer",
    )
    members = []
    for signature in signatures:
        member = re.search(rf"^    {signature} \{{.*?^    }}$", source, re.MULTILINE | re.DOTALL)
        if member is None:
            raise ValueError(f"AOSP member was not found: {signature}")
        members.append(member[0])
    if name == "Candidate":
        for signature in (
            r"private boolean isAmbientLuxWithinThresholds\(float lux\)",
            r"private long lastDeferredAmbientLuxUpdate\(long time\)",
            r"private void resumeDeferredAmbientLuxTimer\(\)",
        ):
            member = re.search(rf"^    {signature} \{{.*?^    }}$", source, re.MULTILINE | re.DOTALL)
            if member is None:
                raise ValueError(f"Candidate member was not found: {signature}")
            members.append(member[0])
    members += re.findall(r"^    private [^\n]*\b(?:AMBIENT_LIGHT_PREDICTION_TIME_MILLIS|"
                          r"mDeferredAmbientLuxUpdateTime|mDeferredAmbientLuxUpdatePeriod)\b[^\n]*;",
                          source, re.MULTILINE)
    return "\n".join([
        f"final class {name} extends Fixture {{",
        "    private final AmbientLightRingBuffer mAmbientLightRingBuffer;",
        f"    {name}(int bright, int dark, int warmup) {{",
        "        super(bright, dark, warmup);",
        "        mAmbientLightRingBuffer = new AmbientLightRingBuffer(",
        "                mNormalLightSensorRate, mAmbientLightHorizonLong, mClock);",
        "    }",
        "    void timer() { updateAmbientLux(); }",
        "    void sensor(long stamp, float value) { handleLightSensorEvent(stamp, value); }",
        "    void enable(boolean enable) { setLightSensorEnabled(enable); }",
        "    void refreshBrightness() { updateAutoBrightness(true, false); }",
        "    long newestTime() { return mAmbientLightRingBuffer.getTime(mAmbientLightRingBuffer.size() - 1); }",
        *members,
        "}",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Unmodified pinned AutomaticBrightnessController.java")
    args = parser.parse_args()
    data = args.source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256:
        raise SystemExit("Source hash mismatch. Use the pinned unmodified controller.")
    java = shutil.which("java")
    if java is None:
        raise SystemExit("OpenJDK 21 is required.")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    with tempfile.TemporaryDirectory(prefix="ambient-lux-host-") as tmp:
        root = Path(tmp)
        source = root / RELATIVE
        source.parent.mkdir(parents=True)
        source.write_bytes(data)
        patch = str(HERE / "ambient-lux-timer-experiment.patch")
        subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
        subprocess.run(["git", "apply", patch], cwd=root, check=True)
        (root / "Stock.java").write_text(extract(data.decode("utf-8"), "Stock"), encoding="utf-8")
        (root / "Candidate.java").write_text(extract(source.read_text(), "Candidate"), encoding="utf-8")
        subprocess.run([*compiler, "-d", str(root), str(HERE / "AmbientLuxHost.java"),
                        "Stock.java", "Candidate.java"], cwd=root, check=True)
        subprocess.run([java, "-cp", str(root), "AmbientLuxHost"], check=True)


if __name__ == "__main__":
    main()
