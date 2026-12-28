#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Replay generated Wi-Fi timelines with production APF compilation and interpretation."""

import argparse
from collections import Counter
from contextlib import ExitStack
import csv
from dataclasses import dataclass
from pathlib import Path
import runpy
import statistics
import sys
from tempfile import TemporaryDirectory

from awake import activity, energy_delta, load_awake
from workload import HOUR_MS, PROFILES, build_timing

VARIANTS = ("upstream", "prior", "current")
RESIDENCES_MS = (50, 250, 1000, 5000)
QUERY_REPLIED = "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED"
HBH_PASS = "PASSED_IPV6_HOPOPTS"
TWO_GROUPS = ("ff02::1:ff00:42", "ff02::1:ff12:3456")
# Illustrative cost inputs, not calibration. The no-cost and penalty-only columns
# expose how the sign changes as the assumed marginal host cost changes.
RESUME_MJ, ACTIVE_MW, OPCODE_NJ, REPLY_UJ = 1, 5, 1, 10


@dataclass(frozen=True)
class Snapshot:
    updates: int
    installed_s: int
    budget: int
    admitted: int
    learned: int
    bytecode: bytes

    def verify(self, ram):
        if not (0 < len(self.bytecode) <= self.budget <= ram
                and 0 <= self.admitted <= self.learned <= 10):
            raise ValueError(f"Invalid install snapshot at t={self.installed_s}s")


@dataclass(frozen=True)
class Outcome:
    verdict: str
    counter: str
    replies: tuple
    instructions: int


@dataclass
class Results:
    deliveries: list
    counters: Counter
    ops: int
    replies: int
    query_replies: int
    installs: int
    initial: Snapshot


def require(condition, label):
    if not condition:
        raise ValueError(label)


def fixture_frames(profile, variant_root, quiet, quiet_ra, controls, router_advertisement):
    canned = quiet["upstream_packets"](variant_root)
    canonical = {"v2-general": canned["v2-general"], "v1-general": canned["v1-general"],
                 "v2-report": canned["v2-report"]}
    for control in controls(profile.version):
        canonical[control.name] = control.frame
    for router in range(1, profile.routers + 1):
        frame = router_advertisement(router)
        if profile.mode == "short-pio":
            frame = quiet_ra["ra"](90, 60, router=router)
        canonical[f"ra-{router}"] = frame
    return canonical


def interpret(engine, profile, old, frame, timestamp, names, state, native):
    prior_data, prior_values, installed_at = state
    ticks = (timestamp - installed_at) * native.TICKS_PER_SECOND // 1000
    verdict, memory, replies, instructions = engine.run(
        profile.version, profile.ram, old.bytecode, frame, ticks, prior_data)
    values = native.decode(memory, names)
    require(values.get("FILTER_AGE_SECONDS", 0) == ticks // native.TICKS_PER_SECOND,
            "Interpreter filter age differs from the timed fixture")
    if profile.version != 4:
        require(values.get("FILTER_AGE_16384THS", 0) == ticks
                and values["APF_VERSION"] == profile.version, "Incorrect APF version or fine age")
    delta = {name: value - prior_values.get(name, 0) for name, value in values.items()
             if name not in native.NON_PACKET_COUNTERS and value != prior_values.get(name, 0)}
    size = (len(names) - 1) * 4
    require(delta.pop("TOTAL_PACKETS", 0) == 1 and list(delta.values()) == [1]
            and instructions > 0, f"Unexpected counter changes {delta}")
    counter, = delta
    require(counter.startswith("PASSED_" if verdict == "PASS" else "DROPPED_")
            and counter not in native.FAILURE_COUNTERS.values(),
            f"Inconsistent APF outcome {verdict}/{counter}")
    return Outcome(verdict, counter, replies, instructions), memory[-size:], values


