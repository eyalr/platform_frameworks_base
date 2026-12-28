# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0

import copy
import hashlib
import subprocess
import unittest
from unittest.mock import patch

import device


BOOT = "142927f7-fc90-441d-a7a4-98c219a638f9"
ANOTHER_BOOT = "d4926f18-d507-428c-9753-848200d72110"


def capture_text(counters, start="100.11", end="100.19", opening=BOOT, closing=BOOT):
    return f"{opening}\n{start} 0.00\n{counters}\n\n{end} 0.00\n{closing}\n"


COUNTERS = (
    "ENDIANNESS: 305419896\n"
    "TOTAL_PACKETS: 400\n"
    "FILTER_AGE_SECONDS: 96\n"
    "FILTER_AGE_16384THS: 1572864 [INFO: zero fractional portion]\n"
    "APF_PROGRAM_ID: 75\n"
    "PASSED_IPV4_UNICAST: 19\n"
    "PASSED_IPV6_HOPOPTS: 12\n"
    "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED: 5\n"
    "DROPPED_RA: 9"
)


class DeviceTest(unittest.TestCase):
    def setUp(self):
        self.before = device.parse_capture(capture_text(COUNTERS))
        self.after = device.parse_capture(capture_text(
            COUNTERS.replace("400", "450")
            .replace("DROPPED_RA: 9", "DROPPED_RA: 17")
            .replace("PASSED_IPV6_HOPOPTS: 12", "PASSED_IPV6_HOPOPTS: 18")
            .replace("DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED: 5",
                     "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED: 8")
            + "\nPASSED_RA: 2\nDROPPED_IPV6_MLD_REPORT: 3"
              "\nDROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED: 2",
            start="110.07", end="110.12",
        ))

    def test_only_selected_values_are_retained(self):
        self.assertEqual(self.before["version"], 3)
        self.assertEqual(self.before["boot_digest"], hashlib.sha256(BOOT.encode()).hexdigest())
        self.assertEqual(self.before["bracket_cs"], [10011, 10019])
        self.assertEqual(self.before["counters"], {
            "TOTAL_PACKETS": 400, "FILTER_AGE_SECONDS": 96, "FILTER_AGE_16384THS": 1572864,
            "APF_PROGRAM_ID": 75, "DROPPED_RA": 9, "PASSED_RA": 0,
            "PASSED_IPV6_HOPOPTS": 12, "DROPPED_IPV6_MLD_REPORT": 0,
            "DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED": 0,
            "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED": 5,
        })
        self.assertNotIn(BOOT, str(self.before))

    def test_window_deltas(self):
        result = device.compare(self.before, self.after)
        self.assertEqual(result["duration_bounds_cs"], [988, 1001])
        self.assertEqual(result["packet_counter_deltas"], {
            "TOTAL_PACKETS": 50, "PASSED_RA": 2, "DROPPED_RA": 8,
            "PASSED_IPV6_HOPOPTS": 6, "DROPPED_IPV6_MLD_REPORT": 3,
            "DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED": 2,
            "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED": 3,
        })
        self.assertIn("IPv6 Hop-by-Hop fallback", result["interpretation"])
        self.assertIn("MLDv1 reports and Done messages", result["interpretation"])
        self.assertIn("incoming queries answered by APF", result["interpretation"])

    def test_older_snapshot_pairs_remain_comparable(self):
        before, after = copy.deepcopy((self.before, self.after))
        for snapshot in (before, after):
            snapshot["version"] = 2
            del snapshot["counters"]["DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED"]
            del snapshot["counters"]["DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED"]
        result = device.compare(before, after)
        self.assertEqual(result["packet_counter_deltas"], {
            "TOTAL_PACKETS": 50, "PASSED_RA": 2, "DROPPED_RA": 8,
            "PASSED_IPV6_HOPOPTS": 6, "DROPPED_IPV6_MLD_REPORT": 3,
        })
        self.assertNotIn("general-query reply counters", result["interpretation"])
        with self.assertRaisesRegex(ValueError, "versions differ"):
            device.compare(before, self.after)
        v2_after = copy.deepcopy(after)

        for snapshot in (before, after):
            snapshot["version"] = 1
            del snapshot["counters"]["PASSED_IPV6_HOPOPTS"]
            del snapshot["counters"]["DROPPED_IPV6_MLD_REPORT"]
        result = device.compare(before, after)
        self.assertEqual(result["packet_counter_deltas"],
                         {"TOTAL_PACKETS": 50, "PASSED_RA": 2, "DROPPED_RA": 8})
        self.assertNotIn("PASSED_IPV6_HOPOPTS", result["interpretation"])
        with self.assertRaisesRegex(ValueError, "versions differ"):
            device.compare(before, self.after)
        with self.assertRaisesRegex(ValueError, "versions differ"):
            device.compare(self.before, after)
        with self.assertRaisesRegex(ValueError, "versions differ"):
            device.compare(before, v2_after)

    def test_snapshot_requires_counters_for_its_version(self):
        for version in (True, 1, 2, 4):
            with self.subTest(version=version):
                malformed = {**self.before, "version": version}
                with self.assertRaises(ValueError):
                    device.compare(malformed, self.after)
        malformed = copy.deepcopy(self.before)
        del malformed["counters"]["DROPPED_IPV6_MLD_REPORT"]
        with self.assertRaisesRegex(ValueError, "Missing or invalid APF counters"):
            device.compare(malformed, self.after)

    def test_unavailable_or_stale_capture_is_rejected(self):
        for counters in [
            "No counter available.",
            COUNTERS.replace("TOTAL_PACKETS: 400", ""),
            COUNTERS.replace("APF_PROGRAM_ID: 75", ""),
            COUNTERS + "\nPASSED_RA: 1\nPASSED_RA: 2",
            COUNTERS.replace("APF_PROGRAM_ID: 75", "APF_PROGRAM_ID: 75 [WARNING: OBSOLETE PROGRAM]"),
            COUNTERS.replace("1572864", "1500000"),
            COUNTERS.replace("DROPPED_RA: 9", "DROPPED_RA: 401"),
            COUNTERS.replace("DROPPED_RA: 9", "DROPPED_RA: 4294967296"),
            COUNTERS + "\nDROPPED_IPV6_MLD_REPORT: 380",
            COUNTERS + "\nDROPPED_IPV6_MLD_REPORT: 4294967296",
            COUNTERS + "\nDROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED: 375",
        ]:
            with self.subTest(counters=counters):
                with self.assertRaises(ValueError):
                    device.parse_capture(capture_text(counters))
        with self.assertRaisesRegex(ValueError, "rebooted"):
            device.parse_capture(capture_text(COUNTERS, closing=ANOTHER_BOOT))
        with self.assertRaisesRegex(ValueError, "24h"):
            device.parse_capture(capture_text(COUNTERS, "86400.00", "86400.01"))

    def test_rejects_invalid_windows(self):
        cases = [
            ("boot differs", {"boot_digest": "a" * 64}, {}),
            ("overlap", {"bracket_cs": [10019, 10100]}, {}),
            ("program changed", {}, {"APF_PROGRAM_ID": 76}),
            ("regressed", {}, {"TOTAL_PACKETS": 399}),
            ("regressed", {}, {"DROPPED_RA": 8}),
            ("regressed", {}, {"PASSED_IPV6_HOPOPTS": 11}),
            ("regressed", {}, {"DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED": 4}),
            ("regressed", {}, {"FILTER_AGE_SECONDS": 95, "FILTER_AGE_16384THS": 95 * 16384}),
            ("outcome deltas", {}, {"TOTAL_PACKETS": 423}),
            ("age advanced without", {},
             {"TOTAL_PACKETS": 400, "PASSED_RA": 0, "DROPPED_RA": 9,
              "PASSED_IPV6_HOPOPTS": 12, "DROPPED_IPV6_MLD_REPORT": 0,
              "DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED": 0,
              "DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED": 5,
              "FILTER_AGE_SECONDS": 97, "FILTER_AGE_16384THS": 97 * 16384}),
        ]
        for error, fields, counters in cases:
            with self.subTest(error=error, fields=fields, counters=counters):
                after = copy.deepcopy(self.after)
                after.update(fields)
                after["counters"].update(counters)
                with self.assertRaisesRegex(ValueError, error):
                    device.compare(self.before, after)

    @patch("device.subprocess.run")
    def test_capture_only_issues_the_read_only_command(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, capture_text(COUNTERS), "")
        self.assertEqual(device.capture("transport"), self.before)
        command = run.call_args.args[0]
        self.assertEqual(command[:4], ["adb", "-s", "transport", "shell"])
        self.assertEqual(command[4].split("; "), [
            "set -e", "cat /proc/sys/kernel/random/boot_id", "cat /proc/uptime",
            "cmd network_stack apf wlan0 dump-counters",
            "cat /proc/uptime", "cat /proc/sys/kernel/random/boot_id",
        ])
        run.return_value = subprocess.CompletedProcess(
            [], 255, "", "Error: This test interface requires uptime < 24h")
        with self.assertRaisesRegex(ValueError, "24h"):
            device.capture(None)


if __name__ == "__main__":
    unittest.main()
