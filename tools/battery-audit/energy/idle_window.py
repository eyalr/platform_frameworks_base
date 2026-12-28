#!/usr/bin/env python3
"""Measure screen-off battery, wakeup attribution, and hardware rail deltas."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import time

import field_study
from field_study import BUILDS, is_uint
import rail_window
import wake_details


SUBSYSTEMS = frozenset((
    "Alarm", "Bluetooth", "Cellular_data", "Sensor", "Sound_trigger", "Unknown", "Wifi",
))
ATTRIBUTION = re.compile(r"([A-Za-z_]+) \[([^\[\]]*)\]")
EVENT = re.compile(
    r"Wakeup\{mType=([12]), mElapsedMillis=([0-9]+), mUptimeMillis=([0-9]+), "
    r"mIrqLines=\[[^\]]*\], mResponsibleSubsystems=0x[0-9a-f]+\}"
)
DURATION = re.compile(
    r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?(\d+)ms"
)
TIMERS = (
    "battery_ms", "battery_awake_ms", "realtime_ms", "awake_ms",
    "screen_off_ms", "screen_off_awake_ms",
)
CONTROLLER_TAGS = {"wifi": "gwfcd", "cellular": "gmcd"}
# Charge provenance follows the AOSP BatteryStatsImpl for this checkin schema.
CONTROLLER_CHARGE_SOURCES = {"wifi": "controller_reported", "cellular": "power_profile_modeled"}
CONTROLLER_CHARGE_FIELDS = ("controller_charge_mAh", "monitored_rail_charge_mAh")
CONTROLLER_CHARGE_NUMBER = re.compile(r"[0-9]{1,19}(?:\.[0-9]{1,19})?(?:[Ee][+-]?[0-9]{1,3})?")
MILLIAMP_MILLISECONDS_PER_MAH = 3_600_000
# Ordered as written by BatteryStats.dumpCheckinLocked. The GN row ends with two Bluetooth fields.
NETWORK_COUNTERS = (
    "cellular_rx_bytes", "cellular_tx_bytes", "wifi_rx_bytes", "wifi_tx_bytes",
    "cellular_rx_packets", "cellular_tx_packets", "wifi_rx_packets", "wifi_tx_packets",
)
MOBILE_RADIO_COUNT = "mobile_radio_active_count"
MOBILE_RADIO_COUNT_INDEX = 13
DUMP_COMMANDS = {
    "battery": "dumpsys -t 10 battery",
    # -c is the live format. Supplying a package without --charged disables history.
    "timers": "dumpsys -t 10 batterystats -c android",
    "rails": f"dumpsys -t 10 {rail_window.HAL}",
    "wakeups": "dumpsys -t 10 batterystats --wakeups",
    "kernel_suspends": "dumpsys -t 10 suspend_control_internal --kernel_suspends",
    "alarm_deliveries": "dumpsys -t 10 alarm",
}
CAPTURE_ORDER = {
    "before": ("battery", "timers", "rails", "kernel_suspends", "alarm_deliveries", "wakeups"),
    "after": ("wakeups", "kernel_suspends", "alarm_deliveries", "battery", "timers", "rails"),
}


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def capture_names(phase, rails, include_wake_details):
    return [name for name in CAPTURE_ORDER[phase]
            if (name != "rails" or rails)
            and (include_wake_details or name not in wake_details.COUNTERS)]


def read_command(phase, rails, include_wake_details=False):
    identity = (
        "cat /proc/sys/kernel/random/boot_id && pidof system_server && "
        "serial=$(getprop ro.boot.serialno) && "
        'printf "%s\\n" "${serial:-$(getprop ro.serialno)}" && '
        "getprop ro.build.fingerprint && "
        "getprop ro.system.build.fingerprint && getprop ro.build.date.utc && "
        "getprop ro.build.version.incremental"
    )
    commands = [identity]
    for name in capture_names(phase, rails, include_wake_details):
        commands.extend((
            f"printf '\\n=== {name} ===\\n'",
            "cat /proc/uptime",
            f"{DUMP_COMMANDS[name]} && rc=0 || rc=$?",
            'printf "\\n=== status=%s ===\\n" "$rc"',
            "cat /proc/uptime",
        ))
    commands.extend(("printf '\\n=== end ===\\n'", identity))
    return "set -e; " + "; ".join(commands)


def parse_identity(output):
    lines = output.strip().splitlines()
    if (
        len(lines) != 7
        or not rail_window.BOOT_ID.fullmatch(lines[0])
        or not re.fullmatch(r"[1-9][0-9]*", lines[1])
        or not re.fullmatch(r"[A-Za-z0-9._-]+", lines[2])
        or lines[2].lower() == "unknown"
        or not all(lines[3:])
    ):
        raise ValueError("Device identity, system_server PID or build properties are unavailable.")
    boot, pid, serial, *build = lines
    return {
        "boot": digest(boot),
        "process": digest(boot + ":" + pid),
        "device": digest(serial),
        "build": digest("\n".join(build)),
    }


def one_line(output, pattern, error):
    matches = re.findall(pattern, output, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(error)
    return matches[0]


def parse_battery(output):
    error = "Live battery state is missing, simulated, or indicates external power."
    if (
        "UPDATES STOPPED" in output
        or not re.search(r"^Current Battery Service state:$", output, re.MULTILINE)
    ):
        raise ValueError(error)
    for source in ("AC", "USB", "Wireless", "Dock"):
        if one_line(output, rf"^ +{source} powered: (true|false)$", error) != "false":
            raise ValueError(error)
    if int(one_line(output, r"^ +status: ([0-9]+)$", error)) not in (3, 4):
        raise ValueError(error)
    if one_line(output, r"^ +present: (true|false)$", error) != "true":
        raise ValueError(error)
    charge = re.findall(r"^ +Charge counter: ([^\n]+)$", output, re.MULTILINE)
    if charge and (len(charge) != 1 or not re.fullmatch(r"-?[0-9]{1,10}", charge[0])):
        raise ValueError("Fuel-gauge charge counter is malformed.")
    gauge = int(charge[0]) if charge else 0
    return {
        "gauge_uah": gauge if gauge > 0 else None,
        "level_pct": int(one_line(
            output, r"^ +level: ([0-9]{1,3})$", "Battery level is missing.",
        )),
        "temperature_deci_c": int(one_line(
            output, r"^ +temperature: (-?[0-9]{1,4})$", "Battery temperature is missing.",
        )),
    }


def parse_timers(output):
    fields = one_line(
        output, r"^9,0,l,bt,([^\n]*)$", "Live BatteryStats battery timer row is missing.",
    ).split(",")
    if (
        len(fields) < 8
        or any(not re.fullmatch(r"[0-9]{1,20}", field) for field in fields[:8])
        or int(fields[5]) < 1
    ):
        raise ValueError("The BatteryStats timer fields are incomplete or unrecognized.")
    starts, battery, battery_awake, elapsed, awake, epoch, off, off_awake = map(int, fields[:8])
    result = {
        "epoch": digest(f"{starts}:{epoch}"),
        **dict(zip(TIMERS, (battery, battery_awake, elapsed, awake, off, off_awake))),
    }
    misc = re.findall(r"^9,0,l,m,([^\n]*)$", output, re.MULTILINE)
    values = misc[0].split(",") if misc else ()
    if misc:
        if len(misc) != 1 or len(values) < 5 or not all(
            re.fullmatch(r"[0-9]{1,20}", values[index]) for index in (3, 4)
        ):
            raise ValueError("The BatteryStats radio or wakelock fields are invalid.")
        result["partial_wakelock_ms"] = int(values[3])
        result["mobile_radio_active_ms"] = int(values[4])
    versions = re.findall(r"^9,0,i,vers(?:,([^,\n]*)(?:,[^\n]*)?)?$", output, re.MULTILINE)
    if versions == ["36"]:  # Android 17 QPR2 CHECKIN_VERSION
        controllers = parse_controller_activity(output)
        if controllers:
            result["controller_activity"] = controllers
        radio = parse_radio_and_traffic(output, values)
        if radio:
            result["radio_and_traffic"] = radio
    return result


def parse_controller_activity(output):
    """Read BatteryStats.dumpControllerActivityLine's global v36 checkin rows."""
    controllers = {}
    for transport, tag in CONTROLLER_TAGS.items():
        rows = re.findall(rf"^9,0,l,{tag}(?:,([^\n]*))?$", output, re.MULTILINE)
        if not rows:
            continue
        fields = rows[0].split(",")
        time_fields = fields[:2] + fields[4:]
        charge_fields = fields[2:4]
        error = f"The BatteryStats {transport} controller row is invalid."
        if (
            len(rows) != 1
            or len(fields) < 5
            or not all(re.fullmatch(r"[0-9]{1,19}", value) for value in time_fields)
            or not all(CONTROLLER_CHARGE_NUMBER.fullmatch(value) for value in charge_fields)
        ):
            raise ValueError(error)
        idle, rx, *tx = map(int, time_fields)
        counters = {
            "idle_ms": idle, "rx_ms": rx, "tx_level_ms": tx,
            **dict(zip(CONTROLLER_CHARGE_FIELDS, map(float, charge_fields))),
        }
        if not controller_counters_valid(counters):
            raise ValueError(error)
        controllers[transport] = counters
    return controllers


