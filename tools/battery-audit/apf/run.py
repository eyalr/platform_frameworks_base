#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Replay compiled Android NetworkStack APF programs in the AOSP C interpreter."""

import argparse
import csv
import ctypes as ct
from dataclasses import dataclass
from decimal import Decimal
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory

# Do not create __pycache__ in the audit source tree.
sys.dont_write_bytecode = True
from packets import controls

HERE = Path(__file__).resolve().parent
VARIANTS = ("upstream", "prior", "work")
VERSIONS = (4, 6000, 6100)
TICKS_PER_SECOND = 16384
NON_PACKET_COUNTERS = {
    "ENDIANNESS", "APF_PROGRAM_ID", "APF_VERSION", "FILTER_AGE_SECONDS", "FILTER_AGE_16384THS",
}
REPLAY_FAULTS = {None: 0, "allocate": 1, "transmit": 2}
FAILURE_COUNTERS = {"allocate": "PASSED_ALLOCATE_FAILURE", "transmit": "PASSED_TRANSMIT_FAILURE"}


def check(condition, error):
    if not condition:
        raise ValueError(error)


def compile_interpreter(apf, build):
    cc = shlex.split(os.environ.get("CC", "cc"))
    flags = ["-std=gnu11", "-O2", "-fPIC", "-I", str(apf)]
    renamed = ["apf_run", "apf_version", "apf_internal_do_transmit_buffer",
               "apf_internal_csum_and_return_dscp", "apf_internal_calc_csum",
               "apf_internal_match_names", "apf_internal_match_single_name"]
    objects = []
    for version, directory, definitions in [
        ("4", "v4", ["accept_packet=apfv4__accept_packet", "APF_FRAME_HEADER_SIZE=14"]),
        ("6", "v6", [f"{name}=apfv6__{name}" for name in renamed]),
        ("61", "v6.1", [f"{name}=apfv61__{name}" for name in renamed]),
    ]:
        obj = build / f"apf{version}.o"
        subprocess.run([*cc, *flags, "-DAPF_TRACE_HOOK=apf_trace_hook",
                        *(f"-D{pair}" for pair in definitions),
                        "-c", apf / directory / "apf_interpreter.c", "-o", obj], check=True)
        objects.append(obj)
    allocator = build / "allocator.o"
    subprocess.run([*cc, *flags, "-Dapf_allocate_buffer=aosp_test_allocate_buffer",
                    "-Dapf_transmit_buffer=aosp_test_transmit_buffer",
                    "-c", apf / "next/test_buf_allocator.c", "-o", allocator], check=True)
    library = build / "replay.so"
    subprocess.run([*cc, *flags, "-shared", "-Wl,--no-undefined", *objects, allocator,
                    HERE / "native/replay.c", "-o", library], check=True)
    return Interpreter(library)


