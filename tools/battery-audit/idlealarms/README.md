# Doze stationary observer alarms

DeviceIdleController uses `DeviceIdleController.motion` to report stationary status and
`DeviceIdleController.motion_registration` to resume listening after motion while stationary
listeners are registered. Removing the last listener during ordinary Doze could leave these wakeup
alarms pending because Doze still needed the sensor. Removing the last listener after sensor
registration failed could also leave the timeout pending. The fix cancels both alarms when the
last listener leaves, preserves the state-based sensor shutdown decision, and skips scheduling
when the boot-selected motion sensor is absent. An already dispatched timeout checks whether
any listeners remain before posting its status.

Deep maintenance uses a wakeup `setIdleUntil` to release AlarmManager's idle gate. The light
maintenance alarm and the light and deep maintenance watchdogs also bound progression. The
current job and alarm booleans cannot establish that a future maintenance window has no eligible
work. The existing early exit replaces the maintenance deadline when idle operations finish.
The accelerometer sensing and location timeouts operate separately from the observer alarms.

## Replay

From the candidate frameworks/base checkout with Python 3 and a Java 17 JDK:

```sh
python3 tools/battery-audit/idlealarms/replay.py ../upstream ../framework .
```

The reference commits are upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the prior
battery branch `f8b030bf3e7a7be00897169fecee3bc3605e2255`. The first two arguments can also point to
directories containing those extracted source snapshots. The harness compiles stationary
registration, cancellation, alarm callbacks, sensor listener, and motion handling methods taken
verbatim from each source snapshot. A test clock and simple fakes model sensor and alarm
delivery, dispatch, and idle state. Windowed runs deliver at the modeled end of the window and
legacy runs use the earliest requested time. The script also checks that nine production Doze
progression, maintenance, and sensing methods match upstream after accounting for the exact
idle-pending suspend history and accelerometer call edits in the candidate.

| Scenario | Upstream deliveries | Prior deliveries | Candidate deliveries |
| --- | ---: | ---: | ---: |
| Last listener removed during normal deep idle | 1 | 1 | 0 |
| One of two listeners removed | 1 | 1 | 1 |
| Replacement listener registers before timeout | 1 | 1 | 1 |
| Last listener removed before delayed re-registration | 1 | 1 | 0 |
| Listener stays registered after motion | 2 | 2 | 2 |
| Last listener removed while active | 0 | 0 | 0 |
| Last listener removed in Quick Doze | 0 | 0 | 0 |
| No motion sensor, including synthetic motion | 3 | 3 | 0 |
| Last listener removed after sensor registration failed | 1 | 1 | 0 |
| Timeout already dispatched when the last listener leaves | 1 | 1 | 1 |
| Total per alarm style across these scenarios | 11 | 11 | 5 |

Listener callback timestamps and states match across the modeled scenarios. In the dispatched
case, the candidate avoids a handler post after the alarm was already dispatched. Without a
motion sensor, the baseline delivers one alarm after subscription and two more after explicitly
injected motion. These deliveries are eligible to wake the device. The replay cannot measure
kernel wakeups, coalescing, current draw, or scenario prevalence.

Run the existing `com.android.server.DeviceIdleControllerTest` suite in a full Android build for
platform coverage. This checkout lacks Android build and device access.
