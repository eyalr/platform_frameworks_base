#!/usr/bin/env python3
"""Run three battery signal replays and price modeled incremental resumes."""

import argparse
import csv
import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

AUDIT = Path(__file__).resolve().parents[1]
ARMS = ("upstream", "prior", "candidate")
DISARM_CASES = ("cancel-last", "cancel-last-keep-nonwakeup")
IDLE_CASES = ("no-demand", "explicit-demand", "flex-demand")


@dataclass(frozen=True)
class Sample:
    exposure: int
    count: int
    details: str
    matching_work: tuple = ()


def positive_cost(value):
    try:
        cost = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("give a finite nonnegative number") from exc
    if not math.isfinite(cost) or cost < 0:
        raise argparse.ArgumentTypeError("give a finite nonnegative number")
    return cost


def count(value):
    if not value.isascii() or not value.isdecimal():
        raise ValueError(f"Expected a nonnegative integer, got {value!r}")
    return int(value)


def add_sample(rows, arm, sample):
    if arm not in ARMS or arm in rows:
        raise ValueError(f"Duplicate or unknown replay arm {arm!r}")
    rows[arm] = sample


def require_comparable(rows, scenario):
    if set(rows) != set(ARMS):
        raise ValueError(f"{scenario}: expected one sample per replay arm")
    workloads = {(sample.exposure, sample.matching_work) for sample in rows.values()}
    if len(workloads) != 1 or next(iter(workloads))[0] <= 0:
        raise ValueError(f"{scenario}: replay workloads differ")
    return rows


def parse_disarm(output):
    names = [
        "version", "scenario", "rounds", "sets", "disarms", "failed_disarms",
        "wakeup_expiries", "nonwakeup_expiries",
    ]
    reader = csv.DictReader(output.splitlines())
    if reader.fieldnames != names:
        raise ValueError("Alarm timer replay schema changed")
    results = {name: {} for name in DISARM_CASES}
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Malformed alarm timer replay row")
        if row["scenario"] not in results:
            continue
        rounds = count(row["rounds"])
        expiries = count(row["wakeup_expiries"])
        nonwakeup = count(row["nonwakeup_expiries"])
        if count(row["failed_disarms"]) or max(expiries, nonwakeup) > rounds:
            raise ValueError("Unexpected alarm timer replay counts")
        add_sample(results[row["scenario"]], row["version"],
                   Sample(rounds, expiries, f"{nonwakeup} non-wakeup expiries", (nonwakeup,)))
    return [(f"Alarm {case}", "rounds", require_comparable(rows, case))
            for case, rows in results.items()]


def parse_idle(output):
    results = {case: {} for case in IDLE_CASES}
    for arm, case, trials, wakings in csv.reader(output.splitlines()):
        if case not in results:
            raise ValueError(f"Unknown JobScheduler idleness scenario {case!r}")
        trials, wakings = count(trials), count(wakings)
        if wakings > trials:
            raise ValueError(f"Idleness replay count exceeds trials in {case}")
        add_sample(results[case], arm, Sample(trials, wakings, "JS idleness deliveries"))
    return [(f"JS idleness {case}", "screen-off intervals", require_comparable(rows, case))
            for case, rows in results.items()]


def parse_gnss(output):
    replay_seconds = 3630
    carryover_seconds = 30
    results = {}
    for line in output.splitlines():
        arm, *fields = line.split(",")
        if not fields or not fields[0].startswith("elapsed_s="):
            continue
        values = {}
        for field in fields:
            name, value = field.split("=", maxsplit=1)
            if name in values:
                raise ValueError(f"Repeated GNSS replay field {name!r}")
            values[name] = count(value)
        if values["elapsed_s"] != replay_seconds:
            continue
        software = values["software_wakeups"] - values["initial_software_wakeups"]
        fifo = values["fifo_reports"] - values["initial_fifo_reports"]
        if (min(software, fifo) < 0
                or values["software_wakeups"] + values["fifo_reports"] != values["total_signals"]):
            raise ValueError("Inconsistent GNSS software or FIFO counts")
        workload = (values["fixes_delivered"], values["starts"], values["stops"])
        add_sample(results, arm.lower(), Sample(
            replay_seconds - carryover_seconds, software + fifo,
            f"{software} software + {fifo} FIFO", workload))
    return [("GNSS steady interval", "seconds", require_comparable(results, "GNSS"))]


def compare(results, cost):
    print(f"Input cost per isolated incremental resume = {cost:g} mJ")
    print("An isolated signal is modeled as one resume. With full overlap, incremental resume "
          "energy and all deltas are 0 mJ. Counts are timer expiries or modeled wake signals. "
          "Physical resumes and rail energy are outside these replays.")
    print()
    print("| Scenario | Exposure | Arm | Count | Detail | Isolated mJ | "
          "Candidate delta vs upstream, mJ | Candidate delta vs prior, mJ |")
    print("| --- | --- | --- | ---: | --- | ---: | ---: | ---: |")
    for scenario, units, rows in results:
        for arm in ARMS:
            sample = rows[arm]
            deltas = [(sample.count - rows[baseline].count) * cost
                      for baseline in ARMS[:2]] if arm == "candidate" else None
            upstream_delta, prior_delta = (f"{value:g}" for value in deltas) if deltas else ("", "")
            print(f"| {scenario} | {sample.exposure} {units} | {arm} | {sample.count} | "
                  f"{sample.details} | {sample.count * cost:g} | {upstream_delta} | "
                  f"{prior_delta} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arm in ARMS:
        parser.add_argument(arm, type=Path, help="Frameworks/base source snapshot")
    parser.add_argument("--mj-per-resume", type=positive_cost, required=True,
                        help="Assumed millijoules per isolated incremental resume")
    args = parser.parse_args()
    roots = [getattr(args, arm).resolve() for arm in ARMS]
    results = []
    replays = [
        ("gnssbatch", parse_gnss),
        ("disarm", parse_disarm),
        ("idledemand", parse_idle),
    ]
    for name, interpret in replays:
        try:
            output = subprocess.check_output(
                [sys.executable, AUDIT / name / "replay.py", *roots], text=True)
            results.extend(interpret(output))
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
            parser.exit(1, f"{name} comparison failed: {exc}\n")
    if any(not math.isfinite(sample.count * args.mj_per_resume)
           for _, _, rows in results for sample in rows.values()):
        parser.error("The cost times the replay count exceeds the supported numeric range")
    compare(results, args.mj_per_resume)


if __name__ == "__main__":
    main()
