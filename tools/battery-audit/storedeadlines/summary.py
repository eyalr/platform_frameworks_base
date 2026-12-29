#!/usr/bin/env python3
"""Pair timings by file and trial. Report source visits separately from CPU time."""
import csv
from collections import defaultdict
from statistics import median
import sys


def summarize(files):
    samples = defaultdict(lambda: defaultdict(dict))
    visits = defaultdict(dict)
    versions = ("upstream", "prior", "candidate")
    for batch, path in enumerate(files):
        with open(path, newline="") as input_file:
            for row in csv.DictReader(input_file):
                key = row["scenario"], int(row["queue_size"])
                version = row["version"]
                ops = int(row["operations"])
                if row["mode"] == "counts":
                    value = int(row["alarm_visits"]) / ops
                    if visits[key].setdefault(version, value) != value:
                        raise ValueError(f"Different scan counts for {key}")
                    continue
                pair = samples[key][batch, int(row["trial"])]
                if version in pair:
                    raise ValueError(f"Duplicate {version} sample for {key}")
                pair[version] = int(row["cpu_ns"]) / ops
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["scenario", "queue_size", "trials", *[v + "_ns" for v in versions],
                     "vs_upstream_pct", "vs_prior_pct", "slower_than_prior",
                     *[v + "_visits" for v in versions]])
    for key in sorted(samples):
        pairs = list(samples[key].values())
        ns = [median(p[v] for p in pairs) for v in versions]
        changes = [median(100 * (p["candidate"] / p[v] - 1) for p in pairs)
                   for v in versions[:2]]
        writer.writerow([*key, len(pairs), *[round(x, 3) for x in ns + changes],
                         sum(p["candidate"] > p["prior"] for p in pairs),
                         *[visits[key][v] for v in versions]])


if __name__ == "__main__":
    summarize(sys.argv[1:])