def parse_radio_and_traffic(output, misc):
    counters = {}
    if len(misc) > MOBILE_RADIO_COUNT_INDEX:
        value = misc[MOBILE_RADIO_COUNT_INDEX]
        if not re.fullmatch(r"[0-9]{1,10}", value) or int(value) >= 2**31:
            raise ValueError("The BatteryStats mobile radio active count is invalid.")
        counters[MOBILE_RADIO_COUNT] = int(value)
    rows = re.findall(r"^9,0,l,gn(?:,([^\n]*))?$", output, re.MULTILINE)
    if rows:
        fields = rows[0].split(",")
        if len(rows) != 1 or len(fields) != 10 or any(
            not re.fullmatch(r"[0-9]{1,19}", value) or not is_uint(int(value))
            for value in fields
        ):
            raise ValueError("The BatteryStats global network row is invalid.")
        counters.update(zip(NETWORK_COUNTERS, map(int, fields)))
    return counters


def parse_attribution(value):
    if value == "N/A":
        return {}
    subsystems = {}
    for field in re.split(r"(?<=\]), ", value):
        match = ATTRIBUTION.fullmatch(field)
        if not match or match[1] not in SUBSYSTEMS or match[1] in subsystems:
            raise ValueError("Unexpected CPU wakeup attribution format.")
        subsystems[match[1]] = bool(match[2].strip())
    return subsystems


