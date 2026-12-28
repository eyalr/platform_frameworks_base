#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Replay quiet single-router RA refreshes with production APF generation and interpretation."""

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import (Packet, Program, TICKS_PER_SECOND, VERSIONS, check, compile_interpreter,
                 counter_names, decode, expect, interpreter_self_test, replay)

from fixtures import icmp_checksum, ipv6, router_advertisement
from replay_compiler import compile_variant, run_batch

RAM = 4096
PIO_OFFSET = 78  # The Source Link-Layer Address option precedes the PIO.
MINIMUM_LIFETIME = 180
EXPIRY_ROUTER = 300
PASSED_RA = "PASSED_RA"
DROPPED_RA = "DROPPED_RA"


@dataclass(frozen=True)
class Profile:
    frame: bytes
    prior_deadline: int
    candidate_deadline: int
    minimum: int = MINIMUM_LIFETIME


def pio(valid, preferred, prefix="2001:db8:1::"):
    return struct.pack("!BBBBIII", 3, 4, 64, 0xc0, valid, preferred, 0) + ipv6(prefix)


def ra(valid, preferred, extra_option=b"", router_lifetime=1800, router=1):
    base = router_advertisement(router)
    # Keep only the RA header and Source Link-Layer Address before inserting the options.
    frame = bytearray(base[:PIO_OFFSET] + pio(valid, preferred, f"2001:db8:{router:x}::")
                      + extra_option)
    struct.pack_into("!H", frame, 18, len(frame) - 54)
    struct.pack_into("!H", frame, 60, router_lifetime)
    return icmp_checksum(frame)


def profiles():
    return {
        "ordinary": Profile(ra(3600, 1800), EXPIRY_ROUTER, EXPIRY_ROUTER),
        "ignored-pio": Profile(ra(90, 60), 10, 255),
        "already-expired": Profile(ra(90, 3), 0, 0),
        "no-kernel-minimum": Profile(ra(90, 6), 1, 1, minimum=0),
        "at-accepted-threshold": Profile(ra(180, 6), 1, 1),
        "mixed-pios": Profile(ra(90, 60, pio(1800, 120, "2001:db8:2::")), 10, 20),
        "pref64": Profile(ra(90, 60, bytes.fromhex("260200080064ff9b0000000000000000")), 10, 10),
        "unknown-option": Profile(ra(90, 60, bytes.fromhex("fd01000000000000")), 10, 10),
        "invalid-pio": Profile(ra(1, 60), 10, 10),
        "no-accepted-finite-lifetime": Profile(ra(90, 60, router_lifetime=0), 10, 10),
        "no-finite-lifetime-with-infinite-pio": Profile(
            ra(90, 60, pio(0xffffffff, 0xffffffff, "2001:db8:2::"), router_lifetime=0), 10, 10
        ),
        "finite-lifetime-exceeds-apf-cap": Profile(
            ra(90, 60, pio(500000, 500000, "2001:db8:2::"), router_lifetime=0), 10, 10
        ),
    }


def build_programs(directory, roots, scenarios):
    training = {}
    for name, profile in scenarios.items():
        training[name] = directory / f"{name}.ra"
        training[name].write_bytes(profile.frame)
    jobs = {}
    for variant, root in roots.items():
        classes = directory / variant
        classes.mkdir()
        compile_variant(root, classes)
        for version in VERSIONS:
            for name, profile in scenarios.items():
                path = directory / f"{variant}-{version}-{name}.bin"
                jobs[version, name, variant] = (path, "\t".join(map(str, (
                    classes, version, RAM, RAM, path, "--process-ra",
                    f"--accept-ra-min-lft={profile.minimum}", training[name],
                ))))
    programs = {}
    for key, result in zip(jobs, run_batch(directory, [job for _, job in jobs.values()]),
                           strict=True):
        _, name, variant = key
        budget, length, admitted, estimated = result
        profile = scenarios[name]
        deadline = profile.candidate_deadline if variant == "candidate" else profile.prior_deadline
        bytecode = jobs[key][0].read_bytes()
        check(0 < length == len(bytecode) <= budget <= RAM and admitted == int(deadline > 0),
              f"{key}: unexpected RA admission or memory use")
        programs[key] = Program(RAM, budget, RAM, estimated, admitted, 1, bytecode)
    return programs


