#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Compare APF duplicate RA delivery with equal rule admission and sweep constrained budgets."""

import argparse
import csv
from dataclasses import dataclass
import math
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packets import OUR_MAC, controls, ipv6
from run import (Packet, Program, TICKS_PER_SECOND, VERSIONS, check, compile_interpreter,
                 counter_names, expect, interpreter_self_test, read_packets, replay)

from fixtures import icmp_checksum, router_advertisement, upstream_test_packet, write_packets

from replay_compiler import EXECUTABLE_BUDGETS, compile_variant, run_batch
VARIANTS = ("upstream", "work", "roomy")
RAM = 4096
ALT_TRAILER = bytes.fromhex("67 10 21 7f 77 d8 9a 0b")


@dataclass(frozen=True)
class Probe:
    packet: Packet
    original_drop: bool = False
    equivalent_drop: bool = False
    rule_index: int = 0


def ra_probe(name, frame, rule, kind="changed_ra", age=1, original=False, equivalent=False):
    packet = Packet(name, kind, age * TICKS_PER_SECOND, "DROP" if original or equivalent
                    else "PASS", frame)
    return Probe(packet, original, equivalent, rule)


def changed_bytes(frame, offset, value):
    updated = bytearray(frame)
    updated[offset:offset + len(value)] = value
    return icmp_checksum(updated)


def append_option(frame, option):
    updated = bytearray(frame + option)
    struct.pack_into("!H", updated, 18, len(updated) - 54)
    return icmp_checksum(updated)


def declared_length(frame):
    return 54 + int.from_bytes(frame[18:20], "big")


def pio_position(frame):
    offset = 70
    while offset < len(frame):
        size = frame[offset + 1] * 8
        check(size > 0 and offset + size <= len(frame), "Bad fixture option length")
        if frame[offset] == 3 and size == 32:
            return offset
        offset += size
    return None


def observed_trailer(upstream):
    frame = upstream_test_packet(upstream, "testRaFilterHandleTrailingBytes", "ra1")
    check(len(frame) > declared_length(frame), "Upstream capture has no trailer")
    return frame


def ra_probes(frame, index):
    core = frame[:declared_length(frame)]
    trailer = frame[len(core):]
    prefix = pio_position(core)

    def probe(name, data, **kwargs):
        return ra_probe(f"{name}-{index + 1:02}", data, index, **kwargs)

    yield probe("exact", frame, kind="exact_duplicate", original=True)
    yield probe("different-trailer-length", core if trailer else core + ALT_TRAILER,
                kind="equivalent_duplicate", equivalent=True)
    if trailer:
        yield probe("same-length-changed-trailer", core + bytes(x ^ 1 for x in trailer),
                    kind="equivalent_duplicate", original=True)
    if prefix is not None:
        reserved = bytes(byte ^ 0x55 for byte in core[prefix + 12:prefix + 16])
        yield probe("pio-reserved2", changed_bytes(core, prefix + 12, reserved) + trailer,
                    kind="equivalent_duplicate", equivalent=True)
        yield probe("changed-prefix", changed_bytes(core, prefix + 16,
                    bytes([core[prefix + 16] ^ 1])) + trailer)
        yield probe("changed-pio-flags", changed_bytes(core, prefix + 3,
                    bytes([core[prefix + 3] ^ 0x40])) + trailer)
        if any(core[prefix + 4:prefix + 12]):
            yield probe("withdrawn-pio", changed_bytes(core, prefix + 4, bytes(8)) + trailer)
        yield probe("malformed-pio-length", changed_bytes(core, prefix + 1, b"\x03") + trailer)
    yield probe("changed-header-flags", changed_bytes(core, 59, bytes([core[59] ^ 0x80])) + trailer)
    if core[60:62] != b"\xff\xff":
        yield probe("changed-router-lifetime", changed_bytes(core, 60, b"\xff\xff") + trailer)
    if any(core[60:62]):
        yield probe("withdrawn-router", changed_bytes(core, 60, b"\x00\x00") + trailer)
    yield probe("expired", frame, age=65536)
    yield probe("expired-different-trailer-length", core if trailer else core + ALT_TRAILER,
                age=65536)
    # Give the frame an extra well-formed option inside IPv6 so a longer frame
    # may only be suppressed when the IPv6-declared length also matches.
    yield probe("changed-ipv6-payload-length", append_option(core, b"\xfa\x01" + bytes(6)))
    yield probe("truncated-ipv6-payload", core[:-1])