def parse_wakeups(output, end_cs):
    error = "CPU wakeup history is missing, incomplete, or has an unsupported format."
    if not output.startswith("CPU wakeup stats:\n"):
        raise ValueError(error)
    durations = {}
    for name in ("wakeup_stats_retention_ms", "wakeup_matching_window_ms"):
        value = one_line(output, rf"^ +{name}=([^\n]+)$", error)
        match = DURATION.fullmatch(value.removeprefix("+"))
        if not match and value != "0":
            raise ValueError(error)
        durations[name] = 0 if not match else sum(
            int(field or 0) * scale
            for field, scale in zip(match.groups(), (86400000, 3600000, 60000, 1000, 1))
        )
    marker = "\n  Wakeup events:\n"
    if output.count(marker) != 1:
        raise ValueError(error)
    section, marker, footer = output.split(marker, 1)[1].partition("  Attribution stats:\n")
    if not marker:
        raise ValueError(error)
    lines = section.splitlines()
    count = int(one_line(footer, r"^ +Total: ([0-9]+)$", error))
    if len(lines) != 3 * count or durations["wakeup_stats_retention_ms"] <= 0:
        raise ValueError(error)
    events = {}
    last = end_cs * 10 + 9  # the uptime clock is truncated to centiseconds
    for index in range(0, len(lines), 3):
        offset, event, annotation = (line.strip() for line in lines[index:index + 3])
        match = EVENT.fullmatch(event)
        if (
            not re.fullmatch(r"(?:0|[+-](?:\d+[dhms])*\d+ms|--):", offset)
            or not match
            or not annotation.startswith("Attribution:")
        ):
            raise ValueError(error)
        elapsed, awake = int(match[2]), int(match[3])
        if elapsed > last or awake > elapsed or str(elapsed) in events:
            raise ValueError(error)
        events[str(elapsed)] = parse_attribution(annotation.partition(":")[2].strip())
        last = elapsed
    return {
        "retention_ms": durations["wakeup_stats_retention_ms"],
        "matching_ms": durations["wakeup_matching_window_ms"],
        "events": events,
    }


def parse_capture(output, phase, rails, include_wake_details=False):
    delimiters = "|".join((*DUMP_COMMANDS, "end"))
    sections = re.split(rf"\n=== ({delimiters}) ===\n", output)
    expected = capture_names(phase, rails, include_wake_details) + ["end"]
    if sections[1::2] != expected:
        raise ValueError("ADB returned an incomplete capture.")
    identity = parse_identity(sections[0])
    if identity != parse_identity(sections[-1]):
        raise ValueError("Device, boot, build, or system_server changed during capture.")

    readings = {}
    previous_end = 0
    for name, block in zip(sections[1:-2:2], sections[2:-1:2]):
        lines = block.splitlines()
        if len(lines) < 3:
            raise ValueError("ADB returned an incomplete capture.")
        status = re.fullmatch(r"=== status=([0-9]+) ===", lines[-2])
        start = rail_window.uptime_centiseconds(lines[0])
        end = rail_window.uptime_centiseconds(lines[-1])
        if not status or not previous_end <= start <= end:
            raise ValueError("Capture status or timing brackets are invalid.")
        previous_end = end
        raw = "\n".join(lines[1:-2]).strip()
        if status[1] != "0" or re.search(r"^\*\*\* SERVICE .+ DUMP TIMEOUT ", raw, re.MULTILINE):
            hint = " See --no-rails." if name == "rails" else ""
            raise ValueError(f"The {name} dump did not complete.{hint}")
        if name == "rails":
            data = rail_window.parse_meter(raw)
        elif name == "battery":
            data = parse_battery(raw)
        elif name == "timers":
            data = parse_timers(raw)
        elif name == "wakeups":
            data = parse_wakeups(raw, end)
        else:
            data = wake_details.PARSERS[name](raw)
        readings[name] = {"bracket_cs": [start, end], "data": data}
    return {"version": 1, "phase": phase, "identity": identity, "readings": readings}


