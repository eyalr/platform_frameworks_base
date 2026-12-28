"""Plan and validate counterbalanced field measurements for idle_window.py."""

from itertools import permutations
import json
from math import comb
from random import Random
import re
from statistics import median


BUILDS = ("upstream", "prior_fork", "candidate")
ORDERS = tuple(permutations(BUILDS))
NANOSECONDS = 1_000_000_000


def is_uint(value):
    return type(value) is int and 0 <= value < 2**63


def schedules(seed, cycles):
    rng = Random(seed)
    for _ in range(cycles):
        orders = list(ORDERS)
        rng.shuffle(orders)
        yield from orders


def make_plan(target, offered, cycles, seed, workload, primary_metric, latency_budget_ms):
    if not is_uint(cycles) or not cycles or not is_uint(seed):
        raise ValueError("Supply a positive cycle count and a nonnegative seed.")
    if not is_uint(target) or not target or not is_uint(offered):
        raise ValueError("Supply a positive duration and a nonnegative offered job count.")
    plan = {
        "target_seconds": target,
        "offered_jobs": offered,
        "field_protocol": {
            "version": 1, "seed": seed, "workload_sha256": workload,
            "primary_metric": primary_metric, "min_settle_seconds": 1200,
            "min_between_windows_seconds": 900, "offer_tolerance_ms": 1000,
            "latency_budget_ms": latency_budget_ms,
        },
        "blocks": [],
    }
    for index, order in enumerate(schedules(seed, cycles), 1):
        block = {"order": list(order)}
        for arm in order:
            prefix = f"{index:03}-{arm}"
            block[arm] = {
                "before": f"{prefix}-before.json", "after": f"{prefix}-after.json",
                "workload": f"{prefix}-workload.json",
            }
        plan["blocks"].append(block)
    validate_plan(plan)
    return plan


