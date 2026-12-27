import contextlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import battery_baseline as baseline


BATTERY = """Battery History:
  com.example.private
  Time on battery: 20s 0ms (99.9%) realtime, 20s 0ms (100.0%) uptime
Statistics since last charge:
  System starts: 1, currently on battery: false
  Time on battery: 1d 2h 3m 4s 5ms (97.1%) realtime, 4h 0m 10s 10ms (15.3%) uptime
  Time on battery screen off: 22h 0m 0s 0ms (84.3%) realtime, 2h 0m 20s 0ms (7.7%) uptime
  Time on battery screen doze: 1h 0m 0s 0ms (3.8%)
  Discharge: 3650 mAh
  Screen off discharge: 1200 mAh
  Screen doze discharge: 45.5 mAh
  Screen on discharge: 2450 mAh
  Screen on: 4h 3m 4s 5ms (15.6%) 50x, Interactive: 4h 2m 0s 0ms (15.5%)
  MULTI-DISPLAY POWER SUMMARY START
    Screen on: 30m 0s 0ms (1.9%)
  MULTI-DISPLAY POWER SUMMARY END
  CONNECTIVITY POWER SUMMARY START
    Cellular Statistics:
     Cellular kernel active time: 2h 5m 3s 2ms (8.0%)
  CONNECTIVITY POWER SUMMARY END
  Device battery use since last full charge
  UID 10123: com.example.private
  Screen on: 5ms (0.0%) 1x, Interactive: 5ms (0.0%)
"""
JOBS = """Settings:
  conn_transport_batch_threshold={0=3, 1=2}
  conn_max_connectivity_job_batch_delay_ms=1800000
  batch_connectivity_jobs_per_network=false
Aconfig flags:
  com.android.server.job.batch_connectivity_jobs_per_network=true
  com.android.server.job.do_not_force_rush_execution_at_boot=false

Power connected: true
  com.android.server.job.batch_connectivity_jobs_per_network=false
  UID 10123: com.example.private
"""
SEPARATOR = "\n" + baseline.SEPARATOR + "\n"


def config(value, status=0):
    return (
        f"\n{baseline.CONFIG_SEPARATOR}\n{value}"
        f"\n{baseline.CONFIG_STATUS}={status}\n"
    )