def capture(phase, rails, serial, include_wake_details=False):
    try:
        result = subprocess.run(
            ["adb", *(["-s", serial] if serial else []), "shell",
             read_command(phase, rails, include_wake_details)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=70 if include_wake_details else 50,
        )
    except FileNotFoundError:
        raise ValueError("adb was not found. Add Android SDK Platform Tools to PATH.") from None
    except subprocess.TimeoutExpired:
        raise ValueError("ADB timed out. Check the device connection and retry.") from None
    if result.returncode:
        raise ValueError("The ADB session did not complete. Verify the authorized device connection.")
    return parse_capture(result.stdout, phase, rails, include_wake_details)


def is_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)


def controller_counters_valid(counters):
    return (
        isinstance(counters, dict)
        and counters.keys() == {"idle_ms", "rx_ms", "tx_level_ms", *CONTROLLER_CHARGE_FIELDS}
        and is_uint(counters["idle_ms"])
        and is_uint(counters["rx_ms"])
        and isinstance(counters["tx_level_ms"], list)
        and bool(counters["tx_level_ms"])
        and all(map(is_uint, counters["tx_level_ms"]))
        and all(
            type(counters[key]) in (float, int)
            and 0 <= counters[key] <= (2**63 - 1) / MILLIAMP_MILLISECONDS_PER_MAH
            for key in CONTROLLER_CHARGE_FIELDS
        )
    )


def load_snapshot(path):
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        phase, identity, readings = (snapshot[key] for key in ("phase", "identity", "readings"))
        with_details = not readings.keys().isdisjoint(wake_details.COUNTERS)
        expected = capture_names(phase, "rails" in readings, with_details)
        if (
            type(snapshot["version"]) is not int
            or snapshot["version"] != 1
            or identity.keys() != {"boot", "process", "device", "build"}
            or not all(map(is_digest, identity.values()))
            or readings.keys() != set(expected)
        ):
            raise ValueError
        previous_end = 0
        for name in expected:
            start, end = readings[name]["bracket_cs"]
            if not is_uint(start) or not is_uint(end) or not previous_end <= start <= end:
                raise ValueError
            previous_end = end
        battery = readings["battery"]["data"]
        gauge = battery["gauge_uah"]
        if (
            (gauge is not None and (not is_uint(gauge) or not gauge))
            or not is_uint(battery["level_pct"])
            or battery["level_pct"] > 100
            or type(battery["temperature_deci_c"]) is not int
        ):
            raise ValueError
        timers = readings["timers"]["data"]
        if (
            not is_digest(timers["epoch"])
            or not set(TIMERS) <= timers.keys()
            or not all(
                is_uint(value) for key, value in timers.items()
                if key not in ("epoch", "controller_activity", "radio_and_traffic")
            )
        ):
            raise ValueError
        controllers = timers.get("controller_activity", {})
        if (
            not isinstance(controllers, dict)
            or not controllers.keys() <= CONTROLLER_TAGS.keys()
            or not all(map(controller_counters_valid, controllers.values()))
        ):
            raise ValueError
        radio = timers.get("radio_and_traffic", {})
        if (
            not isinstance(radio, dict)
            or radio.keys() - {MOBILE_RADIO_COUNT} not in (set(), set(NETWORK_COUNTERS))
            or not all(map(is_uint, radio.values()))
            or radio.get(MOBILE_RADIO_COUNT, 0) >= 2**31
        ):
            raise ValueError
        wakeups = readings["wakeups"]["data"]
        if (
            not is_uint(wakeups["retention_ms"])
            or not wakeups["retention_ms"]
            or not is_uint(wakeups["matching_ms"])
        ):
            raise ValueError
        for ts, attrs in wakeups["events"].items():
            if (
                not re.fullmatch(r"0|[1-9][0-9]{0,18}", ts)
                or int(ts) > readings["wakeups"]["bracket_cs"][1] * 10 + 9
                or not attrs.keys() <= SUBSYSTEMS
                or any(type(value) is not bool for value in attrs.values())
            ):
                raise ValueError
        if "rails" in readings:
            rails = readings["rails"]["data"]
            if not rails or any(
                not re.fullmatch(rail_window.LABEL, name) or name != name.strip()
                or not is_uint(value) for name, value in rails.items()
            ):
                raise ValueError
        if with_details:
            for name, counter_names in wake_details.COUNTERS.items():
                values = readings[name]["data"]
                if values.keys() != set(counter_names) or not all(map(is_uint, values.values())):
                    raise ValueError
            if not wake_details.alarm_counts_consistent(readings["alarm_deliveries"]["data"]):
                raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError(f"Invalid idle snapshot: {path}") from None
    return snapshot