def check_packet(profile, variant, kind, outcome, quiet, guard):
    if kind.startswith("ra-"):
        require(outcome.counter in {"DROPPED_RA", "PASSED_RA"} and not outcome.replies,
                f"Unexpected router outcome {outcome.counter}")
    elif kind == "v2-general":
        expected = profile.ram == 4096 or (
            variant == "current" and profile.version != 4 and profile.routers == 1 and not guard)
        # A memory-constrained multi-router program may decline the MLD rule.
        if profile.routers == 1 or variant != "current":
            require((outcome.counter == QUERY_REPLIED) == expected, "Unexpected MLD eligibility")
        if outcome.counter == QUERY_REPLIED:
            require(outcome.replies in ((quiet["expected_reply"](TWO_GROUPS),),
                                        (quiet["expected_reply"](TWO_GROUPS[::-1]),)),
                    "MLDv2 response bytes do not match fixture membership")
        else:
            require(outcome.counter == HBH_PASS and not outcome.replies, "MLD fallback lost query")
    elif kind in ("v1-general", "control-dhcp-for-host", "control-eapol",
                  "control-ipv4-unicast", "control-ipv6-unicast"):
        require(outcome.verdict == "PASS" and not outcome.replies, f"Required delivery lost: {kind}")
        if kind == "v1-general":
            require(outcome.counter == HBH_PASS, "MLDv1 query did not activate fallback")