class BatteryBaselineTests(unittest.TestCase):
    def run_cli(self, device_output):
        stdout = io.StringIO()
        stderr = io.StringIO()
        response = subprocess.CompletedProcess([], 0, device_output, "private error")
        with (
            patch("battery_baseline.subprocess.run", return_value=response) as run,
            patch("sys.argv", ["battery_baseline.py", "-s", "device-id"]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            status = baseline.main()
        args = run.call_args.args[0]
        self.assertEqual(args[:4], ["adb", "-s", "device-id", "shell"])
        self.assertEqual(args[4], baseline.READ_BASELINE)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_baseline_cli_with_only_allowed_fields(self):
        status, output, errors = self.run_cli(BATTERY + SEPARATOR + JOBS + config("null\n"))
        self.assertEqual(status, 0)
        self.assertEqual(errors, "")
        self.assertEqual(json.loads(output), {
            "since_last_charge": {
                "on_battery_realtime_ms": 93784005,
                "screen_off_realtime_ms": 79200000,
                "screen_off_uptime_ms": 7220000,
                "screen_on_ms": 14584005,
                "screen_doze_ms": 3600000,
                "cellular_active_ms": 7503002,
                "discharge_mah": 3650,
                "screen_off_discharge_mah": 1200,
                "screen_doze_discharge_mah": 45.5,
                "screen_on_discharge_mah": 2450,
            },
            "batch_connectivity_jobs_per_network": True,
            "conn_transport_batch_threshold": {"0": 3, "1": 2},
            "conn_max_connectivity_job_batch_delay_ms": 1800000,
            "cellular_only_batch_threshold_if_enabled": 3,
            "device_config_transport_batch_threshold_state": "absent",
        })
        self.assertNotIn("com.example.private", output)
        self.assertNotIn("10123", output)
        self.assertNotIn("device-id", output)

    def test_partial_fails_gracefully(self):
        status, output, errors = self.run_cli(
            "Permission denied: private info" + SEPARATOR
            + "Aconfig flags:\n  batch_connectivity_jobs_per_network=false\n"
        )
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output), {
            "since_last_charge": {}, "batch_connectivity_jobs_per_network": False,
            "conn_transport_batch_threshold": None,
            "conn_max_connectivity_job_batch_delay_ms": None,
            "cellular_only_batch_threshold_if_enabled": None,
            "device_config_transport_batch_threshold_state": "unknown",
        })
        self.assertIn("Battery totals unavailable", errors)
        self.assertNotIn("private info", errors)

    def test_both_unavailable(self):
        status, output, errors = self.run_cli("Permission denied" + SEPARATOR + "Service not found")
        self.assertEqual(status, 1)
        self.assertIsNone(json.loads(output)["batch_connectivity_jobs_per_network"])
        self.assertIn("Battery totals unavailable", errors)
        self.assertIn("scheduler flag was unavailable", errors)

    def test_old_radio_label_and_zero(self):
        older = BATTERY.replace("     Cellular kernel active time: 2h 5m 3s 2ms (8.0%)",
                                "  Mobile radio active time: 0ms (--%) 0x")
        self.assertEqual(baseline.parse_battery_stats(older)["cellular_active_ms"], 0)

    def test_missing_charge_counters_are_omitted_and_zero_is_retained(self):
        partial = BATTERY.replace("  Discharge: 3650 mAh\n", "")
        partial = partial.replace("  Screen off discharge: 1200 mAh\n", "")
        partial = partial.replace("  Screen doze discharge: 45.5 mAh", "  Screen doze discharge: 0 mAh")
        partial = partial.replace("  Screen on discharge: 2450 mAh", "  Screen on discharge: 0.50 mWh")
        report = baseline.parse_battery_stats(partial)
        self.assertNotIn("discharge_mah", report)
        self.assertNotIn("screen_off_discharge_mah", report)
        self.assertNotIn("screen_on_discharge_mah", report)
        self.assertEqual(report["screen_doze_discharge_mah"], 0)
        self.assertEqual(report["screen_off_realtime_ms"], 79200000)

    def test_effective_cellular_threshold_defaults_to_one_for_readable_settings(self):
        for mapping in ("{}", "{0=0}", "{1=2}"):
            with self.subTest(mapping=mapping):
                _, output, _ = self.run_cli(BATTERY + SEPARATOR + JOBS.replace("{0=3, 1=2}", mapping))
                stats = json.loads(output)
                self.assertEqual(stats["cellular_only_batch_threshold_if_enabled"], 1)
                self.assertIsNotNone(stats["conn_transport_batch_threshold"])

    def test_invalid_or_duplicate_settings_are_unknown(self):
        examples = (
            JOBS.replace("  conn_transport_batch_threshold={0=3, 1=2}\n", ""),
            JOBS.replace("{0=3, 1=2}", "{0=3, 0=2}"),
            JOBS.replace("{0=3, 1=2}", "{0=private}"),
            JOBS.replace("{0=3, 1=2}", "{0=-1}"),
            JOBS.replace("{0=3, 1=2}", "{0=3, 1=2}\n  conn_transport_batch_threshold={}"),
        )
        for settings in examples:
            with self.subTest(settings=settings):
                summary = baseline.parse_connectivity_settings(settings)
                self.assertIsNone(summary["conn_transport_batch_threshold"])
                self.assertIsNone(summary["cellular_only_batch_threshold_if_enabled"])
                self.assertEqual(summary["conn_max_connectivity_job_batch_delay_ms"], 1800000)
        for delay in ("100ms", "-1", "86400001", "0\n  conn_max_connectivity_job_batch_delay_ms=1"):
            with self.subTest(delay=delay):
                summary = baseline.parse_connectivity_settings(JOBS.replace("1800000", delay))
                self.assertIsNone(summary["conn_max_connectivity_job_batch_delay_ms"])
        summary = baseline.parse_connectivity_settings(JOBS.replace("1800000", "0"))
        self.assertEqual(summary["conn_max_connectivity_job_batch_delay_ms"], 0)

    def test_device_config_state_is_allowlisted_and_requires_success(self):
        cases = (
            ("null\n", 0, "absent"),
            ("\n", 0, "present"),
            ("0=3, 1=2\n", 0, "present"),
            ("0=-1\n", 0, "present"),
            ("", 0, "unknown"),
            ("Permission denied: com.example.private\n", 1, "unknown"),
            ("0=3, 0=4\n", 0, "unknown"),
            ("0=3\ncom.example.private\n", 0, "unknown"),
            ("\n", 1, "unknown"),
        )
        for value, status, expected in cases:
            with self.subTest(value=value, status=status):
                _, output, errors = self.run_cli(BATTERY + SEPARATOR + JOBS + config(value, status))
                self.assertEqual(json.loads(output)["device_config_transport_batch_threshold_state"],
                                 expected)
                self.assertNotIn("com.example.private", output + errors)

    def test_ignores_ambiguous_or_unrelated_scheduler_flags(self):
        self.assertIsNone(baseline.parse_flag("  batch_connectivity_jobs_per_network=true"))
        self.assertIsNone(baseline.parse_flag(
            "Aconfig flags:\n  some_other.batch_connectivity_jobs_per_network=true\n"
        ))
        self.assertIsNone(baseline.parse_flag(
            "Aconfig flags:\n  batch_connectivity_jobs_per_network=true\n"
            "  batch_connectivity_jobs_per_network=false\n"
        ))


if __name__ == "__main__":
    unittest.main()
