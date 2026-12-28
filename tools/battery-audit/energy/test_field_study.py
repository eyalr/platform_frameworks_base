import json
from pathlib import Path
import tempfile
import unittest

import field_study
import idle_window
from test_idle_window import snapshot


WORK = idle_window.digest("synthetic workload fixture")
DELTAS = (-3, 5, 4, -1, 0, -3, 3, 0, -2, 1, -4, 2)


class FieldStudyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.manifest = Path(directory.name) / "manifest.json"

    def write_json(self, path, data):
        (self.manifest.parent / path).write_text(json.dumps(data), encoding="utf-8")

    def edit(self, path, transform):
        data = json.loads((self.manifest.parent / path).read_text(encoding="utf-8"))
        transform(data)
        self.write_json(path, data)

    def plan(self, cycles=1, primary="mAh_per_completed_job"):
        plan = field_study.make_plan(1800, 1, cycles, 42, WORK, primary, 1100)
        self.write_json(self.manifest.name, plan)
        run_index = 0
        for block_index, block in enumerate(plan["blocks"]):
            for arm in block["order"]:
                run_index += 1
                spec = block[arm]
                used_mAh = {"upstream": 30, "prior_fork": 33, "candidate": 24}[arm]
                if cycles == 2 and arm == "candidate":
                    used_mAh = 30 + DELTAS[block_index]
                for phase in ("before", "after"):
                    data = snapshot(phase)
                    data["identity"]["boot"] = idle_window.digest(f"boot-{run_index}")
                    data["identity"]["build"] = idle_window.digest("build-" + arm)
                    time_s = 1_750_000_000 + 3000 * run_index + 1800 * (phase == "after")
                    data["host_unix_ns"] = [time_s * 10**9, time_s * 10**9 + 100_000_000]
                    if phase == "after":
                        data["readings"]["battery"]["data"]["gauge_uah"] = 2_476_000 - used_mAh * 1000
                    self.write_json(spec[phase], data)
                self.write_json(spec["workload"], {
                    "workload_sha256": WORK, "started_elapsed_ms": 2_060_000,
                    "finished_elapsed_ms": 2_100_000, "jobs": [{
                        "id": "fixed task", "offered_elapsed_ms": 2_061_000,
                        "completed_elapsed_ms": 2_062_000 + 200 * (arm == "candidate"),
                        "work_units": 100,
                    }],
                })
        return plan

    def test_small_cycle_has_no_joint_interval_and_reports_latency(self):
        plan = self.plan()
        self.assertEqual({tuple(block["order"]) for block in plan["blocks"]}, set(field_study.ORDERS))
        report = idle_window.study(self.manifest)
        contrasts = report["primary_uncertainty"]["candidate_minus_control"]
        self.assertEqual(contrasts["upstream"]["paired_blocks"], 6)
        self.assertIsNone(contrasts["upstream"]["median_interval"])
        self.assertIsNone(contrasts["prior_fork"]["median_interval"])
        self.assertEqual(contrasts["upstream"]["median"], -6)
        self.assertEqual(contrasts["prior_fork"]["median"], -9)
        self.assertEqual(report["per_build"]["candidate"]["p95_completion_latency_ms"]["median"], 1200)
        self.assertEqual(report["per_build"]["candidate"]["jobs_exceeding_latency_budget"]["median"], 1)

    def test_noisy_two_cycle_study_pairs_each_baseline_separately(self):
        plan = self.plan(cycles=2)
        self.assertEqual({tuple(block["order"]) for block in plan["blocks"][6:]}, set(field_study.ORDERS))
        contrasts = idle_window.study(self.manifest)["primary_uncertainty"]["candidate_minus_control"]
        upstream = contrasts["upstream"]["median_interval"]
        fork = contrasts["prior_fork"]["median_interval"]
        self.assertEqual((upstream["lower"], upstream["upper"]), (-3, 4))
        self.assertEqual((fork["lower"], fork["upper"]), (-6, 1))

    def test_exact_interval_keeps_ties(self):
        self.assertIsNone(field_study.median_interval([0] * 6, 975))
        self.assertEqual(field_study.median_interval([0] * 7, 975), {
            "lower": 0, "upper": 0, "coverage_at_least": 0.984375,
        })

    def test_rejects_out_of_order_field_windows(self):
        plan = self.plan()
        block = plan["blocks"][0]
        for phase in ("before", "after"):
            path = self.manifest.parent / block[block["order"][0]][phase]
            stamp = json.loads(path.read_text(encoding="utf-8"))["host_unix_ns"]
            self.edit(block[block["order"][1]][phase], lambda data: data.update(host_unix_ns=stamp))
        with self.assertRaisesRegex(ValueError, "Observed run order"):
            idle_window.study(self.manifest)
        block["order"].reverse()
        self.write_json(self.manifest.name, plan)
        with self.assertRaisesRegex(ValueError, "seeded field schedule"):
            idle_window.study(self.manifest)

    def test_rejects_boot_reuse(self):
        plan = self.plan()
        block = plan["blocks"][0]
        for phase in ("before", "after"):
            self.edit(block[block["order"][1]][phase],
                      lambda data: data["identity"].update(boot=idle_window.digest("boot-1")))
        with self.assertRaisesRegex(ValueError, "fresh boot"):
            idle_window.study(self.manifest)

    def test_checks_actual_work_and_offer_timing(self):
        plan = self.plan()
        block = plan["blocks"][0]
        name = block[block["order"][-1]]["workload"]
        self.edit(name, lambda data: data["jobs"][0].update(work_units=99))
        with self.assertRaisesRegex(ValueError, "completed work units"):
            idle_window.study(self.manifest)
        self.edit(name, lambda data: data["jobs"][0].update(
            work_units=100, offered_elapsed_ms=2_064_000, completed_elapsed_ms=2_066_000,
        ))
        with self.assertRaisesRegex(ValueError, "offer timing"):
            idle_window.study(self.manifest)

    def test_work_must_end_before_endpoint_and_thermal_drift_invalidates_run(self):
        plan = self.plan()
        spec = plan["blocks"][0]["candidate"]
        self.edit(spec["after"], lambda data: data["readings"]["battery"]["data"].update(
            temperature_deci_c=380,
        ))
        with self.assertRaisesRegex(ValueError, "temperature drifted"):
            idle_window.study(self.manifest)
        self.edit(spec["workload"], lambda data: data.update(finished_elapsed_ms=3_800_000))
        with self.assertRaisesRegex(ValueError, "out-of-window workload"):
            idle_window.study(self.manifest)

    def test_unchanged_energy_is_omitted_and_cannot_be_primary(self):
        plan = self.plan(primary="[S1]:MODEM/mean_mW")
        spec = plan["blocks"][0]["candidate"]
        self.edit(spec["after"], lambda data: data["readings"]["rails"]["data"].update(
            {"[S1]:MODEM": 10010},
        ))
        with self.assertRaisesRegex(ValueError, "Primary metric .* unavailable"):
            idle_window.study(self.manifest)
        plan["field_protocol"]["primary_metric"] = "mean_mA"
        self.write_json(self.manifest.name, plan)
        report = idle_window.study(self.manifest)
        self.assertNotIn("[S1]:MODEM/mean_mW", report["per_build"]["candidate"])
        self.assertEqual(report["blocks"][0]["candidate"]["unchanged_energy_counters"], ["[S1]:MODEM"])

    def test_flat_optional_rail_preserves_exposed_labels_across_cycles(self):
        plan = self.plan(cycles=2)
        for block in plan["blocks"][::6]:
            arm = block["order"][0]
            self.edit(block[arm]["after"], lambda data: data["readings"]["rails"]["data"].update(
                {"[S1]:MODEM": 10010},
            ))

        report = idle_window.study(self.manifest)
        self.assertEqual(report["primary_uncertainty"]["metric"], "mAh_per_completed_job")
        self.assertEqual(
            report["primary_uncertainty"]["candidate_minus_control"]["upstream"]["paired_blocks"], 12,
        )
        for metrics in report["per_build"].values():
            self.assertNotIn("[S1]:MODEM/mean_mW", metrics)
        for index in (0, 6):
            arm = plan["blocks"][index]["order"][0]
            self.assertEqual(report["blocks"][index][arm]["unchanged_energy_counters"], ["[S1]:MODEM"])

    def test_changed_exposed_rail_labels_are_rejected_across_cycles(self):
        plan = self.plan(cycles=2)
        spec = plan["blocks"][6]["candidate"]

        def rename_rail(data):
            channels = data["readings"]["rails"]["data"]
            channels["[S1]:WIFI"] = channels.pop("[S1]:MODEM")

        for phase in ("before", "after"):
            self.edit(spec[phase], rename_rail)
        with self.assertRaisesRegex(ValueError, r"Block 7\. Measurement sources or exposed rail labels"):
            idle_window.study(self.manifest)