def duration_bounds(first, last):
    return (
        last["bracket_cs"][0] * 10 - first["bracket_cs"][1] * 10 - 9,
        last["bracket_cs"][1] * 10 - first["bracket_cs"][0] * 10 + 9,
    )


def timed_interval(first, last):
    minimum, maximum = duration_bounds(first, last)
    return {"seconds": (minimum + maximum) / 2000,
            "timing_plus_minus_s": (maximum - minimum) / 2000}


def timer_report(first, last):
    start, end = first["data"], last["data"]
    if start["epoch"] != end["epoch"]:
        raise ValueError("The BatteryStats accounting period changed during the window.")
    delta = {key: end[key] - start[key] for key in TIMERS}
    elapsed = delta["realtime_ms"]
    low_ms, high_ms = duration_bounds(first, last)
    if any(value < 0 for value in delta.values()) or not low_ms - 1 <= elapsed <= high_ms + 1:
        raise ValueError("BatteryStats timers decreased or disagree with elapsed time.")
    awake = delta["screen_off_awake_ms"]
    off = delta["screen_off_ms"]
    if (
        not off
        or abs(elapsed - delta["battery_ms"]) > 2
        or abs(delta["battery_ms"] - off) > 2
        or abs(delta["awake_ms"] - delta["battery_awake_ms"]) > 2
        or abs(delta["battery_awake_ms"] - awake) > 2
        or awake > off
    ):
        raise ValueError("BatteryStats indicates the device was plugged in or the screen was on.")
    report = {
        "window_s": elapsed / 1000,
        "screen_off_s": off / 1000,
        "screen_off_awake_s": awake / 1000,
        "screen_off_suspend_s": (off - awake) / 1000,
        "screen_off_awake_pct": 100 * awake / off,
    }
    for metric in ("partial_wakelock_ms", "mobile_radio_active_ms"):
        if (metric in start) != (metric in end):
            raise ValueError("BatteryStats radio or wakelock availability changed during the window.")
        if metric in start:
            difference = end[metric] - start[metric]
            if difference < 0:
                raise ValueError("A BatteryStats radio or wakelock counter decreased.")
            report[metric.removesuffix("_ms") + "_s"] = difference / 1000
    return report


def controller_activity_report(first, last):
    start = first["data"].get("controller_activity", {})
    end = last["data"].get("controller_activity", {})
    report = {}
    for transport in CONTROLLER_TAGS:
        if transport not in start or transport not in end:
            if transport in start or transport in end:
                # BatteryStats can omit a row with no data, so a missing endpoint has no delta.
                report[transport] = None
            continue
        before, after = start[transport], end[transport]
        if len(before["tx_level_ms"]) != len(after["tx_level_ms"]):
            raise ValueError(f"The BatteryStats {transport} controller TX levels changed.")
        tx = [new - old for old, new in zip(before["tx_level_ms"], after["tx_level_ms"])]
        deltas = {
            key: after[key] - before[key]
            for key in ("idle_ms", "rx_ms", *CONTROLLER_CHARGE_FIELDS)
        }
        if min((*deltas.values(), *tx)) < 0:
            raise ValueError(f"A BatteryStats {transport} controller counter decreased.")
        for charge in CONTROLLER_CHARGE_FIELDS:
            if before[charge] == after[charge] == 0:
                deltas[charge] = None
        report[transport] = {
            **deltas, "tx_ms": sum(tx), "tx_level_ms": tx,
            "controller_charge_source": CONTROLLER_CHARGE_SOURCES[transport],
        }
    return report


def radio_and_traffic_report(start, end, seconds, completed):
    before = start.get("radio_and_traffic", {})
    after = end.get("radio_and_traffic", {})
    if not before and not after:
        return {}
    counts = {
        name: after[name] - before[name] if name in before and name in after else None
        for name in (MOBILE_RADIO_COUNT, *NETWORK_COUNTERS)
        if name in before or name in after
    }
    available = {name: count for name, count in counts.items() if count is not None}
    if any(count < 0 for count in available.values()):
        raise ValueError("A BatteryStats mobile radio count or network counter decreased.")
    report = {
        "counts": counts,
        "per_hour": {name: count * 3600 / seconds for name, count in available.items()},
    }
    if completed:
        report["per_completed_job"] = {name: count / completed for name, count in available.items()}
    return report