def controls_for(version):
    for control in controls(version):
        verdict = "PASS" if control.counter.startswith("PASSED_") else "DROP"
        yield Probe(Packet(control.name, "control", 0, verdict, control.frame,
                           control.counter, control.replies))
    echo = ipv6(OUR_MAC, "fe80::42", 58, b"\x80" + bytes(95), 2)
    yield Probe(Packet("control-ipv6-long-echo", "control", 0, "PASS", echo, "PASSED_IPV6_ICMP"))


def build_programs(directory, roots, training, burst_training, previous_learned, budgets):
    jobs = {}
    for variant, root in zip(VARIANTS, roots, strict=True):
        classes = directory / variant
        classes.mkdir()
        compile_variant(root, classes)
        for version in VERSIONS:
            for name, learned in training.items():
                jobs[version, name, RAM, variant] = classes, (), learned
            for name, learned in burst_training.items():
                jobs[version, name, RAM, variant] = classes, ("--process-ra",), learned
            if variant != "upstream":
                for cap in budgets:
                    jobs[version, "sweep", cap, variant] = classes, (), previous_learned
    lines = []
    paths = {}
    for index, ((version, _, cap, _), (classes, options, learned)) in enumerate(jobs.items()):
        path = directory / f"{index}.bin"
        paths[index] = path
        lines.append("\t".join(map(str, (classes, version, RAM, cap, path, *options, *learned))))
    programs = {}
    for index, (key, result) in enumerate(zip(jobs, run_batch(directory, lines), strict=True)):
        budget, length, admitted, estimate = result
        bytecode = paths[index].read_bytes()
        count = len(jobs[key][2])
        check(0 <= admitted <= count and 0 < length == len(bytecode) <= budget <= key[2],
              f"{key}: invalid APF compiler output")
        programs[key] = Program(RAM, budget, key[2], estimate, admitted, count, bytecode)
    return programs


def burst_sequences(directory, captured):
    initial = captured[:declared_length(captured)]
    prefix = pio_position(initial)
    trailer = captured[len(initial):]
    # Each new trailer length is observable to the prior filter. Mix in Reserved2
    # changes and repeat each complete frame before introducing the next variant.
    variants = [captured]
    for size in (4, 8, 12, 16, 20):
        padding = (trailer + ALT_TRAILER * 3)[:size]
        reserved = size.to_bytes(4, "big")
        variants.append(changed_bytes(initial, prefix + 12, reserved) + padding)
    sequences = {
        "burst-stable": (initial,) * 12,
        "burst-alternating": (captured, initial) * 6,
        "burst-varying": tuple(frame for frame in variants for _ in range(2)),
    }
    stages = {}
    for name, packets in sequences.items():
        seen = list(dict.fromkeys((initial, *packets)))
        check(len(seen) <= 10, f"{name}: exceeds the production cache size")
        learned = []
        for count, frame in enumerate(seen, 1):
            path = directory / f"{name}-{count}.ra"
            path.write_bytes(frame)
            learned.append(path)
            stages[f"{name}-{count}"] = tuple(learned)
    return initial, sequences, stages


def run_bursts(engine, names, programs, initial, sequences):
    rows = []
    for version in VERSIONS:
        for name, frames in sequences.items():
            for variant in VARIANTS:
                seen = {initial}
                stage_count = len(set((initial, *frames)))
                stages = [programs[version, f"{name}-{count}", RAM, variant]
                          for count in range(1, stage_count + 1)]
                for count, program in enumerate(stages, 1):
                    expected = 1 if variant == "roomy" else count
                    check(program.admitted_ra == expected,
                          f"{version}/{name}/{variant}: expected {expected} admitted at stage {count}")
                results = []
                for step, frame in enumerate(frames, 1):
                    repeat = frame in seen
                    # Compare traffic classes across all builds, even when a prior
                    # build has learned a second entry for the same initial RA.
                    kind = "exact_duplicate" if frame == initial else "equivalent_duplicate"
                    probe = ra_probe(f"step-{step:02}", frame, 0, kind=kind, original=repeat,
                                     equivalent=not repeat)
                    current = stages[len(seen) - 1]
                    pair, = run_probes(engine, names, current, variant, version, (probe,))
                    results.append(pair)
                    if pair[1].verdict == "PASS":
                        seen.add(frame)
                rows.append((version, name, variant, stages[len(seen) - 1], results))
    return rows


