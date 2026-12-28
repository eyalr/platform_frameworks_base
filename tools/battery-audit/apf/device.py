#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Capture and compare read-only wlan0 APF counters on an authorized Android device."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
UPTIME = re.compile(r"(\d+)\.(\d{2}) \d+\.\d{2}")
COUNTER = re.compile(r"([A-Z][A-Z0-9_]+): (\d{1,10})( \[[^\]]+\])?")
RA_COUNTERS = ("PASSED_RA", "DROPPED_RA")
MLD_COUNTERS = ("PASSED_IPV6_HOPOPTS", "DROPPED_IPV6_MLD_REPORT")
MLD_REPLY_COUNTERS = (
    "DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED",
    "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED",
)
# A packet can increment at most one of the retained outcome counters.
OUTCOME_COUNTERS = {
    1: RA_COUNTERS,
    2: (*RA_COUNTERS, *MLD_COUNTERS),
    3: (*RA_COUNTERS, *MLD_COUNTERS, *MLD_REPLY_COUNTERS),
}
SNAPSHOT_VERSION = 3
AGE_COUNTERS = ("FILTER_AGE_SECONDS", "FILTER_AGE_16384THS")
MAX_UPTIME_CS = 24 * 60 * 60 * 100
CAPTURE = (
    "set -e; cat /proc/sys/kernel/random/boot_id; cat /proc/uptime; "
    "cmd network_stack apf wlan0 dump-counters; "
    "cat /proc/uptime; cat /proc/sys/kernel/random/boot_id"
)


def uptime_cs(line):
    match = UPTIME.fullmatch(line)
    if not match:
        raise ValueError("Device uptime is unavailable.")
    return int(match[1]) * 100 + int(match[2])


def uint32(value):
    return type(value) is int and 0 <= value <= 0xffffffff


