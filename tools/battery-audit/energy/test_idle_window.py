import contextlib
import copy
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import idle_window as idle
import rail_window
import wake_details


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


def kernel_dump(after):
    return (
        "----- Suspend Stats -----\n"
        f"success: {1400 if after else 1000}\nfail: {14 if after else 12}\n"
        + "".join(f"{name}: 0\n" for name in wake_details.KERNEL_FAILURE_COUNTERS)
        + "".join(f"{name}: 0\n" for name in wake_details.KERNEL_HW_COUNTERS)
        + "\nLast Failures:\n    last_failed_dev: private-kernel-device\n"
        "    last_failed_errno: -1\n    last_failed_step: freeze\n----------\n"
    )


def alarm_dump(after):
    js_wakes, js_nonwakes = (6, 2) if after else (3, 1)
    gnss_nonwakes = 5 if after else 2
    return (
        "Current Alarm Manager state:\n"
        "  Top Alarms:\n"
        "    +1m0s0ms running, 99 wakeups, 99 alarms: 1000:android\n"
        "      *walarm*:JS idleness\n\n"
        "  Alarm Stats:\n"
        f"  *ACTIVE* 1000:android +1s0ms running, {js_wakes + 5} wakeups:\n"
        f"    *ACTIVE* 0 {js_wakes} wakes {js_wakes} alarms, last 0:\n"
        "      *walarm*:JS idleness\n"
        f"    0 0 wakes {js_nonwakes} alarms, last -5s1ms:\n"
        "      *alarm*:JS idleness\n"
        "    0 2 wakes 2 alarms, last -1d1h0m0s0ms:\n"
        "      *walarm*:GnssLocationProvider\n"
        f"    +20ms 0 wakes {gnss_nonwakes} alarms, last -5ms:\n"
        "      *alarm*:GnssLocationProvider\n"
        "    0 1 wakes 2 alarms, last -10ms:\n"
        "      null\n"
        "    0 2 wakes 2 alarms, last -10ms:\n"
        "      *walarm*:com.example/.Receiver\n"
        "    0 0 wakes 1 alarms, last -5ms:\n"
        "      *alarm*:?\n"
        "  u0a123:com.example.private 0 running, 10 wakeups:\n"
        "    0 10 wakes 10 alarms, last --:\n"
        "      *walarm*:JS idleness\n"
        "  1000:com.example.other 0 running, 10 wakeups:\n"
        "    0 10 wakes 10 alarms, last -5ms:\n"
        "      *walarm*:GnssLocationProvider\n"
        "  1001:android 0 running, 10 wakeups:\n"
        "    0 10 wakes 10 alarms, last -5ms:\n"
        "      *walarm*:GnssLocationProvider\n"
        "  u10s1000:android 0 running, 11 wakeups:\n"
        "    0 11 wakes 11 alarms, last -5ms:\n"
        "      *walarm*:JS idleness\n"
        "  u10ai0:com.example.isolated 0 running, 1 wakeups:\n"
        "    0 1 wakes 1 alarms, last -5ms:\n"
        "      *walarm*:GnssLocationProvider\n\n"
        "  Alarm manager stats:\n"
        "    log: count=0, total=0.0ms, avg=0.000ms, max calls/s=0 max dur/s=0.0ms max time=0.0ms"
    )


def capture_fixture(phase, offset=0, rails=True, details=False):
    after = phase == "after"
    initial = 2000000 + offset
    awake_step = 20000 if after else 0
    elapsed_step = 1800000 if after else 0
    brackets = {"battery": (0, 20), "timers": (20, 60), "rails": (60, 80), "wakeups": (80, 90)}
    if after:
        brackets = {"wakeups": (0, 30), "battery": (30, 50), "timers": (50, 70), "rails": (70, 90)}
    detail_edge = 30 if after else 80
    brackets.update(kernel_suspends=(detail_edge, detail_edge),
                    alarm_deliveries=(detail_edge, detail_edge))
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
        "kernel_suspends": kernel_dump(after),
        "alarm_deliveries": alarm_dump(after),
    }
    parts = [IDENTITY]
    for name in idle.capture_names(phase, rails, details):
        start, end = brackets[name]
        parts.extend((
            f"=== {name} ===", uptime(initial + elapsed_step + start), dumps[name],
            "=== status=0 ===", uptime(initial + elapsed_step + end),
        ))
    parts.extend(("=== end ===", IDENTITY))
    return "\n".join(parts)


