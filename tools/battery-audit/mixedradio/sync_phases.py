#!/usr/bin/env python3
"""Check stale Sync results at standard and denser placements in each trace."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import statistics

import replay


def measure(fixture, observation, layout, phases):
    # Keep the padded placement region identical to the full replay's sweep.
    last = max(event.elapsed_ms + event.duration_ms
               for offsets in replay.LAYOUTS.values() for cohort in replay.COHORTS
               for version in replay.VERSIONS
               for event in replay.template(fixture, version, cohort, offsets, "system"))
    padding = max(replay.TAILS)
    tail = 5_000
    offsets = replay.LAYOUTS[layout]
    anchors = replay.windows(observation.window_ms - last - 2 * padding, phases)
    background = replay.intervals(observation.background, tail, observation.window_ms)
    events = {version: replay.template(fixture, version, "sync_only", offsets, "system")
              for version in replay.VERSIONS}
    observations = defaultdict(list)
    for phase in anchors:
        pair = {version: replay.summarize(replay.shifted(events[version], phase + padding),
                                          background, tail, observation.window_ms)
                for version in replay.VERSIONS}
        for metric in ("active_ms", "activations", "illustrative_mJ"):
            for version in replay.VERSIONS:
                observations[f"{version}_{metric}"].append(pair[version][metric])
            observations[f"delta_{metric}"].append(
                round(pair["candidate"][metric] - pair["upstream"][metric], 4))
    return observations


def report(label, layout, phases, devices):
    means = {name: [statistics.mean(device[name]) for device in devices] for name in devices[0]}
    return {
        "observation": label, "layout": layout, "phases": phases, "devices": len(devices),
        **{f"mean_{name}": round(statistics.mean(values), 6) for name, values in means.items()},
        "min_device_mean_delta_active_ms": round(min(means["delta_active_ms"]), 6),
        "max_device_mean_delta_active_ms": round(max(means["delta_active_ms"]), 6),
        "devices_saved_active_time": sum(value < 0 for value in means["delta_active_ms"]),
        "devices_equal_active_time": sum(value == 0 for value in means["delta_active_ms"]),
        "devices_worse_active_time": sum(value > 0 for value in means["delta_active_ms"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace-dir", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, default=replay.HERE / "fixture-events.json")
    parser.add_argument("--phases", type=int, nargs="+", default=(12, 1200))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    paths = sorted(args.trace_dir.glob("*.csv"))
    if not paths or any(phases < 1 for phases in args.phases):
        parser.error("Requires timing CSVs and positive phase counts")
    fixture = json.loads(args.fixtures.read_text())
    groups = defaultdict(list)
    reports = []
    for path in paths:
        observation = replay.read_observation(path)
        condition = observation.name.rsplit("-", 1)[-1]
        for layout in replay.LAYOUTS:
            for phases in args.phases:
                measured = measure(fixture, observation, layout, phases)
                reports.append(report(observation.name, layout, phases, [measured]))
                groups["all_observations", layout, phases].append(measured)
                if condition in ("idle", "mixed"):
                    groups[f"all_{condition}", layout, phases].append(measured)
    for (condition, layout, phases), devices in groups.items():
        reports.append(report(condition, layout, phases, devices))
    replay.write_rows(args.out, reports)


if __name__ == "__main__":
    main()