def check_capacity(directory):
    caps = (650, 680, 720, 800, 920, 1100, 1800)
    training = []
    for router in range(1, 5):
        path = directory / f"capacity-{router}.ra"
        path.write_bytes(ra(90, 60, router=router) if router == 4 else ra(3600, 1800, router=router))
        training.append(path)
    jobs = {}
    # ReplayBatch groups jobs by classpath before compiling.
    for variant in ("combined", "candidate"):
        for version in VERSIONS:
            for cap in caps:
                path = directory / f"capacity-{version}-{cap}-{variant}.bin"
                jobs[version, cap, variant] = "\t".join(map(str, (
                    directory / variant, version, RAM, cap, path, "--process-ra",
                    "--accept-ra-min-lft=180", "--mld-report-monitor", *training,
                )))
    results = dict(zip(jobs, run_batch(directory, list(jobs.values())), strict=True))
    for version in VERSIONS:
        counts = set()
        for cap in caps:
            combined = results[version, cap, "combined"]
            candidate = results[version, cap, "candidate"]
            counts.add(combined[2])
            check(combined == candidate,
                  f"{version}/{cap}: APF size/admission differs {combined} vs {candidate}")
        check(len(counts) > 1 and len(training) in counts,
              f"{version}: tight-cap checks did not cover different admission counts")
    return len(results) // 2


def run_packet(engine, version, program, names, frame, age, expected=None):
    case = Packet("quiet RA", "ra", age * TICKS_PER_SECOND, "PASS", frame)
    outcome = replay(engine, version, program, case, names)
    verdict = outcome.verdict if expected is None else expected
    expect(outcome, verdict, PASSED_RA if verdict == "PASS" else DROPPED_RA, ())
    return outcome


def check_boundaries(engine, programs, names, scenarios):
    probes = 0
    for (version, name, variant), program in programs.items():
        profile = scenarios[name]
        deadline = profile.candidate_deadline if variant == "candidate" else profile.prior_deadline
        ages = {0, deadline, deadline + 1}
        for age in sorted(ages):
            expected = "DROP" if deadline and age <= deadline else "PASS"
            run_packet(engine, version, program, names[variant], profile.frame, age, expected)
        probes += len(ages)
        combined = programs[version, name, "combined"]
        candidate = programs[version, name, "candidate"]
        check(len(candidate.bytecode) == len(combined.bytecode)
              and candidate.admitted_ra == combined.admitted_ra,
              f"{version}/{name}: APF program size or admission changed")
        if profile.candidate_deadline == profile.prior_deadline:
            check(candidate.bytecode == combined.bytecode,
                  f"{version}/{name}: baseline program changed for an ineligible case")
    return probes


def check_updates(engine, programs, names):
    changed_prefix = bytearray(ra(90, 60))
    changed_prefix[PIO_OFFSET + 20] ^= 1
    checks = (
        ("below threshold, same preferred lifetime", ra(179, 60), "DROP"),
        ("valid lifetime reaches threshold", ra(180, 60), "PASS"),
        ("PIO withdrawal", ra(0, 0), "PASS"),
        ("preferred lifetime increases", ra(90, 61), "PASS"),
        ("preferred lifetime reaches zero", ra(90, 0), "PASS"),
        ("routing lifetime sharply decreases", ra(90, 60, router_lifetime=599), "PASS"),
        ("routing withdrawal", ra(90, 60, router_lifetime=0), "PASS"),
        ("prefix changes", icmp_checksum(changed_prefix), "PASS"),
        ("different option length", ra(90, 60, bytes.fromhex("fd01000000000000")), "PASS"),
        ("truncated capture", ra(90, 60)[:-1], "PASS"),
    )
    for version in VERSIONS:
        candidate = programs[version, "ignored-pio", "candidate"]
        for label, frame, expected in checks:
            for age in (1, 255):
                try:
                    run_packet(engine, version, candidate, names["candidate"], frame, age, expected)
                except ValueError as error:
                    raise ValueError(f"{version}/{label}/age {age}: {error}") from error
        accepted = programs[version, "at-accepted-threshold", "candidate"]
        # The existing near-minimum rule tolerates a nonzero decrease at this age.
        run_packet(engine, version, accepted, names["candidate"], ra(179, 6), 1, "DROP")
        run_packet(engine, version, accepted, names["candidate"], ra(179, 6), 2, "PASS")
    return len(VERSIONS) * (2 * len(checks) + 2)


