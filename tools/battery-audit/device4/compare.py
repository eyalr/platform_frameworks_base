#!/usr/bin/env python3
"""Compare root draw counts from two HeldStretchDeviceBenchmark captures."""
import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median

MARKER = "held_stretch_csv="
HEADER = "view,trial,phase,elapsed_ms,root_draws,width_px,height_px"
WIDGETS = ("SCROLL_VIEW", "HORIZONTAL_SCROLL_VIEW", "LIST_VIEW", "GRID_VIEW")
PHASES = ("idle", "ordinary", "held", "release")


def load(path):
    rows = {}
    with path.open() as capture:
        for line in capture:
            if MARKER in line:
                line = line.split(MARKER, 1)[1]
            elif not line.startswith(WIDGETS):
                continue
            line = line.strip()
            if line == HEADER:
                continue
            view, trial, phase, ms, draws, width, height = line.split(",")
            key = view, int(trial), phase
            data = tuple(map(int, (ms, draws, width, height)))
            if key in rows or view not in WIDGETS or phase not in PHASES:
                raise ValueError(f"{path}: repeated or invalid row: {line}")
            if data[0] <= 0 or data[1] < 0 or min(data[2:]) <= 0:
                raise ValueError(f"{path}: invalid measurement: {line}")
            rows[key] = data
    trials = sorted({key[1] for key in rows})
    if not trials or trials != list(range(1, trials[-1] + 1)):
        raise ValueError(f"{path}: no complete trials starting at 1")
    groups = defaultdict(list)
    for trial in trials:
        for view in WIDGETS:
            for phase in PHASES:
                key = view, trial, phase
                if key not in rows:
                    raise ValueError(f"{path}: missing {key}")
                groups[view, phase].append(rows[key])
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("patched", type=Path)
    args = parser.parse_args()
    try:
        stock = load(args.stock)
        patched = load(args.patched)
        summary = []
        for (view, phase), before in stock.items():
            after = patched[view, phase]
            if len(before) != len(after):
                raise ValueError("Both captures must have the same number of trials")
            if len({row[2:] for row in before + after}) != 1:
                raise ValueError(f"Viewport dimensions differ for {view}, {phase}")
            count = [median(row[1] for row in group) for group in (before, after)]
            rate = [median(1000 * row[1] / row[0] for row in group) for group in (before, after)]
            summary.append(f"{view},{phase},{len(before)},{count[0]:g},{count[1]:g},"
                           f"{rate[0]:.2f},{rate[1]:.2f}")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("view,phase,trials,stock_median_draws,patched_median_draws,"
          "stock_median_draws_per_s,patched_median_draws_per_s")
    print("\n".join(summary))


if __name__ == "__main__":
    main()
