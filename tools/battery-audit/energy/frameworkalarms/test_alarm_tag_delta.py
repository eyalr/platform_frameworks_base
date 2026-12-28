"""Synthetic input fixture checks. Run with the audited framework checkout path."""

from pathlib import Path
import subprocess
import sys
import tempfile

SCRIPT = Path(__file__).with_name("alarm_tag_delta.py")
AUDIO = "com.android.server.audio.action.CHECK_MUSIC_ACTIVE"
TTL = "com.android.server.notification.TimeToLiveHelper"
WIDGET = "android.appwidget.action.APPWIDGET_UPDATE"
DOZE = "doze_time_tick"
DEEP = "DeviceIdleController.deep"
MOTION_RESUME = "AnyMotionDetector"
MOTION_RESUME_ABSENT = "any_motion_resume\tabsent\t-\t-"
IDLE_ABSENT = tuple(
    f"device_idle_{name}\tabsent\t-\t-"
    for name in ("light", "motion_registration", "motion", "sensing")
)
PRIVATE = "example.private.placeholder"


def snapshot(elapsed, packages):
    rows = ["Current Alarm Manager state:", f"  nowRTC=123=2000-01-01 00:00:00.000 nowELAPSED={elapsed}",
            "", "  Alarm Stats:"]
    for uid, package, stats in packages:
        package_wakes = sum(count for kind, _, count in stats if kind == "walarm")
        rows.append(f"  {uid}:{package} 0 running, {package_wakes} wakeups:")
        for kind, tag, count in stats:
            wakes = count if kind == "walarm" else 0
            rows.extend((f"    0 {wakes} wakes {count} alarms, last 0:", f"      *{kind}*:{tag}"))
    rows.extend(("", "  Alarm manager stats:", ""))
    return "\n".join(rows)


def run(framework, before, after, extra=()):
    with tempfile.TemporaryDirectory() as directory:
        first = Path(directory) / "before.txt"
        last = Path(directory) / "after.txt"
        first.write_text(before, encoding="utf-8")
        last.write_text(after, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--framework", framework, *extra, str(first), str(last)],
            capture_output=True, text=True, check=False,
        )


def succeeded(result, *rows):
    assert result.returncode == 0 and not result.stderr, result
    assert result.stdout.splitlines()[1:] == list(rows), result.stdout


def rejected(result):
    assert result.returncode != 0 and not result.stdout, result
    assert PRIVATE not in result.stderr and result.stderr.count("\n") == 1, result.stderr


def main(framework):
    before = snapshot(1000, [
        ("1000", "android", [("walarm", AUDIO, 3), ("alarm", AUDIO, 2), ("walarm", TTL, 1)]),
        ("u0a123", "com.android.systemui", [("walarm", DOZE, 2)]),
        ("u0a123", PRIVATE, [("walarm", AUDIO, 56)])])
    after_packages = [
        ("1000", "android", [("walarm", AUDIO, 5), ("alarm", AUDIO, 3), ("walarm", TTL, 1),
                             ("walarm", WIDGET, 10), ("walarm", DEEP, 1)]),
        ("u0a123", "com.android.systemui", [("walarm", DOZE, 4)]),
        ("1000", PRIVATE, [("walarm", WIDGET, 99), ("walarm", DEEP, 99)])]
    after = snapshot(2000, after_packages)
    ambiguous = snapshot(2000, [*after_packages,
                                ("u0a999", "com.android.systemui", [("walarm", DOZE, 28)])])
    succeeded(run(framework, before, after),
              "audio_music_active\tobserved\t3\t2", "notification_ttl\tobserved\t0\t0",
              "widget_update\tobserved\t10\t10", "doze_time_tick\tobserved\t2\t2",
              "device_idle_deep\tobserved\t1\t1", *IDLE_ABSENT, MOTION_RESUME_ABSENT)
    rejected(run(framework, before, ambiguous))
    rejected(run(framework, before, after.replace("u0a123:com.android.systemui",
                                                  "u0a999:com.android.systemui")))
    succeeded(run(framework, before, ambiguous, ("--systemui-uid", "u0a999")),
              "audio_music_active\tobserved\t3\t2", "notification_ttl\tobserved\t0\t0",
              "widget_update\tobserved\t10\t10", "doze_time_tick\tobserved\t28\t28",
              "device_idle_deep\tobserved\t1\t1", *IDLE_ABSENT, MOTION_RESUME_ABSENT)
    empty_first = snapshot(1000, [])
    empty_last = snapshot(2000, [])
    other_absent = (
        "audio_music_active\tabsent\t-\t-", "notification_ttl\tabsent\t-\t-",
        "widget_update\tabsent\t-\t-", "doze_time_tick\tabsent\t-\t-",
        "device_idle_deep\tabsent\t-\t-", *IDLE_ABSENT,
    )
    succeeded(run(framework, empty_first, empty_last), *other_absent, MOTION_RESUME_ABSENT)
    rejected(run(framework, before, empty_last))
    rejected(run(framework, after, before))
    rejected(run(framework, before, after.replace("4 wakeups:", "5 wakeups:", 1)
                 .replace("4 wakes 4 alarms", "5 wakes 4 alarms", 1)))
    rejected(run(framework, before, after.replace("17 wakeups:", "18 wakeups:", 1)))
    rejected(run(framework, before, after.replace("  Alarm manager stats:", PRIVATE)))
    rejected(run(framework, before, after.replace("3 alarms, last", "1 alarms, last", 1)))
    rejected(run(framework, before, after, ("--systemui-uid", PRIVATE)))
    motion_before = snapshot(1000, [
        ("1000", "android", [("walarm", MOTION_RESUME, 2)]),
    ])
    unselected = [
        ("1000", PRIVATE, [("walarm", MOTION_RESUME, 90)]),
        ("u0a124", "android", [("walarm", MOTION_RESUME, 91)]),
    ]
    motion_after = snapshot(2000, [
        ("1000", "android", [("walarm", MOTION_RESUME, 3), ("alarm", MOTION_RESUME, 1),
                             ("walarm", f"{MOTION_RESUME}.{PRIVATE}", 92)]),
        *unselected,
    ])
    succeeded(run(framework, motion_before, motion_after),
              *other_absent, "any_motion_resume\tobserved\t2\t1")
    wrong_attribution = snapshot(2000, [
        ("1000", "android", [("walarm", f"{MOTION_RESUME}.{PRIVATE}", 92)]),
        *unselected,
    ])
    succeeded(run(framework, empty_first, wrong_attribution), *other_absent, MOTION_RESUME_ABSENT)
    rejected(run(framework, motion_before, wrong_attribution))
    print("15 synthetic checks passed.")


if __name__ == "__main__":
    main(sys.argv[1])