def quiet_stream(engine, version, program, names, frame):
    last_delivery = 0  # The initial RA has already been received and learned.
    passed = 0
    instructions = 0
    data = b""
    for count, timestamp in enumerate(range(30, 3601, 30), 1):
        verdict, data, replies, steps = engine.run(
            version, program.ram_bytes, program.bytecode, frame,
            (timestamp - last_delivery) * TICKS_PER_SECOND, data
        )
        instructions += steps
        if verdict == "PASS":
            passed += 1
            # A passed identical RA refreshes the rule with the same bytecode and a new age.
            last_delivery = timestamp
        values = decode(data, names)
        check(not replies and values.get("TOTAL_PACKETS") == count
              and values.get(PASSED_RA, 0) == passed
              and values.get(DROPPED_RA, 0) == count - passed,
              f"{version}/packet {count}: inconsistent quiet-stream counters or transmit")
    return passed, instructions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apf", type=Path)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("combined", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--resume-cost-mj", type=float,
                        help="Assumed energy cost of one isolated host resume")
    parser.add_argument("--isolated-fraction", type=float, default=1.0,
                        help="Assumed fraction of host deliveries that cause isolated resumes")
    args = parser.parse_args()
    if args.resume_cost_mj is not None and (
            not math.isfinite(args.resume_cost_mj) or args.resume_cost_mj < 0
            or not math.isfinite(args.resume_cost_mj * 120)):
        parser.error("--resume-cost-mj must be finite, nonnegative, and fit the trace total")
    if not math.isfinite(args.isolated_fraction) or not 0 <= args.isolated_fraction <= 1:
        parser.error("--isolated-fraction must be finite and between 0 and 1")
    roots = {name: getattr(args, name).resolve() for name in ("upstream", "combined", "candidate")}
    counters = {name: counter_names(root) for name, root in roots.items()}
    scenarios = profiles()
    with TemporaryDirectory(prefix="apf-quiet-ra-") as tmp:
        directory = Path(tmp)
        apf = args.apf.resolve()
        engine = compile_interpreter(apf, directory)
        native = interpreter_self_test(engine, apf)
        programs = build_programs(directory, roots, scenarios)
        capacity = check_capacity(directory)
        behavior = (check_boundaries(engine, programs, counters, scenarios)
                    + check_updates(engine, programs, counters))
        print(f"Native APF fixture checks passed: {native}")
        print(f"RA expiry and update checks passed: {behavior}")
        print(f"Constrained program size and admission checks passed: {capacity}")
        print("Host deliveries are wake opportunities. Physical resumes and energy were unmeasured.")
        header = "apf\tprofile\tvariant\tprogram_bytes\tra_rules\tframes\thost_deliveries\tinstructions"
        if args.resume_cost_mj is not None:
            print(f"Modeled resume energy assumes {args.resume_cost_mj:g} mJ per isolated resume "
                  f"and an isolated fraction of {args.isolated_fraction:g}.")
            header += "\tmodeled_resume_mj"
        print(header)
        for version in VERSIONS:
            for name in ("ordinary", "ignored-pio", "already-expired", "no-kernel-minimum"):
                for variant in roots:
                    program = programs[version, name, variant]
                    passed, instructions = quiet_stream(
                        engine, version, program, counters[variant], scenarios[name].frame
                    )
                    expected = 120
                    if name == "ordinary":
                        expected = 10
                    elif name == "ignored-pio" and variant == "candidate":
                        expected = 13
                    check(passed == expected, f"{version}/{name}/{variant}: unexpected delivery count")
                    row = (f"{version}\t{name}\t{variant}\t{len(program.bytecode)}\t"
                           f"{program.admitted_ra}\t120\t{passed}\t{instructions}")
                    if args.resume_cost_mj is not None:
                        energy = passed * args.isolated_fraction * args.resume_cost_mj
                        row += f"\t{energy:.6g}"
                    print(row)


if __name__ == "__main__":
    main()
