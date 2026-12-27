#!/usr/bin/env python3
"""Replay single-network job batching on a shared stream of check events."""

from bisect import bisect_right
from collections import defaultdict
import argparse
import csv
from dataclasses import dataclass, replace
from heapq import nlargest
from pathlib import Path
import random


HERE = Path(__file__).resolve().parent
POLICIES = ("immediate", "count3", "additive", "topk")


@dataclass(frozen=True)
class Job:
    name: str
    ready: int
    deadline: int | None = None
    urgent: bool = False


@dataclass(frozen=True)
class Trace:
    name: str
    jobs: tuple[Job, ...]
    # Pre-existing guaranteed checks. Only the next guaranteed check is
    # visible to a decision, never future arrivals or external activity.
    guaranteed: tuple[int, ...]
    active_windows: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class Settings:
    k: int = 3
    budget: int = 36
    age_cap: int = 65
    tail: int = 0


@dataclass(frozen=True)
class Dispatch:
    time: int
    reason: str
    jobs: tuple[Job, ...]
    cold: bool
    incremental_cold: bool
    score: int | None
    next_guaranteed: int | None

    def delays(self):
        return [self.time - job.ready for job in self.jobs]


class TopK:
    def __init__(self, k):
        self.k = k
        # Any finished delay below the kth largest never improves a future top-k.
        self.finished = []

    def increase(self, pending_delays):
        return sum(nlargest(self.k, self.finished + pending_delays)) - sum(self.finished)

    def finish(self, delays):
        self.finished = nlargest(self.k, self.finished + delays)


def replay(trace, settings, policy):
    if policy not in POLICIES:
        raise ValueError(f"unknown policy: {policy}")
    if settings.k < 1 or min(settings.budget, settings.age_cap) < 1 or settings.tail < 0:
        raise ValueError(f"invalid settings: {settings}")
    if trace.guaranteed != tuple(sorted(set(trace.guaranteed))):
        raise ValueError("guaranteed check times must be unique and sorted")
    if len({job.name for job in trace.jobs}) != len(trace.jobs):
        raise ValueError("job names must be unique")

    arrivals = defaultdict(list)
    for job in trace.jobs:
        if job.deadline is not None and job.deadline < job.ready:
            raise ValueError(f"deadline precedes readiness: {job}")
        arrivals[job.ready].append(job)
    activity = defaultdict(int)
    for start, end in trace.active_windows:
        if end <= start:
            raise ValueError("network activity window must have positive duration")
        activity[start] = max(activity[start], end)

    times = sorted(set(trace.guaranteed) | arrivals.keys() | activity.keys())
    ready = []
    dispatches = []
    active_until = -1
    state = TopK(settings.k)
    for now in times:
        active_until = max(active_until, activity.get(now, -1))
        ready.extend(arrivals.get(now, ()))
        if not ready:
            continue
        index = bisect_right(trace.guaranteed, now)
        next_check = trace.guaranteed[index] if index < len(trace.guaranteed) else None
        delays = [now - job.ready for job in ready]
        score = None
        if policy == "topk":
            score = state.increase(delays)
        elif policy == "additive":
            score = sum(delays)

        heated = now < active_until
        urgent = any(job.urgent for job in ready)
        if urgent:
            reason = "urgent"
        elif heated:
            reason = "active"
        elif any(job.deadline is not None and now >= job.deadline for job in ready):
            reason = "deadline"
        elif max(delays) >= settings.age_cap:
            reason = "age_cap"
        elif any(next_check is None
                 or next_check > job.ready + settings.age_cap
                 or (job.deadline is not None and next_check > job.deadline)
                 for job in ready):
            # Without another guaranteed check by the limit, release now. A
            # future unscheduled arrival or network event cannot justify waiting.
            reason = "last_safe_check"
        elif policy == "immediate":
            reason = "immediate"
        elif policy == "count3" and len(ready) >= 3:
            reason = "count"
        elif score is not None and score >= settings.budget:
            reason = "budget"
        else:
            continue

        dispatches.append(Dispatch(now, reason, tuple(ready), not heated,
                                   not heated and not urgent, score, next_check))
        if policy == "topk":
            state.finish(delays)
        if not heated and settings.tail:
            active_until = now + settings.tail
        ready.clear()

    validate(trace, settings, dispatches)
    return dispatches


