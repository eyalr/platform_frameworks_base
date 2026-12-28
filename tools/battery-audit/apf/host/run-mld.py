#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Compare multicast listener report delivery when MLD offload is disabled."""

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
from packets import OUR_MAC, checksum, controls
from run import (Packet, Program, VERSIONS, check, compile_interpreter, counter_names, expect,
                 interpreter_self_test, replay)

from fixtures import ipv6, upstream_test_packet, write_packets
from replay_compiler import EXECUTABLE_BUDGETS, compile_variant, run_batch

VARIANTS = ("upstream", "work", "ra_only", "candidate")
HOP_PASS = "PASSED_IPV6_HOPOPTS"
REPORT_DROP = "DROPPED_IPV6_MLD_REPORT"


@dataclass(frozen=True)
class Profile:
    name: str
    ram: int
    cap: int
    learned: int
    opt_out: str | None = None


PROFILES = (
    Profile("2k-one", 2048, 2048, 1),
    Profile("2k-ten", 2048, 2048, 10),
    Profile("4k-ten", 4096, 4096, 10),
    Profile("4k-lock", 4096, 4096, 10, "--multicast-lock"),
    Profile("4k-mld-router-group", 4096, 4096, 10, "--joined-mld-router-group"),
    Profile("4k-all-router-group", 4096, 4096, 10, "--joined-all-router-group"),
    Profile("4k-no-monitor", 4096, 4096, 10, "--no-monitor"),
    Profile("4k-no-snapshot", 4096, 4096, 10, "--missing-multicast-snapshot"),
)


def update_icmp(frame):
    updated = bytearray(frame)
    updated[64:66] = bytes(2)
    body = updated[62:]
    pseudo_header = updated[22:54] + struct.pack("!I3xB", len(body), 58)
    struct.pack_into("!H", updated, 64, checksum(pseudo_header + body))
    return bytes(updated)


def replace(frame, offset, value):
    return frame[:offset] + value + frame[offset + len(value):]


def hop_packets(upstream):
    report = upstream_test_packet(upstream, "testMldV2ReportDropped", "pkt")
    second_record = report[-20:-1] + bytes([report[-1] ^ 1])
    two_records = replace(report + second_record, 68, b"\x00\x02")
    two_records = update_icmp(replace(two_records, 18, struct.pack("!H", len(two_records) - 54)))
    canonical = (
        ("report-aosp", report),
        ("report-two-records", two_records),
        ("report-capture-trailer", report + bytes.fromhex("61 d4 22 71")),
        ("report-l2-unicast", replace(report, 0, OUR_MAC)),
    )
    pass_cases = [
        ("report-v1", upstream_test_packet(upstream, "testMldV1ReportDropped", "pkt")),
        ("done-v1", upstream_test_packet(upstream, "testMldV1DoneDropped", "pkt")),
        ("query-v1", upstream_test_packet(upstream, "testMldV1GeneralQueryReplied", "pkt")),
        ("query-v2", upstream_test_packet(upstream, "testMldV2GeneralQueryReplied", "pkt")),
        ("query-group-v1", upstream_test_packet(upstream, "testMldV1GroupSpecificQueryPassed", "pkt")),
        ("query-group-v2", upstream_test_packet(upstream, "testMldV2GroupSpecificQueryPassed", "pkt")),
        ("other-hbh-option", replace(report, 56, b"\x03")),
        ("other-hbh-next-header", replace(report, 54, b"\x11")),
        ("other-router-alert", replace(report, 58, b"\x00\x01")),
        ("other-hbh-padding", replace(report, 60, b"\x00\x00")),
        ("other-hop-limit", replace(report, 21, b"\x40")),
        ("other-ipv6-destination", update_icmp(replace(report, 38, ipv6("ff02::17")))),
        ("wrong-ip-version", replace(report, 14, b"\x50")),
        ("other-icmpv6-code", update_icmp(replace(report, 63, b"\x01"))),
        ("zero-reported-records", update_icmp(replace(report, 68, b"\x00\x00"))),
        ("two-records-declared-one-present", update_icmp(replace(report, 68, b"\x00\x02"))),
        ("truncated-payload", report[:-1]),
        ("declared-payload-too-short", replace(report[:69], 18, b"\x00\x0f")),
        ("declared-payload-without-record", update_icmp(replace(report[:70], 18, b"\x00\x10"))),
    ]
    for classification, fixtures in (("report", canonical), ("hbh_control", pass_cases)):
        for name, frame in fixtures:
            yield Packet(name, classification, 0, "PASS", frame, HOP_PASS)


