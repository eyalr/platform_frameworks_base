import contextlib
import copy
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import idle_window as idle
import rail_window


IDENTITY = """0e9500ff-42d1-4300-ae10-102030405060
320
PRIVATE_SERIAL
google/phone/phone:17/test/123:user/release-keys
google/phone/phone:17/test/123:user/release-keys
1700000000
123
"""
BATTERY = """Current Battery Service state:
  AC powered: false
  USB powered: false
  Wireless powered: false
  Dock powered: false
  Charge counter: {charge}
  status: 3
  present: true
  level: 50
  temperature: 245
"""


def uptime(ms):
    return f"{ms // 1000}.{ms % 1000 // 10:02d} 888.00"


def event(ts, attribution):
    return (
        "    -1s20ms:\n"
        f"      Wakeup{{mType=1, mElapsedMillis={ts}, mUptimeMillis=100, "
        "mIrqLines=[21, 45], mResponsibleSubsystems=0x11}\n"
        f"      Attribution: {attribution}\n"
    )


def capture_fixture(phase, offset=0, rails=True):
    after = phase == "after"
    initial = 2000000 + offset
    awake_step = 20000 if after else 0
    elapsed_step = 1800000 if after else 0
    brackets = {"battery": (0, 20), "timers": (20, 60), "rails": (60, 80), "wakeups": (80, 90)}
    if after:
        brackets = {"wakeups": (0, 30), "battery": (30, 50), "timers": (50, 70), "rails": (70, 90)}
    events = [(initial - 1000, "Alarm []")]
    if after:
        events[0:0] = [
            (initial + 1799700, "Wifi [u0a567 TP]"),
            (initial + 800000, "N/A"),
            (initial + 100000, "Alarm [u0a123 FGS, u0a124 CEM], Cellular_data [], Unknown []"),
        ]
    dumps = {
        "battery": BATTERY.format(charge=2446000 if after else 2476000),
        "timers": (
            "9,0,i,vers,36,227,17,17\n9,0,i,uid,10123,com.example.private\n"
            f"9,0,l,bt,1,{900000 + elapsed_step},{25000 + awake_step},"
            f"{1000000 + elapsed_step},{40000 + awake_step},1734959558903,"
            f"{700000 + elapsed_step},{10000 + awake_step},5700,5700000,5800000,0\n"
            f"9,0,l,m,0,0,0,{100000 + awake_step},{20000 + awake_step},0,0,0,0"
        ),
        "wakeups": (
            "CPU wakeup stats:\n  Config:\n    wakeup_stats_retention_ms=+1d0h0m0s0ms\n"
            "    wakeup_matching_window_ms=+1s0ms\n    waking_activity_retention_ms=+5m0s0ms\n\n"
            "  Current proc-state map (1):\n    u0a123:FGS\n\n  Wakeup events:\n"
            + "".join(event(ts, attrs) for ts, attrs in events)
            + "  Attribution stats:\n    Subsystem Alarm: 2/2\n"
            + f"    Total: {len(events)}"
        ),
        "rails": (
            f"{rail_window.METER_START}\nChannel                Cumulative Energy\n"
            f"[S1]:MODEM            {16000 if after else 100.10:.2f} mWs\n"
            f"{rail_window.METER_END}\nPrivate UID breakdown"
        ),
    }
    parts = [IDENTITY]
    for name in idle.CAPTURE_ORDER[phase]:
        if name != "rails" or rails:
            start, end = brackets[name]
            parts.extend((
                f"=== {name} ===", uptime(initial + elapsed_step + start), dumps[name],
                "=== status=0 ===", uptime(initial + elapsed_step + end),
            ))
    parts.extend(("=== end ===", IDENTITY))
    return "\n".join(parts)


def snapshot(phase, offset=0, rails=True):
    return idle.parse_capture(capture_fixture(phase, offset, rails), phase, rails)


