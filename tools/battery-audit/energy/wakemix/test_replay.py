import sys
import unittest

import replay

sys.path.insert(0, str(replay.AUDIT / "apf/wifimix"))


class MixedWakeTest(unittest.TestCase):
    def test_overlapping_and_duplicate_signals_are_charged_once(self):
        signals = {
            arm: {"gnss": (100, 100), "idleness": (105,), "alarm": (100,)}
            if arm != "candidate" else {"gnss": (), "idleness": (), "alarm": ()}
            for arm in replay.ARMS
        }
        result = replay.evaluate([(0, 10)], signals, 10, 120)
        for control in replay.ARMS[:2]:
            savings = result["candidate_saves"][control]
            self.assertEqual(savings["resumes"], 1)
            self.assertEqual(savings["awake_ms"], 15)
            for metric in ("resumes", "awake_ms"):
                self.assertAlmostEqual(
                    sum(component[metric] for component in savings["attribution"].values()),
                    savings[metric],
                )

    def test_common_activity_and_end_of_session_clip_intervals(self):
        signals = {
            arm: {"gnss": (95,), "idleness": (), "alarm": ()}
            if arm != "candidate" else {"gnss": (), "idleness": (), "alarm": ()}
            for arm in replay.ARMS
        }
        uncovered = replay.evaluate([(0, 90)], signals, 10, 100)
        self.assertEqual(uncovered["candidate_saves"]["upstream"]["awake_ms"], 5)
        self.assertEqual(uncovered["candidate_saves"]["upstream"]["resumes"], 1)
        covered = replay.evaluate([(0, 100)], signals, 10, 100)
        self.assertEqual(covered["candidate_saves"]["upstream"]["awake_ms"], 0)
        self.assertEqual(covered["candidate_saves"]["upstream"]["resumes"], 0)

    def test_controls_and_alarm_phase(self):
        counts = {
            "gnss": {arm: (30_000, 330_000) for arm in replay.ARMS},
            "JS idleness no-demand": {arm: arm != "candidate" for arm in replay.ARMS},
            "JS idleness explicit-demand": dict.fromkeys(replay.ARMS, True),
            "Alarm cancel-last": {arm: arm != "candidate" for arm in replay.ARMS},
        }
        for name in replay.SCENARIOS[2:]:
            horizon, common, signals = replay.profile(name, counts)
            report = replay.evaluate(common, signals, 1000, horizon)
            for savings in report["candidate_saves"].values():
                self.assertEqual(savings["resumes"], 0, name)
                self.assertEqual(savings["awake_ms"], 0, name)
        for name, expected in (("mixed", 0), ("mixed_alarm_offset", 1)):
            horizon, common, signals = replay.profile(name, counts)
            upstream = signals["upstream"]
            self.assertGreater(min(upstream["alarm"]), replay.GNSS_START + replay.GNSS_SECONDS * 1000)
            self.assertGreater(min(upstream["alarm"]), max(upstream["idleness"]))
            report = replay.evaluate(common, signals, 1000, horizon)
            saving = report["candidate_saves"]["upstream"]["attribution"]["alarm"]
            self.assertEqual(saving["resumes"], expected)
            self.assertEqual(saving["awake_ms"], 1000 if expected else 500)

    def test_rejects_out_of_window_event(self):
        signals = {arm: {"gnss": (100,), "idleness": (), "alarm": ()} for arm in replay.ARMS}
        with self.assertRaisesRegex(ValueError, "observation window"):
            replay.evaluate([], signals, 1000, 100)