def validate_plan(plan):
    protocol = plan["field_protocol"]
    if not isinstance(protocol, dict) or type(protocol.get("version")) is not int or protocol["version"] != 1:
        raise ValueError("Unsupported field protocol version.")
    limits = ("seed", "min_settle_seconds", "min_between_windows_seconds", "offer_tolerance_ms")
    if any(not is_uint(protocol.get(key)) for key in limits) or (
        not protocol["min_settle_seconds"] or not protocol["min_between_windows_seconds"]
    ):
        raise ValueError("Field protocol needs a seed, positive settling and washout, and an offer tolerance.")
    budget = protocol.get("latency_budget_ms")
    if budget is not None and (not is_uint(budget) or not budget):
        raise ValueError("The latency budget must be a positive integer or null.")
    work = protocol.get("workload_sha256")
    if not isinstance(work, str) or not re.fullmatch(r"[0-9a-f]{64}", work):
        raise ValueError("Supply a SHA-256 digest of the fixed workload configuration.")
    metric = protocol.get("primary_metric")
    if not isinstance(metric, str) or not metric.strip():
        raise ValueError("Declare a primary metric before collecting the study.")
    blocks = plan["blocks"]
    if not blocks or len(blocks) % len(ORDERS):
        raise ValueError("A field study requires complete six-block cycles.")
    for index, (block, order) in enumerate(zip(blocks, schedules(protocol["seed"], len(blocks) // 6)), 1):
        if not isinstance(block, dict) or block.keys() != {"order", *BUILDS} or block["order"] != list(order):
            raise ValueError(f"Block {index} does not match the seeded field schedule.")
    return protocol


def endpoint_times(snapshot):
    values = snapshot.get("host_unix_ns")
    if (
        not isinstance(values, list) or len(values) != 2 or not all(map(is_uint, values))
        or not 0 < values[0] < values[1]
    ):
        raise ValueError("Take both endpoints with snapshot --field to record host capture times.")
    return values


def read_workload(path, protocol, offered, before_latest_ms, after_cutoff_ms):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        started, finished = data["started_elapsed_ms"], data["finished_elapsed_ms"]
        jobs = data["jobs"]
        if (
            data["workload_sha256"] != protocol["workload_sha256"]
            or not is_uint(started) or not is_uint(finished)
            or not before_latest_ms < started <= finished < after_cutoff_ms
            or not isinstance(jobs, list) or len(jobs) != offered
        ):
            raise ValueError
        work = {}
        offers = {}
        latency = []
        for job in jobs:
            name = job["id"]
            offer, complete, units = (job[key] for key in (
                "offered_elapsed_ms", "completed_elapsed_ms", "work_units",
            ))
            if (
                not isinstance(name, str) or not name or name in work
                or not is_uint(offer) or not started <= offer <= finished
                or not is_uint(units)
            ):
                raise ValueError
            if complete is None:
                if units:
                    raise ValueError
            elif not is_uint(complete) or not offer <= complete <= finished or not units:
                raise ValueError
            else:
                latency.append(complete - offer)
            work[name] = units
            offers[name] = offer - started
    except (KeyError, ValueError, TypeError):
        raise ValueError(f"Invalid or out-of-window workload record: {path}") from None
    latency.sort()
    budget = protocol.get("latency_budget_ms")
    return (work, offers, {
        "completed_jobs": len(latency),
        "completed_work_units": sum(work.values()),
        "start_lag_ms": started - before_latest_ms,
        **({
            "median_completion_latency_ms": median(latency),
            "p95_completion_latency_ms": latency[(95 * len(latency) + 99) // 100 - 1],
            "max_completion_latency_ms": latency[-1],
        } if latency else {}),
        **({"jobs_exceeding_latency_budget": sum(value > budget for value in latency)}
           if budget is not None else {}),
    })


class FieldRuns:
    """Validate chronology, workload equivalence and comparable measurement conditions."""

    def __init__(self, protocol, target, offered):
        self.protocol = protocol
        self.target = target
        self.offered = offered
        self.boots = set()
        self.previous_end = None
        self.work = None
        self.offer_ranges = {}

    def check(self, path, before, after):
        start, before_end = endpoint_times(before)
        after_start, end = endpoint_times(after)
        if before_end >= after_start:
            raise ValueError("Host capture times overlap or are reversed.")
        washout_ns = self.protocol["min_between_windows_seconds"] * NANOSECONDS
        if self.previous_end is not None and start - self.previous_end < washout_ns:
            raise ValueError("Observed run order or time between field windows differs from the plan.")
        boot = before["identity"]["boot"]
        if boot in self.boots:
            raise ValueError("Field studies require a fresh boot for every run.")
        self.boots.add(boot)
        self.previous_end = end

        sources = before["readings"], after["readings"]
        brackets = [
            (min(row["bracket_cs"][0] for row in readings.values()),
             max(row["bracket_cs"][1] for row in readings.values()))
            for readings in sources
        ]
        (first_cs, last_before_cs), (first_after_cs, last_cs) = brackets
        if first_cs < self.protocol["min_settle_seconds"] * 100:
            raise ValueError("The first endpoint is too soon after boot.")
        limit = max(2, min(10, self.target * 0.01))
        if any(stop - begin > limit * 100 for begin, stop in brackets) or (
            max(before_end - start, end - after_start) > limit * NANOSECONDS
        ):
            raise ValueError("An endpoint capture is too slow for the field protocol.")
        if abs((end - start) / NANOSECONDS - (last_cs - first_cs) / 100) > 2 * limit:
            raise ValueError("Host and device window clocks disagree.")
        guard_ms = max(1000, after["readings"]["wakeups"]["data"]["matching_ms"] + 10)
        work, offers, summary = read_workload(
            path, self.protocol, self.offered, last_before_cs * 10 + 9,
            first_after_cs * 10 - guard_ms,
        )
        if self.work is None:
            self.work = work
        if work != self.work:
            raise ValueError("Job identities, successful jobs or completed work units differ across runs.")
        for name, time in offers.items():
            low, high = self.offer_ranges.get(name, (time, time))
            low, high = min(low, time), max(high, time)
            if high - low > self.protocol["offer_tolerance_ms"]:
                raise ValueError("The workload's offer timing differs across runs.")
            self.offer_ranges[name] = low, high
        return {"host_unix_ns": [start, end], **summary}

    def check_block(self, reports):
        lags = [report["field_run"]["start_lag_ms"] for report in reports.values()]
        if max(lags) - min(lags) > 5000:
            raise ValueError("Workload start offsets differ by more than five seconds within a block.")
        temperatures = [report["battery_endpoints"]["temperature_c"] for report in reports.values()]
        if any(abs(round(start * 10) - round(end * 10)) > 20 for start, end in temperatures):
            raise ValueError("Battery temperature drifted by more than 2 °C within a field window.")
        for endpoints in zip(*temperatures):
            tenths = [round(value * 10) for value in endpoints]
            if max(tenths) - min(tenths) > 20:
                raise ValueError("Battery temperatures differ by more than 2 °C across the block.")


def hide_unresolved_energy(report):
    unavailable = []
    charge = report["charge"]
    if charge and not charge["used_mAh"]:
        report["charge"] = None
        unavailable.append("fuel_gauge")
    rails = report["rails"]
    if rails:
        for name, channel in list(rails["channels"].items()):
            if not channel["delta_mJ"]:
                del rails["channels"][name]
                unavailable.append(name)
    if unavailable:
        report["unchanged_energy_counters"] = unavailable


def median_interval(values, confidence_per_mille):
    """Exact two-sided sign interval for the population median paired difference."""
    ordered = sorted(values)
    count = len(ordered)
    denominator = 1 << count
    tail = 0
    best = None
    for rank in range(count // 2):
        tail += comb(count, rank)
        if 2000 * tail > (1000 - confidence_per_mille) * denominator:
            break
        best = {"lower": ordered[rank], "upper": ordered[-rank - 1],
                "coverage_at_least": 1 - 2 * tail / denominator}
    return best


def uncertainty(metrics, primary):
    estimates = {}
    for control in ("upstream", "prior_fork"):
        differences = [candidate[primary] - baseline[primary] for candidate, baseline in
                       zip(metrics["candidate"], metrics[control])]
        interval = median_interval(differences, 975)
        estimates[control] = {
            "paired_blocks": len(differences),
            "paired_differences": differences,
            "median": median(differences),
            "median_interval": interval,
        }
    return {
        "metric": primary,
        "method": "exact sign intervals with Bonferroni correction across the two baselines",
        "minimum_joint_confidence": 0.95,
        "per_comparison_requested_confidence": 0.975,
        "candidate_minus_control": estimates,
    }
