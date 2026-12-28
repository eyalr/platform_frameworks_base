#!/usr/bin/env python3
"""Replay shared event schedules at every eligible integer millisecond offset."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from fractions import Fraction
from pathlib import Path

import replay

BASELINES = replay.ARMS[:2]
METRICS = ("wall_ms", "activations", "energy_uj")
GROUP_FIELDS = ("set", "group", "radio", "scenario", "tail_ms", "baseline", "status",
                "active_power_mw", "activation_cost_mj", "baseline_bytes", "candidate_bytes",
                "baseline_alarm_expiries", "candidate_alarm_expiries")


class EndpointSums:
    def __init__(self, endpoints):
        self.endpoints = endpoints
        self.sums = [0]
        self.squares = [0]
        for value in endpoints:
            self.sums.append(self.sums[-1] + value)
            self.squares.append(self.squares[-1] + value * value)

    def at(self, time):
        """Return the ramp and triangular sums at this boundary."""
        count = bisect_right(self.endpoints, time)
        ramp = count * time - self.sums[count]
        square = count * time * time - 2 * time * self.sums[count] + self.squares[count]
        return count, ramp, (square + ramp) // 2


class OffsetBackground(replay.Background):
    def __init__(self, packets, tail, window):
        super().__init__(packets, tail, window)
        self.start_sums = EndpointSums(self.starts)
        self.end_sums = EndpointSums(self.ends)


def sum_measures(background, intervals, low, high):
    """Sum marginal wall time and activations for sorted, merged injected spans."""
    phases = high - low + 1
    wall = activations = 0
    for start, end in intervals:
        wall += (end - start) * phases
        activations += phases
        # Summing ramp differences gives the exact overlap. Each ramp's sum
        # over integer offsets is its triangular sum at the phase boundaries.
        starts = background.start_sums
        ends = background.end_sums
        new_count, new_ramp, new_triangle = starts.at(end + high)
        old_count, old_ramp, old_triangle = starts.at(end + low - 1)
        wall -= new_triangle - old_triangle
        wall += starts.at(start + high)[2] - starts.at(start + low - 1)[2]
        wall += ends.at(end + high)[2] - ends.at(end + low - 1)[2]
        _, end_new_ramp, end_new_triangle = ends.at(start + high)
        _, end_old_ramp, end_old_triangle = ends.at(start + low - 1)
        wall -= end_new_triangle - end_old_triangle
        # Count phases where a background span has started by the injected end
        # and has not ended before the injected start, including exact touches.
        activations -= (new_ramp + new_count) - (old_ramp + old_count)
        activations += end_new_ramp - end_old_ramp
    return wall, activations


def transport_matches(scenario, radio):
    name = scenario.lower()
    if name.startswith(("cell_", "cell-")):
        return radio == "cellular"
    if name.startswith(("wifi_", "wifi-", "dhcp")):
        return radio == "wifi"
    return True


def selected_pairs(scenarios, selectors, label):
    selectors = set(selectors)
    valid = set(scenarios)
    valid.update(f"{arm}:{name}" for name in scenarios for arm in BASELINES)
    if unknown := selectors - valid:
        raise ValueError(f"unknown {label}: {', '.join(sorted(unknown))}")
    return {(name, arm) for name in scenarios for arm in BASELINES
            if name in selectors or f"{arm}:{name}" in selectors}


def work_inventory(scenarios, recoveries, skip_unmatched, equivalent_outcomes=()):
    recovery_pairs = selected_pairs(scenarios, recoveries, "recovery")
    equivalent_pairs = selected_pairs(scenarios, equivalent_outcomes, "equivalent outcome")
    if conflicts := recovery_pairs & equivalent_pairs:
        pairs = ", ".join(sorted(f"{arm}:{name}" for name, arm in conflicts))
        raise ValueError(f"conflicting --recovery and --equivalent-outcome: {pairs}")
    work, statuses = {}, {}
    for name, arms in sorted(scenarios.items()):
        work[name] = {
            arm: {
                "network_events": sum(ev.kind == "network" for ev in events),
                "bytes": sum(ev.bytes for ev in events if ev.kind == "network"),
                "alarm_expiries": sum(ev.kind == "alarm" for ev in events),
            }
            for arm, events in arms.items()
        }
        statuses[name] = {}
        candidate_bytes = work[name]["candidate"]["bytes"]
        for arm in BASELINES:
            baseline_bytes = work[name][arm]["bytes"]
            if (name, arm) in recovery_pairs:
                status = "recovery"
            elif (name, arm) in equivalent_pairs:
                status = "equivalent_outcome"
            elif baseline_bytes == candidate_bytes:
                status = "matched"
            elif skip_unmatched:
                status = "skipped_unmatched"
            else:
                raise ValueError(
                    f"{name}: {arm} has {baseline_bytes} network bytes and candidate has "
                    f"{candidate_bytes}. Use --equivalent-outcome {arm}:{name} for verified "
                    f"equivalence, --recovery {arm}:{name}, or --skip-unmatched."
                )
            statuses[name][arm] = status
    return work, statuses


def capture_frames(cell_dir, wifi_dir, later_dir, radio):
    yield "isolated", replay.Trace("isolated", "isolated", 0, ())
    sources = (
        (("primary", cell_dir), ("later", later_dir)) if radio == "cellular"
        else (("primary", wifi_dir),)
    )
    specs = (
        (("cell_idle", "ue*-idle.csv", 900_000), ("cell_mixed", "ue*-mixed.csv", 900_000))
        if radio == "cellular" else (("wifi", "*.csv", 600_000),)
    )
    for source, folder in sources:
        if folder is None:
            continue
        captures = [(path, group, window) for group, pattern, window in specs
                    for path in sorted(folder.glob(pattern))]
        if not captures:
            raise ValueError(f"no normalized {radio} captures in {folder}")
        for path, group, window in captures:
            yield source, replay.read_trace(path, group, window)


def phase_bounds(trace, extent, margin):
    if not trace.window:
        return 0, 0
    low, high = margin, trace.window - extent - margin
    if low > high:
        raise ValueError(f"no whole placement on {trace.name}: window {trace.window} ms, "
                         f"work extent {extent} ms, margin {margin} ms")
    return low, high


def score_arms(arms, background, bounds):
    low, high = bounds
    scores = {}
    for arm, intervals in arms.items():
        if any(low + start < 0 or high + end > background.window for start, end in intervals):
            raise ValueError("an injected interval does not fit inside the replay window")
        scores[arm] = sum_measures(background, intervals, low, high)
    return scores


def score_comparison(baseline, candidate, phases, power, activation_cost, status):
    scores = {"phases": phases}
    pairs = list(zip(baseline, candidate))
    if status in ("matched", "equivalent_outcome"):
        pairs.append(tuple(wall * power + activations * activation_cost * 1000
                           for wall, activations in (baseline, candidate)))
    for metric, (old, new) in zip(METRICS, pairs):
        scores.update({f"baseline_{metric}": old, f"candidate_{metric}": new,
                       f"delta_{metric}": new - old})
    return scores


def mean_field(key):
    if key.endswith("_uj"):
        return f"mean_{key.removesuffix('_uj')}_mj", 1000
    return f"mean_{key}", 1


def metrics_row(scores, power):
    out = {"phases": scores["phases"]}
    for metric in METRICS:
        for prefix in ("baseline", "candidate", "delta"):
            key = f"{prefix}_{metric}"
            field, unit_scale = mean_field(key)
            out[key] = scores.get(key, "")
            out[field] = (round(scores[key] / (scores["phases"] * unit_scale), 9)
                          if key in scores else "")
    wall = scores["delta_wall_ms"]
    activations = scores["delta_activations"]
    out["break_even_mj_per_activation"] = (
        round(-wall * power / (activations * 1000), 9)
        if "delta_energy_uj" in scores and wall < 0 < activations else ""
    )
    return out


def group_metrics(captures, power):
    sums = Counter()
    for _, scores in captures:
        sums.update(scores)
    result = {"captures": len(captures), **metrics_row(sums, power)}
    for metric in METRICS:
        key = f"delta_{metric}"
        present = key in sums
        counts = Counter(replay.outcome(scores[key]) for _, scores in captures) if present else {}
        for label, outcome in (("decreased", "reduced"), ("tied", "equal"), ("increased", "worse")):
            result[f"captures_{metric}_{label}"] = counts[outcome] if present else ""
        worst_field, scale = mean_field(key)
        worst_trace = worst_mean = ""
        if present:
            # Keep ranking and ties exact before rounding the displayed mean.
            worst_trace, scores = min(captures, key=lambda item: (
                -Fraction(item[1][key], item[1]["phases"]), item[0]
            ))
            worst_mean = round(scores[key] / (scores["phases"] * scale), 9)
        result[f"worst_trace_{metric}"] = worst_trace
        result[f"worst_trace_{worst_field}"] = worst_mean
    return result


def comparisons(scenarios, work, statuses, cell_dir, wifi_dir, later_dir):
    for radio, (tails, power, activation_cost) in replay.RADIOS.items():
        selected = {
            name: arms for name, arms in sorted(scenarios.items())
            if transport_matches(name, radio) and
            any(status != "skipped_unmatched" for status in statuses[name].values())
        }
        if not selected:
            continue
        extents = {
            name: max((ev.time + ev.duration for events in arms.values() for ev in events),
                      default=0)
            for name, arms in selected.items()
        }
        schedules = {
            (name, tail): {
                # The merge window contains every unshifted event and its full tail.
                arm: replay.union(sorted(
                    (ev.time, ev.time + ev.duration + tail) for ev in events if ev.kind == "network"
                ), extents[name] + tail)
                for arm, events in arms.items()
            }
            for name, arms in selected.items() for tail in tails
        }
        margin = max(*tails, replay.AP_RESIDENCE_MS)
        for source, trace in capture_frames(cell_dir, wifi_dir, later_dir, radio):
            for tail in tails:
                background = OffsetBackground(trace.packets, tail, trace.window) if trace.window else None
                for name in selected:
                    extent = extents[name]
                    bounds = phase_bounds(trace, extent, margin)
                    phases = bounds[1] - bounds[0] + 1
                    window = background if background is not None else OffsetBackground((), tail, extent + tail)
                    scores = score_arms(schedules[name, tail], window, bounds)
                    for arm, status in statuses[name].items():
                        if status == "skipped_unmatched":
                            continue
                        key = (source, trace.group, radio, name, tail, arm, status, power,
                               activation_cost, work[name][arm]["bytes"], work[name]["candidate"]["bytes"],
                               work[name][arm]["alarm_expiries"], work[name]["candidate"]["alarm_expiries"])
                        yield key, trace.name, bounds, score_comparison(
                            scores[arm], scores["candidate"], phases, power, activation_cost, status
                        )


def write_rows(path, rows, fields):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_results(out, scenarios, work, statuses, cell_dir, wifi_dir, later_dir):
    rows, groups = [], defaultdict(list)
    power_index = GROUP_FIELDS.index("active_power_mw")
    for key, trace, (low, high), scores in comparisons(
            scenarios, work, statuses, cell_dir, wifi_dir, later_dir):
        groups[key].append((trace, scores))
        rows.append({**dict(zip(GROUP_FIELDS, key)), "trace": trace,
                     "min_offset_ms": low, "max_offset_ms": high, **metrics_row(scores, key[power_index])})
    out.mkdir(parents=True, exist_ok=True)
    template = {"phases": 1, "delta_wall_ms": 0, "delta_activations": 0}
    write_rows(out / "by-trace.csv", rows,
               (*GROUP_FIELDS, "trace", "min_offset_ms", "max_offset_ms", *metrics_row(template, 0)))
    write_rows(out / "by-group.csv", (
        {**dict(zip(GROUP_FIELDS, key)), **group_metrics(captures, key[power_index])}
        for key, captures in sorted(groups.items())
    ), (*GROUP_FIELDS, *group_metrics([("", template)], 0)))
    replay.write_csv(out / "work.csv", (
        {"scenario": name, "arm": arm, **counts, "comparison_status": statuses[name].get(arm, "")}
        for name, arms in work.items() for arm, counts in arms.items()
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, nargs="+", required=True)
    parser.add_argument("--cell-dir", type=Path, help="primary normalized cellular windows")
    parser.add_argument("--wifi-dir", type=Path, help="primary normalized Wi-Fi windows")
    parser.add_argument("--later-dir", type=Path, help="later normalized cellular windows")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", action="append", help="select a named case, repeatable")
    parser.add_argument("--recovery", action="append", default=[],
                        help="scenario or baseline:scenario to report as functional recovery")
    parser.add_argument("--equivalent-outcome", action="append", default=[],
                        help="scenario or baseline:scenario with verified equivalent useful work")
    parser.add_argument("--skip-unmatched", action="store_true",
                        help="skip pairs with unequal bytes and record their status in work.csv")
    args = parser.parse_args()
    try:
        scenarios = replay.load_events(args.events)
        if args.scenario:
            selected = set(args.scenario)
            if unknown := selected - scenarios.keys():
                raise ValueError(f"unknown scenario: {', '.join(sorted(unknown))}")
            scenarios = {name: arms for name, arms in scenarios.items() if name in selected}
        if not scenarios:
            raise ValueError("no scenarios in the selected event schedules")
        work, statuses = work_inventory(
            scenarios, args.recovery, args.skip_unmatched, args.equivalent_outcome)
        write_results(args.out, scenarios, work, statuses, args.cell_dir, args.wifi_dir, args.later_dir)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