def wakeup_report(first, last):
    start, end = first["data"], last["data"]
    settings = ("retention_ms", "matching_ms")
    if any(start[key] != end[key] for key in settings):
        raise ValueError("CPU wakeup retention or matching settings changed during the window.")
    # Exclude bracket edges and allow activity after each wakeup to be matched.
    guard_ms = max(1000, end["matching_ms"] + 10)
    begin = first["bracket_cs"][1] * 10 + 9
    finish = last["bracket_cs"][0] * 10 - guard_ms
    duration_ms = finish - begin
    if duration_ms <= 0:
        raise ValueError("The CPU wakeup window is too short for its attribution settings.")
    oldest_retained = last["bracket_cs"][1] * 10 + 9 - end["retention_ms"]
    if begin <= oldest_retained:
        raise ValueError("The CPU wakeup window exceeds the conservative retention bound.")
    if any(
        int(ts) > oldest_retained and ts not in end["events"] for ts in start["events"]
    ):
        raise ValueError("Previously recorded CPU wakeups disappeared within the retention bound.")
    events = [attrs for ts, attrs in end["events"].items() if begin < int(ts) < finish]
    counts = {
        name: {"responsible": sum(name in event for event in events),
               "matched_activity": sum(event.get(name, False) for event in events)}
        for name in sorted(SUBSYSTEMS)
    }
    return {
        "window_s": duration_ms / 1000,
        "end_guard_s": guard_ms / 1000,
        "supported_events": len(events),
        "events_without_subsystem": sum(not event for event in events),
        "supported_events_per_hour": len(events) * 3600000 / duration_ms,
        "by_subsystem": counts,
    }


def wake_details_report(first, last):
    report = {}
    for source, names in wake_details.COUNTERS.items():
        start, end = first[source], last[source]
        timing = timed_interval(start, end)
        counts = {name: end["data"][name] - start["data"][name] for name in names}
        if any(count < 0 for count in counts.values()) or (
            source == "alarm_deliveries" and not wake_details.alarm_counts_consistent(counts)
        ):
            raise ValueError(f"A {source} counter decreased during the window.")
        report[source] = {
            **timing,
            "counts": counts,
            "per_hour": {name: count * 3600 / timing["seconds"] for name, count in counts.items()},
        }
    return report


def compare(before, after, completed=None):
    identity = before["identity"]
    if before["phase"] != "before" or after["phase"] != "after":
        raise ValueError("Expected a before snapshot followed by an after snapshot.")
    if identity != after["identity"]:
        raise ValueError("The device, boot, build, or system_server differs between snapshots.")
    first, last = before["readings"], after["readings"]
    if first.keys() != last.keys():
        raise ValueError("Capture sources changed between snapshots.")
    if max(row["bracket_cs"][1] for row in first.values()) >= min(
        row["bracket_cs"][0] for row in last.values()
    ):
        raise ValueError("Capture windows overlap or are in reverse order.")

    timers = timer_report(first["timers"], last["timers"])
    wakeups = wakeup_report(first["wakeups"], last["wakeups"])
    start_battery, end_battery = first["battery"]["data"], last["battery"]["data"]
    if end_battery["level_pct"] > start_battery["level_pct"]:
        raise ValueError("Battery level increased during the window.")
    gauge_start, gauge_end = start_battery["gauge_uah"], end_battery["gauge_uah"]
    if (gauge_start is None) != (gauge_end is None):
        raise ValueError("Fuel-gauge charge availability changed during the window.")
    charge = None
    if gauge_start is not None:
        timing = timed_interval(first["battery"], last["battery"])
        mah_used = (gauge_start - gauge_end) / 1000
        if mah_used < 0:
            raise ValueError("Fuel-gauge charge increased during the window.")
        charge = {
            **timing, "used_mAh": mah_used, "mean_mA": mah_used * 3600 / timing["seconds"],
        }
    rails = None
    if "rails" in first:
        timing = timed_interval(first["rails"], last["rails"])
        deltas = rail_window.rail_deltas(first["rails"]["data"], last["rails"]["data"])
        rails = {
            **timing,
            "channels": {name: {"delta_mJ": value / 100,
                                "mean_mW": value / (100 * timing["seconds"])}
                         for name, value in sorted(deltas.items())},
        }
    if completed:
        wakeups["supported_events_per_completed_job"] = wakeups["supported_events"] / completed
        if charge:
            charge["mAh_per_completed_job"] = charge["used_mAh"] / completed
        if rails:
            for channel in rails["channels"].values():
                channel["mJ_per_completed_job"] = channel["delta_mJ"] / completed
    result = {
        "completed_jobs": completed,
        "battery_endpoints": {
            "level_pct": [start_battery["level_pct"], end_battery["level_pct"]],
            "temperature_c": [start_battery["temperature_deci_c"] / 10,
                              end_battery["temperature_deci_c"] / 10],
        },
        "timers": timers,
        "wakeups": wakeups,
        "charge": charge,
        "rails": rails,
    }
    if "kernel_suspends" in first:
        result["wake_details"] = wake_details_report(first, last)
    controllers = controller_activity_report(first["timers"], last["timers"])
    if controllers:
        result["controller_activity"] = controllers
    radio = radio_and_traffic_report(
        first["timers"]["data"], last["timers"]["data"], timers["window_s"], completed,
    )
    if radio:
        result["radio_and_traffic"] = radio
    return result


