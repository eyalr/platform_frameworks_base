#!/usr/bin/env python3
"""Compare allowlisted Android alarm delivery counters locally."""

import argparse
import importlib.util
from pathlib import Path
import re
import sys

ALARM_TAGS = {
    "com.android.server.audio.action.CHECK_MUSIC_ACTIVE": ("audio_music_active", "android"),
    "com.android.server.notification.TimeToLiveHelper": ("notification_ttl", "android"),
    "android.appwidget.action.APPWIDGET_UPDATE": ("widget_update", "android"),
    "doze_time_tick": ("doze_time_tick", "com.android.systemui"),
    "DeviceIdleController.deep": ("device_idle_deep", "android"),
    "DeviceIdleController.light": ("device_idle_light", "android"),
    "DeviceIdleController.motion_registration": ("device_idle_motion_registration", "android"),
    "DeviceIdleController.motion": ("device_idle_motion", "android"),
    "DeviceIdleController.sensing": ("device_idle_sensing", "android"),
    "AnyMotionDetector": ("any_motion_resume", "android"),
}
ELAPSED = re.compile(r"^  nowRTC=[^\n]* nowELAPSED=([0-9]{1,19})$", re.MULTILINE)
SYSTEMUI_UID = re.compile(r"1000|u[0-9]{1,5}(?:a|s)[0-9]{1,5}")


class AmbiguousSystemUiError(ValueError):
    pass


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Invalid arguments. Use --help for usage.\n")


def load_parser(framework):
    path = framework / "tools/battery-audit/energy/wake_details.py"
    spec = importlib.util.spec_from_file_location("branch_wake_details", path)
    parser = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(parser)
    finally:
        sys.dont_write_bytecode = previous
    return parser


def read_snapshot(data, parser):
    # Reject partial dumps and inconsistent counters through the branch parser.
    parser.parse_alarm_deliveries(data)
    start, end = parser.ALARM_STATS.finditer(data)
    elapsed = ELAPSED.findall(data[:start.start()])
    if len(elapsed) != 1:
        raise ValueError

    selected = {}
    systemui_uids = set()
    rows = data[start.end():end.start()].strip("\n").splitlines()
    package, uid = None, None
    for index, row in enumerate(rows):
        package_match = parser.ALARM_PACKAGE.fullmatch(row)
        if package_match:
            uid, package = package_match.group(1, 2)
            if package == "com.android.systemui" and SYSTEMUI_UID.fullmatch(uid):
                systemui_uids.add(uid)
            continue
        tag_match = parser.ALARM_TAG.fullmatch(row)
        if tag_match is None or tag_match[2] not in ALARM_TAGS:
            continue
        label, allowed_package = ALARM_TAGS[tag_match[2]]
        uid_allowed = uid == "1000" if allowed_package == "android" else uid in systemui_uids
        if package == allowed_package and uid_allowed:
            counts = parser.ALARM_COUNTS.fullmatch(rows[index - 1])
            selected[label, tag_match[1], uid] = tuple(map(int, counts.groups()))
    return int(elapsed[0]), selected, systemui_uids


def compare(before, after, systemui_uid):
    before_time, before_counts, before_uids = before
    after_time, after_counts, after_uids = after
    if systemui_uid is None:
        uids = before_uids | after_uids
        if len(uids) > 1:
            raise AmbiguousSystemUiError
        systemui_uid = next(iter(uids), None)

    before_counts = {key: counts for key, counts in before_counts.items()
                     if key[0] != "doze_time_tick" or key[2] == systemui_uid}
    after_counts = {key: counts for key, counts in after_counts.items()
                    if key[0] != "doze_time_tick" or key[2] == systemui_uid}
    if after_time <= before_time or before_counts.keys() - after_counts.keys():
        raise ValueError

    result = []
    for label, package in ALARM_TAGS.values():
        uid = systemui_uid if package == "com.android.systemui" else "1000"
        wakes = deliveries = 0
        present = False
        for kind in ("alarm", "walarm"):
            key = (label, kind, uid)
            if key not in after_counts:
                continue
            present = True
            previous_wakes, previous_total = before_counts.get(key, (0, 0))
            current_wakes, current_total = after_counts[key]
            wake_delta = current_wakes - previous_wakes
            total_delta = current_total - previous_total
            if not 0 <= wake_delta <= total_delta:
                raise ValueError
            wakes += wake_delta
            deliveries += total_delta
        result.append((label, "observed", deliveries, wakes) if present else
                      (label, "absent", "-", "-"))
    return result


def main():
    cli = PrivateArgumentParser(
        description=__doc__,
        prog="alarm_tag_delta.py",
    )
    cli.add_argument("--framework", type=Path, required=True, help="path to the branch checkout")
    cli.add_argument("--systemui-uid",
                     help="override automatic UID selection for com.android.systemui")
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    options = cli.parse_args()
    if options.systemui_uid is not None and not SYSTEMUI_UID.fullmatch(options.systemui_uid):
        cli.error(None)
    try:
        parser = load_parser(options.framework)
    except (ImportError, OSError, SyntaxError, AttributeError, TypeError, ValueError):
        cli.exit(1, "Could not load the branch alarm parser.\n")
    try:
        before = read_snapshot(options.before.read_text(encoding="utf-8"), parser)
        after = read_snapshot(options.after.read_text(encoding="utf-8"), parser)
        result = compare(before, after, options.systemui_uid)
    except AmbiguousSystemUiError:
        cli.exit(1, "SystemUI UID is ambiguous. Verify it locally and use --systemui-uid.\n")
    except (OSError, ValueError, AttributeError, TypeError):
        cli.exit(1, "Unusable alarm snapshots. Check format, order, boot, and counter resets.\n")

    print("tag\tstatus\tdeliveries\twakeup_deliveries")
    for row in result:
        print(*row, sep="\t")


if __name__ == "__main__":
    main()