def validate(snapshot):
    keys = {"version", "boot_digest", "interface", "bracket_cs", "counters"}
    if type(snapshot) is not dict or set(snapshot) != keys:
        raise ValueError("Invalid APF counter snapshot.")
    version = snapshot["version"]
    if (type(version) is not int or version not in OUTCOME_COUNTERS
            or snapshot["interface"] != "wlan0"):
        raise ValueError("Unsupported APF snapshot version or interface.")
    digest = snapshot["boot_digest"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Device boot identity is unavailable.")
    bracket = snapshot["bracket_cs"]
    if (type(bracket) is not list or len(bracket) != 2
            or not all(type(value) is int for value in bracket)
            or not 0 <= bracket[0] <= bracket[1] < MAX_UPTIME_CS):
        raise ValueError("Invalid capture uptime bracket. Android requires uptime below 24h.")
    counters = snapshot["counters"]
    retained = {"TOTAL_PACKETS", *OUTCOME_COUNTERS[version], *AGE_COUNTERS, "APF_PROGRAM_ID"}
    if (type(counters) is not dict or set(counters) != retained
            or not all(uint32(value) for value in counters.values())):
        raise ValueError("Missing or invalid APF counters.")
    if not counters["APF_PROGRAM_ID"] or not counters["TOTAL_PACKETS"]:
        raise ValueError("APF has no active program with recorded packets.")
    if sum(counters[name] for name in OUTCOME_COUNTERS[version]) > counters["TOTAL_PACKETS"]:
        raise ValueError("Retained outcome counts exceed total APF packets.")
    age = counters["FILTER_AGE_SECONDS"]
    fine = counters["FILTER_AGE_16384THS"]
    if age > (bracket[1] + 99) // 100 or (fine and fine // 16384 != age):
        raise ValueError("APF age counters disagree with each other or with device uptime.")


def parse_capture(output):
    lines = output.strip().splitlines()
    if len(lines) < 5 or not BOOT_ID.fullmatch(lines[0]) or lines[0] != lines[-1]:
        raise ValueError("APF capture was incomplete or the device rebooted during capture.")
    values = {}
    for line in lines[2:-2]:
        if not line.strip():
            continue
        match = COUNTER.fullmatch(line)
        if not match:
            raise ValueError("APF counters unavailable or in an unsupported format.")
        name, value, note = match.groups()
        if name in values or not uint32(int(value)):
            raise ValueError("APF counter dump contained an invalid or repeated value.")
        if note:
            if (name, note) != ("FILTER_AGE_16384THS", " [INFO: zero fractional portion]"):
                raise ValueError("Device reported stale, invalid or unsupported APF counter data.")
            if int(value) % 16384:
                raise ValueError("Device reported a contradictory APF age counter.")
        values[name] = int(value)

    # ApfCounterTracker skips zero counters in shell output.
    snapshot = {
        "version": SNAPSHOT_VERSION,
        "boot_digest": hashlib.sha256(lines[0].encode("utf-8")).hexdigest(),
        "interface": "wlan0",
        "bracket_cs": [uptime_cs(lines[1]), uptime_cs(lines[-2])],
        "counters": {
            name: values.get(name, 0)
            for name in ("TOTAL_PACKETS", *OUTCOME_COUNTERS[SNAPSHOT_VERSION],
                         *AGE_COUNTERS, "APF_PROGRAM_ID")
        },
    }
    validate(snapshot)
    return snapshot


def capture(serial):
    transport = ["-s", serial] if serial else []
    try:
        result = subprocess.run(["adb", *transport, "shell", CAPTURE],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=20)
    except FileNotFoundError:
        raise ValueError("adb was not found. Add Android SDK Platform Tools to PATH.") from None
    except subprocess.TimeoutExpired:
        raise ValueError("ADB timed out while reading the APF counters.") from None
    if result.returncode or result.stderr.strip():
        if "requires uptime < 24h" in (result.stdout + result.stderr):
            raise ValueError("Android requires device uptime below 24h for this APF shell command.")
        raise ValueError("Could not read wlan0 APF counters from the authorized device.")
    return parse_capture(result.stdout)


def compare(before, after):
    validate(before)
    validate(after)
    version = before["version"]
    if version != after["version"]:
        raise ValueError("APF counter snapshot versions differ between captures.")
    if before["boot_digest"] != after["boot_digest"]:
        raise ValueError("Device boot differs between APF counter captures.")
    start_first, end_first = before["bracket_cs"]
    start_last, end_last = after["bracket_cs"]
    if end_first >= start_last:
        raise ValueError("APF capture brackets overlap or are out of order.")
    first, last = before["counters"], after["counters"]
    if first["APF_PROGRAM_ID"] != last["APF_PROGRAM_ID"]:
        raise ValueError("APF program changed between captures.")
    outcomes = OUTCOME_COUNTERS[version]
    packet_counters = ("TOTAL_PACKETS", *outcomes)
    if any(last[name] < first[name] for name in (*packet_counters, *AGE_COUNTERS)):
        raise ValueError("APF packet or age counters regressed or wrapped.")
    delta = {name: last[name] - first[name] for name in packet_counters}
    if sum(delta[name] for name in outcomes) > delta["TOTAL_PACKETS"]:
        raise ValueError("Retained outcome deltas exceed the total APF packet delta.")
    if delta["TOTAL_PACKETS"] == 0 and any(last[name] != first[name] for name in AGE_COUNTERS):
        raise ValueError("APF filter age advanced without a corresponding packet.")
    interpretation = (
        "PASSED_RA counts host-delivery opportunities. Device resumes and energy "
        "are measured separately."
    )
    if version >= 2:
        interpretation += (
            " PASSED_IPV6_HOPOPTS counts all packets passed by the IPv6 Hop-by-Hop fallback."
            " DROPPED_IPV6_MLD_REPORT may include MLDv1 reports and Done messages with full "
            "MLD offload enabled."
        )
    if version >= 3:
        interpretation += (
            " The MLDv1 and MLDv2 general-query reply counters count incoming queries answered "
            "by APF without delivery to the host."
        )
    return {
        "interface": "wlan0",
        "boot_digest": before["boot_digest"],
        "before_bracket_cs": before["bracket_cs"],
        "after_bracket_cs": after["bracket_cs"],
        "duration_bounds_cs": [start_last - end_first, end_last - start_first],
        "apf_program_id": first["APF_PROGRAM_ID"],
        "packet_counter_deltas": delta,
        "interpretation": interpretation,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-s", "--serial", help="ADB transport to use for snapshot")
    actions = parser.add_subparsers(dest="action", required=True)
    snapshot = actions.add_parser("snapshot", help="Capture selected counters to a new JSON file")
    snapshot.add_argument("path", type=Path)
    comparison = actions.add_parser("compare", help="Compare two captures from the same APF program")
    comparison.add_argument("before", type=Path)
    comparison.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "snapshot":
            result = capture(args.serial)
            with args.path.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, indent=2, sort_keys=True)
                stream.write("\n")
        else:
            before = json.loads(args.before.read_text(encoding="utf-8"))
            after = json.loads(args.after.read_text(encoding="utf-8"))
            print(json.dumps(compare(before, after), indent=2, sort_keys=True))
    except (OSError, ValueError) as error:
        parser.exit(1, f"APF counter operation failed: {error}\n")


if __name__ == "__main__":
    main()