def study_metrics(report):
    timers, wakeups = report["timers"], report["wakeups"]
    metrics = {
        "screen_off_awake_pct": timers["screen_off_awake_pct"],
        "supported_wakeups_per_hour": wakeups["supported_events_per_hour"],
    }
    for metric in ("partial_wakelock_s", "mobile_radio_active_s"):
        if metric in timers:
            metrics[metric + "_per_hour"] = timers[metric] * 3600 / timers["window_s"]
    if report["completed_jobs"]:
        metrics["supported_wakeups_per_completed_job"] = wakeups["supported_events_per_completed_job"]
    for subsystem, counts in wakeups["by_subsystem"].items():
        for key, count in counts.items():
            metrics[f"{subsystem}/{key}_per_hour"] = count * 3600 / wakeups["window_s"]
    for source, data in report.get("wake_details", {}).items():
        for name, count in data["counts"].items():
            metrics[f"wake_details/{source}/{name}"] = count
            metrics[f"wake_details/{source}/{name}_per_hour"] = data["per_hour"][name]
    for transport, counters in report.get("controller_activity", {}).items():
        if counters is not None:
            for name in ("idle_ms", "rx_ms", "tx_ms", *CONTROLLER_CHARGE_FIELDS):
                value = counters[name]
                if value is not None:
                    metrics[f"controller_activity/{transport}/{name}_per_hour"] = (
                        value * 3600 / timers["window_s"]
                    )
    radio = report.get("radio_and_traffic", {})
    for normalization in ("per_hour", "per_completed_job"):
        for name, value in radio.get(normalization, {}).items():
            metrics[f"radio_and_traffic/{name}_{normalization}"] = value
    if report["charge"]:
        for key in ("mean_mA", "mAh_per_completed_job"):
            if key in report["charge"]:
                metrics[key] = report["charge"][key]
    if report["rails"]:
        for name, channel in report["rails"]["channels"].items():
            for key in ("mean_mW", "mJ_per_completed_job"):
                if key in channel:
                    metrics[f"{name}/{key}"] = channel[key]
    if "field_run" in report:
        for key in (
            "median_completion_latency_ms", "p95_completion_latency_ms",
            "max_completion_latency_ms", "jobs_exceeding_latency_budget",
        ):
            if key in report["field_run"]:
                metrics[key] = report["field_run"][key]
    return metrics


def summarize(values):
    return {"median": median(values), "min": min(values), "max": max(values)}


