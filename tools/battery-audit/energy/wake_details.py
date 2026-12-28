"""Read cumulative kernel suspend and selected framework alarm delivery counts."""

import re


ALARM_TAGS = {"JS idleness": "js_idleness", "GnssLocationProvider": "gnss_location_provider"}
COUNTERS = {
    "kernel_suspends": ("successes", "failures"),
    "alarm_deliveries": tuple(f"{name}_{kind}" for name in ALARM_TAGS.values()
                              for kind in ("deliveries", "wakeup_deliveries")),
}

KERNEL_FAILURE_COUNTERS = (
    "failed_freeze", "failed_prepare", "failed_suspend", "failed_suspend_late",
    "failed_suspend_noirq", "failed_resume", "failed_resume_early", "failed_resume_noirq",
)
KERNEL_HW_COUNTERS = ("last_hw_sleep", "total_hw_sleep", "max_hw_sleep")
KERNEL_STATS = re.compile(
    r"----- Suspend Stats -----\n"
    r"success: ([0-9]{1,10})\nfail: ([0-9]{1,10})\n"
    + "".join(rf"{name}: [0-9]{{1,10}}\n" for name in KERNEL_FAILURE_COUNTERS)
    + "(?:" + "".join(rf"{name}: [0-9]{{1,20}}\n" for name in KERNEL_HW_COUNTERS) + ")?"
    r"\nLast Failures:\n[ \t]+last_failed_dev:[^\n]*\n"
    r"[ \t]+last_failed_errno: -?[0-9]{1,10}\n[ \t]+last_failed_step:[^\n]*\n----------"
)

DURATION = r"(?:0|--|[+-](?:[0-9]+[dhms])*[0-9]+ms)"
ACTIVE = r"(?:\*ACTIVE\* )?"
ALARM_PACKAGE = re.compile(
    rf"  {ACTIVE}([0-9]+|u[0-9]+(?:a|ai|i|s)[0-9]+):([^:\s]+)"
    rf" {DURATION} running, ([0-9]{{1,10}}) wakeups:"
)
ALARM_COUNTS = re.compile(
    rf"    {ACTIVE}{DURATION} ([0-9]{{1,10}}) wakes ([0-9]{{1,10}}) alarms, last {DURATION}:"
)
# PendingIntent#getTag can return null when no request Intent exists.
ALARM_TAG = re.compile(r"      (?:\*(alarm|walarm)\*:(.*)|null)")
ALARM_STATS = re.compile(r"^  (?:Alarm Stats|Alarm manager stats):$", re.MULTILINE)


def parse_kernel_suspends(output):
    match = KERNEL_STATS.fullmatch(output.strip())
    if match is None:
        raise ValueError("Kernel suspend stats are missing, incomplete, or unsupported.")
    return dict(zip(COUNTERS["kernel_suspends"], map(int, match.groups())))


def parse_alarm_deliveries(output):
    error = "Alarm Stats are missing, incomplete, or unsupported."
    markers = list(ALARM_STATS.finditer(output))
    if (
        not output.startswith("Current Alarm Manager state:\n")
        or [match[0] for match in markers] != ["  Alarm Stats:", "  Alarm manager stats:"]
    ):
        raise ValueError(error)
    rows = output[markers[0].end():markers[1].start()].strip("\n").splitlines()
    result = dict.fromkeys(COUNTERS["alarm_deliveries"], 0)
    seen_packages = set()
    index = 0
    while index < len(rows):
        package = ALARM_PACKAGE.fullmatch(rows[index])
        if package is None or package.group(1, 2) in seen_packages:
            raise ValueError(error)
        seen_packages.add(package.group(1, 2))
        index += 1
        seen_tags = set()
        package_wakes = 0
        while index < len(rows) and rows[index].startswith("    "):
            counts = ALARM_COUNTS.fullmatch(rows[index])
            tag = ALARM_TAG.fullmatch(rows[index + 1]) if index + 1 < len(rows) else None
            if counts is None or tag is None or tag[0] in seen_tags:
                raise ValueError(error)
            seen_tags.add(tag[0])
            wakes, total = map(int, counts.groups())
            if wakes > total or (tag[1] is not None
                                 and wakes != (total if tag[1] == "walarm" else 0)):
                raise ValueError(error)
            package_wakes += wakes
            name = ALARM_TAGS.get(tag[2])
            if name and package.group(1, 2) == ("1000", "android"):
                result[f"{name}_deliveries"] += total
                result[f"{name}_wakeup_deliveries"] += wakes
            index += 2
        if not seen_tags or package_wakes != int(package[3]):
            raise ValueError(error)
    return result


PARSERS = {
    "kernel_suspends": parse_kernel_suspends,
    "alarm_deliveries": parse_alarm_deliveries,
}


def alarm_counts_consistent(counts):
    return all(counts[f"{name}_wakeup_deliveries"] <= counts[f"{name}_deliveries"]
               for name in ALARM_TAGS.values())