def run_probes(engine, names, program, variant, version, probes):
    for probe in probes:
        packet = probe.packet
        try:
            outcome = replay(engine, version, program, packet, names[variant])
            if packet.counter:
                expect(outcome, packet.expected_roomy, packet.counter, packet.replies)
            else:
                drops = probe.original_drop or (variant == "roomy" and probe.equivalent_drop)
                verdict = "DROP" if drops and probe.rule_index < program.admitted_ra else "PASS"
                expect(outcome, verdict, "DROPPED_RA" if verdict == "DROP" else "PASSED_RA", ())
        except ValueError as error:
            raise ValueError(f"{version}/{variant}/{program.clamp_bytes}/{packet.name}: {error}") from error
        yield packet, outcome


def check_sweep(engine, names, programs, budgets, probes):
    checked = 0
    for version in VERSIONS:
        previous = {variant: 0 for variant in VARIANTS[1:]}
        version_probes = (*probes, *controls_for(version))
        for cap in budgets:
            group = {v: programs[version, "sweep", cap, v] for v in VARIANTS[1:]}
            check(group["roomy"].admitted_ra >= group["work"].admitted_ra,
                  f"{version}/{cap}: coverage regressed")
            for variant, program in group.items():
                check(program.budget_bytes == cap and program.admitted_ra >= previous[variant],
                      f"{version}/{variant}/{cap}: bad budget or nonmonotonic coverage")
                previous[variant] = program.admitted_ra
                for _ in run_probes(engine, names, program, variant, version, version_probes):
                    checked += 1
    print(f"Constrained APF coverage checked at {len(budgets)} caps per version "
          f"({checked} packet replays across work and roomy)")


def report(groups, details, cost, fractions):
    table = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    detail_table = csv.writer(details, delimiter="\t", lineterminator="\n") if details else None
    table.writerow(("apf", "training", "variant", "budget_bytes", "program_bytes", "ra_rules",
                    "exact_duplicate_host_pass", "equivalent_duplicate_host_pass",
                    "total_host_pass", "frames", "tx_replies", "apf_instructions",
                    "instructions_exact", "instructions_equivalent", "instructions_changed",
                    "instructions_controls"))
    if detail_table:
        detail_table.writerow(("apf", "training", "variant", "packet", "class",
                               "age_ticks_16384_per_s", "verdict", "instructions", "counters",
                               "tx_frames_hex"))
    comparisons = {}
    for version, profile, variant, program, results in groups:
        host_pass = sum(outcome.verdict == "PASS" for _, outcome in results)
        comparisons[version, profile, variant] = host_pass
        duplicate_passes = [sum(out.verdict == "PASS" and packet.classification == kind
                                for packet, out in results)
                            for kind in ("exact_duplicate", "equivalent_duplicate")]
        instructions = [sum(out.instructions for packet, out in results if packet.classification == kind)
                        for kind in ("exact_duplicate", "equivalent_duplicate", "changed_ra", "control")]
        table.writerow((version, profile, variant, program.budget_bytes, len(program.bytecode),
                        program.admitted_ra, *duplicate_passes, host_pass, len(results),
                        sum(len(out.replies) for _, out in results), sum(instructions), *instructions))
        if detail_table:
            for packet, out in results:
                detail_table.writerow((version, profile, variant, packet.name, packet.classification,
                                       packet.age_ticks, out.verdict, out.instructions,
                                       ",".join(f"{key}={value}" for key, value in out.counters.items()),
                                       ",".join(reply.hex() for reply in out.replies)))
    print("\nAvoided host deliveries across the individual fixture sets and RA bursts")
    if cost is not None:
        print(f"Conditional energy uses {cost:g} mJ per isolated resume and the supplied fractions.")
    print("A host delivery is a wake opportunity. Physical resumes and battery energy were unmeasured.")
    print("The scenario excludes APF, radio and host processing energy.")
    table.writerow(("apf", "training", "baseline", "host_passes_avoided",
                    *(f"avoided_mJ_at_{fraction:g}_isolated" for fraction in fractions)))
    for (version, profile, variant), count in comparisons.items():
        if variant != "roomy":
            delta = count - comparisons[version, profile, "roomy"]
            table.writerow((version, profile, variant, delta,
                            *(f"{delta * cost * fraction:g}" for fraction in fractions)))


