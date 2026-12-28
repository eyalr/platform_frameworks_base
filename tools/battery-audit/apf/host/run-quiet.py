#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Replay a quiet Wi-Fi hour and validate APF MLD replies and host fallback."""

import argparse
import csv
from dataclasses import dataclass
from ipaddress import IPv4Address
import math
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packets import Control, OUR_IP, OUR_MAC, PEER_IP, PEER_MAC, checksum, controls
from run import (NON_PACKET_COUNTERS, Outcome, Packet, Program, TICKS_PER_SECOND, VERSIONS,
                 check, compile_interpreter, counter_names, decode, expect, interpreter_self_test,
                 replay)

from fixtures import ipv6, router_advertisement, upstream_test_packet, write_packets
from replay_compiler import compile_variant, run_batch

VARIANTS = ("upstream", "previous", "quiet")
SOLICITED = ("ff02::1:ff00:42", "ff02::1:ff12:3456")
ROUTER_ALERT = bytes.fromhex("3a00050200000100")
REPORT_DEST = ipv6("ff02::16")
HBH_PASS = "PASSED_IPV6_HOPOPTS"
QUERY_REPLIED = "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED"
RA_EXPIRY_SECONDS = 300
CHECKSUM_CASES = 256


@dataclass(frozen=True)
class Profile:
    name: str
    ram: int = 2048
    cap: int = 2048
    learned: int = 1
    monitor: bool = True
    groups: tuple[str, ...] = SOLICITED[:1]
    quiet_enabled: bool = True
    full_mld: bool = False
    extra: tuple[str, ...] = ()


MAIN = Profile("one-router", groups=SOLICITED)
PERIODIC = Profile("periodic-only", learned=0, groups=SOLICITED)
PROFILES = (
    MAIN, PERIODIC, Profile("one-group"),
    Profile("ten-routers", learned=10),
    Profile("2.5k", 2560, 2560), Profile("2996-bytes", 2996, 2996),
    Profile("full-mld", 3000, 3000, full_mld=True),
    Profile("full-mld-4096", 4096, 4096, full_mld=True),
    Profile("with-igmp", groups=SOLICITED, extra=("--igmp-offload",)),
    Profile("multicast-lock", extra=("--multicast-lock",)),
    Profile("no-monitor", monitor=False),
    Profile("no-group", groups=()),
    Profile("other-group", groups=("ff02::fb",)),
    Profile("no-multicast-snapshot", extra=("--missing-multicast-snapshot",)),
    Profile("disabled", quiet_enabled=False),
)
SWEEPS = tuple(Profile(f"cap-{cap}", cap=cap) for cap in range(1150, 1757, 10))


def amend(frame, offset, data, refresh_checksum=False):
    packet = bytearray(frame)
    packet[offset:offset + len(data)] = data
    if refresh_checksum:
        packet[64:66] = b"\0\0"
        body = packet[62:]
        pseudo_header = packet[22:54] + struct.pack("!I3xB", len(body), 58)
        struct.pack_into("!H", packet, 64, checksum(pseudo_header + body))
    return bytes(packet)


