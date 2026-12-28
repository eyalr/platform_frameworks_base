# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from awake import Activity, activity, energy_delta, load_awake
from workload import HOUR_MS, PROFILES, build_timing


class ActivityTest(unittest.TestCase):
    def test_known_awake_deliveries_extend_one_interval(self):
        self.assertEqual(activity([150, 240, 500], [(100, 200)], 100, 1000),
                         Activity(2, 340, 1))

    def test_equal_timestamp_does_not_charge_two_transitions(self):
        self.assertEqual(activity([100, 100, 150], [], 50, 1000), Activity(1, 100, 0))

    def test_packets_can_bridge_two_exogenous_intervals(self):
        awake = [(100, 200), (250, 300)]
        self.assertEqual(activity([], awake, 100, 1000), Activity(2, 150, 0))
        self.assertEqual(activity([190], awake, 100, 1000), Activity(1, 200, 1))

    def test_already_awake_and_right_censoring(self):
        self.assertEqual(activity([8], [(0, 3)], 100, 10), Activity(1, 5, 0))
        self.assertEqual(activity([0], [], 2, 10), Activity(1, 2, 0))

    def test_zero_effect_when_fully_covered(self):
        awake = [(0, 1000)]
        self.assertEqual(activity([100, 999], awake, 100, 1000),
                         Activity(0, 1000, 2))

    def test_input_validation(self):
        for bad in (([1000], [], 50), ([], [(300, 200)], 50), ([], [], 0)):
            with self.assertRaises(ValueError):
                activity(*bad, 1000)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "awake.tsv"
            path.write_text("start_ms\tend_ms\n17\t99\n105\t127\n")
            self.assertEqual(load_awake(path, 200), [(17, 99), (105, 127)])
            with self.assertRaises(ValueError):
                load_awake(path, 126)

    def test_energy_units_and_sign(self):
        self.assertAlmostEqual(energy_delta(1, 100, 10_000, 5, 1, 5, 1, 10), 1.44)
        self.assertAlmostEqual(energy_delta(0, 0, 10_000, 5, 1, 5, 1, 10), -0.06)


class TimingTest(unittest.TestCase):
    def test_paired_controls_get_same_timestamps(self):
        profiles = {profile.name: profile for profile in PROFILES}
        mixed = build_timing(profiles["mixed"], 11)
        self.assertEqual(build_timing(profiles["full-mld"], 11), mixed)
        self.assertEqual(build_timing(profiles["full-mld-v61"], 11), mixed)
        self.assertEqual(build_timing(profiles["legacy-v4"], 11), mixed)
        self.assertNotEqual(build_timing(profiles["mixed"], 23), mixed)
        self.assertEqual(build_timing(profiles["short-pio"], 11),
                         build_timing(profiles["short-pio-minimum-off"], 11))
        mixed_querier, windows = build_timing(profiles["mixed-querier"], 11)
        self.assertEqual([entry for entry in mixed_querier if entry[1] != "v1-general"], mixed[0])
        self.assertEqual(windows, mixed[1])

    def test_schedules_include_awake_unicast_and_distinct_router_arrivals(self):
        for profile in PROFILES:
            frames, windows = build_timing(profile, 11)
            for timestamp, _ in frames:
                self.assertTrue(0 <= timestamp < HOUR_MS)
            self.assertGreater(activity([at for at, kind in frames if "unicast" in kind],
                                        windows, 250, HOUR_MS).covered_deliveries, 0)
            routers = {kind for _, kind in frames if kind.startswith("ra-")}
            self.assertEqual(len(routers), profile.routers)


if __name__ == "__main__":
    unittest.main()
