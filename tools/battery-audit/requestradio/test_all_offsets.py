import csv
from hashlib import sha256
import os
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

import all_offsets as exact
import replay


class AllOffsetsTest(unittest.TestCase):
    def test_randomized_all_phases_match_scalar_oracle(self):
        rng = Random(448380)
        for _ in range(2000):
            low = rng.randint(0, 30)
            high = low + rng.randint(0, 45)
            tail = rng.randint(1, 15)
            packets = sorted(rng.choices(range(170), k=rng.randint(0, 40)))
            background = exact.OffsetBackground(packets, tail, 170)
            spans = sorted((start, start + rng.randint(1, 25))
                           for start in rng.choices(range(55), k=rng.randint(0, 12)))
            expected = tuple(map(sum, zip(*(background.measure(spans, offset)
                                            for offset in range(low, high + 1)))))
            self.assertEqual(expected, exact.sum_measures(background, replay.union(spans, 170), low, high))

    def test_touching_intervals_merge_without_overlap(self):
        background = exact.OffsetBackground((0, 20), 10, 40)
        self.assertEqual((10, -1), exact.sum_measures(background, [(10, 20)], 0, 0))
        self.assertEqual((28, -1), exact.sum_measures(background, [(10, 20)], -1, 1))

    def test_uses_exact_capture_sign_and_orders_worst_before_rounding(self):
        def score(delta):
            return exact.score_comparison((0, 0), (delta, 0), 10**12, 300, 100, "matched")

        captures = [("a", score(1)), ("c", score(2)), ("b", score(2)),
                    ("d", score(0)), ("e", score(-1))]
        result = exact.group_metrics(captures, 300)
        self.assertEqual(0, result["mean_delta_energy_mj"])
        self.assertEqual("b", result["worst_trace_energy_uj"])
        self.assertEqual((3, 1, 1), tuple(result[f"captures_energy_uj_{sign}"]
                                         for sign in ("increased", "tied", "decreased")))

    def test_energy_and_break_even_use_wall_and_activation_sums(self):
        scores = exact.score_comparison((3000, 2), (2000, 5), 3, 300, 100, "matched")
        self.assertEqual(0, scores["delta_energy_uj"])
        self.assertEqual(100, exact.metrics_row(scores, 300)["break_even_mj_per_activation"])
        recovery = exact.score_comparison((3000, 2), (2000, 5), 3, 300, 100, "recovery")
        self.assertEqual("", exact.metrics_row(recovery, 300)["break_even_mj_per_activation"])
        self.assertEqual("", exact.group_metrics([("capture", recovery)], 300)["captures_energy_uj_tied"])

    def test_default_rejects_unequal_bytes_and_explicit_handling_is_pair_specific(self):
        event = replay.Event(0, 1, 100, "network")
        schedules = {"work": {"upstream": [], "fork": [event], "candidate": [event]}}
        with self.assertRaisesRegex(ValueError, "upstream has 0 network bytes"):
            exact.work_inventory(schedules, set(), False)
        _, status = exact.work_inventory(schedules, {"upstream:work"}, False)
        self.assertEqual({"upstream": "recovery", "fork": "matched"}, status["work"])
        _, status = exact.work_inventory(schedules, set(), True)
        self.assertEqual({"upstream": "skipped_unmatched", "fork": "matched"}, status["work"])

    def test_verified_equivalence_includes_energy_for_the_selected_pair(self):
        event = replay.Event(0, 1000, 100, "network")
        schedules = {"wifi_work": {"upstream": [event], "fork": [event], "candidate": []}}
        work, statuses = exact.work_inventory(schedules, set(), True, {"upstream:wifi_work"})
        self.assertEqual({"upstream": "equivalent_outcome", "fork": "skipped_unmatched"},
                         statuses["wifi_work"])
        with TemporaryDirectory() as folder:
            out = Path(folder)
            exact.write_results(out, schedules, work, statuses, None, None, None)
            with (out / "work.csv").open(newline="") as stream:
                work_rows = {row["arm"]: row for row in csv.DictReader(stream)}
            self.assertEqual("equivalent_outcome", work_rows["upstream"]["comparison_status"])
            self.assertEqual("100", work_rows["upstream"]["bytes"])
            self.assertEqual("0", work_rows["candidate"]["bytes"])
            for filename in ("by-trace.csv", "by-group.csv"):
                with (out / filename).open(newline="") as stream:
                    rows = list(csv.DictReader(stream))
                self.assertTrue(rows)
                for row in rows:
                    self.assertEqual("upstream", row["baseline"])
                    self.assertEqual("equivalent_outcome", row["status"])
                    self.assertLess(int(row["delta_energy_uj"]), 0)

    def test_equivalent_outcome_selectors_validate_and_cannot_overlap_recovery(self):
        schedules = {"work": {arm: [] for arm in replay.ARMS}}
        _, statuses = exact.work_inventory(schedules, {"fork:work"}, False, {"upstream:work"})
        self.assertEqual({"upstream": "equivalent_outcome", "fork": "recovery"}, statuses["work"])
        _, statuses = exact.work_inventory(schedules, set(), False, {"work"})
        self.assertEqual({"upstream": "equivalent_outcome", "fork": "equivalent_outcome"},
                         statuses["work"])
        for recoveries, equivalents in [
                ({"work"}, {"upstream:work"}),
                ({"upstream:work"}, {"work"}),
                ({"upstream:work"}, {"upstream:work"})]:
            with self.assertRaisesRegex(ValueError, "conflicting .*upstream:work"):
                exact.work_inventory(schedules, recoveries, False, equivalents)
        for selector in ("missing", "upstream:", "candidate:work"):
            with self.assertRaisesRegex(ValueError, "unknown equivalent outcome"):
                exact.work_inventory(schedules, set(), False, {selector})

    def test_routes_prefixes_and_skips_unused_capture_sources(self):
        unused = Path("/unused-directory")
        for name, radio in (("cell_foo", "cellular"), ("Cell-foo", "cellular"),
                            ("wifi_foo", "wifi"), ("WIFI-foo", "wifi"), ("dhcpFoo", "wifi")):
            schedules = {name: {arm: [] for arm in replay.ARMS}}
            work, statuses = exact.work_inventory(schedules, set(), False)
            rows = list(exact.comparisons(schedules, work, statuses, unused if radio == "wifi" else None,
                                         unused if radio == "cellular" else None,
                                         unused if radio == "wifi" else None))
            self.assertEqual(8, len(rows))
            self.assertTrue(all(key[:3] == ("isolated", "isolated", radio)
                                and bounds == (0, 0) for key, _, bounds, _ in rows))
        self.assertTrue(all(exact.transport_matches("unprefixed", radio) for radio in replay.RADIOS))

    def test_uses_last_whole_phase_including_full_tail(self):
        trace = replay.Trace("wifi", "capture", 30, ())
        self.assertEqual((10, 10), exact.phase_bounds(trace, 10, 10))
        with self.assertRaisesRegex(ValueError, "no whole placement"):
            exact.phase_bounds(trace, 11, 10)
        background = exact.OffsetBackground((), 10, trace.window)
        self.assertEqual({"fork": (10, 1)},
                         exact.score_arms({"fork": [(10, 20)]}, background, (10, 10)))
        with self.assertRaisesRegex(ValueError, "does not fit"):
            exact.score_arms({"fork": [(10, 20)]}, background, (10, 11))

    def test_skipping_all_unmatched_leaves_auditable_csvs(self):
        schedules = {"work": {"upstream": [], "fork": [],
                              "candidate": [replay.Event(0, 1, 100, "network")]}}
        work, statuses = exact.work_inventory(schedules, set(), True)
        with TemporaryDirectory() as folder:
            out = Path(folder)
            exact.write_results(out, schedules, work, statuses, None, None, None)
            for filename in ("by-trace.csv", "by-group.csv"):
                with (out / filename).open(newline="") as stream:
                    table = csv.DictReader(stream)
                    self.assertIn("status", table.fieldnames)
                    self.assertEqual([], list(table))
            with (out / "work.csv").open(newline="") as stream:
                self.assertEqual(["skipped_unmatched", "skipped_unmatched", ""],
                                 [row["comparison_status"] for row in csv.DictReader(stream)])