def run_trace(engine, host, path, profile, variant, seed, timestamps, frames, names, quiet,
              native, detail):
    options = ["--nd-offload", "--ipv4-ping-offload", "--mld-report-monitor",
               "--quiet-mld", "--full-mld", f"--accept-ra-min-lft={profile.minimum}",
               *(f"--mld-group={group}" for group in TWO_GROUPS)]
    routers = (path.parent / f"{profile.name}-ra-{i}.bin"
               for i in range(1, profile.routers + 1))
    snapshot = Snapshot(*host.request("start", path, profile.version, profile.ram,
                                      profile.ram, "-", *options, *routers))
    snapshot.verify(profile.ram)
    initial = snapshot
    require(snapshot.installed_s == 0, "Initial program installed outside replay start")
    state = (b"", {}, 0)
    deliveries = []
    counters = Counter()
    ops = replies = query_replies = 0
    guard = False

    for timestamp, kind in timestamps:
        old = snapshot
        outcome, data, values = interpret(engine, profile, snapshot, frames[kind], timestamp,
                                           names, state, native)
        check_packet(profile, variant, kind, outcome, quiet, guard)
        if kind == "v1-general":
            guard = True
        if outcome.verdict == "PASS":
            deliveries.append(timestamp)
            if kind.startswith("ra-"):
                snapshot = Snapshot(*host.request("ra", timestamp // 1000, frames[kind].hex()))
                snapshot.verify(profile.ram)
                if snapshot.updates != old.updates:
                    require(snapshot.updates == old.updates + 1
                            and snapshot.installed_s == timestamp // 1000,
                            "Unordered APF install")
                    state = (*state[:2], timestamp)
        counters[kind, outcome.verdict] += 1
        ops += outcome.instructions
        replies += len(outcome.replies)
        query_replies += int(outcome.counter == QUERY_REPLIED)
        state = (data, values, state[2])
        if detail:
            detail.writerow((profile.name, seed, variant, timestamp, kind, outcome.verdict,
                             outcome.counter, outcome.instructions, len(outcome.replies),
                             len(old.bytecode), old.admitted, old.learned, old.updates,
                             snapshot.updates))

    return Results(deliveries, counters, ops, replies, query_replies,
                   snapshot.updates - initial.updates, initial)


def validate(profile, results):
    names = {kind for result in results.values() for kind, _ in result.counters}
    for kind in names:
        if kind.startswith("control-"):
            counts = {result.counters[kind, "PASS"] for result in results.values()}
            require(len(counts) == 1, f"Control delivery changed: {profile.name}/{kind}")
    if profile.name.startswith("full-mld") or profile.name == "legacy-v4":
        candidate, prior = results["current"], results["prior"]
        require(candidate.initial.bytecode == prior.initial.bytecode
                and candidate.deliveries == prior.deliveries and candidate.ops == prior.ops
                and candidate.replies == prior.replies and candidate.installs == prior.installs,
                f"Matched control diverged: {profile.name}")
    if profile.mode == "short-pio":
        candidate, prior = results["current"], results["prior"]
        kind = ("ra-1", "PASS")
        if profile.minimum:
            require(0 < candidate.counters[kind] < prior.counters[kind]
                    and candidate.installs < prior.installs, "Ignored prefix did not suppress refresh work")
        else:
            require(candidate.counters[kind] == prior.counters[kind]
                    and candidate.installs == prior.installs, "Accepted prefix refresh changed")
    if profile.mode == "no-querier":
        require(results["prior"].deliveries == results["current"].deliveries,
                "The offload changed host deliveries without query traffic")
    if profile.name == "capacity":
        candidate = results["current"]
        require(0 < candidate.initial.admitted < candidate.initial.learned == 10,
                "The ten-router profile did not put pressure on APF memory")
        require(candidate.counters["v2-general", "PASS"] > 0, "No capacity fallback exercised")


def measure(profile, seed, timestamps, windows, results, summary, differences):
    comparisons = {}
    for residence in RESIDENCES_MS:
        baseline = activity([], windows, residence, HOUR_MS)
        current = activity(results["current"].deliveries, windows, residence, HOUR_MS)
        for variant, result in results.items():
            model = activity(result.deliveries, windows, residence, HOUR_MS)
            summary.writerow((profile.name, seed, variant, profile.version, profile.ram,
                              residence, len(timestamps), len(windows), len(result.deliveries),
                              result.query_replies, result.counters["v2-report", "PASS"],
                              sum(n for (kind, verdict), n in result.counters.items()
                                  if kind.startswith("ra-") and verdict == "PASS"),
                              result.ops, result.replies, result.installs,
                              model.covered_deliveries, baseline.resumes, model.resumes,
                              baseline.awake_ms, model.awake_ms, result.initial.admitted))
            if variant == "current":
                continue
            resumes = model.resumes - current.resumes
            awake = model.awake_ms - current.awake_ms
            added_ops = results["current"].ops - result.ops
            added_replies = results["current"].replies - result.replies
            values = (resumes, awake, added_ops, added_replies)
            overhead = -energy_delta(*values, 0, 0, OPCODE_NJ, REPLY_UJ)
            illustrative = energy_delta(*values, RESUME_MJ, ACTIVE_MW, OPCODE_NJ, REPLY_UJ)
            break_even = f"{max(0, overhead) / resumes:.6f}" if resumes > 0 else "NA"
            differences.writerow((profile.name, seed, variant, residence, *values,
                                  f"{overhead:.6f}", f"{illustrative:.6f}",
                                  break_even))
            comparisons[variant, residence] = (resumes, awake, illustrative)
    return comparisons


def writer(stack, path, header):
    output = csv.writer(stack.enter_context(path.open("w", newline="", encoding="utf-8")),
                        delimiter="\t", lineterminator="\n")
    output.writerow(header.split())
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interpreter", type=Path)
    for variant in VARIANTS:
        parser.add_argument(variant, type=Path)
    parser.add_argument("--audit", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Folder containing the existing apf/run.py and host helpers")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seeds", type=int, nargs="+", default=(11, 23, 37, 51, 71, 97, 113, 137))
    parser.add_argument("--awake-tsv", type=Path,
                        help="Replace generated awake windows with start_ms/end_ms TSV")
    parser.add_argument("--packet-log", action="store_true", help="Export first seed's packet events")
    args = parser.parse_args()
    awake_override = load_awake(args.awake_tsv, HOUR_MS) if args.awake_tsv else None
    roots = {name: getattr(args, name).resolve() for name in VARIANTS}
    if len(args.seeds) != len(set(args.seeds)):
        parser.error("seeds must be distinct")

    audit = args.audit.resolve()
    sys.path[:0] = [str(audit), str(audit / "host")]
    import run as native
    from fixtures import router_advertisement
    from host_live import TimedReplay, compile_live
    from packets import controls

    quiet = runpy.run_path(str(audit / "host/run-quiet.py"))
    quiet_ra = runpy.run_path(str(audit / "host/run-quiet-ra.py"))
    counter_names = {name: native.counter_names(root) for name, root in roots.items()}
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []

    with ExitStack() as stack:
        build = Path(stack.enter_context(TemporaryDirectory(prefix="apf-mixed-")))
        engine = native.compile_interpreter(args.interpreter.resolve(), build)
        fixture_count = native.interpreter_self_test(engine, args.interpreter)
        print(f"Passed {fixture_count} upstream interpreter fixtures")
        classes = {}
        for name, root in roots.items():
            directory = build / name
            directory.mkdir()
            compile_live(root, audit / "host", directory)
            classes[name] = directory
        host = stack.enter_context(TimedReplay(classes.values()))
        summary = writer(stack, args.output / "runs.tsv",
                         "profile seed variant version ram residence_ms input_packets "
                         "awake_windows deliveries query_replies report_deliveries ra_deliveries "
                         "opcodes firmware_replies "
                         "installs covered_deliveries background_resumes total_resumes "
                         "background_awake_ms total_awake_ms initial_ra_filters")
        differences = writer(stack, args.output / "deltas.tsv",
                             "profile seed reference residence_ms resumes_saved awake_ms_saved "
                             "extra_opcodes extra_replies added_firmware_mj illustrative_savings_mj "
                             "fixed_resume_breakeven_mj")
        detail = writer(stack, args.output / "packets.tsv",
                        "profile seed variant time_ms packet verdict counter instructions "
                        "replies program_bytes ra_admitted ra_learned install_before install_after"
                        ) if args.packet_log else None
        window_log = writer(stack, args.output / "awake.tsv",
                            "profile seed start_ms end_ms")

        for profile in PROFILES:
            packets = fixture_frames(profile, roots["upstream"], quiet, quiet_ra, controls,
                                     router_advertisement)
            for i in range(1, profile.routers + 1):
                (build / f"{profile.name}-ra-{i}.bin").write_bytes(packets[f"ra-{i}"])
            for seed in args.seeds:
                timestamps, windows = build_timing(profile, seed)
                if awake_override is not None:
                    windows = awake_override
                for start, end in windows:
                    window_log.writerow((profile.name, seed, start, end))
                results = {
                    name: run_trace(engine, host, classes[name], profile, name, seed, timestamps,
                                    packets, counter_names[name], quiet, native,
                                    detail if seed == args.seeds[0] else None)
                    for name in VARIANTS
                }
                validate(profile, results)
                models = measure(profile, seed, timestamps, windows, results, summary, differences)
                rows.append((profile.name, results, models))
            print(f"Passed {profile.name} with {len(args.seeds)} matched timing seeds", flush=True)

    print("Medians at 250 ms residence across the generated seeds")
    print("profile deliveries-U/P/C query-replies-U/P/C saved-resumes-vs-U/P "
          "awake-ms-saved-vs-U/P illustrative-mJ-saved-vs-U/P")
    for profile in PROFILES:
        group = [(results, models) for name, results, models in rows if name == profile.name]
        delivered = [statistics.median(len(results[name].deliveries) for results, _ in group)
                     for name in VARIANTS]
        query_replies = [statistics.median(results[name].query_replies for results, _ in group)
                         for name in VARIANTS]
        model = [[statistics.median(models[name, 250][i] for _, models in group)
                  for name in VARIANTS[:2]] for i in range(3)]
        print(profile.name, *("/".join(f"{v:.4g}" for v in series)
                              for series in (delivered, query_replies, *model)))


if __name__ == "__main__":
    main()
