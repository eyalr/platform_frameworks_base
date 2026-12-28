# Doze hardware trigger enrollment

SystemUI updates the configured state of quick pickup and under-display fingerprint long press
after fingerprint enrollment changes. An early return left a hardware trigger armed when its
configuration changed from enabled to disabled. That trigger could later wake SystemUI for
a gesture, even after DozeSensors was destroyed. The fix cancels an arm when configuration changes
and allows re-enrollment to arm it again. A queued trigger still delivers its pulse. If a newer arm
was requested while that pulse was queued, the callback preserves the newer registration.

## Replay

From the candidate frameworks/base checkout with Python 3 and a Java 17 JDK:

```sh
python3 tools/battery-audit/dozesensors/replay.py ../framework-checks/base ../framework-checks/prior .
```

Pass frameworks/base checkouts or exported source directories at upstream
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and prior battery branch
`f8b030bf3e7a7be00897169fecee3bc3605e2255`. The runner compiles the hardware TriggerSensor class,
enrollment configuration and callback, and destroy method directly from the three source
snapshots. It checks that source outside the hardware TriggerSensor matches upstream. Its
sensor fake consumes one-shot arms before invoking the trigger and queues the SystemUI callback
separately.

| Scenario | Upstream | Prior | Candidate |
| --- | ---: | ---: | ---: |
| Quick pickup active registrations after enrollment removal and destroy | 1 | 1 | 0 |
| Fingerprint long press active registrations after enrollment removal and destroy | 1 | 1 | 0 |
| Quick pickup pulses from a gesture injected after enrollment removal | 1 | 1 | 0 |
| Fingerprint long press pulses from a gesture injected after enrollment removal | 1 | 1 | 0 |
| Pulses from a gesture already queued when configuration is disabled | 1 | 1 | 1 |
| Arm requests when a queued long press overlaps enrollment removal and restoration | 1 | 1 | 2 |
| Active arms after enabled quick pickup fires | 1 | 1 | 1 |
| Active arms after enabled long press fires | 0 | 0 | 0 |

Additional replay assertions cover posture changes, a failed arm request, restoration of
enrollment, and cancellation of the most recent arm on destroy. The replay controls event
ordering and cancellation at a fake sensor boundary. Android's AsyncSensorManager submits
hardware requests asynchronously, so device validation would be needed to quantify in-flight
hardware races and actual wakeups. The replay does not measure either wakeups or current draw.

Run `com.android.systemui.doze.DozeSensorsTest` in a full Android build for platform coverage.
This checkout lacks the Android build and a test device.
