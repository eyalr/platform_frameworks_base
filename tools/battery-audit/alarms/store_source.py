"""Extract the real LazyAlarmStore members used by the host alarm replays."""
import re


def extract(java, prefix):
    match = re.search(r"^    " + re.escape(prefix) + r".*?^    }", java, re.M | re.S)
    if match is None:
        raise ValueError(f"Could not extract {prefix}")
    return match.group()


def extract_field(java, prefix):
    match = re.search(r"^    " + re.escape(prefix) + r"[^;]+;", java, re.M)
    if match is None:
        raise ValueError(f"Could not extract {prefix}")
    return match.group()


def store_members(java):
    members = [
        extract_field(java, "private static final long ALARM_DEADLINE_SLOP"),
        extract_field(java, "private static final Comparator<Alarm> sDecreasingTimeOrder"),
    ]
    if "private static final long DEADLINE_UNKNOWN" in java:
        members.extend([
            extract_field(java, "private static final long DEADLINE_UNKNOWN"),
            extract_field(java, "private long mNextDeliveryTime"),
            extract_field(java, "private long mNextWakeupDeliveryTime"),
            extract(java, "private void invalidateDeliveryTimes("),
            extract(java, "private void invalidateDeliveryTime("),
        ])
    members.extend([
        extract(java, "public void add(Alarm a)"),
        extract(java, "public void addAll("),
        extract(java, "public ArrayList<Alarm> removePendingAlarms("),
    ])
    return members


def replay_store(java):
    members = store_members(java)
    members.extend([
        extract(java, "public ArrayList<Alarm> remove(Predicate<Alarm>"),
        extract(java, "public int size("),
        extract(java, "public long getNextWakeupDeliveryTime("),
        extract(java, "public long getNextDeliveryTime("),
        extract(java, "public boolean updateAlarmDeliveries("),
        extract(java, "public Alarm getNextWakeFromIdleAlarm("),
    ])
    if "private void repositionAlarm(" in java:
        members.append(extract(java, "private void repositionAlarm("))
    if "public boolean hasAlarmDueBy(" in java:
        members.append(extract(java, "public boolean hasAlarmDueBy("))
    return "\n".join(members)