def upstream_packets(upstream):
    def sample(name):
        frame = upstream_test_packet(upstream, name, "pkt")
        return frame[:54 + int.from_bytes(frame[18:20], "big")]

    query = sample("testMldV2GeneralQueryReplied")
    return {
        "v2-general": query,
        "v2-general-l2-unicast": amend(query, 0, OUR_MAC),
        "v2-general-timers": amend(amend(query, 66, b"\x03\xe8"), 86, b"\x02\x7d", True),
        "v2-general-trailer": query + bytes.fromhex("d8a16423"),
        "v1-general": sample("testMldV1GeneralQueryReplied"),
        "v1-group": sample("testMldV1GroupSpecificQueryPassed"),
        "v2-group": sample("testMldV2GroupSpecificQueryPassed"),
        "v2-report": sample("testMldV2ReportDropped"),
        "v1-report": sample("testMldV1ReportDropped"),
        "v1-done": sample("testMldV1DoneDropped"),
        "wrong-hop-limit": amend(query, 21, b"\x40"),
        "wrong-router-alert": amend(query, 58, b"\x00\x01"),
        "wrong-icmp-code": amend(query, 63, b"\x01", True),
        "wrong-ipv6-destination": amend(query, 38, ipv6("ff02::2"), True),
        "wrong-l2-destination": amend(query, 0, bytes.fromhex("0200000000de")),
        "multicast-l2-source": amend(query, 6, bytes.fromhex("030000000099")),
        "remote-source": amend(query, 22, ipv6("2001:db8::1"), True),
        "invalid-checksum": amend(query, 64, bytes([query[64] ^ 1])),
        "nonzero-reserved": amend(query, 68, b"\x00\x01", True),
        "suppress-flag": amend(query, 86, b"\x08", True),
        "truncated": query[:-1],
        "wrong-payload-length": amend(query, 18, b"\x00\x25"),
        "missing-source-list": amend(query, 88, b"\x00\x01", True),
        "igmp-v3-general": upstream_test_packet(upstream, "testIgmpV3GeneralQueryReplied", "pkt"),
    }


def profile_options(profile):
    options = ["--nd-offload", "--ipv4-ping-offload", *profile.extra]
    if profile.monitor:
        options.append("--mld-report-monitor")
    if profile.quiet_enabled:
        options.append("--quiet-mld")
    if profile.full_mld:
        options.append("--full-mld")
    options.extend(f"--mld-group={address}" for address in profile.groups)
    return options