def build_programs(directory, roots, learned, profiles):
    jobs = {}
    for variant, root in roots.items():
        classes = directory / variant
        classes.mkdir()
        compile_variant(root, classes)
        for version in VERSIONS:
            for profile in profiles:
                path = directory / f"{variant}-{version}-{profile.name}.bin"
                options = ["--mld-report-monitor"] if profile.opt_out != "--no-monitor" else []
                if options and profile.opt_out:
                    options.append(profile.opt_out)
                jobs[version, profile, variant] = (path, "\t".join(map(str, (
                    classes, version, profile.ram, profile.cap, path, *options,
                    *learned[:profile.learned],
                ))))
    programs = {}
    for key, result in zip(jobs, run_batch(directory, [job for _, job in jobs.values()]), strict=True):
        _, profile, _ = key
        budget, length, admitted, estimate = result
        bytecode = jobs[key][0].read_bytes()
        check(0 < length == len(bytecode) <= budget <= min(profile.cap, profile.ram)
              and 0 <= admitted <= profile.learned, f"{key}: invalid compiler output")
        programs[key] = Program(profile.ram, budget, profile.cap, estimate, admitted,
                                profile.learned, bytecode)
    return programs


def verify_programs(engine, version, profile, group, counters, hop_frames, exact):
    baseline, candidate = group["ra_only"], group["candidate"]
    check(candidate.admitted_ra == baseline.admitted_ra,
          "MLDv2 classification changed RA admission")
    check(candidate.budget_bytes == baseline.budget_bytes, "APF program budgets differ")
    outcomes = {variant: {} for variant in VARIANTS}
    control_frames = tuple(
        Packet(control.name, "network_control", 0,
               "PASS" if control.counter.startswith("PASSED_") else "DROP",
               control.frame, control.counter, control.replies)
        for control in controls(version)
    )
    packets = (*hop_frames, *control_frames, *exact[:profile.learned])
    for packet in packets:
        for variant, program in group.items():
            result = replay(engine, version, program, packet, counters[variant])
            if packet.classification == "exact_duplicate":
                index = int(packet.name.rsplit("-", 1)[-1])
                dropped = index <= program.admitted_ra
                expect(result, "DROP" if dropped else "PASS",
                       "DROPPED_RA" if dropped else "PASSED_RA", ())
            elif packet.classification == "report" and variant == "candidate":
                dropped = result.verdict == "DROP"
                expect(result, "DROP" if dropped else "PASS", REPORT_DROP if dropped else HOP_PASS, ())
            elif packet.classification != "network_control" or profile.opt_out != "--multicast-lock":
                expect(result, packet.expected_roomy, packet.counter, packet.replies)
            outcomes[variant][packet.name] = result
        if packet.classification != "report":
            right = outcomes["candidate"][packet.name]
            for variant in VARIANTS[:-1]:
                if (packet.classification == "exact_duplicate"
                        and group[variant].admitted_ra != candidate.admitted_ra):
                    continue
                left = outcomes[variant][packet.name]
                check((left.verdict, left.counters, left.replies)
                      == (right.verdict, right.counters, right.replies),
                      f"{variant}/{packet.name}: verdict, counters or TX frames changed")
                if variant == "ra_only" and packet.classification == "network_control":
                    check(right.instructions <= left.instructions,
                          f"{packet.name}: extra non-HBH APF control instructions")
    active = {outcomes["candidate"][packet.name].verdict == "DROP" for packet in hop_frames
              if packet.classification == "report"}
    check(len(active) == 1, "Canonical reports had inconsistent outcomes")
    enabled, = active
    expect_passthrough = version == 4 or bool(profile.opt_out)
    if expect_passthrough or not enabled:
        check(not enabled and candidate.bytecode == baseline.bytecode,
              "The fallback program differs from the baseline")
    return enabled, outcomes, packets