def validate(trace, settings, dispatches):
    opportunities = (set(trace.guaranteed) | {job.ready for job in trace.jobs}
                     | {start for start, _ in trace.active_windows})
    seen = set()
    for batch in dispatches:
        if batch.time not in opportunities:
            raise AssertionError(f"dispatch occurred outside trace events: {batch}")
        for job, delay in zip(batch.jobs, batch.delays()):
            if job.name in seen or not 0 <= delay <= settings.age_cap:
                raise AssertionError(f"duplicate launch or age violation: {job}")
            if job.deadline is not None and batch.time > job.deadline:
                raise AssertionError(f"deadline violated: {job}")
            if job.urgent and delay != 0:
                raise AssertionError(f"urgent job was delayed: {job}")
            seen.add(job.name)
    if seen != {job.name for job in trace.jobs}:
        raise AssertionError("at least one job was never dispatched")


def jobs_at(times, prefix):
    return tuple(Job(f"{prefix}{i:02}", time) for i, time in enumerate(times))


def irregular_checks(until):
    checks = [0]
    gaps = (8, 13, 7, 16, 11, 21, 9)
    while checks[-1] < until:
        checks.append(checks[-1] + gaps[(len(checks) - 1) % len(gaps)])
    return tuple(checks)


def traces():
    mixed = jobs_at(
        (2, 5, 17, 44, 53, 59, 61, 87, 106, 109, 116, 149, 152, 160, 165,
         201, 205, 222, 248, 251, 271, 302, 303, 305, 315, 351, 359, 382, 401,
         405, 408, 448, 477, 488, 523, 524, 549, 568, 587, 588), "m")
    mixed += (Job("urgent1", 62, urgent=True), Job("urgent2", 307, urgent=True),
              Job("report", 237, 256), Job("upload", 471, 499))
    sparse = jobs_at((4, 83, 159, 239, 327, 421, 509, 590), "s")
    burst = jobs_at((t + i % 4 for t in (13, 111, 209, 307, 405, 503)
                     for i in range(10)), "b")
    near = tuple(Job(f"n{i:02}", t, t + (6 if i % 2 else 13))
                 for i, t in enumerate((5, 12, 24, 53, 56, 69, 88, 114, 125, 152, 164, 187)))
    near += jobs_at((4, 51, 84, 126, 150, 181), "other")
    gaps = jobs_at((0, 1, 2, 54, 55, 59, 111, 112, 115, 177, 181, 182,
                    242, 246, 286, 291, 331, 336), "g")
    return (
        Trace("mixed", mixed, irregular_checks(730), ((207, 216), (390, 400), (552, 563))),
        Trace("sparse", sparse, irregular_checks(730), ((188, 200), (620, 627))),
        Trace("burst", burst, irregular_checks(650), ((212, 222),)),
        Trace("near_deadline", near, irregular_checks(320), ((123, 133),)),
        Trace("adversarial_gaps", gaps,
              (0, 50, 72, 88, 108, 125, 142, 165, 190, 215, 240, 290, 320, 370, 430, 460)),
    )


