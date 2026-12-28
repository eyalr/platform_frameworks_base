#!/usr/bin/env python3
"""Extract timestamp-only replay inputs from pinned Git LFS Wi-Fi captures."""

import argparse
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


SOURCE_URL = "https://github.com/receptemelli/WiFi-Dataset-SU-Airties"
SOURCE_REVISION = "7580395d498462fded4c868b5bcce2237f0ce725"
SOURCE_DOI = "10.1016/j.adhoc.2021.102608"
APPLICATIONS = {
    "netflix": ("netflix", "netflix"),
    "skype": ("skype", "skype"),
    "spotify": ("spotify", "spotify"),
    "twitch": ("twitch", "twitch"),
    "whatsapp": ("whatsapp", "whatsapp"),
    "youtube": ("youtube", "youtube"),
    "youtubelive": ("youtube live", "youtube_live"),
}
TRACE_IDS = (1, 11, 21)
START_S, END_S = 60, 660
WINDOW_MS = (END_S - START_S) * 1000


def sha256(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def verify_lfs(path, pointer):
    match = re.fullmatch(
        r"version https://git-lfs.github.com/spec/v1\noid sha256:([0-9a-f]{64})\n"
        r"size ([0-9]+)\n", pointer,
    )
    if not match:
        raise ValueError(f"{path}: expected a pinned Git LFS pointer")
    expected_hash, expected_size = match.groups()
    if path.stat().st_size != int(expected_size) or sha256(path) != expected_hash:
        raise ValueError(f"{path}: Git LFS size or SHA-256 mismatch")
    return expected_hash


def write_trace(source, destination):
    timestamps = []
    earliest = latest = previous = None
    reordered = total = before = after = 0
    with source.open(encoding="utf-8-sig", newline="") as data:
        rows = csv.reader(data, strict=True)
        header = next(rows, [])
        if header.count("Time") != 1:
            raise ValueError(f"{source}: expected one Time column")
        time_column = header.index("Time")
        for row in rows:
            if len(row) != len(header):
                raise ValueError(f"{source}:{rows.line_num}: unexpected column count")
            try:
                time = Decimal(row[time_column])
            except InvalidOperation as exc:
                raise ValueError(f"{source}:{rows.line_num}: invalid Time") from exc
            if not time.is_finite() or time < 0:
                raise ValueError(f"{source}:{rows.line_num}: invalid Time")
            if previous is not None and time < previous:
                reordered += 1
            previous = time
            earliest = time if earliest is None else min(earliest, time)
            latest = time if latest is None else max(latest, time)
            total += 1
            if time < START_S:
                before += 1
            elif time >= END_S:
                after += 1
            else:
                numerator, denominator = time.as_integer_ratio()
                timestamps.append(numerator * 1000 // denominator - START_S * 1000)

    timestamps.sort()
    ties = large_gaps = max_gap = 0
    for left, right in zip(timestamps, timestamps[1:]):
        gap = right - left
        ties += gap == 0
        large_gaps += gap > 1000
        max_gap = max(max_gap, gap)

    with destination.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("elapsed_ms", "duration_ms", "window_ms"))
        writer.writerows((time, 0, WINDOW_MS) for time in timestamps)

    return {
        "source_frames": total,
        "frames_before_window": before,
        "frames_at_or_after_window_end": after,
        "first_source_time_s": str(earliest) if earliest is not None else None,
        "last_source_time_s": str(latest) if latest is not None else None,
        "source_backward_steps": reordered,
        "active_frames": len(timestamps),
        "active_first_elapsed_ms": timestamps[0] if timestamps else None,
        "active_last_elapsed_ms": timestamps[-1] if timestamps else None,
        "active_observed_span_ms": timestamps[-1] - timestamps[0] if timestamps else None,
        "active_tied_steps": ties,
        "active_gaps_gt_1000_ms": large_gaps,
        "active_max_interframe_gap_ms": max_gap if len(timestamps) > 1 else None,
        "normalized_sha256": sha256(destination),
    }


def import_traces(checkout, output, manifest):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True)

    if git("rev-parse", "HEAD").strip() != SOURCE_REVISION:
        raise ValueError(f"{checkout}: expected checkout at {SOURCE_REVISION}")
    if manifest.resolve().is_relative_to(output.resolve()):
        raise ValueError("manifest must be outside the normalized trace directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    records = []
    with tempfile.TemporaryDirectory(prefix="wifi-timing-", dir=output.parent) as tmpdir:
        staged = Path(tmpdir)
        for application, (directory, prefix) in APPLICATIONS.items():
            for index in TRACE_IDS:
                path = f"{directory}/{prefix}_{index}.csv"
                filename = f"{application}-{index:02d}.csv"
                sha = verify_lfs(checkout / path, git("show", f"{SOURCE_REVISION}:{path}"))
                records.append({
                    "application": application,
                    "trace_index": index,
                    "source_path": path,
                    "source_lfs_sha256": sha,
                    "normalized_file": filename,
                    **write_trace(checkout / path, staged / filename),
                })

        provenance = {
            "source_url": SOURCE_URL,
            "source_revision": SOURCE_REVISION,
            "source_doi": SOURCE_DOI,
            "measurement": "downlink Wi-Fi QoS data frame arrival timestamps",
            "active_window_start_inclusive_s": START_S,
            "active_window_end_exclusive_s": END_S,
            "nominal_window_ms": WINDOW_MS,
            "trace_indices": list(TRACE_IDS),
            "trace_count": len(records),
            "total_active_frames": sum(record["active_frames"] for record in records),
            "traces_without_frame_at_or_after_window_end": [
                record["normalized_file"] for record in records
                if not record["frames_at_or_after_window_end"]
            ],
            "traces_without_active_frames": [
                record["normalized_file"] for record in records if not record["active_frames"]
            ],
            "traces": records,
        }
        output.mkdir(exist_ok=True)
        for record in records:
            filename = record["normalized_file"]
            (staged / filename).replace(output / filename)
        manifest.write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return provenance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        result = import_traces(args.checkout, args.output, args.manifest)
    except (OSError, ValueError, csv.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Verified and imported {result['trace_count']} traces with "
          f"{result['total_active_frames']} active Wi-Fi frames.")
    short = result["traces_without_frame_at_or_after_window_end"]
    if short:
        print("No frame at or after the window end: " + ", ".join(short))


if __name__ == "__main__":
    main()
