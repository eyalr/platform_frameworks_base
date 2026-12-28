#!/usr/bin/env python3
"""Run DozeSensors hardware registration logic from three source snapshots."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path("packages/SystemUI/src/com/android/systemui/doze/DozeSensors.java")


def extract(source, pattern):
    start = re.search(r"^    " + pattern, source, re.MULTILINE)
    if not start:
        raise ValueError(f"Missing production declaration: {pattern}")
    end = re.search(r"^    };?$", source[start.end():], re.MULTILINE)
    if not end:
        raise ValueError(f"Missing closing brace: {pattern}")
    return source[start.start():start.end() + end.end()]


def read_source(root, candidate):
    if candidate or not (root / ".git").exists():
        return (root / SOURCE).read_text()
    return subprocess.check_output(
        ["git", "-C", str(root), "show", f"HEAD:{SOURCE}"], text=True
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "prior", "candidate"):
        parser.add_argument(label, type=Path, help="Frameworks/base checkout or exported snapshot")
    args = parser.parse_args()
    template = Path(__file__).with_name("Replay.java").read_text()
    upstream = read_source(args.upstream, False)
    hardware_pattern = r"class TriggerSensor extends TriggerEventListener \{"
    upstream_hardware = extract(upstream, hardware_pattern)
    control = upstream.replace(upstream_hardware, "")
    patterns = (
        hardware_pattern,
        r"private boolean udfpsLongPressConfigured\(\) \{",
        r"private boolean quickPickUpConfigured\(\) \{",
        r"public void destroy\(\) \{",
        r"private final AuthController.Callback mAuthControllerCallback = "
        r"new AuthController.Callback\(\) \{",
    )
    print("snapshot,scenario,arm_requests,cancellations,gesture_pulses,active_at_end", flush=True)
    for label, root in vars(args).items():
        source = read_source(root, label == "candidate")
        hardware = extract(source, hardware_pattern)
        if source.replace(hardware, "") != control:
            raise ValueError(f"Non-hardware TriggerSensor source differs from upstream: {label}")
        production = "\n\n".join(extract(source, pattern) for pattern in patterns)
        with tempfile.TemporaryDirectory(prefix="dozesensors-") as directory:
            fixture = Path(directory) / "Replay.java"
            fixture.write_text(template.replace("    // INSERT_PRODUCTION", production))
            subprocess.run(["javac", "-d", directory, str(fixture)], check=True)
            subprocess.run(["java", "-cp", directory, "Replay", label], check=True)


if __name__ == "__main__":
    main()