def verify():
    state = TopK(3)
    state.finish([40, 35, 25])
    assert state.increase([20, 26, 50]) == 25
    assert state.increase([20, 20]) == 0
    rng = random.Random(20591)
    for k in range(1, 9):
        state = TopK(k)
        complete = []
        for _ in range(200):
            projected = [rng.randrange(100) for _ in range(rng.randrange(12))]
            old = sum(sorted(complete, reverse=True)[:k])
            new = sum(sorted(complete + projected, reverse=True)[:k])
            assert state.increase(projected) == new - old
            state.finish(projected)
            complete.extend(projected)

    checks = (0, 5, 10, 30, 80)
    urgent = Trace("test_urgent", (Job("a", 0), Job("u", 10, urgent=True)), checks)
    for policy in POLICIES:
        runs = replay(urgent, Settings(), policy)
        assert runs[-1].time == 10 and runs[-1].reason == "urgent"
        assert not runs[-1].incremental_cold

    forced = Trace("test_forced", (Job("a", 0, 9), Job("b", 10)), (0, 5, 10, 30))
    runs = replay(forced, Settings(age_cap=20), "topk")
    assert [run.time for run in runs] == [5, 30]
    assert [run.reason for run in runs] == ["last_safe_check", "age_cap"]

    exact = Trace("test_exact", (Job("a", 0),), checks)
    runs = replay(exact, Settings(budget=10), "topk")
    assert (runs[0].time, runs[0].reason, runs[0].score) == (10, "budget", 10)

    crossing = Trace("test_no_added_check", (Job("a", 0),), checks)
    runs = replay(crossing, Settings(budget=7), "topk")
    assert runs[0].time == 10 and runs[0].score == 10

    active = Trace("test_active", (Job("a", 0), Job("b", 10)), checks, ((9, 15),))
    runs = replay(active, Settings(), "topk")
    assert [run.time for run in runs] == [9, 10]
    assert all(not run.cold and run.reason == "active" for run in runs)

    retained = Trace("test_history", (Job("a", 0), Job("b", 12)),
                     (0, 10, 12, 22, 30, 100))
    top = replay(retained, Settings(k=1, budget=10), "topk")
    additive = replay(retained, Settings(budget=10), "additive")
    assert [run.time for run in top] == [10, 30]
    assert [run.time for run in additive] == [10, 22]


def percentile(values, percentage):
    """Nearest rank for a nonempty ascending list."""
    return values[(percentage * len(values) + 99) // 100 - 1]


def aggregate(trace, settings, policy, runs):
    delays = sorted(delay for run in runs for delay in run.delays())
    return (
        trace.name, policy, settings.k if policy == "topk" else "",
        settings.budget if policy in ("topk", "additive") else "",
        settings.age_cap, settings.tail, len(delays), len(runs),
        sum(run.incremental_cold for run in runs), sum(run.cold for run in runs),
        sum(run.reason == "last_safe_check" for run in runs),
        percentile(delays, 50), percentile(delays, 95), delays[-1],
        sum(nlargest(3, delays)),
    )


METRIC_FIELDS = (
    "trace", "policy", "k", "budget_job_seconds", "age_cap_s", "tail_s", "jobs",
    "batches", "incremental_cold_batches", "all_cold_batches", "last_safe_batches",
    "p50_wait_s", "p95_wait_s", "max_wait_s", "final_top3_wait_s",
)


def write_csv(file, header, rows):
    with file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def benchmark(output):
    output.mkdir(parents=True, exist_ok=True)
    default = Settings()
    primary = []
    events = []
    sensitivity = []
    for trace in traces():
        for policy in POLICIES:
            runs = replay(trace, default, policy)
            primary.append(aggregate(trace, default, policy, runs))
            for run in runs:
                events.append((trace.name, policy, run.time, run.reason, int(run.cold),
                               int(run.incremental_cold), run.score, run.next_guaranteed,
                               " ".join(job.name for job in run.jobs),
                               " ".join(str(delay) for delay in run.delays())))
        for k in (1, 3, 6):
            for budget in (20, 36, 70):
                variant = replace(default, k=k, budget=budget)
                sensitivity.append(aggregate(trace, variant, "topk", replay(trace, variant, "topk")))
        for budget in (20, 70):
            variant = replace(default, budget=budget)
            sensitivity.append(aggregate(trace, variant, "additive",
                                         replay(trace, variant, "additive")))
        for variant in (replace(default, age_cap=30), replace(default, age_cap=120),
                        replace(default, tail=12)):
            for policy in POLICIES:
                sensitivity.append(aggregate(trace, variant, policy, replay(trace, variant, policy)))
    write_csv(output / "results.csv", METRIC_FIELDS, primary)
    write_csv(output / "sensitivity.csv", METRIC_FIELDS, sensitivity)
    write_csv(output / "dispatches.csv",
              ("trace", "policy", "t_s", "reason", "cold", "incremental_cold",
               "score", "next_guaranteed_s", "job_ids", "wait_seconds"), events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    verify()
    if not args.verify_only:
        benchmark(args.out)
    print("Verified exact top-k deltas, replay checks, deadline and age caps, and urgent handling.")


if __name__ == "__main__":
    main()