def run_suite(args, directory):
    roots = [getattr(args, variant).resolve() for variant in VARIANTS]
    names = {variant: counter_names(root) for variant, root in zip(VARIANTS, roots, strict=True)}
    engine = compile_interpreter(args.apf.resolve(), directory)
    print(f"AOSP APF interpreter fixture checks passed: {interpreter_self_test(engine, args.apf)}")
    original_learned = write_packets(directory, args.upstream)
    previous_frames = [path.read_bytes() for path in original_learned]
    synthetic = append_option(router_advertisement(3), b"\xfa\x01" + bytes(6))
    captured = observed_trailer(args.upstream)
    synthetic_reserved = changed_bytes(synthetic, pio_position(synthetic) + 12, b"\x88\xc3\x12\x34")
    profiles = {
        "single-unpadded": (synthetic,),
        "single-padded": (synthetic + ALT_TRAILER,),
        "single-reserved2": (synthetic_reserved,),
        "single-aosp-unpadded": (captured[:declared_length(captured)],),
        "single-aosp-captured": (captured,),
        "ten-mixed": (captured, synthetic, *previous_frames[0:2], *previous_frames[4:10]),
    }
    training = {}
    for profile, frames in profiles.items():
        training[profile] = []
        for index, frame in enumerate(frames):
            path = directory / f"{profile}-{index}.ra"
            path.write_bytes(frame)
            training[profile].append(path)
    budgets = EXECUTABLE_BUDGETS
    initial, bursts, burst_training = burst_sequences(directory, captured)
    programs = build_programs(directory, roots, training, burst_training, original_learned, budgets)
    extra_sweep_probes = tuple(probe for index, frame in enumerate(previous_frames)
                              for probe in ra_probes(frame, index))
    prior_sweep_probes = tuple(
        Probe(packet, packet.expected_roomy == "DROP", rule_index=int(packet.name[-2:]) - 1)
        for packet in read_packets(directory)
    )
    check_sweep(engine, names, programs, budgets, (*extra_sweep_probes, *prior_sweep_probes))
    rows = []
    for version in VERSIONS:
        for profile, frames in profiles.items():
            probes = [probe for index, frame in enumerate(frames) for probe in ra_probes(frame, index)]
            if profile in ("single-unpadded", "single-padded"):
                train = frames[0]
                alternate = synthetic + ALT_TRAILER if train == synthetic else synthetic
                probes.extend([
                    ra_probe("expiry-at-boundary", alternate, 0, age=150,
                             kind="equivalent_duplicate", equivalent=True),
                    ra_probe("expiry-past-boundary", alternate, 0, age=151),
                ])
            probes.extend(controls_for(version))
            check(len({(probe.packet.frame, probe.packet.age_ticks) for probe in probes}) == len(probes),
                  f"{profile}: repeated exposure to the same fixture and age")
            baseline_controls = {}
            for variant in VARIANTS:
                program = programs[version, profile, RAM, variant]
                check(program.admitted_ra == len(frames),
                      f"{version}/{profile}/{variant}: not all RA rules fit at 4 KiB")
                outcomes = list(run_probes(engine, names, program, variant, version, probes))
                for packet, out in outcomes:
                    if packet.classification != "control":
                        continue
                    if variant != "roomy":
                        older = baseline_controls.get(packet.name, out.instructions)
                        baseline_controls[packet.name] = min(older, out.instructions)
                    else:
                        check(out.instructions <= baseline_controls[packet.name],
                              f"{version}/{profile}/{packet.name}: extra APF control instructions")
                rows.append((version, profile, variant, program, outcomes))
    return rows + run_bursts(engine, names, programs, initial, bursts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apf", type=Path, help="AOSP hardware/google/apf checkout")
    for variant in VARIANTS:
        parser.add_argument(variant, type=Path, help=f"{variant} NetworkStack checkout")
    parser.add_argument("--details", type=Path, help="Write a roomy per-packet TSV")
    parser.add_argument("--resume-cost-mj", type=float, help="Assumed cost of one isolated resume")
    parser.add_argument("--isolated-fraction", type=float, action="append",
                        help="Assumed isolated resume fraction, repeatable (default 0, 0.25, 1)")
    args = parser.parse_args()
    cost = args.resume_cost_mj
    fractions = args.isolated_fraction or ([0, 0.25, 1] if cost is not None else [])
    if cost is not None and (not math.isfinite(cost) or cost < 0):
        parser.error("--resume-cost-mj must be finite and nonnegative")
    if fractions and cost is None:
        parser.error("--isolated-fraction requires --resume-cost-mj")
    if not all(0 <= fraction <= 1 for fraction in fractions):
        parser.error("--isolated-fraction must be between zero and one")
    with TemporaryDirectory(prefix="apf-roomy-") as directory:
        rows = run_suite(args, Path(directory))
    if args.details:
        with args.details.open("w", newline="") as details:
            report(rows, details, cost, fractions)
    else:
        report(rows, None, cost, fractions)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Roomy APF replay failed: {error}")
