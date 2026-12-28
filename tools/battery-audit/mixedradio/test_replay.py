import json
from pathlib import Path
import tempfile
import unittest

import collect
import replay


class RadioReplayTest(unittest.TestCase):
    def test_touching_tails_and_duplicate_packets_share_activation(self):
        pulses = [replay.Stimulus(0, 0), replay.Stimulus(0, 0), replay.Stimulus(5000, 0)]
        self.assertEqual(replay.intervals(pulses, 5000, 15_000), [(0, 10_000)])

    def test_long_transfer_and_shorter_overlapping_tail_use_longer_end(self):
        pulses = [replay.Stimulus(0, 3000), replay.Stimulus(1000, 0)]
        self.assertEqual(replay.intervals(pulses, 5000, 7000), [(0, 7000)])

    def test_shared_activity_can_lower_activations_and_raise_active_time(self):
        background = replay.intervals(
            [replay.Stimulus(0, 0), replay.Stimulus(8000, 0)], 5000, 20_000)
        prior = replay.summarize([], background, 5000, 20_000)
        candidate = replay.summarize([replay.Stimulus(4000, 0)], background, 5000, 20_000)
        self.assertEqual(prior["activations"], 2)
        self.assertEqual(candidate["activations"], 1)
        self.assertEqual(candidate["active_ms"] - prior["active_ms"], 3000)

    def test_read_metadata_defaults_and_out_of_range(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ue01-idle.csv"
            path.write_text("elapsed_ms,window_ms\n350,300000\n1,300000\n")
            obs = replay.read_observation(path)
            self.assertEqual(obs.window_ms, 300_000)
            self.assertEqual(replay.intervals(obs.background, 1000, obs.window_ms), [(1, 1350)])
            with self.assertRaisesRegex(ValueError, "outside"):
                replay.read_observation(path, 350)

    def test_ntp_ledger_excludes_either_cleared_cache_outcome(self):
        index = replay.FEATURES.index("ntp")
        selected = {cases[index] for cases in replay.COHORTS.values()} - {None}
        records = "\n".join(
            f"MIXED,work,{version},{case},queries=1;gnss_injections=1;suggestions=1"
            for version in ("upstream", "previous", "new") for case in sorted(selected)
        )
        cleared = ("\nMIXED,work,new,CLEARED_gnss_wifi_cellular_stale,"
                   "queries=1;gnss_injections={};suggestions=0")
        expected = collect.parse_ntp(records)
        self.assertEqual(set(expected["candidate"]), selected)
        self.assertEqual(collect.parse_ntp(records + cleared.format(0)), expected)
        self.assertEqual(collect.parse_ntp(records + cleared.format(1)), expected)
        fixture = json.loads(replay.HERE.joinpath("fixture-events.json").read_text())
        for cases in fixture["ntp"].values():
            self.assertEqual(set(cases), selected)

    def test_work_and_quiet_control_at_five_seconds(self):
        fixture = json.loads(replay.HERE.joinpath("fixture-events.json").read_text())
        for backend in ("system", "application"):
            with self.subTest(backend=backend):
                replay.assert_work(fixture, backend)
                obs = replay.Observation("quiet", 300_000, ())
                paired, ledger = replay.replay(fixture, [obs], 1, [5000], ["clustered"], backend)
                by_cohort = {row["cohort"]: row for row in paired}
                self.assertEqual(by_cohort["ordinary"]["delta_active_ms"], 0)
                self.assertEqual(by_cohort["failure_recovery"]["delta_active_ms"], 0)
                self.assertEqual(by_cohort["sync_only"]["delta_active_ms"], -5000)
                self.assertEqual(by_cohort["restored"]["delta_active_ms"], 15_000)
                self.assertEqual(by_cohort["stale_and_restored"]["delta_active_ms"], 9150)
                self.assertTrue(ledger)
                summary, sensitivity = replay.analyze(paired, False)
                low = next(row for row in summary if row["case_or_profile"] == "low_incidence")
                self.assertEqual(low["active_ms_equal_fraction"], .98)
                active = next(row for row in sensitivity if row["metric"] == "active_ms")
                self.assertAlmostEqual(active["restored_fraction_at_zero"], .281, places=2)


if __name__ == "__main__":
    unittest.main()
