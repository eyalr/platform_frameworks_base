#!/usr/bin/env python3
"""Combine three host wake benchmarks in a synthetic screen-off session."""

import argparse
from fractions import Fraction
from itertools import combinations
import json
import math
from pathlib import Path
import subprocess
import sys


AUDIT = Path(__file__).resolve().parents[2]
ARMS = ("upstream", "prior", "candidate")
COMPONENTS = ("gnss", "idleness", "alarm")
SCENARIOS = ("mixed", "mixed_alarm_offset", "short_idle", "no_eligible_opportunities",
             "explicit_demand", "fully_awake")
GNSS_SECONDS = 612
HOUR = 3_600_000
GNSS_START = 600_000
IDLE_DEADLINE_MS = 600_000
IDLE_WINDOW_MS = 60_000
ALARM_EXPIRY_MS = 1_500_000
ALARM_HEADER = "version,scenario,rounds,sets,disarms,failed_disarms,wakeup_expiries,nonwakeup_expiries"


def load_inputs(audit, log, roots):
    sys.path.insert(0, str(audit / "energy"))
    sys.path.insert(0, str(audit / "apf/wifimix"))
    import wake_cost

    if log is not None:
        text = log.read_text(encoding="utf-8")
        alarm_rows = []
        after_header = False
        for line in text.splitlines():
            if line == ALARM_HEADER:
                if after_header:
                    raise ValueError("Expected only one alarm replay table in the smoke log.")
                after_header = True
                alarm_rows.append(line)
            elif after_header and line.split(",", 1)[0] in ARMS and line.count(",") == 7:
                alarm_rows.append(line)
        disarm = "\n".join(alarm_rows)
        idle_keys = {(arm, case) for arm in ARMS for case in wake_cost.IDLE_CASES}
        idle = "\n".join(line for line in text.splitlines()
                         if tuple(line.split(",", 2)[:2]) in idle_keys)
        gnss = text
    else:
        def run(name):
            return subprocess.check_output(
                [sys.executable, audit / name / "replay.py", *roots], text=True,
            )
        gnss, disarm, idle = (run(name) for name in ("gnssbatch", "disarm", "idledemand"))

    counts = {}

    def binary_outcomes(rows):
        result = {}
        for arm, sample in rows.items():
            if sample.count not in (0, sample.exposure):
                raise ValueError("Replay does not define a deterministic one-opportunity outcome.")
            result[arm] = sample.count == sample.exposure
        return result

    for name, _, rows in (*wake_cost.parse_disarm(disarm), *wake_cost.parse_idle(idle)):
        counts[name] = binary_outcomes(rows)

    short_gnss = {}
    for line in gnss.splitlines():
        arm, _, fields = line.partition(f",elapsed_s={GNSS_SECONDS},")
        if not fields or arm.lower() not in ARMS:
            continue
        pairs = [field.split("=", 1) for field in fields.split(",")]
        values = {name: wake_cost.count(value) for name, value in pairs}
        if len(values) != len(pairs):
            raise ValueError("Duplicate GNSS replay field.")
        software = values["software_wakeups"]
        fifo = values["fifo_reports"]
        if (
            values["initial_software_wakeups"] != 1 or values["initial_fifo_reports"] != 0
            or software + fifo != values["total_signals"] or values["timer_flushes"] != software
            or values["fixes_delivered"] != GNSS_SECONDS // 5
        ):
            raise ValueError("Inconsistent short GNSS signal or location delivery counts.")
        # The source fixture starts with a common 30 s flush. Later software alarms
        # are 30 s apart and FIFO reports require 60 new fixes spaced 5 s apart.
        events = ([30_000 * n for n in range(1, software + 1)]
                  + [30_000 + 300_000 * n for n in range(1, fifo + 1)])
        expected_fifo = (GNSS_SECONDS - 30) // 300 if software == 1 else 0
        if software not in (1, GNSS_SECONDS // 30) or fifo != expected_fifo:
            raise ValueError("Short GNSS counts do not fit the source fixture timing.")
        wake_cost.add_sample(short_gnss, arm.lower(), wake_cost.Sample(
            GNSS_SECONDS, len(events), "", (
                values["fixes_delivered"], values["starts"], values["stops"],
            ),
        ))
        counts.setdefault("gnss", {})[arm.lower()] = tuple(sorted(events))
    wake_cost.require_comparable(short_gnss, "612-second GNSS")
    counts["gnss_workload"] = dict(zip(("fixes_delivered", "starts", "stops"),
                                      short_gnss["candidate"].matching_work))
    return counts


def profile(name, counts):
    horizon = 2 * HOUR
    common = [(0, 3_000), (GNSS_START, GNSS_START + 2_000),
              (GNSS_START + 306_000, GNSS_START + 309_000),
              (1_212_000, 1_214_000), (ALARM_EXPIRY_MS + 500, ALARM_EXPIRY_MS + 2500),
              (2_100_000, 2_102_000), (5_400_000, 5_403_000)]
    if name == "fully_awake":
        common = [(0, horizon)]
    if name == "short_idle":
        horizon, common = 300_000, common[:1]
    if name in ("no_eligible_opportunities", "explicit_demand"):
        common = [(0, 3_000), (2_100_000, 2_102_000), (5_400_000, 5_403_000)]

    signals = {}
    for arm in ARMS:
        events = {component: () for component in COMPONENTS}
        if name in ("mixed", "mixed_alarm_offset", "fully_awake"):
            events["gnss"] = tuple(GNSS_START + at for at in counts["gnss"][arm])
            if counts["JS idleness no-demand"][arm]:
                events["idleness"] = (IDLE_DEADLINE_MS + IDLE_WINDOW_MS,)
            if counts["Alarm cancel-last"][arm]:
                # GNSS and idleness timers have completed. The independent overlap is
                # a packet receive wake, so no other wakeup alarm is required here.
                offset = 15_500 if name == "mixed_alarm_offset" else 0
                events["alarm"] = (ALARM_EXPIRY_MS + offset,)
        elif name == "explicit_demand" and counts["JS idleness explicit-demand"][arm]:
            events["idleness"] = (IDLE_DEADLINE_MS,)
        signals[arm] = events
    return horizon, common, signals


def evaluate(common, signals, residence, horizon):
    from awake import activity

    def state(events):
        return activity([event for times in events.values() for event in times],
                        common, residence, horizon)

    measurements = {arm: state(events) for arm, events in signals.items()}
    report = {
        "horizon_ms": horizon,
        "common_awake": vars(state({})),
        "arms": {arm: {"signals": {key: len(times) for key, times in events.items()},
                       **vars(measurements[arm])} for arm, events in signals.items()},
        "candidate_saves": {},
    }
    for baseline in ARMS[:2]:
        mixed = {}
        for size in range(len(COMPONENTS) + 1):
            for switched in combinations(COMPONENTS, size):
                mixed[frozenset(switched)] = state({
                    key: signals["candidate" if key in switched else baseline][key]
                    for key in COMPONENTS
                })
        attributed = {}
        for component in COMPONENTS:
            attributed[component] = {}
            for metric in ("resumes", "awake_ms"):
                savings = Fraction()
                for switched, before in mixed.items():
                    if component in switched:
                        continue
                    after = mixed[switched | {component}]
                    weight = Fraction(1, len(COMPONENTS) * math.comb(len(COMPONENTS) - 1, len(switched)))
                    savings += weight * (getattr(before, metric) - getattr(after, metric))
                attributed[component][metric] = float(savings)
        report["candidate_saves"][baseline] = {
            "resumes": measurements[baseline].resumes - measurements["candidate"].resumes,
            "awake_ms": measurements[baseline].awake_ms - measurements["candidate"].awake_ms,
            "attribution": attributed,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--smoke-log", type=Path, help="Combined host smoke log with the three tables")
    source.add_argument("--sources", nargs=3, type=Path, metavar=("UPSTREAM", "PRIOR", "CANDIDATE"))
    parser.add_argument("--audit-tools", type=Path, default=AUDIT)
    parser.add_argument("--residence-ms", type=int, default=1000)
    parser.add_argument("--mj-per-resume", type=float)
    parser.add_argument("--extra-awake-mw", type=float)
    args = parser.parse_args()
    costs = args.mj_per_resume, args.extra_awake_mw
    if args.residence_ms <= 0 or any(value is not None and (
        not math.isfinite(value) or value < 0
    ) for value in costs):
        parser.error("Use a positive residence and finite nonnegative energy inputs.")
    try:
        counts = load_inputs(args.audit_tools, args.smoke_log, args.sources)
        reports = {}
        for name in SCENARIOS:
            horizon, common, signals = profile(name, counts)
            result = evaluate(common, signals, args.residence_ms, horizon)
            if any(value is not None for value in costs):
                for contrast in result["candidate_saves"].values():
                    contrast["modeled_mJ"] = (
                        contrast["resumes"] * (args.mj_per_resume or 0)
                        + contrast["awake_ms"] * ((args.extra_awake_mw or 0) / 1000)
                    )
            reports[name] = result
        print(json.dumps({
            "synthetic": True, "residence_ms": args.residence_ms,
            "mj_per_resume": args.mj_per_resume, "extra_awake_mw": args.extra_awake_mw,
            "gnss_workload": counts["gnss_workload"], "sessions": reports,
        }, indent=2, allow_nan=False))
    except (ImportError, OSError, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Mixed wake replay failed: {exc}\n")


if __name__ == "__main__":
    main()