def snapshot(phase, offset=0, rails=True, details=False):
    return idle.parse_capture(capture_fixture(phase, offset, rails, details), phase, rails, details)


class IdleWindowTest(unittest.TestCase):
    def with_checkin_rows(self, phase, *rows, count=None, network=None, version="36", offset=0):
        raw = capture_fixture(phase, offset).replace(
            "9,0,i,vers,36,", f"9,0,i,vers,{version},",
        )
        if count is not None:
            raw = re.sub(r"^(9,0,l,m,[^\n]+)$", rf"\g<1>,0,0,0,0,{count},0,0,0,0,0,0,0",
                         raw, flags=re.MULTILINE)
        if network is not None:
            rows += (f"9,0,l,gn{network}",)
        if rows:
            raw = raw.replace("\n9,0,l,bt,", "\n" + "\n".join(rows) + "\n9,0,l,bt,")
        return idle.parse_capture(raw, phase, True)

    def test_radio_activity_and_global_network_deltas(self):
        before = self.with_checkin_rows("before", count=40, network=",100,200,300,400,10,20,30,40,900,901")
        after = self.with_checkin_rows("after", count=45, network=",120,230,340,450,16,27,38,49,920,930")
        report = idle.compare(before, after, completed=2)
        expected = {
            "mobile_radio_active_count": 5,
            "cellular_rx_bytes": 20, "cellular_tx_bytes": 30,
            "wifi_rx_bytes": 40, "wifi_tx_bytes": 50,
            "cellular_rx_packets": 6, "cellular_tx_packets": 7,
            "wifi_rx_packets": 8, "wifi_tx_packets": 9,
        }
        self.assertEqual(report["radio_and_traffic"], {
            "counts": expected,
            "per_hour": {key: value * 2 for key, value in expected.items()},
            "per_completed_job": {key: value / 2 for key, value in expected.items()},
        })
        baseline = idle.compare(snapshot("before"), snapshot("after"), completed=2)
        for source in ("timers", "wakeups", "rails", "charge"):
            self.assertEqual(report[source], baseline[source])
        metrics = idle.study_metrics(report)
        self.assertEqual(metrics["radio_and_traffic/mobile_radio_active_count_per_hour"], 10)
        self.assertEqual(metrics["radio_and_traffic/wifi_tx_packets_per_completed_job"], 4.5)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "before.json"
            path.write_text(json.dumps(before), encoding="utf-8")
            self.assertEqual(idle.load_snapshot(path), before)

    def test_radio_rows_require_supported_version_and_two_endpoints(self):
        zeros = ",0,0,0,0,0,0,0,0,0,0"
        before = self.with_checkin_rows("before", count=0, network=zeros)
        traffic_only = self.with_checkin_rows("after", network=zeros)
        count_only = self.with_checkin_rows("after", count=0)
        report = idle.compare(before, traffic_only, completed=0)["radio_and_traffic"]
        self.assertIsNone(report["counts"]["mobile_radio_active_count"])
        self.assertEqual(report["counts"]["cellular_rx_packets"], 0)
        self.assertNotIn("mobile_radio_active_count", report["per_hour"])
        self.assertNotIn("per_completed_job", report)
        report = idle.compare(before, count_only)["radio_and_traffic"]
        self.assertEqual(report["counts"]["mobile_radio_active_count"], 0)
        self.assertIsNone(report["counts"]["wifi_rx_bytes"])
        self.assertEqual(report["per_hour"], {"mobile_radio_active_count": 0})
        for version in ("35", "37", "", "36,0,0,0\n9,0,i,vers"):
            with self.subTest(version=version):
                unsupported = self.with_checkin_rows("before", count="invalid", network=",invalid", version=version)
                self.assertEqual(unsupported, snapshot("before"))
        self.assertNotIn("radio_and_traffic", idle.compare(snapshot("before"), snapshot("after")))
        raw = capture_fixture("before").replace(
            "\n9,0,l,bt,", "\n9,123,l,gn,invalid\n9,0,u,gn,invalid\n9,0,l,bt,",
        )
        self.assertEqual(idle.parse_capture(raw, "before", True), snapshot("before"))

    def test_rejects_malformed_or_reset_radio_and_traffic_counters(self):
        for count in ("", -1, "1.0", 2**31):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "active count"):
                self.with_checkin_rows("before", count=count)
        zeros = ",0,0,0,0,0,0,0,0,0,0"
        for fields in ("", zeros[:-2], zeros + ",0", zeros.replace(",0", ",-1", 1),
                       zeros.replace(",0", f",{2**63}", 1), zeros + "\n9,0,l,gn" + zeros):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "global network row"):
                self.with_checkin_rows("before", network=fields)
        before = self.with_checkin_rows("before", count=10, network=",10,20,30,40,1,2,3,4,5,6")
        for after in (self.with_checkin_rows("after", count=9), self.with_checkin_rows("after", count=11, network=zeros)):
            with self.assertRaisesRegex(ValueError, "counter decreased"):
                idle.compare(before, after)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            for key, invalid in (("wifi_rx_bytes", True), ("wifi_tx_packets", -1),
                                 ("mobile_radio_active_count", 2**31), ("bt_rx_bytes", 0)):
                altered = copy.deepcopy(before)
                altered["readings"]["timers"]["data"]["radio_and_traffic"][key] = invalid
                path.write_text(json.dumps(altered), encoding="utf-8")
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Invalid idle snapshot"):
                    idle.load_snapshot(path)

    def test_controller_activity_delta(self):
        before = self.with_checkin_rows(
            "before", "9,0,l,gwfcd,1000,120,0.25,0.5,10",
            "9,0,l,gmcd,2000,45,1.25,0,1,3,5,7,9",
            "9,123,l,gmcd,0,0,0,0,0", "9,0,u,gmcd,0,0,0,0,0",
        )
        after = self.with_checkin_rows(
            "after", "9,0,l,gwfcd,3000,520,0.75,5.0E-1,110",
            "9,0,l,gmcd,2100,145,1.75,1.25E-1,3,6,9,12,15",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "before.json"
            path.write_text(json.dumps(before), encoding="utf-8")
            self.assertEqual(idle.load_snapshot(path), before)
        result = idle.compare(before, after)
        self.assertEqual(result["controller_activity"], {
            "wifi": {
                "idle_ms": 2000, "rx_ms": 400, "tx_ms": 100, "tx_level_ms": [100],
                "controller_charge_mAh": 0.5, "monitored_rail_charge_mAh": 0.0,
                "controller_charge_source": "controller_reported",
            },
            "cellular": {
                "idle_ms": 100, "rx_ms": 100, "tx_ms": 20, "tx_level_ms": [2, 3, 4, 5, 6],
                "controller_charge_mAh": 0.5, "monitored_rail_charge_mAh": 0.125,
                "controller_charge_source": "power_profile_modeled",
            },
        })
        self.assertEqual(result["timers"]["screen_off_awake_s"], 20)
        self.assertEqual(result["rails"], idle.compare(snapshot("before"), snapshot("after"))["rails"])
        metrics = idle.study_metrics(result)
        self.assertEqual(metrics["controller_activity/cellular/tx_ms_per_hour"], 40)
        self.assertEqual(metrics["controller_activity/wifi/controller_charge_mAh_per_hour"], 1)

    def test_controller_activity_zero_and_missing_samples(self):
        self.assertNotIn("controller_activity", idle.compare(snapshot("before"), snapshot("after")))
        before = self.with_checkin_rows("before", "9,0,l,gwfcd,0,0,0.0,0.0,0")
        after = self.with_checkin_rows("after", "9,0,l,gwfcd,0,0,0.0,0.0,0")
        self.assertEqual(idle.compare(before, snapshot("after"))["controller_activity"], {"wifi": None})
        self.assertEqual(idle.compare(snapshot("before"), after)["controller_activity"], {"wifi": None})
        result = idle.compare(before, after)
        wifi = result["controller_activity"]["wifi"]
        self.assertEqual((wifi["idle_ms"], wifi["rx_ms"], wifi["tx_ms"]), (0, 0, 0))
        self.assertIsNone(wifi["controller_charge_mAh"])
        self.assertIsNone(wifi["monitored_rail_charge_mAh"])
        self.assertNotIn("controller_activity/wifi/controller_charge_mAh_per_hour",
                         idle.study_metrics(result))
        raw = capture_fixture("before").replace(
            "9,0,i,vers,36,227,17,17", "9,0,i,vers,37,227,17,17\n9,0,l,gmcd,0,0,0,0,0",
        )
        unsupported = idle.parse_capture(raw, "before", True)
        self.assertEqual(unsupported, snapshot("before"))

    def test_controller_activity_rejects_invalid_rows_and_counters(self):
        for body in (
            "", ",0,0,0,0", ",0,0,0,0,1,", ",0,-1,0,0,1", ",0,0,NaN,0,1",
            ",0,0,1E+999,0,1", ",0,0,0,0,9223372036854775808",
            ",0,0,0,0,1\n9,0,l,gmcd,0,0,0,0,1",
        ):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "controller row"):
                self.with_checkin_rows("before", "9,0,l,gmcd" + body)

        before = self.with_checkin_rows("before", "9,0,l,gmcd,100,200,1.25,0.5,10,20")
        for body, error in (
            ("99,201,1.25,0.5,10,20", "counter decreased"),
            ("100,201,1.25,0.5,9,21", "counter decreased"),
            ("100,201,1.24,0.5,10,20", "counter decreased"),
            ("100,201,1.25,0.49,10,20", "counter decreased"),
            ("100,201,1.25,0.5,30", "TX levels changed"),
        ):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, error):
                idle.compare(before, self.with_checkin_rows("after", "9,0,l,gmcd," + body))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            for key, invalid in (
                ("tx_level_ms", []), ("tx_level_ms", [True]), ("rx_ms", -1),
                ("controller_charge_mAh", float("inf")), ("monitored_rail_charge_mAh", "0"),
            ):
                modified = copy.deepcopy(before)
                modified["readings"]["timers"]["data"]["controller_activity"]["cellular"][key] = invalid
                path.write_text(json.dumps(modified), encoding="utf-8")
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Invalid idle snapshot"):
                    idle.load_snapshot(path)

    def test_kernel_failure_indentation_and_empty_failure_fields(self):
        raw = kernel_dump(False).replace("private-kernel-device", "").replace("step: freeze", "step: ")
        for indent in ("    ", " ", "\t"):
            with self.subTest(indent=indent):
                dump = raw.replace("    last_failed_", f"{indent}last_failed_")
                self.assertEqual(
                    wake_details.parse_kernel_suspends(dump),
                    {"successes": 1000, "failures": 12},
                )

    def test_wake_details_capture_report_and_privacy(self):
        legacy = idle.read_command("before", False)
        self.assertNotIn("suspend_control_internal", legacy)
        self.assertNotIn("dumpsys -t 10 alarm", legacy)
        response = subprocess.CompletedProcess([], 0, capture_fixture("before", rails=False,
                                                                     details=True), "")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "details.json"
            with patch("idle_window.subprocess.run", return_value=response) as run, patch(
                "sys.argv", ["idle_window.py", "snapshot", "before", str(path),
                             "--no-rails", "--wake-details"],
            ), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(idle.main(), 0)
            command = run.call_args.args[0][-1]
            self.assertIn("dumpsys -t 10 suspend_control_internal --kernel_suspends", command)
            self.assertIn("dumpsys -t 10 alarm", command)
            for value in ("1000:android", "u0a123", "com.example.private",
                          "private-kernel-device", "Alarm Stats:"):
                self.assertNotIn(value, path.read_text(encoding="utf-8"))
            before = idle.load_snapshot(path)
        result = idle.compare(before, snapshot("after", rails=False, details=True))
        kernel = result["wake_details"]["kernel_suspends"]
        alarms = result["wake_details"]["alarm_deliveries"]
        self.assertEqual(kernel["counts"], {"successes": 400, "failures": 2})
        self.assertEqual(alarms["counts"], {
            "js_idleness_deliveries": 4,
            "js_idleness_wakeup_deliveries": 3,
            "gnss_location_provider_deliveries": 3,
            "gnss_location_provider_wakeup_deliveries": 0,
        })
        self.assertEqual(alarms["seconds"], 1799.95)
        self.assertEqual(alarms["timing_plus_minus_s"], 0.009)
        self.assertAlmostEqual(kernel["per_hour"]["successes"], 800.0222, places=4)
        self.assertEqual(result["wakeups"]["supported_events"], 2)
        self.assertNotIn("wake_details", idle.compare(snapshot("before"), snapshot("after")))

    def test_wake_details_reject_partial_or_unknown_source_data(self):
        raw = capture_fixture("before", details=True)
        for old, new in (
            ("----- Suspend Stats -----", "unsupported"),
            ("\nsuccess: 1000", "\nsuccess: -1"),
            ("\nfailed_resume: 0", ""),
            ("\n    last_failed_errno: -1", ""),
            ("\n----------", ""),
            ("  Alarm Stats:", "  Top Alarms:"),
            ("  Alarm manager stats:", "  Stats:"),
            ("    +20ms 0 wakes 2 alarms, last -5ms:\n", ""),
            ("      *alarm*:JS idleness", "      *walarm*:JS idleness"),
            ("    0 1 wakes 2 alarms, last -10ms:", "    0 3 wakes 2 alarms, last -10ms:"),
            ("  *ACTIVE* 1000:android +1s0ms running, 8 wakeups:",
             "  *ACTIVE* 1000:android +1s0ms running, 9 wakeups:"),
        ):
            with self.subTest(old=old), self.assertRaises(ValueError):
                idle.parse_capture(raw.replace(old, new, 1), "before", True, True)
        self.assertEqual(
            wake_details.parse_alarm_deliveries(
                "Current Alarm Manager state:\n  Alarm Stats:\n\n  Alarm manager stats:"
            ),
            dict.fromkeys(wake_details.COUNTERS["alarm_deliveries"], 0),
        )
        with self.assertRaisesRegex(ValueError, "incomplete capture"):
            idle.parse_capture(capture_fixture("before"), "before", True, True)

    def test_wake_details_reject_reset_and_mixed_snapshots(self):
        before, after = snapshot("before", details=True), snapshot("after", details=True)
        with self.assertRaisesRegex(ValueError, "sources changed"):
            idle.compare(before, snapshot("after"))
        for source, key, value in (
            ("kernel_suspends", "successes", 500),
            ("kernel_suspends", "failures", 1),
            ("alarm_deliveries", "js_idleness_wakeup_deliveries", 2),
            ("alarm_deliveries", "js_idleness_deliveries", 6),
        ):
            altered = copy.deepcopy(after)
            altered["readings"][source]["data"][key] = value
            with self.subTest(source=source, key=key), self.assertRaisesRegex(ValueError, "decreased"):
                idle.compare(before, altered)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            for source, key, value in (
                ("kernel_suspends", "failures", True),
                ("alarm_deliveries", "js_idleness_wakeup_deliveries", 99),
                ("alarm_deliveries", "unrecognized", 0),
            ):
                altered = copy.deepcopy(after)
                altered["readings"][source]["data"][key] = value
                path.write_text(json.dumps(altered), encoding="utf-8")
                with self.subTest(source=source, key=key), self.assertRaisesRegex(
                    ValueError, "Invalid idle snapshot"
                ):
                    idle.load_snapshot(path)
            del after["readings"]["kernel_suspends"]
            path.write_text(json.dumps(after), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid idle snapshot"):
                idle.load_snapshot(path)

    def test_wake_details_paired_study_and_mixed_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            block = {arm: {"completed_jobs": 0} for arm in idle.BUILDS}
            for arm in idle.BUILDS:
                for phase in ("before", "after"):
                    sample = snapshot(phase, details=True)
                    sample["identity"]["boot"] = idle.digest(arm)
                    sample["identity"]["build"] = idle.digest("build-" + arm)
                    if arm == "candidate" and phase == "after":
                        sample["readings"]["kernel_suspends"]["data"]["successes"] -= 100
                    if arm == "candidate":
                        legacy = copy.deepcopy(sample)
                        for source in wake_details.COUNTERS:
                            del legacy["readings"][source]
                        (folder / f"legacy-{phase}.json").write_text(json.dumps(legacy))
                    filename = f"{arm}-{phase}.json"
                    (folder / filename).write_text(json.dumps(sample), encoding="utf-8")
                    block[arm][phase] = filename
            manifest = folder / "manifest.json"
            plan = {"offered_jobs": 0, "target_seconds": 1800, "blocks": [block]}
            manifest.write_text(json.dumps(plan), encoding="utf-8")
            report = idle.study(manifest)
            key = "wake_details/kernel_suspends/successes"
            self.assertEqual(report["per_build"]["candidate"][key]["median"], 300)
            for control in ("upstream", "prior_fork"):
                paired = report["candidate_minus_control_paired"][control]
                self.assertEqual(paired[key]["median"], -100)
                self.assertAlmostEqual(paired[f"{key}_per_hour"]["median"], -200.0056, places=4)
            block["candidate"].update(before="legacy-before.json", after="legacy-after.json")
            manifest.write_text(json.dumps(plan), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Measurement sources"):
                idle.study(manifest)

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
                        rows = ["9,0,l,gwfcd,100,0,0,0,10" if phase == "before"
                                else "9,0,l,gwfcd,200,1,0,0,20"]
                        if arm != "upstream" or phase != "before":
                            rows.append("9,0,l,gmcd,100,0,0,0,0,10" if phase == "before"
                                        else "9,0,l,gmcd,200,1,0,0,1,20")
                        count = 21 if phase == "before" else (24 if arm == "candidate" else 27)
                        network = ",1,2,3,4,5,6,7,8,9,10"
                        if arm == "upstream" and phase == "before":
                            network = None
                        sample = self.with_checkin_rows(
                            phase, *rows, count=count, network=network, offset=index * 2000000,
                        )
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
            for arm in idle.BUILDS:
                self.assertEqual(
                    output["per_build"][arm]["controller_activity/wifi/idle_ms_per_hour"]["median"],
                    200,
                )
                self.assertNotIn("controller_activity/wifi/controller_charge_mAh_per_hour",
                                 output["per_build"][arm])
                self.assertNotIn("controller_activity/cellular/idle_ms_per_hour",
                                 output["per_build"][arm])
                self.assertNotIn("radio_and_traffic/wifi_rx_packets_per_hour", output["per_build"][arm])
            self.assertEqual(
                output["candidate_minus_control_paired"]["upstream"]
                ["radio_and_traffic/mobile_radio_active_count_per_completed_job"]["median"],
                -0.25,
            )
            self.assertEqual(
                output["per_build"]["candidate"]["radio_and_traffic/mobile_radio_active_count_per_hour"]
                ["median"], 6,
            )
            self.assertIsNone(output["blocks"][0]["upstream"]["controller_activity"]["cellular"])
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