def build_programs(directory, roots, learned):
    jobs = {}
    for variant, root in roots.items():
        classes = directory / variant
        classes.mkdir()
        compile_variant(root, classes)
        profiles = (*PROFILES, *SWEEPS) if variant != "upstream" else PROFILES
        for version in VERSIONS:
            for profile in profiles:
                path = directory / f"{variant}-{version}-{profile.name}.bin"
                jobs[version, profile, variant] = (path, "\t".join(map(str, (
                    classes, version, profile.ram, profile.cap, path,
                    *profile_options(profile), *learned[:profile.learned],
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


def ipv6_packet(destination_mac, destination, source, next_header, hop_limit, body, extensions=b""):
    header = struct.pack("!IHBB", 6 << 28, len(extensions) + len(body), next_header, hop_limit)
    pseudo_header = source + destination + struct.pack("!I3xB", len(body), 58)
    body = amend(body, 2, struct.pack("!H", checksum(pseudo_header + body)))
    return destination_mac + OUR_MAC + bytes.fromhex("86dd") + header + source + destination + extensions + body


def expected_reply(groups):
    body = bytes.fromhex("8f0000000000") + struct.pack("!H", len(groups))
    body += b"".join(b"\x02\x00\x00\x00" + ipv6(group) for group in groups)
    return ipv6_packet(bytes.fromhex("333300000016"), REPORT_DEST, ipv6("fe80::42"),
                       0, 1, body, ROUTER_ALERT)


def verify_reply(outcome, groups):
    check(len(outcome.replies) == 1, "Expected one firmware MLDv2 report")
    frame, = outcome.replies
    check(len(frame) == 70 + 20 * len(groups), "Wrong firmware MLDv2 report frame length")
    body = frame[62:]
    pseudo_header = frame[22:54] + struct.pack("!I3xB", len(body), 58)
    check(checksum(pseudo_header + body) == 0, "Invalid on-wire ICMPv6 checksum")
    check(frame in (expected_reply(groups), expected_reply(groups[::-1])),
          "Firmware MLDv2 report bytes differ")
    expect(outcome, "DROP", QUERY_REPLIED, (frame,))


def interpret(engine, version, program, counters, name, frame, age=0, **kwargs):
    packet = Packet(name, "quiet", age * TICKS_PER_SECOND, "PASS", frame)
    try:
        return replay(engine, version, program, packet, counters, **kwargs)
    except ValueError as error:
        raise ValueError(f"{version}/{program.clamp_bytes}/{name}: {error}") from error


class ReplayState:
    """Carry the APF counter region across packets and bytecode installations."""

    def __init__(self, engine, version, names):
        self.engine = engine
        self.version = version
        self.names = names
        self.counter_bytes = (len(names) - 1) * 4
        self.data = b""
        self.counters = {}

    def run(self, program, frame, age):
        verdict, data, replies, instructions = self.engine.run(
            self.version, program.ram_bytes, program.bytecode, frame,
            age * TICKS_PER_SECOND, self.data,
        )
        self.data = data[-self.counter_bytes:]
        counters = decode(data, self.names)
        metadata = {key: counters.pop(key, 0) for key in sorted(NON_PACKET_COUNTERS)}
        delta = {key: value - self.counters.get(key, 0) for key, value in counters.items()
                 if value != self.counters.get(key, 0)}
        check(delta.get("TOTAL_PACKETS") == 1 and instructions > 0, "Invalid stateful replay counters")
        check(metadata["FILTER_AGE_SECONDS"] == age, "Invalid stateful APF program age")
        self.counters = counters
        return Outcome(verdict, delta, metadata, replies, instructions)


def same_traffic(left, right, name):
    check((left.verdict, left.counters, left.replies) == (right.verdict, right.counters, right.replies),
          f"{name}: host verdict, APF counter or transmitted bytes changed")


def ipv4_echo(destination_mac, source_mac, source, destination, icmp_type):
    body = struct.pack("!BBHHH", icmp_type, 0, 0, 1, 2) + bytes(range(24))
    body = amend(body, 2, struct.pack("!H", checksum(body)))
    header = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 7, 0,
                         64, 1, 0, source, destination)
    header = amend(header, 10, struct.pack("!H", checksum(header)))
    return destination_mac + source_mac + bytes.fromhex("0800") + header + body


def expected_igmp_report(groups):
    payload = bytes.fromhex("220000000000") + struct.pack("!H", len(groups))
    payload += b"".join(b"\x02\x00\x00\x00" + IPv4Address(group).packed for group in groups)
    payload = amend(payload, 2, struct.pack("!H", checksum(payload)))
    header = struct.pack("!BBHHHBBH4s4s", 0x46, 0xc0, 24 + len(payload), 0, 0x4000,
                         1, 2, 0, OUR_IP, IPv4Address("224.0.0.22").packed)
    header += bytes.fromhex("94040000")
    header = amend(header, 10, struct.pack("!H", checksum(header)))
    return bytes.fromhex("01005e000016") + OUR_MAC + bytes.fromhex("0800") + header + payload


def verify_igmp(version, outputs):
    groups = ("224.0.0.251", "239.1.2.3")
    for outcome in outputs.values():
        if version == 4:
            expect(outcome, "DROP", "DROPPED_IPV4_MULTICAST", ())
        else:
            check(len(outcome.replies) == 1, "Expected one firmware IGMPv3 report")
            frame, = outcome.replies
            check(frame in (expected_igmp_report(groups), expected_igmp_report(groups[::-1])),
                  "Firmware IGMPv3 report bytes differ")
            expect(outcome, "DROP", "DROPPED_IGMP_V3_GENERAL_QUERY_REPLIED", (frame,))


def check_controls(engine, version, programs, names):
    request = ipv4_echo(OUR_MAC, PEER_MAC, PEER_IP, OUR_IP, 8)
    reply = ipv4_echo(PEER_MAC, OUR_MAC, OUR_IP, PEER_IP, 0)
    ping = Control("control-ipv4-echo", request, "PASSED_IPV4_UNICAST") if version == 4 else Control(
        "control-ipv4-echo", request, "DROPPED_IPV4_PING_REQUEST_REPLIED", (reply,))
    for control in (*controls(version), ping):
        expected = "PASS" if control.counter.startswith("PASSED_") else "DROP"
        counter, replies = control.counter, control.replies
        if version != 4 and control.name == "control-ipv6-neighbor-solicitation":
            target = ipv6("fe80::42")
            nd_body = bytes.fromhex("88000000e0000000") + target + b"\x02\x01" + OUR_MAC
            replies = (ipv6_packet(PEER_MAC, ipv6("fe80::99"), target, 58, 255, nd_body),)
            expected, counter = "DROP", "DROPPED_IPV6_NS_REPLIED_NON_DAD"
        results = []
        for variant in VARIANTS:
            outcome = interpret(engine, version, programs[version, MAIN, variant], names[variant],
                                control.name, control.frame)
            expect(outcome, expected, counter, replies)
            results.append(outcome)
        check(results[-1].instructions <= results[-2].instructions,
              f"{version}/{control.name}: extra unrelated APF instructions")


def verify_full_mld(version, key, outputs, groups):
    same_traffic(outputs["previous"], outputs["quiet"], key)
    if version == 4:
        return
    if key == "v2-general":
        for outcome in outputs.values():
            verify_reply(outcome, groups)
    if key == "v1-general":
        group, = (ipv6(group) for group in groups)
        frame = ipv6_packet(b"\x33\x33" + group[-4:], group, ipv6("fe80::42"), 0, 1,
                            bytes.fromhex("8300000000000000") + group, ROUTER_ALERT)
        for outcome in outputs.values():
            expect(outcome, "DROP", "DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED", (frame,))


def verify_mixed_epoch(engine, version, names, programs, fixtures, details):
    state = ReplayState(engine, version, names)
    current = programs[version, MAIN, "quiet"]
    replacement = programs[version, PERIODIC, "quiet"]
    query_names = ("v2-general", "v2-general", "v1-general", "v2-general", "v2-general")
    for index, key in enumerate(query_names):
        program, age = (replacement, 0) if index == 4 else (current, index)
        outcome = state.run(program, fixtures[key], age)
        if index < 2:
            verify_reply(outcome, MAIN.groups)
        else:
            expect(outcome, "PASS", HBH_PASS, ())
        if details:
            name = f"{index + 1}-{key}" + ("-reinstalled" if index == 4 else "")
            details.writerow((version, "mixed-epoch", "quiet", name, outcome.verdict,
                              outcome.instructions, ",".join(outcome.counters),
                              ",".join(frame.hex() for frame in outcome.replies)))
    check(state.counters == {"TOTAL_PACKETS": 5, QUERY_REPLIED: 2, HBH_PASS: 3},
          "Mixed MLD epoch lost persistent counters")


def verify_query_checksums(engine, version, names, programs, query):
    for index in range(CHECKSUM_CASES):
        # Mix all four IID words and cover the range of encoded timer values.
        iid = (0x9e3779b97f4a7c15 * (index + 1)) & ((1 << 64) - 1)
        frame = amend(query, 30, struct.pack("!Q", iid))
        frame = amend(frame, 66, struct.pack("!H", index * 257))
        frame = amend(frame, 86, bytes((index % 8, index ^ (index >> 1))), True)
        label = f"checksum-sweep-{index:03}"
        for variant in VARIANTS:
            outcome = interpret(engine, version, programs[version, MAIN, variant], names[variant],
                                label, frame)
            if variant == "quiet":
                verify_reply(outcome, MAIN.groups)
            else:
                expect(outcome, "PASS", HBH_PASS, ())
        corrupted = bytearray(frame)
        corrupted[64 + (index % 16) // 8] ^= 1 << (index % 8)
        outcome = interpret(engine, version, programs[version, MAIN, "quiet"], names["quiet"],
                            label + "-corrupted", bytes(corrupted))
        expect(outcome, "PASS", HBH_PASS, ())


def verify(engine, names, programs, fixtures, learned, details):
    summary = []
    named_profiles = []
    valid_queries = {name for name in fixtures if name.startswith("v2-general")}
    eligible_names = {"one-router", "periodic-only", "one-group", "2.5k", "2996-bytes", "with-igmp"}
    for version in VERSIONS:
        active_caps, fallback_caps = [], []
        check_controls(engine, version, programs, names)
        for profile in (*PROFILES, *SWEEPS):
            previous, candidate = (programs[version, profile, variant] for variant in VARIANTS[1:])
            check(previous.admitted_ra == candidate.admitted_ra,
                  f"{version}/{profile.name}: lightweight filter changed RA admission")
            sweeping = profile in SWEEPS
            variants = VARIANTS[1:] if sweeping else VARIANTS
            if profile.full_mld:
                probes = {key: fixtures[key] for key in ("v2-general", "v1-general", "v2-group")}
            elif sweeping:
                probes = {key: fixtures[key] for key in ("v2-general", "v2-report")}
            else:
                probes = fixtures
            active = False
            for key, frame in probes.items():
                if key == "igmp-v3-general" and profile.name != "with-igmp":
                    continue
                outputs = {variant: interpret(engine, version, programs[version, profile, variant],
                                              names[variant], key, frame) for variant in variants}
                if key == "v2-general":
                    active = outputs["quiet"].verdict == "DROP"
                    if not sweeping:
                        for variant, outcome in outputs.items():
                            program = programs[version, profile, variant]
                            named_profiles.append((
                                version, profile.name, variant, program.ram_bytes,
                                program.budget_bytes, len(program.bytecode), program.admitted_ra,
                                outcome.verdict, len(outcome.replies), outcome.instructions,
                            ))
                if key == "igmp-v3-general":
                    verify_igmp(version, outputs)
                elif profile.full_mld:
                    verify_full_mld(version, key, outputs, profile.groups)
                elif key in valid_queries:
                    for variant in variants[:-1]:
                        expect(outputs[variant], "PASS", HBH_PASS, ())
                    if active:
                        verify_reply(outputs["quiet"], profile.groups)
                    else:
                        expect(outputs["quiet"], "PASS", HBH_PASS, ())
                else:
                    same_traffic(outputs["previous"], outputs["quiet"], key)
                if details and not sweeping:
                    for variant, outcome in outputs.items():
                        details.writerow((version, profile.name, variant, key, outcome.verdict,
                                          outcome.instructions, ",".join(outcome.counters),
                                          ",".join(reply.hex() for reply in outcome.replies)))
            if sweeping:
                (active_caps if active else fallback_caps).append(profile.cap)
            elif not profile.full_mld:
                expected_active = version != 4 and profile.name in eligible_names
                check(active == expected_active, f"{version}/{profile.name}: wrong query eligibility")
            if not active or profile.full_mld:
                check(candidate.bytecode == previous.bytecode,
                      f"{version}/{profile.name}: fallback changed APF bytecode")
            for i, frame in enumerate(learned[:profile.learned]):
                for variant in variants:
                    program = programs[version, profile, variant]
                    out = interpret(engine, version, program, names[variant], f"ra-{i + 1}", frame)
                    dropped = i < program.admitted_ra
                    expect(out, "DROP" if dropped else "PASS",
                           "DROPPED_RA" if dropped else "PASSED_RA", ())
        if version == 4:
            check(not active_caps, "APF v4 cannot transmit lightweight MLD replies")
        else:
            check(active_caps and fallback_caps, f"{version}: did not exercise capacity fallback")
            verify_query_checksums(engine, version, names, programs, fixtures["v2-general"])
            for fault in ("allocate", "transmit"):
                query = fixtures["v2-general"]
                program = programs[version, MAIN, "quiet"]
                outcome = interpret(engine, version, program, names["quiet"], fault, query, fault=fault)
                expect(outcome, "PASS", f"PASSED_{fault.upper()}_FAILURE", ())
                recovered = interpret(engine, version, program, names["quiet"], fault + "-recovered", query)
                verify_reply(recovered, MAIN.groups)
            verify_mixed_epoch(engine, version, names["quiet"], programs, fixtures, details)
        summary.append((version, len(SWEEPS), len(active_caps), len(fallback_caps),
                        min(active_caps, default="")))
    return summary, named_profiles


def wake_count(times, hold_ms):
    end = -1
    count = 0
    for time in times:
        instant = time * 1000
        # Simultaneous deliveries share a wake even with a zero hold window.
        if instant > end:
            count += 1
        end = max(end, instant + hold_ms)
    return count


def simulate(engine, names, programs, query, ra, hold_ms):
    queries = range(0, 3600, 125)
    refreshes = range(200, 3600, 200)
    schedules = {
        "quiet-hour": (MAIN, queries, refreshes),
        "quiet-no-queries": (MAIN, (), refreshes),
        "first-query": (MAIN, (0,), refreshes),
        "periodic-queries-only": (PERIODIC, queries, ()),
    }
    rows = []
    for version in VERSIONS:
        for workload, (profile, query_times, ra_times) in schedules.items():
            events = sorted([(time, "mld", query) for time in query_times]
                            + [(time, "ra", ra) for time in ra_times])
            for variant in VARIANTS:
                program = programs[version, profile, variant]
                installed_at = 0
                passes = []
                queries_passed = 0
                ra_passed = 0
                replies = 0
                operations = 0
                state = ReplayState(engine, version, names[variant])
                for time, kind, frame in events:
                    age = time - installed_at
                    out = state.run(program, frame, age)
                    operations += out.instructions
                    if out.verdict == "PASS":
                        passes.append(time)
                    if kind == "ra":
                        expired = age > RA_EXPIRY_SECONDS
                        expect(out, "PASS" if expired else "DROP",
                               "PASSED_RA" if expired else "DROPPED_RA", ())
                        if expired:
                            ra_passed += 1
                            # Relearning the same expired router produces the same
                            # single-router bytecode with a new installation age.
                            installed_at = time
                    elif variant == "quiet" and version != 4:
                        verify_reply(out, profile.groups)
                        replies += 1
                    else:
                        expect(out, "PASS", HBH_PASS, ())
                        queries_passed += 1
                rows.append((version, workload, variant, len(events), queries_passed, ra_passed,
                             len(passes), wake_count(passes, hold_ms), replies, operations,
                             len(program.bytecode), program.admitted_ra))
    return rows


def report(rows, sweep, named_profiles, args):
    table = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    print(f"Modeled wake opportunities merge host deliveries within {args.wake_hold_ms:g} ms.")
    table.writerow(("apf", "workload", "variant", "frames", "query_host_pass", "ra_host_pass",
                    "host_pass", "wake_opportunities", "firmware_reports", "apf_instructions",
                    "program_bytes", "ra_rules"))
    table.writerows(rows)
    print("\nMLDv2 general-query profile checks")
    table.writerow(("apf", "profile", "variant", "ram_bytes", "budget_bytes", "program_bytes",
                    "ra_rules", "verdict", "firmware_reports", "apf_instructions"))
    table.writerows(named_profiles)
    print("\nConstrained one-router executable-cap sweep")
    table.writerow(("apf", "caps", "active", "passthrough", "first_active_cap"))
    table.writerows(sweep)
    print("Verified mixed MLD epochs with retained counters and allocation/transmit failure recovery "
          "on APF v6 and v6.1.")
    print(f"Verified {CHECKSUM_CASES} valid and {CHECKSUM_CASES} checksum-corrupted MLDv2 "
          "queries per APF v6 and v6.1 version.")
    print("\nDifference against the same workload")
    fields = ("apf", "workload", "baseline", "host_passes_avoided", "wake_opportunities_avoided")
    if args.resume_cost_mj is not None:
        fields += ("modeled_mJ_avoided",)
        print(f"Inputs are {args.isolated_fraction:g} isolated fraction, "
              f"{args.resume_cost_mj:g} mJ/resume, {args.firmware_opcode_nj:g} nJ/APF "
              f"opcode and {args.firmware_report_uj:g} µJ/firmware report.")
    table.writerow(fields)
    keyed = {(row[0], row[1], row[2]): row[6:10] for row in rows}
    for (version, workload, variant), (passed, wakes, replies, operations) in keyed.items():
        if variant == "quiet":
            continue
        quiet_passed, quiet_wakes, quiet_replies, quiet_ops = keyed[version, workload, "quiet"]
        result = (version, workload, variant, passed - quiet_passed, wakes - quiet_wakes)
        if args.resume_cost_mj is not None:
            energy = ((wakes - quiet_wakes) * args.isolated_fraction * args.resume_cost_mj
                      + (operations - quiet_ops) * args.firmware_opcode_nj / 1e6
                      + (replies - quiet_replies) * args.firmware_report_uj / 1000)
            result += (f"{energy:g}",)
        table.writerow(result)
    print("Physical resumes, host replies and measured energy are outside this simulation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apf", type=Path, help="AOSP hardware/google/apf checkout")
    for variant in VARIANTS:
        parser.add_argument(variant, type=Path, help=f"{variant} NetworkStack checkout")
    parser.add_argument("--details", type=Path, help="Write named profile packet outcomes as TSV")
    parser.add_argument("--wake-hold-ms", type=float, default=100,
                        help="Merge host deliveries in this assumed awake window (default 100 ms)")
    parser.add_argument("--resume-cost-mj", type=float, help="Modeled cost of one isolated resume")
    parser.add_argument("--isolated-fraction", type=float, default=1,
                        help="Fraction of potential wakes realized as actual resumes in the energy model")
    parser.add_argument("--firmware-opcode-nj", type=float, default=0,
                        help="Optional modeled marginal cost of one APF opcode")
    parser.add_argument("--firmware-report-uj", type=float, default=0,
                        help="Optional marginal energy for a firmware MLDv2 report")
    args = parser.parse_args()
    if not 0 <= args.isolated_fraction <= 1:
        parser.error("--isolated-fraction must be between zero and one")
    for value in (args.wake_hold_ms, args.resume_cost_mj, args.firmware_opcode_nj,
                  args.firmware_report_uj):
        if value is not None and (not math.isfinite(value) or value < 0):
            parser.error("Timing and energy inputs must be finite and nonnegative")
    roots = {variant: getattr(args, variant).resolve() for variant in VARIANTS}
    names = {variant: counter_names(root) for variant, root in roots.items()}
    fixtures = upstream_packets(roots["upstream"])
    with TemporaryDirectory(prefix="apf-quiet-") as temporary:
        directory = Path(temporary)
        engine = compile_interpreter(args.apf.resolve(), directory)
        print(f"AOSP APF interpreter fixture checks passed: {interpreter_self_test(engine, args.apf)}")
        ra = router_advertisement(4)
        original = write_packets(directory, roots["upstream"])
        path = directory / "quiet-router.ra"
        path.write_bytes(ra)
        # Keep ten distinct routers. Router 4 is already fourth in the earlier corpus.
        learned = (path, *original[:3], *original[4:])
        programs = build_programs(directory, roots, learned)
        packets = tuple(path.read_bytes() for path in learned)
        if args.details:
            with args.details.open("w", newline="") as file:
                details = csv.writer(file, delimiter="\t", lineterminator="\n")
                details.writerow(("apf", "profile", "variant", "packet", "verdict",
                                  "instructions", "counters", "tx_frames_hex"))
                sweep, named_profiles = verify(engine, names, programs, fixtures, packets, details)
        else:
            sweep, named_profiles = verify(engine, names, programs, fixtures, packets, None)
        rows = simulate(engine, names, programs, fixtures["v2-general"], ra, args.wake_hold_ms)
    report(rows, sweep, named_profiles, args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Quiet Wi-Fi APF replay failed: {error}")
