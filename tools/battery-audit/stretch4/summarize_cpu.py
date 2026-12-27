#!/usr/bin/env python3
"""Summarize frame-control and paired host CPU results from verifier output."""

import argparse
from collections import defaultdict
from math import comb
from pathlib import Path
from statistics import median


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("raw", type=Path)
args = parser.parse_args()
buckets = defaultdict(dict)
variants = ("stock", "repeat", "old", "new")
workloads = ("normal", "moving", "short-hold", "held", "jitter")
round_number = None
for line in args.raw.read_text().splitlines():
    parts = line.split(",")
    if parts[0] == "fork":
        round_number = int(parts[1])
    elif parts[0] == "median":
        _, variant, workload, cpu, allocated = parts
        buckets[workload][round_number, variant] = float(cpu), float(allocated)

print("| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |")
print("| --- | ---: | ---: | ---: | ---: | ---: |")
for workload in workloads:
    values = buckets[workload]
    rounds = [n for n in sorted({n for n, _ in values}) if all((n, v) in values for v in variants)]
    if not rounds:
        continue
    cpu = [median(values[n, v][0] for n in rounds) for v in variants]
    allocation = [median(values[n, v][1] for n in rounds) for v in ("stock", "old", "new")]
    print("|", workload, "|", " | ".join(f"{time:.1f}" for time in cpu), "|",
          " / ".join(f"{count:.2f}" for count in allocation), "|")

print()
print("| Paired CPU comparison | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |")
print("| --- | ---: | ---: | ---: |")
for workload in workloads:
    values = buckets[workload]
    rounds = [n for n in sorted({n for n, _ in values}) if all((n, v) in values for v in variants)]
    if not rounds:
        continue
    size = len(rounds)
    # Distribution-free median interval with at least 95% coverage when possible.
    cut = 0
    while cut < size // 2 and 2 * sum(comb(size, i) for i in range(cut + 1)) <= 0.05 * 2**size:
        cut += 1
    interval = cut > 0
    for candidate, baseline in (("repeat", "stock"), ("old", "stock"), ("new", "stock"), ("new", "old")):
        paired = sorted(values[n, candidate][0] - values[n, baseline][0] for n in rounds)
        part = f"{median(paired) / 20:+.2f}" if workload == "normal" else "—"
        limits = f"{paired[cut - 1]:+.1f} to {paired[-cut]:+.1f}" if interval else "—"
        print(f"| {workload}, {candidate} − {baseline} | {median(paired):+.1f} | {part} | {limits} |")
