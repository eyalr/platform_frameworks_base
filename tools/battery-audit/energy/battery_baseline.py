#!/usr/bin/env python3
"""Print a small, local summary of Android battery usage and connectivity batching."""

import argparse
import json
import re
import subprocess
import sys


SEPARATOR = "=== pixel battery baseline: JobScheduler ==="
CONFIG_SEPARATOR = "=== pixel battery baseline: DeviceConfig ==="
CONFIG_STATUS = "=== pixel battery baseline: DeviceConfig status ==="
THRESHOLD_KEY = "conn_transport_batch_threshold"
DELAY_KEY = "conn_max_connectivity_job_batch_delay_ms"
CELLULAR_ONLY_THRESHOLD_KEY = "cellular_only_batch_threshold_if_enabled"
CONFIG_STATE_KEY = "device_config_transport_batch_threshold_state"
CELLULAR_TRANSPORT = 0
MAX_BATCH_DELAY_MS = 24 * 60 * 60 * 1000
READ_BASELINE = (
    "dumpsys -t 10 batterystats --charged; "
    f"printf '\\n%s\\n' '{SEPARATOR}'; "
    "dumpsys -t 10 jobscheduler; "
    f"printf '\\n%s\\n' '{CONFIG_SEPARATOR}'; "
    f"device_config get jobscheduler {THRESHOLD_KEY} 2>&1; "
    f"printf '\\n%s=%s\\n' '{CONFIG_STATUS}' \"$?\""
)
CHARGED_HEADER = "Statistics since last charge:"
FLAGS_HEADER = "Aconfig flags:"
SETTINGS_HEADER = "Settings:"
TIME = (
    r"(?:(?P<days>[0-9]+)d )?(?:(?P<hours>[0-9]+)h )?"
    r"(?:(?P<minutes>[0-9]+)m )?(?:(?P<seconds>[0-9]+)s )?"
    r"(?P<millis>[0-9]+)ms"
)
RATIO = r"\((?:[0-9.,]+|--)%\)"
SCALES = {"days": 86400000, "hours": 3600000, "minutes": 60000, "seconds": 1000, "millis": 1}
TIMERS = {
    "on_battery_realtime_ms": rf" {{1,2}}Time on battery: {TIME} {RATIO} realtime, .+ uptime",
    "screen_off_realtime_ms": rf" {{1,2}}Time on battery screen off: {TIME} {RATIO} realtime, .+ uptime",
    "screen_off_uptime_ms": rf" {{1,2}}Time on battery screen off: .+ realtime, {TIME} {RATIO} uptime",
    "screen_on_ms": rf" {{1,2}}Screen on: {TIME} {RATIO} [0-9]+x, Interactive: .+",
    "screen_doze_ms": rf" {{1,2}}Time on battery screen doze: {TIME} {RATIO}",
    "cellular_active_ms": (
        rf" {{1,5}}(?:Cellular kernel active time|Mobile radio active time): {TIME} {RATIO}(?: [0-9]+x)?"
    ),
}
DISCHARGE_FIELDS = {
    "discharge_mah": "Discharge",
    "screen_off_discharge_mah": "Screen off discharge",
    "screen_doze_discharge_mah": "Screen doze discharge",
    "screen_on_discharge_mah": "Screen on discharge",
}
FLAG = re.compile(r"(?:com\.android\.server\.job\.)?batch_connectivity_jobs_per_network=(true|false)")


def parse_battery_stats(text):
    lines = text.splitlines()
    indices = [i for i, line in enumerate(lines) if line == CHARGED_HEADER]
    if len(indices) != 1:
        return {}
    lines = lines[indices[0] + 1:]
    # Device totals precede attribution. Ignore history and per-UID detail.
    for index, line in enumerate(lines):
        if line.strip().startswith(("Device battery use since last full charge", "Estimated power use")):
            lines = lines[:index]
            break
    stats = {}
    for key, pattern in TIMERS.items():
        matches = [match for line in lines if (match := re.fullmatch(pattern, line.rstrip()))]
        if len(matches) == 1:
            stats[key] = sum(int(matches[0][unit] or 0) * scale for unit, scale in SCALES.items())
    for key, label in DISCHARGE_FIELDS.items():
        pattern = rf" {{1,2}}{label}: ([0-9]{{1,20}}(?:\.[0-9]{{1,8}})?) mAh"
        matches = [match for line in lines if (match := re.fullmatch(pattern, line.rstrip()))]
        if len(matches) == 1:
            stats[key] = float(matches[0][1])
    return stats


