#!/usr/bin/env python3
"""Replay production DozeUi minute ticks with deterministic clock and Handler inputs."""

import argparse
import importlib.util
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FOLLOWUP = HERE.parent / "aodrefresh"
SPEC = importlib.util.spec_from_file_location("aodrefresh_replay", FOLLOWUP / "replay.py")
FOLLOWUP_REPLAY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FOLLOWUP_REPLAY)
CONTROL_BLOBS = {
    "upstream": "c3533f42b64749e4b682049f8b7a06da93982854",
    "baseline": "c37075e001f6378d129616caf16bdaf6f76f854e",
}
ALARM_TIMEOUT_BLOB = "38ac5e6be2e1de1ebd77746d39cd85a6f2d1d4f9"


def run(root, label, common, benchmark):
    reader = FOLLOWUP_REPLAY
    source = reader.read(root, reader.DOZE_UI, CONTROL_BLOBS.get(label))
    filename = "Benchmark.java" if benchmark else "Replay.java"
    template = benchmark_source(source, label) if benchmark else replay_source(root, common, source)
    with tempfile.TemporaryDirectory(prefix="aod-minute-replay-") as tmp:
        generated = Path(tmp) / filename
        generated.write_text(template)
        return subprocess.check_output(["java", "-XX:-UsePerfData", str(generated), label],
                                       text=True)


def replay_source(root, common, source):
    reader = FOLLOWUP_REPLAY
    alarm = reader.read(root, reader.SYSTEM_UI / "util/AlarmTimeout.java", ALARM_TIMEOUT_BLOB)
    template = reader.write_wake_lock(root, common)
    alarm_body = alarm[alarm.index("public class AlarmTimeout"):]
    alarm_body = alarm_body.replace("public class AlarmTimeout", "static class AlarmTimeout", 1)
    begin = template.index("    static class AlarmTimeout")
    end = template.index("    interface WakeLock", begin)
    template = template[:begin] + alarm_body + "\n" + template[end:]

    body = source[source.index("public class DozeUi"):]
    body = body.replace("public class DozeUi", "static class DozeUi", 1)
    return template.replace("/* DozeUi */", body)


def benchmark_source(source, label):
    template = (HERE / "Benchmark.java.in").read_text()
    if label == "candidate":
        interval = next(line.strip() for line in source.splitlines()
                        if line.startswith("    private static final long TIME_TICK_INTERVAL"))
        delay = next(line.strip() for line in source.splitlines()
                     if line.strip().startswith("long delay = TIME_TICK_INTERVAL"))
        return template.replace("/* round method */", interval).replace(
            "/* delay formula */", delay + "\n        return delay;")
    start = source.index("    private long roundToNextMinute(")
    end = source.index("\n    }", start) + len("\n    }")
    helper = source[start:end].replace("private long", "private static long", 1)
    return template.replace("/* round method */", helper).replace(
        "/* delay formula */", "return roundToNextMinute(time) - time;")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    labels = ("upstream", "baseline", "candidate")
    for label in labels:
        parser.add_argument(f"--{label}", required=True, type=Path)
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()
    common = (FOLLOWUP / "Replay.java.in").read_text().split("    public static void main(", 1)[0]
    common += (HERE / "Scenarios.java.in").read_text()
    header = None
    for label in labels:
        lines = run(getattr(args, label), label, common, args.benchmark).splitlines()
        if header is None:
            header = lines[0]
            print(f"source\t{header}")
        if lines[0] != header:
            raise SystemExit(f"Unexpected result columns for {label}: {lines[0]}")
        for line in lines[1:]:
            print(f"{label}\t{line}")


if __name__ == "__main__":
    main()
