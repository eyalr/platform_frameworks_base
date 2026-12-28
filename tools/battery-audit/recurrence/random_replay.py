#!/usr/bin/env python3
"""Compare deliveries, queues, and timer events under seeded alarm churn."""
import argparse
import csv
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
from recurrence.replay import compile_replay


def run(label, path, work, count):
    out = work / label
    compile_replay(path, out)
    subprocess.run(["javac", "-d", ".", str(HERE / "RandomEvents.java")], check=True, cwd=out)
    totals = [0] * 7
    events, outcomes = [], []
    expiry_hash, outcome_hash = hashlib.sha256(), hashlib.sha256()
    # Limit each JVM's working set for large comparisons.
    step = 15000
    for start in range(0, count, step):
        size = min(count - start, step)
        cmd = ["java", "RandomEvents", str(size), str(start)]
        with subprocess.Popen(cmd, cwd=out, stdout=subprocess.PIPE, text=True) as proc:
            for row in csv.reader(proc.stdout):
                if len(row) != 11 or int(row[0]) != len(outcomes):
                    raise ValueError(f"Bad row in {label} at {len(outcomes)}")
                totals = [x + int(y) for x, y in zip(totals, row[1:8], strict=True)]
                records = (row[8] + "," + row[9] + "\n").encode()
                outcomes.append(hashlib.sha256(records).digest())
                outcome_hash.update(records)
                ticks = (row[10] + "\n").encode()
                expiry_hash.update(ticks)
                events.append(hashlib.sha256(ticks).digest())
            if proc.wait() != 0 or len(outcomes) != start + size:
                raise ValueError(f"{label} stopped at seed {len(outcomes)}")
    return totals, outcome_hash.hexdigest(), outcomes, expiry_hash.hexdigest(), events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    labels = ("upstream", "prior", "candidate")
    for key in labels:
        parser.add_argument(key, type=Path)
    parser.add_argument("--trials", type=int, default=10000)
    args = parser.parse_args()
    if args.trials <= 0:
        parser.error("--trials must be positive")
    with tempfile.TemporaryDirectory(prefix="repeatdiff-") as folder:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["version", "scenarios", "reschedules", "queries", "wakeup_sets",
                         "nonwakeup_sets", "wakeup_events", "nonwakeup_events", "sends",
                         "dispatch_queue_sha256", "vs_prior", "expiry_sha256", "expiry_vs_prior"])
        data = {label: run(label, getattr(args, label), Path(folder), args.trials)
                for label in labels}
        for label in labels:
            totals, digest, outcomes, tick_hash, ticks = data[label]
            changed = [i for i, ref in enumerate(data["prior"][2]) if outcomes[i] != ref]
            timing = [i for i, ref in enumerate(data["prior"][4]) if ticks[i] != ref]
            writer.writerow([label, args.trials, *totals, digest, len(changed),
                             tick_hash, len(timing)])
            if label == "candidate" and (changed or timing):
                raise AssertionError(f"Changed outcome seeds {changed[:10]}, "
                                     f"changed timer seeds {timing[:10]}")


if __name__ == "__main__":
    main()
