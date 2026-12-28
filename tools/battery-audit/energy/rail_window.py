#!/usr/bin/env python3
"""Measure Pixel hardware rail energy between two read-only ADB snapshots."""

import argparse
import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import re
import subprocess
import sys


HAL = "android.hardware.power.stats.IPowerStats/default"
READ_RAILS = (
    "cat /proc/sys/kernel/random/boot_id && cat /proc/uptime && "
    f"dumpsys -t 10 {HAL} && cat /proc/uptime"
)
METER_START = "============= PowerStats HAL 2.0 energy meter =============="
METER_END = "========== End of PowerStats HAL 2.0 energy meter =========="
METER_HEADER = re.compile(r"Channel\s+Cumulative Energy")
BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
UPTIME = re.compile(r"([0-9]+\.[0-9]{2})\s+[0-9]+\.[0-9]{2}")
# Only simple hardware labels from the meter table can reach a report.
LABEL = r"\[[A-Za-z0-9_./() +:-]+\]:[A-Za-z0-9_./() +:-]*"
METER_ROW = re.compile(rf"({LABEL})\s+([0-9]+\.[0-9]{{2}}) mWs")


def uptime_centiseconds(line):
    match = UPTIME.fullmatch(line)
    if not match:
        raise ValueError("Device uptime is unavailable or has an unexpected format.")
    return int(match[1].replace(".", ""))


def parse_meter(output):
    lines = output.strip().splitlines()
    if lines.count(METER_START) != 1 or lines.count(METER_END) != 1:
        raise ValueError("Live HAL meter section unavailable, denied or incomplete.")
    start = lines.index(METER_START)
    end = lines.index(METER_END)
    if end <= start + 1:
        raise ValueError("Live HAL meter section has an unexpected layout.")
    if not METER_HEADER.fullmatch(lines[start + 1].strip()):
        raise ValueError("Live HAL meter section has an unexpected header.")

    rails = {}
    for line in lines[start + 2:end]:
        match = METER_ROW.fullmatch(line.strip())
        if not match:
            raise ValueError("Live HAL meter section has an unsupported row or energy value.")
        label, energy = match.groups()
        label = label.rstrip()
        if label in rails:
            raise ValueError("Live HAL meter section contains duplicate rail labels.")
        rails[label] = int(energy.replace(".", ""))
    if not rails:
        raise ValueError("The Power Stats HAL returned no meter channels.")
    return rails


def parse_capture(output):
    lines = output.strip().splitlines()
    if len(lines) < 3 or not BOOT_ID.fullmatch(lines[0]):
        raise ValueError("Device boot ID is unavailable or has an unexpected format.")
    rails = parse_meter("\n".join(lines[2:-1]))
    start_cs = uptime_centiseconds(lines[1])
    end_cs = uptime_centiseconds(lines[-1])
    if end_cs < start_cs:
        raise ValueError("Device uptime went backward during capture.")
    return {
        "version": 1,
        "boot_digest": hashlib.sha256(lines[0].encode("ascii")).hexdigest(),
        "start_cs": start_cs,
        "end_cs": end_cs,
        "rails_hundredths_mj": rails,
    }


def capture(transport):
    command = ["adb", *transport, "shell", READ_RAILS]
    try:
        result = subprocess.run(
            command, capture_output=True, encoding="utf-8", errors="replace", timeout=20
        )
    except FileNotFoundError:
        raise ValueError("adb was not found. Add Android SDK Platform Tools to PATH.") from None
    except subprocess.TimeoutExpired:
        raise ValueError("ADB timed out. Check the device connection and retry.") from None
    if result.returncode:
        if any(BOOT_ID.fullmatch(line) for line in result.stdout.splitlines()[:1]):
            raise ValueError("The device shell could not complete the live HAL capture.")
        raise ValueError("ADB device or boot ID unavailable. Check the connection with adb devices.")
    return parse_capture(result.stdout)


def load_snapshot(path):
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        version = snapshot["version"]
        boot = snapshot["boot_digest"]
        start_cs = snapshot["start_cs"]
        end_cs = snapshot["end_cs"]
        rails = snapshot["rails_hundredths_mj"]
        if (
            version != 1
            or not re.fullmatch(r"[0-9a-f]{64}", boot)
            or type(start_cs) is not int
            or type(end_cs) is not int
            or not 0 <= start_cs <= end_cs
            or not isinstance(rails, dict)
            or not rails
            or any(
                not re.fullmatch(LABEL, name)
                or name != name.strip()
                or type(value) is not int
                or value < 0
                for name, value in rails.items()
            )
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"Invalid snapshot file: {path}") from None
    return snapshot


def rail_deltas(first, last):
    if first.keys() != last.keys():
        raise ValueError("The exposed rail set changed between captures. Repeat the window.")
    deltas = {name: last[name] - first[name] for name in first}
    if any(delta < 0 for delta in deltas.values()):
        raise ValueError("A rail counter decreased. Repeat the window after counters stabilize.")
    return deltas


def write_report(before, after, output):
    if before["boot_digest"] != after["boot_digest"]:
        raise ValueError("The snapshots came from different boots or devices.")
    min_cs = after["start_cs"] - before["end_cs"]
    max_cs = after["end_cs"] - before["start_cs"]
    if min_cs <= 0:
        raise ValueError("Capture windows overlap or are in reverse order.")
    deltas = rail_deltas(before["rails_hundredths_mj"], after["rails_hundredths_mj"])

    seconds = Decimal(min_cs + max_cs) / 200
    uncertainty = Decimal(max_cs - min_cs + 2) / 200  # includes uptime resolution
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("rail", "delta_mJ", "mean_mW", "window_s", "timing_plus_minus_s"))
    for name, delta in sorted(deltas.items(), key=lambda row: (-row[1], row[0])):
        millijoules = Decimal(delta) / 100
        writer.writerow((
            name, f"{millijoules:.2f}", f"{millijoules / seconds:.3f}",
            f"{seconds:.3f}", f"{uncertainty:.3f}",
        ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-s", "--serial", help="ADB transport to select before the subcommand")
    actions = parser.add_subparsers(dest="action", required=True)
    snapshot = actions.add_parser("snapshot", help="Capture rail counters to a new local file")
    snapshot.add_argument("path", type=Path)
    compare = actions.add_parser("compare", help="Print a CSV of per-rail differences")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    args = parser.parse_args()

    try:
        if args.action == "snapshot":
            transport = ["-s", args.serial] if args.serial else []
            result = capture(transport)
            with args.path.open("x", encoding="utf-8") as file:
                json.dump(result, file, indent=2, sort_keys=True)
                file.write("\n")
            print(f"Saved {len(result['rails_hundredths_mj'])} rail readings to {args.path}.")
        else:
            write_report(load_snapshot(args.before), load_snapshot(args.after), sys.stdout)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
