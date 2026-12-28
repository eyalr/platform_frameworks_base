#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Model incremental host activity for the isolated legacy-disabled audio alarm replay."""

import argparse
from bisect import bisect_right
import csv
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
import sys

AUDIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AUDIT / "apf/wifimix"))
from awake import activity, joined_intervals

SCENARIO = "legacy_disabled_10_clips_120s"
PERIOD_MS = 120_000
CLIP_MS = 1_000
ALARM_MS = 60_000
PHASES = tuple(range(0, PERIOD_MS, 1_000))
RESIDENCES = (250, 1_000, 2_000)
POLICIES = ("removed", "due_while_awake", "next_awake")


@dataclass(frozen=True)
class Comparison:
    opportunities: int
    candidate_callbacks: int
    awake_ms_saved: int
    resumes_saved: int
    candidate_callback_awake_ms: int


def load_replay_counts(path):
    with path.open(newline="", encoding="utf-8") as handle:
        rows = {row["source"]: tuple(int(row[field]) for field in
                ("arms", "deliveries", "wakeup_deliveries", "stream_queries"))
                for row in csv.DictReader(handle, delimiter="\t") if row["scenario"] == SCENARIO}
    if rows != {"upstream": (10, 10, 10, 10), "baseline": (10, 10, 10, 10),
                "candidate": (10, 10, 0, 10)}:
        raise ValueError(f"Unexpected audio replay results for {SCENARIO}: {rows}")
    return rows["baseline"][0]


def load_packets(path, horizon):
    arrivals = set()
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            time = int(row["elapsed_ms"])
            if not 0 <= time < horizon or int(row["window_ms"]) != horizon:
                raise ValueError(f"{path}: unexpected timestamp or capture horizon")
            arrivals.add(time)
    return sorted(arrivals)


def clip_starts(phase, horizon, limit):
    return [time for index in range(limit)
            if (time := phase + index * PERIOD_MS) + CLIP_MS <= horizon]


def deliveries(alarms, background, horizon):
    starts = [interval[0] for interval in background]
    due, next_awake = [], []
    for alarm in alarms:
        later = bisect_right(starts, alarm)
        if later and alarm < background[later - 1][1]:
            due.append(alarm)
            next_awake.append(alarm)
        elif later < len(starts) and starts[later] < min(alarm + PERIOD_MS - ALARM_MS, horizon):
            # The next modeled clip replaces the outstanding pending intent.
            next_awake.append(starts[later])
    return {"removed": [], "due_while_awake": due, "next_awake": next_awake}


def evaluate(background, phase, residence, horizon, limit):
    clips = clip_starts(phase, horizon, limit)
    alarms = [start + ALARM_MS for start in clips if start + ALARM_MS < horizon]
    common = joined_intervals(background + [(start, start + CLIP_MS) for start in clips])
    shared_awake_ms = sum(end - start for start, end in common)
    baseline = activity(alarms, common, residence, horizon)
    result = {}
    for policy, callbacks in deliveries(alarms, common, horizon).items():
        variant = activity(callbacks, common, residence, horizon)
        result[policy] = Comparison(len(alarms), len(callbacks),
                                    baseline.awake_ms - variant.awake_ms,
                                    baseline.resumes - variant.resumes,
                                    variant.awake_ms - shared_awake_ms)
    return result


def summary_rows(label, traces, horizon, limit, phases=PHASES):
    for residence in RESIDENCES:
        comparisons = {policy: [] for policy in POLICIES}
        for packets in traces:
            background = joined_intervals((at, min(at + residence, horizon)) for at in packets)
            for phase in phases:
                for policy, result in evaluate(background, phase, residence, horizon, limit).items():
                    comparisons[policy].append(result)
        for policy, cases in comparisons.items():
            yield summarize(label, residence, policy, len(traces), len(phases), cases)


def summarize(label, residence, policy, trace_count, phase_count, cases):
    opportunities = sum(case.opportunities for case in cases)
    retained = sum(case.candidate_callbacks for case in cases)
    awake_ms_saved = [case.awake_ms_saved for case in cases]
    resumes_saved = [case.resumes_saved for case in cases]
    return {
        "background": label, "residence_ms": residence, "policy": policy,
        "captures": trace_count, "phases": phase_count, "alarm_opportunities": opportunities,
        "candidate_callbacks": retained,
        "mean_awake_ms_saved": round(mean(awake_ms_saved), 3),
        "min_awake_ms_saved": min(awake_ms_saved), "max_awake_ms_saved": max(awake_ms_saved),
        "mean_resumes_saved": round(mean(resumes_saved), 3),
        "min_resumes_saved": min(resumes_saved), "max_resumes_saved": max(resumes_saved),
        "cases_more_resumes": sum(value < 0 for value in resumes_saved),
        "mean_callback_awake_ms": round(mean(case.candidate_callback_awake_ms for case in cases), 3),
    }


def control_rows(limit):
    horizon = 600_000
    for residence in RESIDENCES:
        controls = {
            "quiet": [],
            "already_awake": [(0, horizon)],
            # The first interval ends as the old alarm would fire, and the alarm bridges
            # the gap to the second. Without a wake at the deadline, the second resumes again.
            "bridge": [(ALARM_MS - residence, ALARM_MS),
                       (ALARM_MS + residence // 2, ALARM_MS + 3 * residence // 2)],
        }
        for label, background in controls.items():
            window = PERIOD_MS if label == "bridge" else horizon
            for policy, case in evaluate(background, 0, residence, window, limit).items():
                yield summarize(label, residence, policy, 1, 1, [case])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cellular", type=Path, help="directory containing t15 normalized captures")
    cli.add_argument("wifi", type=Path, help="directory containing twifi normalized captures")
    cli.add_argument("--alarm-replay", type=Path, default=AUDIT / "audioalarms/results.tsv")
    args = cli.parse_args()
    limit = load_replay_counts(args.alarm_replay)
    groups = (
        ("cellular_idle", sorted(args.cellular.glob("*-idle.csv")), 900_000, 10),
        ("cellular_mixed", sorted(args.cellular.glob("*-mixed.csv")), 900_000, 10),
        ("wifi", sorted(args.wifi.glob("*.csv")), 600_000, 21),
    )
    rows = list(control_rows(limit))
    for label, paths, horizon, expected_count in groups:
        if len(paths) != expected_count:
            raise ValueError(f"{label}: expected {expected_count} captures, found {len(paths)}")
        rows.extend(summary_rows(label, [load_packets(path, horizon) for path in paths],
                                 horizon, limit))
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
