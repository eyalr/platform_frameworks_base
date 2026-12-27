import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import rail_window as window


BOOT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def fixture(start="10000.00", end="10000.16", display="9999.95", modem="20000.00"):
    return "\r\n".join((
        BOOT,
        f"{start} 12345.67",
        "",
        "============= PowerStats HAL 2.0 energy consumers ==============",
        "  12345 -        1.23 mWs",
        "  com.example.private",
        "========== End of PowerStats HAL 2.0 energy consumers ==========",
        "",
        "============= PowerStats HAL 2.0 energy meter ==============",
        f"  {'Channel':>32}   {'Cumulative Energy':>18}",
        f"  {'[S2M_VDD_DISPLAY]:Display':>32}   {display:>14} mWs",
        f"  {'[S2M_VDD_MODEM]:Modem':>32}   {modem:>14} mWs",
        "========== End of PowerStats HAL 2.0 energy meter ==========",
        f"{end} 12345.70",
        "",
    ))


class RailWindowTests(unittest.TestCase):
    def setUp(self):
        self.before = window.parse_capture(fixture())
        self.after = window.parse_capture(fixture("10120.00", "10120.20", "16000.95"))
        self.output = io.StringIO()

    def test_energy_timing_and_privacy(self):
        window.write_report(self.before, self.after, self.output)
        self.assertEqual(list(csv.reader(io.StringIO(self.output.getvalue())))[1:], [
            ["[S2M_VDD_DISPLAY]:Display", "6001.00", "50.000", "120.020", "0.190"],
            ["[S2M_VDD_MODEM]:Modem", "0.00", "0.000", "120.020", "0.190"],
        ])
        for private_value in (BOOT, "com.example.private", "12345"):
            self.assertNotIn(private_value, json.dumps(self.before))
            self.assertNotIn(private_value, self.output.getvalue())

    def test_unavailable_or_unexpected_meter(self):
        original = fixture()
        cases = [
            ("section", original.replace(window.METER_START, "Can't find service")),
            ("section", original.replace(window.METER_END, "")),
            ("unsupported row", original.replace("9999.95", "-9999.95")),
            ("unsupported row", original.replace("9999.95", "nan")),
            ("duplicate", original.replace("[S2M_VDD_MODEM]:Modem", "[S2M_VDD_DISPLAY]:Display")),
            ("no meter channels", "\n".join(
                line for line in original.splitlines() if "[S2M_" not in line
            )),
            ("boot ID", original.replace(BOOT, "Permission denied")),
            ("uptime", original.replace("10000.16 12345.70", "Permission denied")),
        ]
        for message, output in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                window.parse_capture(output)

    def test_rejects_incomparable_windows(self):
        cases = [
            ("different boots", {"boot_digest": "a" * 64}),
            ("overlap", {"start_cs": self.before["end_cs"]}),
            ("rail set changed", {"rails_hundredths_mj": {"[NEW]:New": 20}}),
            ("decreased", {"rails_hundredths_mj": {
                name: value - 1 for name, value in self.before["rails_hundredths_mj"].items()
            }}),
        ]
        for message, changes in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                window.write_report(self.before, self.after | changes, self.output)
        self.assertEqual(self.output.getvalue(), "")

    def test_capture_calls_read_only_adb_and_discards_raw_output(self):
        with patch("rail_window.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, fixture(), "")
            self.assertEqual(window.capture(["-s", "transport"]), self.before)
            self.assertEqual(run.call_args.args[0], [
                "adb", "-s", "transport", "shell",
                "cat /proc/sys/kernel/random/boot_id && cat /proc/uptime && "
                "dumpsys -t 10 android.hardware.power.stats.IPowerStats/default && cat /proc/uptime",
            ])

    def test_capture_unavailable_or_timeout_has_actionable_error(self):
        with patch("rail_window.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, "", "private info")
            with self.assertRaisesRegex(ValueError, "Check the connection with adb devices"):
                window.capture([])
            run.side_effect = subprocess.TimeoutExpired("adb", 20)
            with self.assertRaisesRegex(ValueError, "ADB timed out"):
                window.capture([])

    def test_compare_cli(self):
        script = Path(window.__file__).resolve()
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            before = folder / "before.json"
            after = folder / "after.json"
            before.write_text(json.dumps(self.before), encoding="utf-8")
            after.write_text(json.dumps(self.after), encoding="utf-8")
            command = [sys.executable, str(script), "compare", str(before), str(after)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("6001.00,50.000,120.020,0.190", result.stdout)
            after.write_text('{"version": 1}', encoding="utf-8")
            invalid = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(invalid.returncode, 1)
            self.assertEqual(invalid.stdout, "")
            self.assertIn("Invalid snapshot file", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
