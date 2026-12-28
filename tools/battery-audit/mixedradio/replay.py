#!/usr/bin/env python3
"""Replay paired host events against shared cellular packet timing."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import statistics

HERE = Path(__file__).resolve().parent
VERSIONS = ("upstream", "candidate")
TAILS = (1_000, 5_000, 10_000, 15_000)
LAYOUTS = {
    "clustered": {"sync": 0, "ntp": 0, "psds": 650, "keepalive": 0},
    "spread": {"sync": 20_000, "ntp": 55_000, "psds": 90_000, "keepalive": 0},
}
ORDINARY = ("NO_OVERLAP", "solo_cellular", "fresh_offline_demand", "software_only")
STALE = ("STALE_EXPEDITED", "FRESH_gnss_wifi_cellular_stale",
         "boot_demand_already_fulfilled", "late_after_drop_open")
RESTORED = "pending_replacement_fallback"
COHORTS = {
    "ordinary": ORDINARY,
    "failure_recovery": ("IO_FAILURE", "FIRST_FAILED_detector_wifi_cellular_stale",
                         "prior_failure_recovery", "software_only"),
    "stale": STALE,
    "stale_same_radio": ("STALE_EXPEDITED", "FRESH_gnss_cellular_cellular_stale",
                         "reconnect_dequeued_before_success", "late_after_drop_closed"),
    "restored": (*ORDINARY[:3], RESTORED),
    "stale_and_restored": (*STALE[:3], RESTORED),
    "sync_only": ("STALE_EXPEDITED", None, None, None),
}
PROFILES = {
    "zero_eligible": {"ordinary": 0.90, "failure_recovery": 0.10},
    "low_incidence": {"ordinary": 0.88, "failure_recovery": 0.10, "stale": 0.01, "restored": 0.01},
    "savings_tilted": {"ordinary": 0.75, "failure_recovery": 0.10, "stale": 0.075,
                       "stale_same_radio": 0.05, "restored": 0.025},
    "recovery_tilted": {"ordinary": 0.75, "failure_recovery": 0.10, "stale": 0.025,
                        "stale_same_radio": 0.025, "restored": 0.10},
}
FEATURES = ("sync", "ntp", "psds", "keepalive")
ACTIVE_POWER_MW = 300
ACTIVATION_MJ = 100


@dataclass(frozen=True)
class Stimulus:
    elapsed_ms: int
    duration_ms: int
    payload_bytes: int = 0
    source: str = "background"
    scenario: str = ""
    event: str = ""


@dataclass(frozen=True)
class Observation:
    name: str
    window_ms: int
    background: tuple


def merge(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = merged[-1][0], end
        else:
            merged.append((start, end))
    return merged


def intervals(events, tail_ms, window_ms):
    return merge(
        (event.elapsed_ms, min(window_ms, event.elapsed_ms + event.duration_ms + tail_ms))
        for event in events if event.elapsed_ms < window_ms
    )


def measures(intervals):
    return {"active_ms": sum(end - start for start, end in intervals), "activations": len(intervals)}


def summarize(stimuli, background, tail_ms, window_ms):
    state = measures(merge([*background, *intervals(stimuli, tail_ms, window_ms)]))
    active_energy = state["active_ms"] * ACTIVE_POWER_MW / 1_000
    activation_energy = state["activations"] * ACTIVATION_MJ
    return {
        **state,
        "active_component_mJ": active_energy,
        "activation_component_mJ": activation_energy,
        "illustrative_mJ": active_energy + activation_energy,
        "payload_bytes": sum(event.payload_bytes for event in stimuli),
    }


def read_observation(path, override=None):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream, skipinitialspace=True)
        if not reader.fieldnames or "elapsed_ms" not in reader.fieldnames:
            raise ValueError(f"{path}: missing elapsed_ms column")
        packet_times = []
        durations = set()
        for line, row in enumerate(reader, 2):
            try:
                timestamp = int(row["elapsed_ms"])
                length = int(row.get("duration_ms") or 0)
                if timestamp < 0 or length < 0:
                    raise ValueError("negative time or duration")
                packet_times.append(Stimulus(timestamp, length))
                if row.get("window_ms"):
                    durations.add(int(row["window_ms"]))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{path}:{line}: invalid elapsed_ms, duration_ms or window_ms") from exc
    if len(durations) > 1:
        raise ValueError(f"{path}: window_ms must be constant")
    inferred = max((event.elapsed_ms + max(1, event.duration_ms) for event in packet_times), default=0)
    window = override if override is not None else next(iter(durations), inferred)
    if window <= 0:
        raise ValueError(f"{path}: an empty trace requires --window-ms")
    if any(event.elapsed_ms >= window or event.elapsed_ms + event.duration_ms > window
           for event in packet_times):
        raise ValueError(f"{path}: a background event falls outside [0, {window})")
    return Observation(path.stem, window, tuple(packet_times))


def synthetic(window):
    yield Observation("no_background", window, ())
    for gap in (60_000, 20_000, 10_000, 5_000, 2_000, 500):
        events = tuple(Stimulus(time, 0) for time in range(0, window, gap))
        yield Observation(f"background_gap_{gap}ms", window, events)


def keepalive_row(fixture, version, scenario, backend):
    variant = "stock" if version == "upstream" else version
    return next(row for row in fixture["keepalive"]
                if (row["variant"], row["scenario"], row["backend"]) == (variant, scenario, backend))


def windows(optimum, phases):
    if optimum < 0:
        raise ValueError("Window is too short for the complete workload and tail")
    return sorted({((2 * phase + 1) * optimum) // (2 * phases) for phase in range(phases)})


def template(fixture, version, cohort, offsets, backend):
    stimuli = []
    for source, scenario in zip(FEATURES, COHORTS[cohort]):
        if scenario is None:
            continue
        if source == "keepalive":
            row = keepalive_row(fixture, version, scenario, backend)
            for receive in filter(None, row["udp"].split(";")):
                endpoint, seconds = receive.split("@")
                stimuli.append(Stimulus(offsets[source] + int(seconds) * 1_000, 0, 1, source,
                                        scenario, f"software_udp_{endpoint}"))
        else:
            recorded = fixture[source][version][scenario]["events"]
            for time, duration, size, transport, event in recorded:
                if transport == "cellular":
                    stimuli.append(Stimulus(offsets[source] + time, duration, size, source,
                                            scenario, event))
    return sorted(stimuli, key=lambda event: event.elapsed_ms)


def shifted(events, time):
    return [Stimulus(event.elapsed_ms + time, event.duration_ms, event.payload_bytes,
                     event.source, event.scenario, event.event) for event in events]


def assert_work(fixture, backend):
    rows = []
    for cohort, scenarios in COHORTS.items():
        for feature, case in zip(FEATURES, scenarios):
            if case is None:
                continue
            work = {}
            for version in VERSIONS:
                if feature == "keepalive":
                    info = keepalive_row(fixture, version, case, backend)
                    work[version] = {field: info[field] for field in (
                        "udp", "schedules", "fires", "send_failures", "dropped", "hardware_requests")}
                    continue
                work[version] = fixture[feature][version][case]["work"]
                if version == "upstream" and fixture[feature][version][case] != fixture[feature]["prior"][case]:
                    raise AssertionError(f"Stock and feature-specific prior disagree: {feature}/{case}")
            upstream, candidate = (work[version] for version in VERSIONS)
            if feature == "sync" and upstream["completions"] != candidate["completions"]:
                raise AssertionError("Sync successful content changed")
            if feature == "ntp":
                for variant in work.values():
                    if variant["gnss_injections"] != 1 or variant["suggestions"] != 1:
                        raise AssertionError(f"NTP consumer did not get a time sample: {case}")
            if feature == "psds":
                expected = 2 if case == "fresh_offline_demand" else 1
                if candidate["injections"] != expected:
                    raise AssertionError(f"PSDS useful work changed: {case}")
            if feature == "keepalive" and case == RESTORED:
                if candidate["udp"].split(";")[-3:] != ["C@50", "C@100", "C@150"]:
                    raise AssertionError("Missing newest-endpoint keepalive recovery")
            rows.append({
                "cohort": cohort, "source": feature, "scenario": case,
                **{version: json.dumps(work[version], sort_keys=True) for version in VERSIONS},
            })
    return rows


METRICS = ("active_ms", "activations", "active_component_mJ", "activation_component_mJ",
           "illustrative_mJ", "payload_bytes")


def replay(fixture, observations, phases, tails, layouts, backend):
    templates = {(layout, cohort, version): template(fixture, version, cohort, LAYOUTS[layout], backend)
                 for layout in layouts for cohort in COHORTS for version in VERSIONS}
    last_event = max(event.elapsed_ms + event.duration_ms
                     for events in templates.values() for event in events)
    # Use the same fully observed injection phases for all tails and workloads in a trace.
    pad = max(tails)
    runs, ledger = [], []
    for observation in observations:
        if observation.window_ms < last_event + 2 * pad:
            raise ValueError(f"{observation.name}: requires {last_event + 2 * pad} ms "
                             "to retain the leading context and complete final tail")
        anchors = [pad + offset for offset in windows(observation.window_ms - last_event - 2 * pad, phases)]
        backgrounds = {tail: intervals(observation.background, tail, observation.window_ms)
                       for tail in tails}
        baselines = {tail: measures(background) for tail, background in backgrounds.items()}
        for phase, anchor in enumerate(anchors):
            for layout in layouts:
                for cohort in COHORTS:
                    pair = {version: shifted(templates[layout, cohort, version], anchor)
                            for version in VERSIONS}
                    if observation is observations[0] and phase == 0:
                        for version, events in pair.items():
                            for event in events:
                                ledger.append(dict(observation=observation.name, layout=layout,
                                                   cohort=cohort, version=version, **event.__dict__))
                    for tail in tails:
                        base = baselines[tail]
                        states = {version: summarize(events, backgrounds[tail], tail, observation.window_ms)
                                  for version, events in pair.items()}
                        if cohort in ("ordinary", "failure_recovery") and states["upstream"] != states["candidate"]:
                            raise AssertionError(f"Unchanged control diverged: {cohort}")
                        runs.append({
                            "observation": observation.name, "window_ms": observation.window_ms,
                            "tail_ms": tail, "layout": layout, "cohort": cohort, "phase": phase,
                            "injection_ms": anchor, "background_events": len(observation.background),
                            "background_active_ms": base["active_ms"],
                            "background_activations": base["activations"],
                            **{f"{version}_{metric}": round(states[version][metric], 4)
                               for version in VERSIONS for metric in METRICS},
                            **{f"delta_{metric}": round(states["candidate"][metric] - states["upstream"][metric], 4)
                               for metric in METRICS},
                        })
    ledger.sort(key=lambda row: (row["observation"], row["layout"], row["cohort"], row["version"],
                                 row["elapsed_ms"]))
    return runs, ledger


def distribution(samples):
    columns = {}
    for metric in METRICS:
        values = [(row[f"delta_{metric}"], weight) for row, weight in samples]
        columns.update({
            f"mean_delta_{metric}": round(sum(value * weight for value, weight in values), 6),
            f"min_delta_{metric}": min(value for value, _ in values),
            f"max_delta_{metric}": max(value for value, _ in values),
        })
        if metric in ("active_ms", "activations", "illustrative_mJ"):
            for label, match in (("saved", lambda value: value < 0), ("equal", lambda value: value == 0),
                                 ("worse", lambda value: value > 0)):
                columns[f"{metric}_{label}_fraction"] = round(sum(
                    weight for value, weight in values if match(value)), 6)
    return columns


def analyze(runs, aggregate):
    buckets = defaultdict(lambda: defaultdict(list))
    dimensions = {row["observation"] for row in runs}
    for row in runs:
        tail, layout = row["tail_ms"], row["layout"]
        observation = row["observation"]
        buckets[observation, tail, layout][row["cohort"]].append(row)
        if aggregate and len(dimensions) > 1:
            buckets["all_observations", tail, layout][row["cohort"]].append(row)
            condition = observation.rsplit("-", 1)[-1]
            if condition in ("idle", "mixed"):
                buckets[f"all_{condition}", tail, layout][row["cohort"]].append(row)

    summary, sensitivity = [], []
    for (observation, tail, layout), cases in buckets.items():
        for profile, weights in ({name: {name: 1.0} for name in cases} | PROFILES).items():
            samples = []
            for cohort, weight in weights.items():
                counts = Counter(row["observation"] for row in cases[cohort])
                samples.extend((row, weight / (len(counts) * counts[row["observation"]]))
                               for row in cases[cohort])
            summary.append({
                "observation": observation, "tail_ms": tail, "layout": layout, "case_or_profile": profile,
                "observations": len({row["observation"] for row, _ in samples}),
                "paired_runs": len(samples), **distribution(samples),
            })
        # Ordinary and failure controls are neutral. Interpolate between stale and restored cases.
        for metric in ("active_ms", "activations", "illustrative_mJ"):
            means = {}
            for cohort in ("stale", "restored"):
                by_observation = defaultdict(list)
                for row in cases[cohort]:
                    by_observation[row["observation"]].append(row[f"delta_{metric}"])
                means[cohort] = statistics.mean(map(statistics.mean, by_observation.values()))
            before, after = means["stale"], means["restored"]
            crossover = -before / (after - before) if before != after else None
            sensitivity.append({
                "observation": observation, "tail_ms": tail, "layout": layout, "metric": metric,
                "stale_mean_delta": round(before, 6), "restored_mean_delta": round(after, 6),
                "restored_fraction_at_zero": round(crossover, 6)
                if crossover is not None and 0 <= crossover <= 1 else "",
            })
    return summary, sensitivity


def write_rows(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=HERE / "fixture-events.json")
    parser.add_argument("--trace", action="append", type=Path, default=[])
    parser.add_argument("--trace-dir", type=Path)
    parser.add_argument("--window-ms", type=int)
    parser.add_argument("--phases", type=int, default=12)
    parser.add_argument("--tails-ms", nargs="+", type=int, default=TAILS)
    parser.add_argument("--layouts", nargs="+", choices=LAYOUTS, default=list(LAYOUTS))
    parser.add_argument("--backend", choices=("system", "application"), default="system")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.phases < 1 or any(tail <= 0 for tail in args.tails_ms):
        parser.error("phases and tails must be positive")
    if args.window_ms is not None and args.window_ms <= 0:
        parser.error("window-ms must be positive")
    traces = args.trace + (sorted(args.trace_dir.glob("*.csv")) if args.trace_dir else [])
    if args.trace_dir and not traces:
        parser.error("--trace-dir contains no CSV traces")
    observations = ([read_observation(path, args.window_ms) for path in traces]
                    if traces else list(synthetic(args.window_ms or 300_000)))
    names = [item.name for item in observations]
    reserved = {"all_observations", "all_idle", "all_mixed"}
    if len(names) != len(set(names)) or reserved.intersection(names):
        parser.error("Observation names must be unique and cannot match aggregate names")
    fixture = json.loads(args.fixtures.read_text())
    work = assert_work(fixture, args.backend)
    runs, ledger = replay(fixture, observations, args.phases, args.tails_ms, args.layouts, args.backend)
    summary, sensitivity = analyze(runs, bool(traces))
    args.out.mkdir(parents=True, exist_ok=True)
    for filename, rows in {
        "runs.csv": runs, "events.csv": ledger, "work.csv": work, "summary.csv": summary,
        "sensitivity.csv": sensitivity, "keepalive.csv": fixture["keepalive"],
        "ntpwire.csv": fixture["ntpwire"],
    }.items():
        write_rows(args.out / filename, rows)
    print(f"{len(observations)} observations, {len(runs)} paired runs; outputs in {args.out}")


if __name__ == "__main__":
    main()
