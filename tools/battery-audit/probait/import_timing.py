#!/usr/bin/env python3
"""Extract verified packet arrival timing from a local ProBait CSV export."""

import argparse
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile


SOURCE_REVISION = "86d6c1ddb1f444816fe3a6049e10925a58fa1825"
ROW_PATH = re.compile(
    r"(Stationary|Mobility/(?:Bus|Car|Subway))/(Idle|Mixed(?: Usage)?)/ue([1-9][0-9]*)(_bg)?\.csv"
)
BLOB_ROW = re.compile(r"([0-9a-f]{40})  (.+)")
SECONDS = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def inventory(blob_list, wanted):
    sources = []
    seen = {}
    for line in blob_list.read_text(encoding="utf-8").splitlines():
        item = BLOB_ROW.fullmatch(line)
        match = ROW_PATH.fullmatch(item[2]) if item else None
        if not match:
            raise ValueError("Unrecognized row in the ProBait blob list.")
        context, condition, device, idle_suffix = match.groups()
        device = int(device)
        if wanted and device not in wanted:
            continue
        idle = condition == "Idle"
        if idle != bool(idle_suffix):
            raise ValueError("A capture's condition and filename disagree.")
        condition = "idle" if idle else "mixed"
        options = seen.setdefault(device, {})
        if condition in options:
            raise ValueError(f"Duplicate capture for UE{device} ({condition}).")
        options[condition] = context
        sources.append((device, condition, context, item[1], item[2]))
    if not seen or (wanted and seen.keys() != wanted) or any(
        len(options) != 2 or len(set(options.values())) != 1 for options in seen.values()
    ):
        raise ValueError("Each selected device needs one idle and one mixed capture in the same context.")
    return sorted(sources)


def load_times(path, expected):
    size = path.stat().st_size
    git_blob = hashlib.sha1(f"blob {size}\0".encode("ascii"))
    sha256 = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            git_blob.update(block)
            sha256.update(block)
    if git_blob.hexdigest() != expected:
        raise ValueError(f"Git blob hash mismatch for {path}.")
    timestamps = []
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as source:
        rows = csv.reader(source, strict=True)
        header = next(rows, [])
        if header.count("Time") != 1:
            raise ValueError(f"Missing or ambiguous Time column in {path}.")
        index = header.index("Time")
        for row in rows:
            if not row:
                continue
            if len(row) <= index or not SECONDS.fullmatch(row[index]):
                raise ValueError(f"Invalid Time at CSV line {rows.line_num} in {path}.")
            timestamps.append(Decimal(row[index]))
    if len(timestamps) < 2:
        raise ValueError(f"At least two packet timestamps are required in {path}.")
    return timestamps, sha256.hexdigest()


def extract(root, source, output, window_ms):
    device, condition, context, blob, relative_path = source
    times, digest = load_times(root / relative_path, blob)
    inversions = sum(after < before for before, after in zip(times, times[1:]))
    first_row_is_earliest = times[0] == min(times)
    times.sort()
    origin = times[0]
    span_ms = (times[-1] - origin) * 1000
    if span_ms <= 0:
        raise ValueError(f"UE{device} {condition} has no observed duration.")
    if window_ms is None:
        window_ms = int(span_ms) + 1
    elif span_ms < window_ms:
        raise ValueError(f"UE{device} {condition} covers only {span_ms} ms, below {window_ms} ms.")

    name = f"ue{device:02}-{condition}.csv"
    retained = 0
    previous = 0
    max_gap = 0
    same_ms = 0
    with (output / name).open("x", encoding="ascii", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("elapsed_ms", "duration_ms", "window_ms"))
        for timestamp in times:
            elapsed = int((timestamp - origin) * 1000)
            if elapsed >= window_ms:
                break
            if retained:
                max_gap = max(max_gap, elapsed - previous)
                same_ms += elapsed == previous
            writer.writerow((elapsed, 0, window_ms))
            retained += 1
            previous = elapsed
    return {
        "device_index": device, "condition": condition, "context": context, "file": name,
        "source_path": relative_path, "source_git_blob_sha1": blob, "source_sha256": digest,
        "observed_span_ms": str(span_ms), "source_packet_count": len(times),
        "retained_packet_count": retained, "first_elapsed_ms": 0, "last_elapsed_ms": previous,
        "max_interarrival_gap_ms": max_gap, "trailing_gap_ms": window_ms - previous,
        "window_ms": window_ms, "out_of_order_transitions": inversions,
        "first_row_is_earliest": first_row_is_earliest, "same_millisecond_arrivals": same_ms,
    }


def convert(root, blob_list, output, manifest, window_ms, wanted=None):
    if output.exists() or manifest.exists() or output.resolve() in manifest.resolve().parents:
        raise ValueError("Choose a new output directory and a new manifest outside it.")
    sources = inventory(blob_list, wanted)
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        traces = Path(staging) / "traces"
        traces.mkdir()
        results = [extract(root, source, traces, window_ms) for source in sources]
        summary = {
            "source_revision": SOURCE_REVISION, "window_ms": window_ms, "traces": results,
        }
        with manifest.open("x", encoding="utf-8") as file:
            try:
                json.dump(summary, file, indent=2)
                file.write("\n")
                file.flush()
                traces.rename(output)
            except OSError:
                manifest.unlink()
                raise
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path, help="Local checkout or export of the pinned source")
    parser.add_argument("output", type=Path, help="New directory for timing-only CSVs")
    parser.add_argument("manifest", type=Path, help="New summary JSON outside the output directory")
    parser.add_argument("--blobs", type=Path, default=Path(__file__).with_name("blobs.txt"))
    parser.add_argument("--ue", action="append", type=int, help="Retain one device pair, repeatable")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--window-ms", type=int, help="Uniform window length, default 900000 ms")
    mode.add_argument("--full", action="store_true", help="Use each capture's observed duration")
    args = parser.parse_args()
    try:
        if args.window_ms is not None and args.window_ms <= 0:
            raise ValueError("Window length must be positive.")
        window_ms = None if args.full else (args.window_ms or 900_000)
        summary = convert(args.raw, args.blobs, args.output, args.manifest, window_ms, set(args.ue or ()))
    except (csv.Error, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Imported {len(summary['traces'])} timing traces.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