def study(path):
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
        target, offered, blocks = (plan[key] for key in ("target_seconds", "offered_jobs", "blocks"))
        if not is_uint(target) or not target or not is_uint(offered) or not isinstance(blocks, list):
            raise ValueError
        if not blocks:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("Invalid study manifest.") from None
    field = None
    if "field_protocol" in plan:
        field = field_study.FieldRuns(field_study.validate_plan(plan), target, offered)

    identities = {}
    used_intervals = {}
    sample_keys = None
    matched_completions = None
    all_reports = []
    for index, block in enumerate(blocks, 1):
        reports = {}
        try:
            if not field and block.keys() != set(BUILDS):
                raise ValueError("A block needs exactly upstream, prior_fork and candidate.")
            for build in (block["order"] if field else BUILDS):
                spec = block[build]
                before = load_snapshot(path.parent / spec["before"])
                after = load_snapshot(path.parent / spec["after"])
                field_run = None
                if field:
                    field_run = field.check(path.parent / spec["workload"], before, after)
                completed = field_run["completed_jobs"] if field_run else spec["completed_jobs"]
                if not is_uint(completed) or completed > offered:
                    raise ValueError("Completed jobs must be between zero and the offered job count.")
                if matched_completions is None:
                    matched_completions = completed
                if completed != matched_completions:
                    raise ValueError("All study windows need the same number of completed jobs.")
                report = compare(before, after, completed)
                if field_run:
                    report["field_run"] = field_run
                identity = before["identity"]
                key = (identity["device"], identity["build"])
                if identities.setdefault(build, key) != key:
                    raise ValueError("A study arm changed devices or builds.")
                timing = report["timers"]["window_s"]
                if abs(timing - target) > max(2, target * 0.02):
                    raise ValueError("A window fell outside the study duration tolerance.")
                start = min(row["bracket_cs"][0] for row in before["readings"].values())
                finish = max(row["bracket_cs"][1] for row in after["readings"].values())
                intervals = used_intervals.setdefault(identity["boot"], [])
                if any(start <= end and finish >= begin for begin, end in intervals):
                    raise ValueError("Study windows overlap or reuse a capture from the same boot.")
                intervals.append((start, finish))
                reports[build] = report

            for endpoint, tolerance in (("level_pct", 5), ("temperature_c", 2)):
                values = [report["battery_endpoints"][endpoint][0] for report in reports.values()]
                if round(max(values) - min(values), 1) > tolerance:
                    raise ValueError("Starting battery levels or temperatures differ across the block.")
            for report in reports.values():
                channels = report["rails"]["channels"] if report["rails"] else {}
                keys = (
                    report["charge"] is not None, frozenset(channels), frozenset(report["timers"]),
                    frozenset(report.get("wake_details", {})),
                )
                if sample_keys is None:
                    sample_keys = keys
                if sample_keys != keys:
                    raise ValueError("Measurement sources or exposed rail labels differ across runs.")
            if field:
                field.check_block(reports)
                for report in reports.values():
                    field_study.hide_unresolved_energy(report)
        except (AttributeError, KeyError, TypeError):
            raise ValueError(f"Block {index} has invalid run fields.") from None
        except ValueError as exc:
            raise ValueError(f"Block {index}. {exc}") from None
        all_reports.append(reports)

    if len({device for device, build in identities.values()}) != 1:
        raise ValueError("The three builds must be tested on the same phone.")
    if len({build for device, build in identities.values()}) != len(BUILDS):
        raise ValueError("The three builds must expose distinct build identities.")

    metrics = {build: [study_metrics(block[build]) for block in all_reports] for build in BUILDS}
    common_keys = set.intersection(*(set(sample) for samples in metrics.values() for sample in samples))
    result = {
        "target_seconds": target, "offered_jobs_per_window": offered,
        "blocks": all_reports,
        "per_build": {
            build: {key: summarize([sample[key] for sample in metrics[build]])
                    for key in sorted(common_keys)}
            for build in BUILDS
        },
        "candidate_minus_control_paired": {
            control: {
                key: summarize([candidate[key] - baseline[key] for candidate, baseline in
                                zip(metrics["candidate"], metrics[control])])
                for key in sorted(common_keys)
            }
            for control in ("upstream", "prior_fork")
        },
    }
    if field:
        primary = field.protocol["primary_metric"]
        if primary not in common_keys:
            raise ValueError(f"Primary metric {primary!r} is unavailable in one or more field runs.")
        result["field_protocol"] = field.protocol
        result["scheduled_orders"] = [block["order"] for block in blocks]
        result["primary_uncertainty"] = field_study.uncertainty(metrics, primary)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-s", "--serial", help="ADB transport to select before the subcommand")
    actions = parser.add_subparsers(dest="action", required=True)
    snapshot = actions.add_parser("snapshot", help="Capture a read-only endpoint to a new local file")
    snapshot.add_argument("phase", choices=CAPTURE_ORDER)
    snapshot.add_argument("path", type=Path)
    snapshot.add_argument("--no-rails", action="store_true", help="Skip the optional live HAL read")
    snapshot.add_argument("--wake-details", action="store_true",
                          help="Include kernel suspend and selected alarm delivery counts")
    snapshot.add_argument("--field", action="store_true", help="Record host times for field study order")
    comparison = actions.add_parser("compare", help="Report window deltas and rates in JSON")
    comparison.add_argument("before", type=Path)
    comparison.add_argument("after", type=Path)
    comparison.add_argument("--completed", type=int, help="Successful workload jobs in the window")
    matched = actions.add_parser("study", help="Compare repeated blocks of all three builds")
    matched.add_argument("manifest", type=Path)
    planner = actions.add_parser("plan-field", help="Write a counterbalanced field study manifest")
    planner.add_argument("manifest", type=Path)
    planner.add_argument("--target-seconds", type=int, required=True)
    planner.add_argument("--offered-jobs", type=int, required=True)
    planner.add_argument("--cycles", type=int, default=2, help="Number of six-block cycles")
    planner.add_argument("--seed", type=int, required=True)
    planner.add_argument("--workload-sha256", required=True)
    planner.add_argument("--primary-metric", required=True)
    planner.add_argument("--latency-budget-ms", type=int)
    args = parser.parse_args()
    try:
        if args.action == "snapshot":
            started = time.time_ns() if args.field else None
            result = capture(args.phase, not args.no_rails, args.serial, args.wake_details)
            if args.field:
                result["host_unix_ns"] = [started, time.time_ns()]
            with args.path.open("x", encoding="utf-8") as file:
                json.dump(result, file, indent=2, sort_keys=True)
                file.write("\n")
            print(f"Saved idle {args.phase} snapshot to {args.path}.")
            return 0
        if args.action == "plan-field":
            plan = field_study.make_plan(
                args.target_seconds, args.offered_jobs, args.cycles, args.seed,
                args.workload_sha256, args.primary_metric, args.latency_budget_ms,
            )
            with args.manifest.open("x", encoding="utf-8") as file:
                json.dump(plan, file, indent=2)
                file.write("\n")
            print(f"Saved field plan with {len(plan['blocks'])} blocks to {args.manifest}.")
            return 0
        if args.action == "compare":
            if args.completed is not None and not is_uint(args.completed):
                raise ValueError("Completed jobs must be a nonnegative integer.")
            result = compare(load_snapshot(args.before), load_snapshot(args.after), args.completed)
        else:
            result = study(args.manifest)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