@unittest.skipUnless(os.environ.get("ALL_OFFSETS_ARCHIVE_ROOT"), "set ALL_OFFSETS_ARCHIVE_ROOT to the prior workspace")
class AllOffsetsArchiveTest(unittest.TestCase):
    def test_prior_exact_capture_and_exhaustive_results(self):
        root = Path(os.environ["ALL_OFFSETS_ARCHIVE_ROOT"])
        archive = root / "reduce/outputs/holdout/phase"
        later = root / "work-op/later"
        for line in (root / "opportunity/later-cell/SHA256SUMS").read_text().splitlines():
            digest, filename = line.split()
            self.assertEqual(digest, sha256((later / filename).read_bytes()).hexdigest(), filename)
        with (archive / "exact-means-by-trace.csv").open(newline="") as stream:
            previous = {
                (row["set"], row["group"], row["scenario"], int(row["tail_ms"]), row["trace"]): row
                for row in csv.DictReader(stream)
            }
        selected = {key[2] for key in previous}
        schedules = replay.load_events([
            root / "framework/tools/battery-audit/syncreduce/events.csv",
            root / "ipsec/tools/battery-audit/keepalivereduce/events.csv",
        ])
        schedules = {name: events for name, events in schedules.items() if name in selected}
        recoveries = {f"fork:{name}" for name in selected}
        work, statuses = exact.work_inventory(schedules, recoveries, True)
        observed = {}
        for key, trace, (low, high), scores in exact.comparisons(
                schedules, work, statuses, root / "t15", root / "twifi", later):
            source, group, _, scenario, tail, baseline, status, power, activation_cost, *_ = key
            if source == "isolated" or baseline != "fork":
                continue
            self.assertEqual("recovery", status)
            self.assertNotIn("delta_energy_uj", scores)
            # Reconstruct the legacy arithmetic for the archive check only.
            scores.update({
                f"{arm}_energy_uj": scores[f"{arm}_wall_ms"] * power
                + scores[f"{arm}_activations"] * activation_cost * 1000
                for arm in ("baseline", "candidate", "delta")
            })
            lookup = (source, group, scenario, tail, trace)
            observed[lookup] = scores
            row = previous[lookup]
            self.assertEqual((int(row["min_offset_ms"]), int(row["max_offset_ms"])), (low, high))
            for field, result in scores.items():
                self.assertEqual(int(row[field.replace("baseline_", "fork_")]), result,
                                 (lookup, field))
        self.assertEqual(912, len(observed))
        self.assertEqual(set(previous), set(observed))
        with (archive / "phase-results.csv").open(newline="") as stream:
            exhaustive = {row["trace"]: row for row in csv.DictReader(stream)
                          if row["population"] == "integer_ms"}
        totals = {"phases": 0, "delta_activations": 0, "delta_energy_uj": 0}
        for trace, row in exhaustive.items():
            if trace == "all_mixed":
                continue
            scores = observed[("later", "cell_mixed", "ike_system_queued_replacement_2ms", 10000, trace)]
            phases = scores["phases"]
            self.assertEqual(int(row["placements"]), phases)
            self.assertEqual(int(row["activations_worse"]) - int(row["activations_reduced"]),
                             scores["delta_activations"])
            self.assertLess(phases, 1_000_000)
            self.assertEqual(round(float(row["mean_wall_delta_ms"]) * phases), scores["delta_wall_ms"])
            self.assertAlmostEqual(float(row["mean_energy_delta_mj"]),
                                   scores["delta_energy_uj"] / (1000 * phases), places=6)
            for field in totals:
                totals[field] += scores[field]
        self.assertEqual((5_759_992, 128), (totals["phases"], totals["delta_activations"]))
        self.assertAlmostEqual(float(exhaustive["all_mixed"]["mean_energy_delta_mj"]),
                               totals["delta_energy_uj"] / (1000 * totals["phases"]), places=6)


if __name__ == "__main__":
    unittest.main()