class Interpreter:
    def __init__(self, library):
        self.lib = ct.CDLL(library)
        self.lib.replay_packet.restype = ct.c_int
        self.lib.replay_packet.argtypes = [
            ct.c_uint32, ct.POINTER(ct.c_uint32), ct.c_uint32, ct.c_uint32, ct.c_char_p,
            ct.c_uint32, ct.c_uint32, ct.c_uint32, ct.POINTER(ct.c_uint32),
        ]
        self.lib.replay_reply.restype = ct.c_void_p
        self.lib.replay_reply.argtypes = [ct.c_uint32, ct.POINTER(ct.c_uint32)]
        self.lib.replay_clear_replies.restype = None
        self.lib.replay_clear_replies.argtypes = []

    def run(self, version, ram_size, program, packet, age_ticks, initial_data=b"", *, fault=None):
        check(14 <= len(packet) and len(program) + len(initial_data) <= ram_size,
              "Invalid frame size or APF memory layout")
        check(version == 4 or ram_size % 4 == 0, "Unaligned APF v6/6.1 RAM size")
        check(fault in REPLAY_FAULTS, f"Unknown APF replay fault {fault}")
        check(fault is None or version in (6000, 6100), "APF replay fault needs transmit support")
        # C requires a 32-bit-aligned RAM base. Clear it so each case is independent.
        ram = (ct.c_uint32 * ((ram_size + 3) // 4))()
        ct.memmove(ram, program, len(program))
        if initial_data:
            ct.memmove(ct.addressof(ram) + ram_size - len(initial_data),
                       initial_data, len(initial_data))
        instructions = ct.c_uint32()
        result = self.lib.replay_packet(version, ram, len(program), ram_size, packet,
                                        len(packet), age_ticks, REPLAY_FAULTS[fault],
                                        ct.byref(instructions))
        replies = []
        size = ct.c_uint32()
        while addr := self.lib.replay_reply(len(replies), ct.byref(size)):
            replies.append(ct.string_at(addr, size.value))
        self.lib.replay_clear_replies()
        check(result in (0, 1), f"Unexpected interpreter return {result}")
        data = ct.string_at(ct.addressof(ram) + len(program), ram_size - len(program))
        return ("PASS" if result else "DROP"), data, tuple(replies), instructions.value


def interpreter_self_test(engine, apf):
    cases = 0
    for fixture in sorted((apf / "testdata").glob("*.program")):
        program = bytes.fromhex(fixture.read_text())
        packet = bytes.fromhex(fixture.with_suffix(".packet").read_text())
        age_file = fixture.with_suffix(".age")
        age = int(age_file.read_text()) if age_file.exists() else 0
        data_file = fixture.with_suffix(".data")
        data = bytes.fromhex(data_file.read_text()) if data_file.exists() else b""
        expected = fixture.with_suffix(".output").read_text()
        verdict, actual, replies, _ = engine.run(4, len(program) + len(data),
                                                  program, packet, age * TICKS_PER_SECOND, data)
        check(f"Packet {'passed' if verdict == 'PASS' else 'dropped'}\n" in expected,
              f"{fixture.name}: AOSP verdict fixture failed")
        check(not data or f"Data: {actual.hex()}\n" in expected,
              f"{fixture.name}: AOSP data fixture failed")
        check(not replies, f"{fixture.name}: unexpected transmitted packet")
        cases += 1
    check(cases > 0, f"No AOSP interpreter fixtures at {apf / 'testdata'}")
    return cases


@dataclass(frozen=True)
class Program:
    ram_bytes: int
    budget_bytes: int
    clamp_bytes: int
    overestimate_bytes: int
    admitted_ra: int
    learned_ra: int | None
    bytecode: bytes


@dataclass(frozen=True)
class Packet:
    name: str
    classification: str
    age_ticks: int
    expected_roomy: str
    frame: bytes
    counter: str | None = None
    replies: tuple[bytes, ...] = ()


@dataclass(frozen=True)
class Outcome:
    verdict: str
    counters: dict[str, int]
    metadata: dict[str, int]
    replies: tuple[bytes, ...]
    instructions: int


def read_programs(fixtures):
    manifests = [fixtures / "manifest.tsv"]
    short_manifest = fixtures / "short-corpus.tsv"
    if short_manifest.is_file():
        manifests.append(short_manifest)
    programs = {}
    for manifest in manifests:
        with manifest.open(newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                key = int(row["version"]), row["profile"], row["variant"]
                bytecode = (fixtures / row["program_file"]).read_bytes()
                ram = int(row["ram_bytes"])
                budget = int(row["budget_bytes"])
                check(0 < len(bytecode) == int(row["program_bytes"]) <= budget <= ram,
                      f"{key}: invalid APF program size")
                check(key not in programs, f"{key}: duplicate program")
                learned = int(row["learned_ra"]) if "learned_ra" in row else None
                programs[key] = Program(ram, budget, int(row["clamp_bytes"]),
                                        int(row["overestimate_bytes"]), int(row["admitted_ra"]),
                                        learned, bytecode)
    groups = sorted({(version, profile) for version, profile, _ in programs})
    check(set(version for version, _ in groups) == set(VERSIONS), "Missing or unsupported APF version")
    for version in VERSIONS:
        check((version, "roomy") in groups, f"{version}: missing roomy profile")
    check(set(programs) == {(version, profile, variant) for version, profile in groups
                            for variant in VARIANTS}, "Expected all three variants per APF profile")
    return programs, groups


def read_packets(fixtures):
    with (fixtures / "packets.tsv").open(newline="") as stream:
        packets = []
        for row in csv.DictReader(stream, delimiter="\t"):
            age = int(Decimal(row["age_seconds"]) * TICKS_PER_SECOND)
            check(0 <= age < 2**32, f"{row['packet']}: invalid filter age")
            expected = row["expected_roomy"]
            check(expected in ("PASS", "DROP"), f"{row['packet']}: unknown verdict {expected}")
            packets.append(Packet(row["packet"], row["class"], age, expected,
                                  (fixtures / row["packet_file"]).read_bytes()))
    check(len({packet.name for packet in packets}) == len(packets), "Duplicate packet name")
    for classification in ("duplicate_ra", "changed_ra", "expired_ra"):
        check(any(packet.classification == classification for packet in packets),
              f"No {classification} fixtures")
    return packets


def counter_names(root):
    code = (root / "src/android/net/apf/ApfCounterTracker.java").read_text()
    enum = code.split("public enum Counter {", 1)[1].split(";", 1)[0]
    return re.findall(r"^\s*([A-Z][A-Z0-9_]+)\s*[,;]?", enum, re.MULTILINE)


def decode(data, names):
    check(len(data) >= (len(names) - 1) * 4, "Missing APF counter RAM")
    endianness = {b"\0\0\0\0": "big", bytes.fromhex("12345678"): "big",
                  bytes.fromhex("78563412"): "little"}
    marker = data[-4:]
    check(marker in endianness, f"Invalid counter endianness marker 0x{marker.hex()}")
    values = {}
    for index, name in enumerate(names[1:], start=1):
        value = int.from_bytes(data[len(data) - index * 4:len(data) - (index - 1) * 4],
                               endianness[marker])
        if value:
            values[name] = value
    return values


def replay(engine, version, program, packet, names, *, fault=None):
    verdict, data, replies, instructions = engine.run(version, program.ram_bytes, program.bytecode,
                                                       packet.frame, packet.age_ticks, fault=fault)
    counters = decode(data, names)
    metadata = {name: counters.pop(name, 0) for name in sorted(NON_PACKET_COUNTERS)}
    check(metadata["FILTER_AGE_SECONDS"] == packet.age_ticks // TICKS_PER_SECOND,
          "Filter age counter disagrees with supplied age")
    if version != 4:
        check(metadata["FILTER_AGE_16384THS"] == packet.age_ticks,
              "Fine-grained filter age counter disagrees with supplied age")
        check(metadata["APF_VERSION"] == version and metadata["ENDIANNESS"] == 0x12345678,
              "Incorrect APF interpreter metadata")
    check(counters.get("TOTAL_PACKETS") == 1, "Expected exactly one packet seen by the interpreter")
    for name in ("EXCEPTIONS", "CORRUPT_DNS_PACKET", "PASSED_ALLOCATE_FAILURE",
                 "PASSED_TRANSMIT_FAILURE"):
        if name != FAILURE_COUNTERS.get(fault):
            check(name not in counters, f"Unexpected interpreter counter {name}")
    check(instructions > 0, "No interpreter instructions executed")
    outcome = Outcome(verdict, counters, metadata, replies, instructions)
    if fault is not None:
        expect(outcome, "PASS", FAILURE_COUNTERS[fault], ())
    return outcome


def expect(outcome, verdict, counter, replies):
    check(outcome.verdict == verdict, f"Expected {verdict}, got {outcome.verdict}")
    if counter:
        check(outcome.counters == {"TOTAL_PACKETS": 1, counter: 1},
              f"Expected {counter}, got {outcome.counters}")
    check(outcome.replies == replies, "Transmitted frames differ from the expected bytes")


def disposition(packet, outcome, roomy):
    expected = packet.expected_roomy
    # A rule may be absent when the RAM is constrained. Only inputs the roomy program
    # suppresses as duplicates may change verdict, and their counter follows the verdict.
    if not roomy and packet.classification == "duplicate_ra" and expected == "DROP":
        expected = outcome.verdict
    counter = packet.counter
    if not counter and packet.classification != "unrelated":
        counter = "PASSED_RA" if expected == "PASS" else "DROPPED_RA"
    expect(outcome, expected, counter, packet.replies)


def equivalence(baseline, candidate, packet, roomy):
    if not roomy and packet.classification == "duplicate_ra" and packet.expected_roomy == "DROP":
        # Additional duplicate suppression must preserve coverage of earlier rules.
        check(candidate.verdict == "DROP" or baseline.verdict == "PASS",
              "Duplicate RA previously dropped now passes")
        if (baseline.verdict, candidate.verdict) == ("PASS", "DROP"):
            check(candidate.replies == baseline.replies, "TX changed for newly suppressed RA")
            return
    check((candidate.verdict, candidate.counters, candidate.replies) ==
          (baseline.verdict, baseline.counters, baseline.replies),
          "Verdict, packet counters or transmitted bytes changed")
    if roomy or packet.classification == "unrelated":
        check(candidate.instructions <= baseline.instructions,
              "Extra interpreter work on unchanged traffic")


def run_suite(engine, fixtures, roots):
    programs, groups = read_programs(fixtures)
    fixture_packets = read_packets(fixtures)
    names = {variant: counter_names(root) for variant, root in zip(VARIANTS, roots)}
    rows = []
    for version, profile in groups:
        group = {variant: programs[version, profile, variant] for variant in VARIANTS}
        check(len({(p.ram_bytes, p.budget_bytes, p.clamp_bytes, p.learned_ra)
                   for p in group.values()}) == 1,
              f"{version}/{profile}: variants use different inputs or budgets")
        learned = group["upstream"].learned_ra
        packets = fixture_packets if learned is None else [
            packet for packet in fixture_packets if packet.classification == "unrelated"
            or int(packet.name.rsplit("-", 1)[1]) <= learned
        ]
        packets = packets + [
            Packet(control.name, "unrelated", 0,
                   "PASS" if control.counter.startswith("PASSED_") else "DROP",
                   control.frame, control.counter, control.replies)
            for control in controls(version)
        ]
        results = {variant: {} for variant in VARIANTS}
        for baseline in VARIANTS[:2]:
            if group["work"].admitted_ra == group[baseline].admitted_ra:
                check(group["work"].bytecode == group[baseline].bytecode,
                      f"{version}/{profile}: same RA admission as {baseline} changed bytecode")
        for packet in packets:
            for variant in VARIANTS:
                try:
                    outcome = replay(engine, version, group[variant], packet, names[variant])
                    disposition(packet, outcome, roomy=profile == "roomy")
                    results[variant][packet.name] = outcome
                except ValueError as error:
                    raise ValueError(f"{version}/{profile}/{variant}/{packet.name}: {error}") from error
            for baseline in VARIANTS[:2]:
                try:
                    original = results[baseline][packet.name]
                    candidate = results["work"][packet.name]
                    equivalence(original, candidate, packet, roomy=profile == "roomy")
                    if group["work"].admitted_ra == group[baseline].admitted_ra:
                        check(candidate.instructions == original.instructions,
                              "Instruction count changed at equal RA admission")
                except ValueError as error:
                    raise ValueError(
                        f"{version}/{profile}/work vs {baseline}/{packet.name}: {error}") from error
        for variant, program in group.items():
            outcomes = results[variant]
            duplicates = [outcomes[packet.name] for packet in packets
                          if re.fullmatch(r"duplicate-ra-\d+", packet.name)]
            check(len(duplicates) > 0, "Missing distinct trained duplicate RA probes")
            check(sum(outcome.verdict == "DROP" for outcome in duplicates) == program.admitted_ra,
                  f"{version}/{profile}/{variant}: admitted rules disagree with duplicate probes")
            rows.append((version, profile, variant, program, outcomes, duplicates, packets))
    for version in VERSIONS:
        for baseline in VARIANTS[:2]:
            admissions = {(profile, variant): program.admitted_ra
                          for ver, profile, variant, program, *_ in rows
                          if ver == version and program.learned_ra is None}
            check(any(profile != "roomy" and count > admissions[profile, baseline]
                      for (profile, variant), count in admissions.items() if variant == "work"),
                  f"{version}: no increase in duplicate RA suppression vs {baseline}")
    return rows


def write_details(rows, path):
    with path.open("w", newline="") as stream:
        details = csv.writer(stream, delimiter="\t", lineterminator="\n")
        details.writerow(["apf", "profile", "variant", "packet", "packet_class",
                          "age_ticks_16384_per_s", "verdict", "instructions", "counters",
                          "metadata", "tx_frames_hex"])
        for version, profile, variant, _, outcomes, _, packets in rows:
            for packet in packets:
                out = outcomes[packet.name]
                details.writerow([version, profile, variant, packet.name, packet.classification,
                                  packet.age_ticks, out.verdict, out.instructions,
                                  ",".join(f"{key}={out.counters[key]}" for key in sorted(out.counters)),
                                  ",".join(f"{key}={val}" for key, val in out.metadata.items()),
                                  ",".join(reply.hex() for reply in out.replies)])


def report(rows, unit_cost, fractions):
    print("APF host-delivery opportunities over one replay of each fixture frame")
    table = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    table.writerow(["apf", "profile", "variant", "ram_bytes", "clamp_bytes", "budget_bytes",
                    "program_bytes", "overestimate_bytes", "ra_rules", "duplicate_ra_pass", "duplicate_ra_total", "host_pass", "frames",
                    "tx_replies", "apf_instructions", "instructions_duplicate_ra",
                    "instructions_changed_expired_ra", "instructions_other"])
    passes = {}
    for version, profile, variant, program, outcomes, duplicates, packets in rows:
        host_pass = sum(outcome.verdict == "PASS" for outcome in outcomes.values())
        passes[version, profile, variant] = host_pass
        all_instructions = sum(outcome.instructions for outcome in outcomes.values())
        duplicate_instructions = sum(outcomes[packet.name].instructions for packet in packets
                                     if packet.classification == "duplicate_ra")
        change_instructions = sum(outcomes[packet.name].instructions for packet in packets
                                  if packet.classification in ("changed_ra", "expired_ra"))
        table.writerow([version, profile, variant, program.ram_bytes, program.clamp_bytes,
                        program.budget_bytes, len(program.bytecode), program.overestimate_bytes,
                        program.admitted_ra,
                        sum(outcome.verdict == "PASS" for outcome in duplicates), len(duplicates),
                        host_pass, len(outcomes),
                        sum(len(outcome.replies) for outcome in outcomes.values()),
                        all_instructions, duplicate_instructions, change_instructions,
                        all_instructions - duplicate_instructions - change_instructions])
    print()
    print("Conditional incremental resume energy over the same fixture exposure")
    print(f"Cost input per isolated resume = {unit_cost:g} mJ")
    print("Scenario energy avoided = host passes avoided × assumed isolated fraction × cost input.")
    print("A host pass is a wakeup opportunity. Physical resumes and rail energy were unmeasured.")
    print("The scenario omits incremental interpreter, NIC and host processing energy.")
    table.writerow(["apf", "profile", "baseline", "host_passes_avoided",
                    *(f"avoided_mJ_at_{fraction:g}_isolated" for fraction in fractions)])
    for version, profile, variant, *_ in rows:
        if variant == "work":
            for baseline in VARIANTS[:2]:
                delta = passes[version, profile, baseline] - passes[version, profile, variant]
                table.writerow([version, profile, baseline, delta,
                                *(f"{delta * unit_cost * fraction:g}" for fraction in fractions)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apf", type=Path, help="AOSP hardware/google/apf checkout")
    for variant in VARIANTS:
        parser.add_argument(variant, type=Path, help=f"{variant} NetworkStack checkout")
    parser.add_argument("--fixtures", type=Path, help="Use previously compiled Java fixture output")
    parser.add_argument("--details", type=Path, help="Write a per-packet TSV")
    parser.add_argument("--resume-cost-mj", type=float, default=1.0,
                        help="Assumed cost of one incremental isolated resume (default 1 mJ)")
    parser.add_argument("--isolated-fraction", type=float, action="append",
                        help="Assumed isolated fraction (repeatable, defaults to 0, 0.25 and 1)")
    args = parser.parse_args()
    fractions = args.isolated_fraction if args.isolated_fraction is not None else [0, 0.25, 1]
    if not math.isfinite(args.resume_cost_mj) or args.resume_cost_mj < 0:
        parser.error("--resume-cost-mj must be finite and nonnegative")
    if not all(0 <= fraction <= 1 for fraction in fractions):
        parser.error("--isolated-fraction must be between zero and one")

    roots = [getattr(args, variant).resolve() for variant in VARIANTS]
    with TemporaryDirectory(prefix="apf-replay-") as temporary:
        build = Path(temporary)
        engine = compile_interpreter(args.apf.resolve(), build)
        cases = interpreter_self_test(engine, args.apf.resolve())
        fixtures = args.fixtures
        if fixtures is None:
            fixtures = build / "fixtures"
            subprocess.run([sys.executable, HERE / "host/build-replay.py", "--output", fixtures,
                            *roots], check=True)
        rows = run_suite(engine, fixtures, roots)
    if args.details:
        write_details(rows, args.details)
    print(f"AOSP APF interpreter fixture checks passed: {cases}")
    report(rows, args.resume_cost_mj, fractions)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"APF replay failed: {error}")
