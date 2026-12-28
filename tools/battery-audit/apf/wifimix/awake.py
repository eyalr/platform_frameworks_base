# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Model whole-host activity by combining packet residence and common awake intervals."""

import csv
from dataclasses import dataclass


@dataclass(frozen=True)
class Activity:
    resumes: int
    awake_ms: int
    covered_deliveries: int


def load_awake(path, horizon):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames != ["start_ms", "end_ms"]:
            raise ValueError("Awake TSV header must be start_ms and end_ms")
        result = [(int(row["start_ms"]), int(row["end_ms"])) for row in reader]
    if any(not 0 <= start < end <= horizon for start, end in result):
        raise ValueError("Awake intervals must be positive and within the replay hour")
    return result


def joined_intervals(intervals):
    # Adjacent activity does not introduce a modeled suspend/resume at the shared endpoint.
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            beginning, previous_end = merged[-1]
            merged[-1] = (beginning, max(previous_end, end))
        else:
            merged.append((start, end))
    return merged


def activity(deliveries, awake, residence_ms, horizon):
    if residence_ms <= 0:
        raise ValueError("Residence must be positive")
    if any(not 0 <= at < horizon for at in deliveries):
        raise ValueError("Deliveries must occur within the observation window")
    if any(not 0 <= start < end <= horizon for start, end in awake):
        raise ValueError("Awake intervals must be positive and within the observation window")
    background = joined_intervals(awake)
    # Coverage uses the observed background alone. Packet-initiated overlap is represented
    # separately by merging the intervals of every delivery in the arm.
    covered = sum(any(start <= at < end for start, end in background) for at in deliveries)
    intervals = [(at, min(at + residence_ms, horizon)) for at in deliveries]
    merged = joined_intervals(background + intervals)
    already_awake = bool(background and background[0][0] == 0)
    return Activity(len(merged) - int(already_awake),
                    sum(end - start for start, end in merged), covered)


def energy_delta(resumes_saved, awake_ms_saved, added_ops, added_replies,
                 resume_mj, awake_mw, opcode_nj, reply_uj):
    # Residence and per-transition costs represent different parts of the model.
    return (resumes_saved * resume_mj + awake_ms_saved * awake_mw / 1000
            - added_ops * opcode_nj / 1_000_000 - added_replies * reply_uj / 1000)