class IdleWindowTest(unittest.TestCase):
    def test_timer_epoch_accepts_a_zero_start_count_after_a_reset(self):
        old = snapshot("before")["readings"]["timers"]["data"]["epoch"]
        raw = capture_fixture("before").replace("9,0,l,bt,1,", "9,0,l,bt,0,")
        reset = idle.parse_capture(raw, "before", True)["readings"]["timers"]["data"]["epoch"]
        self.assertNotEqual(old, reset)

    def test_capture_and_report(self):
        response = subprocess.CompletedProcess([], 0, capture_fixture("before"), "private")
        with patch("idle_window.subprocess.run", return_value=response) as run:
            before = idle.capture("before", True, "private")
        command = run.call_args.args[0]
        self.assertEqual(command[:4], ["adb", "-s", "private", "shell"])
        self.assertIn("dumpsys -t 10 batterystats -c android", command[-1])
        self.assertIn("dumpsys -t 10 batterystats --wakeups", command[-1])
        self.assertNotIn("--checkin", command[-1])
        saved = json.dumps(before)
        for private in ("PRIVATE_SERIAL", "u0a123", "com.example.private", "mIrqLines"):
            self.assertNotIn(private, saved)
        result = idle.compare(before, snapshot("after"), 12)
        self.assertEqual(result["timers"]["screen_off_awake_s"], 20)
        self.assertEqual(result["timers"]["screen_off_suspend_s"], 1780)
        self.assertEqual(result["timers"]["mobile_radio_active_s"], 20)
        self.assertEqual(result["timers"]["partial_wakelock_s"], 20)
        self.assertEqual(result["wakeups"]["supported_events"], 2)
        self.assertEqual(result["wakeups"]["events_without_subsystem"], 1)
        self.assertEqual(result["wakeups"]["by_subsystem"]["Alarm"], {
            "responsible": 1, "matched_activity": 1,
        })
        self.assertEqual(result["wakeups"]["by_subsystem"]["Cellular_data"], {
            "responsible": 1, "matched_activity": 0,
        })
        self.assertEqual(result["wakeups"]["by_subsystem"]["Wifi"]["responsible"], 0)
        self.assertEqual(result["charge"]["mAh_per_completed_job"], 2.5)
        self.assertAlmostEqual(result["charge"]["mean_mA"], 60, places=2)
        self.assertEqual(result["rails"]["channels"]["[S1]:MODEM"]["delta_mJ"], 15899.9)
        self.assertNotIn("1734959558903", json.dumps(result))

    def test_rejects_incomplete_and_unsafe_capture(self):
        original = capture_fixture("before")
        for old, new in (
            ("USB powered: false", "USB powered: true"),
            ("AC powered:", "(UPDATES STOPPED)\n  AC powered:"),
            ("status: 3", "status: 2"),
            ("\n320\n", "\n\n"),
            ("Total: 1", "Total: 3"),
            ("wakeup_stats_retention_ms", "unrecognized_config"),
            ("wakeup_matching_window_ms", "unrecognized_config"),
            (rail_window.METER_END, "incomplete meter"),
            ("=== status=0 ===", "=== status=1 ==="),
            ("Private UID breakdown", "*** SERVICE 'powerstats' DUMP TIMEOUT (10000ms) EXPIRED ***"),
            ("9,0,l,bt,", "9,0,c,bt,"),
        ):
            with self.subTest(old=old), self.assertRaises(ValueError):
                idle.parse_capture(original.replace(old, new, 1), "before", True)

    def test_rejects_noncomparable_endpoints(self):
        before, after = snapshot("before"), snapshot("after")
        for key in ("boot", "process", "device", "build"):
            altered = copy.deepcopy(after)
            altered["identity"][key] = idle.digest("other")
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "differs"):
                idle.compare(before, altered)
        with self.assertRaisesRegex(ValueError, "before snapshot"):
            idle.compare(after, before)
        with self.assertRaisesRegex(ValueError, "sources changed"):
            idle.compare(before, snapshot("after", rails=False))
        for section, key, value, error in (
            ("timers", "epoch", idle.digest("reset"), "accounting period"),
            ("timers", "battery_ms", 2680000, "plugged in or"),
            ("timers", "screen_off_ms", 2480000, "plugged in or"),
            ("timers", "partial_wakelock_ms", 1, "counter decreased"),
            ("wakeups", "retention_ms", 25, "settings changed"),
            ("wakeups", "events", {}, "wakeups disappeared"),
            ("rails", "[S1]:MODEM", 0, "counter decreased"),
            ("battery", "gauge_uah", None, "availability changed"),
        ):
            altered = copy.deepcopy(after)
            altered["readings"][section]["data"][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                idle.compare(before, altered)
        for sample in (before, after):
            sample["readings"]["wakeups"]["data"]["retention_ms"] = 300000
        with self.assertRaisesRegex(ValueError, "retention bound"):
            idle.compare(before, after)

    def test_optional_rails_and_gauge_and_zero_wakeups(self):
        before, after = snapshot("before", rails=False), snapshot("after", rails=False)
        for sample in (before, after):
            sample["readings"]["battery"]["data"]["gauge_uah"] = None
            sample["readings"]["wakeups"]["data"]["events"] = {}
        report = idle.compare(before, after, 0)
        self.assertIsNone(report["rails"])
        self.assertIsNone(report["charge"])
        self.assertEqual(report["wakeups"]["supported_events"], 0)
        self.assertNotIn("supported_events_per_completed_job", report["wakeups"])

    def test_study_paired_differences_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            plan = {"offered_jobs": 12, "target_seconds": 1800, "blocks": []}
            manifest = folder / "manifest.json"
            for index in range(2):
                block = {}
                for arm in idle.BUILDS:
                    run = {"completed_jobs": 12}
                    for phase in ("before", "after"):
                        filename = f"{arm}-{index}-{phase}.json"
                        sample = snapshot(phase, index * 2000000)
                        sample["identity"]["boot"] = idle.digest(arm)
                        sample["identity"]["build"] = idle.digest("build-" + arm)
                        if phase == "after" and arm == "candidate":
                            sample["readings"]["battery"]["data"]["gauge_uah"] += 6000
                        (folder / filename).write_text(json.dumps(sample), encoding="utf-8")
                        run[phase] = filename
                    block[arm] = run
                plan["blocks"].append(block)
            manifest.write_text(json.dumps(plan), encoding="utf-8")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout), patch(
                "sys.argv", ["idle_window.py", "study", str(manifest)]
            ):
                self.assertEqual(idle.main(), 0)
            output = json.loads(stdout.getvalue())
            self.assertEqual(output["per_build"]["candidate"]["mAh_per_completed_job"]["median"], 2)
            self.assertEqual(
                output["candidate_minus_control_paired"]["prior_fork"]["mAh_per_completed_job"]["median"],
                -0.5,
            )
            plan["blocks"][0]["candidate"]["completed_jobs"] = 10
            manifest.write_text(json.dumps(plan), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "same number of completed jobs"):
                idle.study(manifest)
            plan["blocks"][0]["candidate"]["completed_jobs"] = 12
            plan["blocks"][1] = plan["blocks"][0]
            manifest.write_text(json.dumps(plan), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "overlap or reuse"):
                idle.study(manifest)


if __name__ == "__main__":
    unittest.main()
