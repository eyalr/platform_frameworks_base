#!/usr/bin/env python3
"""Pair event traces on identical observed cellular and Wi-Fi backgrounds."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
import csv
from dataclasses import dataclass
from pathlib import Path

ARMS = ("upstream", "fork", "candidate")
HEADER = ("scenario", "arm", "time_ms", "duration_ms", "bytes", "kind")
RADIOS = {
    "cellular": ((1000, 5000, 10000, 15000), 300, 100),
    "wifi": ((50, 200, 500, 1000), 100, 5),
}
AP_RESIDENCE_MS = 100
PLACEMENTS = 120


@dataclass(frozen=True)
class Event:
    time: int
    duration: int
    bytes: int
    kind: str


@dataclass(frozen=True)
class Trace:
    group: str
    name: str
    window: int
    packets: tuple


def load_events(paths):
    scenarios = {}
    for path in paths:
        selected = set()
        inventory = path.with_name("scenarios.csv")
        if inventory.is_file():
            with inventory.open(newline="") as stream:
                for row in csv.DictReader(stream):
                    name = row["scenario"]
                    if name in scenarios:
                        raise ValueError(f"duplicate scenario {name} in {inventory}")
                    selected.add(name)
                    scenarios[name] = {arm: [] for arm in ARMS}
        with path.open(newline="") as stream:
            reader = csv.DictReader(stream)
            if tuple(reader.fieldnames or ()) != HEADER:
                raise ValueError(f"unexpected event header in {path}")
            for row in reader:
                name, arm = row["scenario"], row["arm"]
                event = Event(int(row["time_ms"]), int(row["duration_ms"]),
                              int(row["bytes"]), row["kind"])
                if (not name or arm not in ARMS or event.kind not in ("network", "alarm", "none")
                        or min(event.time, event.duration, event.bytes) < 0
                        or (event.kind == "none" and (event.time or event.duration or event.bytes))):
                    raise ValueError(f"invalid event row in {path}: {row}")
                if name not in selected:
                    if name in scenarios:
                        raise ValueError(f"duplicate scenario {name} in {path}")
                    selected.add(name)
                    scenarios[name] = {}
                events = scenarios[name].setdefault(arm, [])
                if event.kind != "none":
                    events.append(event)
        for name in selected:
            if set(scenarios[name]) != set(ARMS):
                raise ValueError(f"{name} needs all three arms or a scenario inventory")
    return scenarios


def read_trace(path, group, window):
    times = []
    with path.open(newline="") as stream:
        reader = csv.reader(stream)
        if next(reader) != ["elapsed_ms", "duration_ms", "window_ms"]:
            raise ValueError(f"unexpected normalized trace header in {path}")
        for row in reader:
            start, duration, observed_window = map(int, row)
            if (duration or observed_window != window or not 0 <= start < window
                    or (times and start < times[-1])):
                raise ValueError(f"invalid trace row in {path}: {row}")
            if not times or start != times[-1]:
                times.append(start)
    if not times:
        raise ValueError(f"empty packet trace {path}")
    return Trace(group, path.stem, window, tuple(times))


def load_traces(cell_dir, wifi_dir):
    for group, folder, pattern, count, window in (
        ("cell_idle", cell_dir, "ue*-idle.csv", 10, 900000),
        ("cell_mixed", cell_dir, "ue*-mixed.csv", 10, 900000),
        ("wifi", wifi_dir, "*.csv", 21, 600000),
    ):
        paths = sorted(folder.glob(pattern))
        if len(paths) != count:
            raise ValueError(f"expected {count} {group} traces in {folder}, saw {len(paths)}")
        for path in paths:
            yield read_trace(path, group, window)


def union(intervals, window):
    merged = []
    for start, end in intervals:
        if start >= window:
            break
        start, end = max(0, start), min(window, end)
        if start >= end:
            continue
        if merged and merged[-1][1] >= start:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


class Background:
    def __init__(self, packets, tail, window):
        self.window = window
        intervals = union(((at, at + tail) for at in packets), window)
        self.starts = tuple(start for start, _ in intervals)
        self.ends = tuple(end for _, end in intervals)
        self.prefix = [0]
        for start, end in intervals:
            self.prefix.append(self.prefix[-1] + end - start)

    def measure(self, injected, offset):
        wall = episodes = 0
        for start, end in union(((offset + start, offset + end) for start, end in injected),
                                self.window):
            left = bisect_left(self.ends, start)
            right = bisect_right(self.starts, end)
            wall += end - start
            episodes += 1 - (right - left)
            if left < right:
                wall -= self.prefix[right] - self.prefix[left]
                wall += max(0, start - self.starts[left])
                wall += max(0, self.ends[right - 1] - end)
        return wall, episodes


def offsets(window, extent, max_tail):
    low, high = max_tail, window - extent - max_tail
    if high - low < PLACEMENTS - 1:
        raise ValueError(f"cannot fit {PLACEMENTS} whole placements in window {window}: {extent}")
    return tuple(low + ((high - low) * i // (PLACEMENTS - 1)) for i in range(PLACEMENTS))


def eligible(scenario, baseline, recoveries):
    if (scenario.startswith("ike_application_queued_replacement") and baseline == "upstream"
            or scenario in recoveries or f"{baseline}:{scenario}" in recoveries):
        return "recovery"
    return "matched"


def summarize(stats):
    n = stats["placements"]
    row = {"placements": n}
    for metric in ("baseline_wall_ms", "candidate_wall_ms", "wall_delta_ms", "absolute_wall_delta_ms",
                   "baseline_activations", "candidate_activations", "activations_delta",
                   "absolute_activations_delta"):
        row[f"mean_{metric}"] = round(stats[metric] / n, 6)
    for metric in ("baseline_uj", "candidate_uj", "energy_delta_uj", "absolute_energy_delta_uj"):
        row[f"mean_{metric[:-2]}mj"] = (
            round(stats[metric] / (n * 1000), 6) if metric in stats else ""
        )
    for metric in ("activations", "energy"):
        for change in ("reduced", "equal", "worse"):
            key = f"{metric}_{change}"
            row[key] = stats[key] if metric == "activations" or "energy_delta_uj" in stats else ""
    return row


def compare(baseline, proposed, power, promotion, status):
    stats = Counter(placements=1)
    for metric, old, new in zip(("wall_ms", "activations"), baseline, proposed):
        stats[f"baseline_{metric}"] = old
        stats[f"candidate_{metric}"] = new
        delta = "wall_delta_ms" if metric == "wall_ms" else "activations_delta"
        stats[delta] = new - old
        stats[f"absolute_{delta}"] = abs(new - old)
        if metric == "activations":
            stats[f"activations_{outcome(new - old)}"] += 1
    if power is not None and status == "matched":
        old = baseline[0] * power + baseline[1] * promotion * 1000
        new = proposed[0] * power + proposed[1] * promotion * 1000
        stats.update(baseline_uj=old, candidate_uj=new, energy_delta_uj=new - old)
        stats["absolute_energy_delta_uj"] = abs(new - old)
        stats[f"energy_{outcome(new - old)}"] += 1
    return stats


def outcome(delta):
    if delta < 0:
        return "reduced"
    if delta > 0:
        return "worse"
    return "equal"


def replay(scenarios, traces, recoveries):
    frames = [
        *(("cellular", trace) for trace in traces if trace.group.startswith("cell_")),
        *(("wifi", trace) for trace in traces if trace.group == "wifi"),
        *((radio, Trace("isolated", "isolated", 0, ())) for radio in RADIOS),
    ]
    for radio, trace in frames:
        tails, power, promotion = RADIOS[radio]
        proxies = [("radio", tail, power, promotion) for tail in tails]
        proxies.append(("ap", AP_RESIDENCE_MS, None, None))
        backgrounds = {tail: Background(trace.packets, tail, trace.window)
                       for _, tail, _, _ in proxies} if trace.window else {}
        max_tail = max(*tails, AP_RESIDENCE_MS)
        for name, arms in sorted(scenarios.items()):
            if radio == "cellular" and name.lower().startswith("dhcp"):
                continue
            extent = max((ev.time + ev.duration for events in arms.values() for ev in events),
                         default=0)
            placement = offsets(trace.window, extent, max_tail) if trace.window else (0,)
            for proxy, tail, mw, mj in proxies:
                background = (backgrounds[tail] if trace.window
                              else Background((), tail, extent + max_tail))
                intervals = {arm: sorted(
                    (ev.time, ev.time + ev.duration + tail) for ev in events
                    if proxy == "ap" or ev.kind == "network"
                ) for arm, events in arms.items()}
                statuses = {arm: eligible(name, arm, recoveries) for arm in ARMS[:2]}
                totals = {arm: Counter() for arm in ARMS[:2]}
                for offset in placement:
                    measures = {arm: background.measure(data, offset)
                                for arm, data in intervals.items()}
                    for arm, stats in totals.items():
                        stats.update(compare(measures[arm], measures["candidate"], mw, mj,
                                             statuses[arm]))
                alarms = {arm: sum(ev.kind == "alarm" for ev in events)
                          for arm, events in arms.items()}
                for arm, stats in totals.items():
                    yield (name, radio, trace.group, proxy, tail, arm, statuses[arm],
                           alarms[arm], alarms["candidate"]), trace.name, stats


def write_csv(path, rows):
    rows = list(rows)
    if not rows:
        raise ValueError(f"no rows for {path}")
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, keys, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, nargs="+", required=True)
    parser.add_argument("--cell-dir", type=Path, required=True)
    parser.add_argument("--wifi-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--recovery", action="append", default=[],
                        help="scenario or baseline:scenario with different required work")
    args = parser.parse_args()
    scenarios = load_events(args.events)
    recoveries = set(args.recovery)
    recoveries.update(name for name in scenarios if name.replace("_", "-") == "dhcp-roam-infinite")
    traces = list(load_traces(args.cell_dir, args.wifi_dir))
    summary = {}
    by_trace = []
    columns = ("scenario", "radio", "group", "proxy", "tail_ms", "baseline", "status",
               "baseline_alarm_expiries", "candidate_alarm_expiries")
    for key, trace, stats in replay(scenarios, traces, recoveries):
        by_trace.append({**dict(zip(columns, key)), "trace": trace, **summarize(stats)})
        summary.setdefault(key, Counter()).update(stats)
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "comparisons.csv", (
        {**dict(zip(columns, key)), **summarize(stats)} for key, stats in sorted(summary.items())
    ))
    write_csv(args.out / "by-trace.csv", by_trace)
    write_csv(args.out / "work.csv", (
        {"scenario": scenario, "arm": arm, "network_events": sum(ev.kind == "network" for ev in events),
         "bytes": sum(ev.bytes for ev in events if ev.kind == "network"),
         "alarm_expiries": sum(ev.kind == "alarm" for ev in events)}
        for scenario, arms in sorted(scenarios.items()) for arm, events in arms.items()
    ))


if __name__ == "__main__":
    main()
