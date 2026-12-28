#!/usr/bin/env python3
# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Build production-generated APF bytecode and packet manifests for offline replay."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Running the replay should not create __pycache__ in a source tree.
sys.dont_write_bytecode = True
from extract import extract_filter
from fixtures import write_packets
from shims import write_shims

HOST = Path(__file__).resolve().parent
VERSIONS = (4, 6000, 6100)
# Each profile is (name, physical RAM, installable program size clamp).
PROFILES = (
    ("ram-1024", 1024, 1024),
    ("ram-1536", 1536, 1536),
    ("ram-2048", 2048, 2048),
    ("clamp-1024", 4096, 1024),
    ("roomy", 4096, 4096),
)


def compile_variant(root, build):
    apf = root / "src/android/net/apf"
    generated = build / "HostFilter.java"
    generated.write_text(extract_filter((apf / "ApfFilter.java").read_text(encoding="utf-8"),
                                        (HOST / "HostFilter.java.in").read_text(encoding="utf-8")),
                         encoding="utf-8")
    sources = [generated, *write_shims(build), *sorted(apf.glob("*Generator*.java")),
               apf / "ApfConstants.java", apf / "ApfCounterTracker.java"]
    subprocess.run([os.environ.get("JAVAC", "javac"), "-encoding", "UTF-8",
                    "-d", str(build), *map(str, sources)], check=True)


def run_batch(temporary, jobs):
    job_file = temporary / "jobs.tsv"
    job_file.write_text("\n".join(jobs) + "\n", encoding="utf-8")
    result = subprocess.run(
        [os.environ.get("JAVA", "java"), str(HOST / "ReplayBatch.java"), str(job_file)],
        check=True, text=True, stdout=subprocess.PIPE,
    )
    return [tuple(map(int, line.split("\t"))) for line in result.stdout.splitlines()]


def check_budget_sweep(temporary, learned, variants):
    budgets = sorted(set(range(650, 3805, 16)) | {732, 1024, 1244, 1756, 3804})
    jobs = []
    programs = {}
    for variant in variants:
        classes = temporary / variant
        for version in VERSIONS:
            for budget in budgets:
                program = temporary / f"{variant}-{version}-{budget}.bin"
                programs[variant, version, budget] = program
                jobs.append("\t".join(map(str, (classes, version, 4096, budget, program, *learned))))
    results = {}
    for (key, path), outcome in zip(programs.items(), run_batch(temporary, jobs), strict=True):
        budget, length, admitted, _ = outcome
        bytecode = path.read_bytes()
        if not (0 < length == len(bytecode) <= budget == key[2]):
            raise ValueError(f"Invalid executable size in budget sweep for {key}")
        results[key] = admitted, bytecode

    for version in VERSIONS:
        last = [0] * len(variants)
        wins = 0
        for budget in budgets:
            upstream, prior, work = [results[v, version, budget] for v in variants]
            counts = [outcome[0] for outcome in (upstream, prior, work)]
            if any(count < old for count, old in zip(counts, last)):
                raise ValueError(f"APF {version} admission decreased at {budget} bytes")
            last = counts
            if upstream != prior or work[0] < upstream[0]:
                raise ValueError(f"APF {version} admission regressed at {budget} bytes")
            if work[0] == upstream[0] and work[1] != upstream[1]:
                raise ValueError(f"APF {version} changed bytecode at equal admission ({budget} bytes)")
            wins += work[0] > upstream[0]
        print(f"APF {version}: {len(budgets)} budgets, {wins} with more RA filters")
    print(f"Budget sweep checked {len(programs)} programs")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--budget-sweep", action="store_true",
                        help="also validate admission across a sweep of executable budgets")
    parser.add_argument("upstream", type=Path)
    parser.add_argument("prior", type=Path)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    programs = output / "programs"
    programs.mkdir(parents=True, exist_ok=True)
    learned = write_packets(output, args.upstream)
    rows = ["variant\tversion\tprofile\tram_bytes\tbudget_bytes\tprogram_bytes\tadmitted_ra"
            "\tprogram_file\toverestimate_bytes\tclamp_bytes"]
    short_rows = [rows[0] + "\tlearned_ra"]
    short_programs = {}
    variants = ("upstream", "prior", "work")
    with tempfile.TemporaryDirectory(prefix="apf-replay-") as temporary:
        jobs = []
        metadata = []
        temporary = Path(temporary)
        for variant in variants:
            build = temporary / variant
            build.mkdir()
            compile_variant(getattr(args, variant), build)
            for version in VERSIONS:
                cases = [(profile, ram, clamp, len(learned)) for profile, ram, clamp in PROFILES]
                cases += [(f"learned-{count}-ra", 1536, 1536, count) for count in (1, 2)]
                for profile, ram, clamp, count in cases:
                    program = programs / f"{variant}-{version}-{profile}.bin"
                    jobs.append("\t".join(map(str, (
                        build, version, ram, clamp, program, *learned[:count],
                    ))))
                    metadata.append((variant, version, profile, ram, clamp, program, count))
        for job, outcome in zip(metadata, run_batch(temporary, jobs), strict=True):
            variant, version, profile, ram, clamp, program, count = job
            budget, length, admitted, estimate = outcome
            row = (f"{variant}\t{version}\t{profile}\t{ram}\t{budget}\t{length}\t"
                   f"{admitted}\t{program.relative_to(output)}\t{estimate}\t{clamp}")
            if count == len(learned):
                rows.append(row)
            else:
                short_rows.append(f"{row}\t{count}")
                short_programs[version, count, variant] = admitted, program.read_bytes()
        if args.budget_sweep:
            check_budget_sweep(temporary, learned, variants)
    for version in VERSIONS:
        for count in (1, 2):
            work_admitted, work_program = short_programs[version, count, "work"]
            if work_admitted != count:
                raise ValueError(f"APF {version} with {count} learned RAs admitted {work_admitted}")
            for baseline in ("upstream", "prior"):
                admitted, program = short_programs[version, count, baseline]
                expected = 1 if version == 4 else count
                if admitted != expected:
                    raise ValueError(f"APF {version} {baseline}: expected {expected} got {admitted}")
                if admitted == work_admitted and program != work_program:
                    raise ValueError(f"APF {version} changed bytecode at equal short-corpus admission")
    (output / "manifest.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (output / "short-corpus.tsv").write_text("\n".join(short_rows) + "\n", encoding="utf-8")



if __name__ == "__main__":
    main()