def report(groups, summary, details, cost, fractions):
    table = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    table.writerow(("apf", "profile", "variant", "ram_bytes", "budget_bytes", "program_bytes",
                    "ra_rules", "report_host_pass", "reports", "other_host_pass", "tx_replies",
                    "instructions_reports", "instructions_hbh_controls", "instructions_network_controls",
                    "instructions_exact_ra"))
    detailed = csv.writer(details, delimiter="\t", lineterminator="\n") if details else None
    if detailed:
        detailed.writerow(("apf", "profile", "variant", "packet", "class", "verdict",
                           "counters", "instructions", "tx_frames_hex"))
    passes = {}
    for version, profile, group, outcomes, packets in groups:
        for variant, program in group.items():
            results = outcomes[variant]
            reports = {packet.name for packet in packets if packet.classification == "report"}
            total_host_pass = sum(out.verdict == "PASS" for out in results.values())
            report_pass = sum(results[name].verdict == "PASS" for name in reports)
            passes[version, profile.name, variant] = report_pass
            instructions = [sum(results[packet.name].instructions for packet in packets
                                if packet.classification == classification)
                            for classification in ("report", "hbh_control", "network_control",
                                                   "exact_duplicate")]
            table.writerow((version, profile.name, variant, profile.ram, program.budget_bytes,
                            len(program.bytecode), program.admitted_ra, report_pass, len(reports),
                            total_host_pass - report_pass, sum(len(out.replies) for out in results.values()),
                            *instructions))
            if detailed:
                for packet in packets:
                    out = results[packet.name]
                    detailed.writerow((version, profile.name, variant, packet.name, packet.classification,
                                       out.verdict, ",".join(f"{key}={val}" for key, val in out.counters.items()),
                                       out.instructions,
                                       ",".join(reply.hex() for reply in out.replies)))
    print("\nConstrained-cap sweep with 4 KiB of physical RAM and ten learned RAs")
    table.writerow(("apf", "caps", "classifier_enabled", "fallback", "first_enabled_cap"))
    table.writerows(summary)
    print("\nAvoided MLDv2 report deliveries over one exposure to each fixture")
    if cost is not None:
        print(f"Conditional energy uses {cost:g} mJ per isolated resume and the supplied fractions.")
        print("The scenario excludes APF, radio and host processing energy.")
    table.writerow(("apf", "profile", "baseline", "report_host_passes_avoided",
                    *(f"avoided_mJ_at_{fraction:g}_isolated" for fraction in fractions)))
    for (version, profile, variant), count in passes.items():
        if variant != "candidate":
            delta = count - passes[version, profile, "candidate"]
            table.writerow((version, profile, variant, delta,
                            *(f"{delta * cost * fraction:g}" for fraction in fractions)))
    print("A host delivery is a wake opportunity. Physical resumes and battery energy were unmeasured.")


def run_suite(args, directory):
    roots = {variant: getattr(args, variant).resolve() for variant in VARIANTS}
    counters = {variant: counter_names(root) for variant, root in roots.items()}
    engine = compile_interpreter(args.apf.resolve(), directory)
    print(f"AOSP APF interpreter fixture checks passed: {interpreter_self_test(engine, args.apf)}")
    learned = write_packets(directory, args.upstream)
    exact = tuple(Packet(f"exact-ra-{index:02}", "exact_duplicate", 0, "DROP", path.read_bytes())
                  for index, path in enumerate(learned, 1))
    hop_frames = tuple(hop_packets(args.upstream))
    sweeps = tuple(Profile(f"cap-{cap}", 4096, cap, 10) for cap in EXECUTABLE_BUDGETS)
    programs = build_programs(directory, roots, learned, (*PROFILES, *sweeps))
    rows = []
    summary = []
    for version in VERSIONS:
        enabled_caps = []
        for profile in (*PROFILES, *sweeps):
            try:
                group = {variant: programs[version, profile, variant] for variant in VARIANTS}
                enabled, outcomes, packets = verify_programs(
                    engine, version, profile, group, counters, hop_frames, exact,
                )
                if profile in PROFILES:
                    rows.append((version, profile, group, outcomes, packets))
                    if version != 4 and profile.name in ("2k-one", "4k-ten"):
                        check(enabled, "Missing canonical report suppression in available RAM")
                elif enabled:
                    enabled_caps.append(profile.cap)
            except ValueError as error:
                raise ValueError(f"{version}/{profile.name}: {error}") from error
        if version != 4:
            check(0 < len(enabled_caps) < len(sweeps), f"{version}: no constrained fallback boundary")
        summary.append((version, len(sweeps), len(enabled_caps), len(sweeps) - len(enabled_caps),
                        min(enabled_caps, default="")))
    return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apf", type=Path, help="AOSP hardware/google/apf checkout")
    parser.add_argument("upstream", type=Path, help="Stock NetworkStack checkout providing packet fixtures")
    parser.add_argument("work", type=Path, help="Published NetworkStack checkout with tighter RA admission")
    parser.add_argument("ra_only", type=Path, help="Candidate with its RA changes")
    parser.add_argument("candidate", type=Path, help="Corresponding checkout with MLDv2 classification")
    parser.add_argument("--details", type=Path, help="Write a per-packet TSV for named profiles")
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
    with TemporaryDirectory(prefix="apf-mld-") as directory:
        rows, summary = run_suite(args, Path(directory))
    if args.details:
        with args.details.open("w", newline="") as details:
            report(rows, summary, details, cost, fractions)
    else:
        report(rows, summary, None, cost, fractions)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"MLDv2 APF replay failed: {error}")
