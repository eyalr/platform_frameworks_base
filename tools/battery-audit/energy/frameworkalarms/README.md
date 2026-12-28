# Framework alarm delivery deltas

This optional Python 3 diagnostic reads two local `dumpsys alarm` snapshots. It uses the checked-out branch's `tools/battery-audit/energy/wake_details.py` to validate the complete Alarm Stats section, then displays only the ten allowlisted tags.

Use one Android device, boot, and system_server process throughout the window. Check the boot ID and PID immediately before and after each capture and confirm they match throughout. Use a fixed device serial if multiple devices are connected. Do not reset the alarm statistics between captures. Keep the full dumps local since they can contain third-party app data.

```sh
umask 077
adb shell 'cat /proc/sys/kernel/random/boot_id && pidof system_server'
adb shell dumpsys -t 10 alarm > before.txt
adb shell 'cat /proc/sys/kernel/random/boot_id && pidof system_server'
# Observe the device during the window.
adb shell 'cat /proc/sys/kernel/random/boot_id && pidof system_server'
adb shell dumpsys -t 10 alarm > after.txt
adb shell 'cat /proc/sys/kernel/random/boot_id && pidof system_server'
python3 alarm_tag_delta.py --framework /path/to/framework before.txt after.txt
```

| Report label | Expected UID and package | Exact tag |
|---|---|---|
| `audio_music_active` | `1000:android` | `com.android.server.audio.action.CHECK_MUSIC_ACTIVE` |
| `notification_ttl` | `1000:android` | `com.android.server.notification.TimeToLiveHelper` |
| `widget_update` | `1000:android` | `android.appwidget.action.APPWIDGET_UPDATE` |
| `doze_time_tick` | Unique supported UID for exact package `com.android.systemui` | `doze_time_tick` |
| `device_idle_deep` | `1000:android` | `DeviceIdleController.deep` |
| `device_idle_light` | `1000:android` | `DeviceIdleController.light` |
| `device_idle_motion_registration` | `1000:android` | `DeviceIdleController.motion_registration` |
| `device_idle_motion` | `1000:android` | `DeviceIdleController.motion` |
| `device_idle_sensing` | `1000:android` | `DeviceIdleController.sensing` |
| `any_motion_resume` | `1000:android` | `AnyMotionDetector` |

On this branch SystemUI declares the `android.uid.systemui` shared user. The script identifies its UID from the exact package name in either snapshot and accepts a single supported UID across the pair. If multiple UIDs appear, verify the intended UID locally and pass its printed UID from the Alarm Stats header using `--systemui-uid` (for example `u0a123`). AlarmManager attributes PendingIntent deliveries to their creator UID/package. A widget broadcast can target a provider while its alarm creator is `1000:android`. Direct listener alarms are attributed to the scheduling UID/package. Vendor changes to tags or attribution may leave a row absent.

The `any_motion_resume` row tracks the listener alarm that restarts accelerometer sampling after the interval between detection windows. The reported wakeup deliveries count alarms flagged as wakeup alarms. Several such alarms can arrive in one suspend exit or while the device is already awake. An `absent` tag is missing in both dumps and does not establish that no wakeups occurred. With the same running service and no reset, a tag first seen in the second dump uses a zero baseline. A previously seen selected counter that disappears or decreases causes the comparison to fail. The elapsed clock check catches reversed snapshots. The script cannot establish a common boot or detect all resets by itself.

Supported input is the audited branch's full plain-text `dumpsys alarm`, including the elapsed time and complete Alarm Stats block. Proto output, excerpts, incomplete dumps and incompatible formats are rejected. The script reads local files and emits only the fixed labels, status, two deltas, and fixed error messages.

Run the synthetic checks with `python3 test_alarm_tag_delta.py /path/to/framework`. The fixtures cover allowlisted counts, other UID/package exclusions, missing rows, SystemUI UID ambiguity and override, malformed counters, and reset or order rejection.