def scheduler_section(text, heading):
    lines = text.splitlines()
    indices = [i for i, line in enumerate(lines) if line == heading]
    if len(indices) != 1:
        return []
    section = []
    for line in lines[indices[0] + 1:]:
        if not line.strip() or not line[0].isspace():
            break
        section.append(line.strip())
    return section


def parse_flag(text):
    matches = [
        match[1] for line in scheduler_section(text, FLAGS_HEADER) if (match := FLAG.fullmatch(line))
    ]
    return matches[0] == "true" if len(matches) == 1 else None


def setting(section, key):
    prefix = key + "="
    values = [line[len(prefix):] for line in section if line.startswith(prefix)]
    return values[0] if len(values) == 1 else None


def parse_threshold_entries(entries):
    thresholds = {}
    if not entries:
        return thresholds
    for entry in entries.split(","):
        match = re.fullmatch(r"([+-]?[0-9]{1,10})\s*=\s*([+-]?[0-9]{1,10})", entry.strip())
        if not match:
            return None
        transport, threshold = map(int, match.groups())
        if transport in thresholds or any(
            not -(2**31) <= number < 2**31 for number in (transport, threshold)
        ):
            return None
        thresholds[transport] = threshold
    return thresholds


def parse_connectivity_settings(text):
    section = scheduler_section(text, SETTINGS_HEADER)
    value = setting(section, THRESHOLD_KEY)
    thresholds = None
    effective_threshold = None
    if value is not None and value.startswith("{") and value.endswith("}"):
        thresholds = parse_threshold_entries(value[1:-1])
        if thresholds is not None and any(value < 0 for value in thresholds.values()):
            thresholds = None
    if thresholds is not None:
        effective_threshold = max(1, thresholds.get(CELLULAR_TRANSPORT, 0))

    delay = setting(section, DELAY_KEY)
    delay_ms = None
    if delay is not None and re.fullmatch(r"[0-9]{1,8}", delay):
        if int(delay) <= MAX_BATCH_DELAY_MS:
            delay_ms = int(delay)

    return {
        THRESHOLD_KEY: thresholds,
        DELAY_KEY: delay_ms,
        CELLULAR_ONLY_THRESHOLD_KEY: effective_threshold,
    }


def parse_device_config_state(text):
    value, separator, status = text.partition("\n" + CONFIG_STATUS + "=")
    if not separator or status != "0\n":
        return "unknown"
    # The GET command prints one line even for an explicit empty string.
    lines = value.splitlines()
    if len(lines) != 1:
        return "unknown"
    if lines[0] == "null":
        return "absent"
    if parse_threshold_entries(lines[0]) is not None:
        return "present"
    return "unknown"


def parse_summary(text):
    battery, separator, remainder = text.partition("\n" + SEPARATOR + "\n")
    if not separator:
        raise ValueError("ADB returned an incomplete capture. Verify the connection with adb devices.")
    jobs, _, config = remainder.partition("\n" + CONFIG_SEPARATOR + "\n")
    return {
        "since_last_charge": parse_battery_stats(battery),
        "batch_connectivity_jobs_per_network": parse_flag(jobs),
        **parse_connectivity_settings(jobs),
        CONFIG_STATE_KEY: parse_device_config_state(config),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-s", "--serial", help="ADB transport to select")
    args = parser.parse_args()
    transport = ["-s", args.serial] if args.serial else []
    try:
        response = subprocess.run(
            ["adb", *transport, "shell", READ_BASELINE],
            capture_output=True, encoding="utf-8", errors="replace", timeout=25,
        )
        summary = parse_summary(response.stdout)
    except FileNotFoundError:
        print("Error: adb was not found. Add Android SDK Platform Tools to PATH.", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print("Error: ADB timed out. Check the device connection and retry.", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    stats = summary["since_last_charge"]
    flag = summary["batch_connectivity_jobs_per_network"]
    print(json.dumps(summary, indent=2))
    if not stats:
        print("Battery totals unavailable or unrecognized on this build.", file=sys.stderr)
    if flag is None:
        print("The scheduler flag was unavailable or unrecognized on this build.", file=sys.stderr)
    if summary[THRESHOLD_KEY] is None or summary[DELAY_KEY] is None:
        print("Some scheduler settings were unavailable or unrecognized on this build.", file=sys.stderr)
    scheduler_data = any(summary[key] is not None for key in (THRESHOLD_KEY, DELAY_KEY))
    return 0 if stats or flag is not None or scheduler_data or summary[CONFIG_STATE_KEY] != "unknown" else 1


if __name__ == "__main__":
    sys.exit(main())
