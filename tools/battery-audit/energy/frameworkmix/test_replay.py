# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0

import unittest

from replay import ALARM_MS, AUDIT, activity, deliveries, evaluate, load_replay_counts


class ReplayTest(unittest.TestCase):
    def test_upstream_and_fork_retain_callback_and_candidate_changes_wake_flag(self):
        self.assertEqual(load_replay_counts(AUDIT / "audioalarms/results.tsv"), 10)

    def test_quiet_alarm_adds_one_resume_and_full_residence(self):
        result = evaluate([], 0, 250, 120_000, 10)
        for case in result.values():
            self.assertEqual(case.opportunities, 1)
            self.assertEqual(case.candidate_callbacks, 0)
            self.assertEqual(case.awake_ms_saved, 250)
            self.assertEqual(case.resumes_saved, 1)

    def test_fully_awake_no_residency_savings_but_callbacks_remain(self):
        result = evaluate([(0, 120_000)], 0, 250, 120_000, 10)
        self.assertEqual(result["removed"].candidate_callbacks, 0)
        self.assertEqual(result["next_awake"].candidate_callbacks, 1)
        self.assertEqual(result["next_awake"].candidate_callback_awake_ms, 0)
        self.assertEqual(result["next_awake"].awake_ms_saved, 0)
        self.assertEqual(result["next_awake"].resumes_saved, 0)

    def test_piggyback_at_due_can_extend_the_awake_interval(self):
        result = evaluate([(ALARM_MS - 100, ALARM_MS + 150)], 0, 250, 120_000, 10)
        self.assertEqual(result["removed"].awake_ms_saved, 100)
        self.assertEqual(result["next_awake"].candidate_callback_awake_ms, 100)
        self.assertEqual(result["next_awake"].awake_ms_saved, 0)

    def test_already_wakeful_intervals_can_be_unbridged(self):
        result = evaluate([(59_750, 60_000), (60_125, 60_375)], 0, 250, 120_000, 10)
        self.assertEqual(result["next_awake"].awake_ms_saved, 125)
        self.assertEqual(result["next_awake"].resumes_saved, -1)
        self.assertEqual(result["next_awake"].candidate_callbacks, 1)

    def test_wifi_boundary_sensitivity(self):
        # Local interval geometry from twitch-01.csv at phase 54,000 ms.
        common = [(196_099, 234_000), (234_013, 235_136)]
        deferred = activity([234_013], common, 250, 600_000)
        due_minus_one = activity([233_999], common, 250, 600_000)
        original = activity([234_000], common, 250, 600_000)
        due_plus_one = activity([234_001], common, 250, 600_000)

        candidates = [deliveries([due], common, 600_000)["next_awake"]
                      for due in (233_999, 234_000, 234_001)]
        self.assertEqual(candidates, [[233_999], [234_013], [234_013]])
        candidate_minus_one = activity(candidates[0], common, 250, 600_000)
        self.assertEqual(due_minus_one, candidate_minus_one)
        self.assertEqual(original.awake_ms - deferred.awake_ms, 13)
        self.assertEqual(original.resumes - deferred.resumes, -1)
        self.assertEqual(due_plus_one.awake_ms - deferred.awake_ms, 12)
        self.assertEqual(due_plus_one.resumes - deferred.resumes, 0)

        # Treat the endpoint as inclusive for eligibility only, leaving activity unchanged.
        inclusive = deliveries([234_000], [(196_099, 234_001), common[1]], 600_000)
        self.assertEqual(inclusive["next_awake"], [234_000])
        self.assertEqual(original, activity(inclusive["next_awake"], common, 250, 600_000))

    def test_next_clip_replaces_outstanding_nonwakeup_alarm(self):
        result = evaluate([], 0, 250, 600_000, 10)
        self.assertEqual(result["next_awake"].opportunities, 5)
        self.assertEqual(result["next_awake"].candidate_callbacks, 0)
        self.assertEqual(evaluate([], 60_000, 250, 600_000, 10)["removed"].opportunities, 4)


if __name__ == "__main__":
    unittest.main()
