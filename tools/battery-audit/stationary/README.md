# Accelerometer registration failure during Doze sensing

`AnyMotionDetector` takes a partial wake lock while collecting accelerometer samples for
`DeviceIdleController`. If sensor registration fails, the measurement is never marked as in
progress. The measurement timeout therefore exits without a result or retry, and the wake lock
is held until its 30-second watchdog or a controller reset. This also happens when registration
fails after the first measurement window.

The detector stops immediately on a false registration result. This releases the wake lock and
skips the measurement timeout. The detector still sends no motion result in either failure case.
It can accept a fresh request immediately. A direct check with no accelerometer now skips work,
consistent with DeviceIdleController's existing `hasSensor()` guard.
The controller retains its separate sensing alarm and state transitions. In ordinary deep sensing,
that alarm calls `becomeInactiveIfAppropriateLocked()`, which starts normal deep progression from
`STATE_ACTIVE` and leaves an existing `STATE_SENSING` alone unless Quick Doze applies.

A successfully registered accelerometer can still deliver too few samples or no samples. Its
measurement timeout and the existing retry path remain in use. Normal deep maintenance does not
restart the accelerometer checks. The two successful windows and five-second interval preserve
both the average-gravity comparison and the existing detection timing. The five-argument
constructor used here schedules the interval on a Handler uptime deadline with the partial wake
lock held. The controller's eligible suspend path uses a wakeup alarm and has a separate replay.
DeviceIdleController's separate motion sensor stays registered when deep Doze or a stationary
observer needs it to detect future movement. See [motion gap replay](../motiongap/README.md).

On a successful result, the detector cancels its wake-lock watchdog once under its own lock.
The sensor callback and the measurement timeout previously repeated the cancellation after
releasing that lock. A new check could start in that gap and lose its watchdog. The detector now
also retires the watchdog when it stops with the wake lock already released. Each check has its
own watchdog, so a callback already dequeued when a check ends cannot stop a later check.

## Replay

Run from the frameworks/base checkout with Python 3 and JDK 17 or newer. Pass the upstream and
previous battery branch checkouts or extracted snapshots with their source directory structure.
Use upstream `008444ab` and the battery branch at `fc47cfc9` for the original failure comparison.

```sh
python3 tools/battery-audit/stationary/replay.py /path/to/upstream /path/to/prior .
```

The replay compiles the full `AnyMotionDetector.java` unmodified from each snapshot against small
Android API fakes. It models scheduled handlers, synchronous registration results, supplied sensor
events, and wake lock lifetime. Timestamps model 40 ms sample delivery and immediate sensor manager
calls. The results measure scheduled work and wake lock lifetime in the fixture. They do not
measure device suspend, current draw, or the prevalence of sensor registration failure.

| Scenario | Upstream and prior wake lock, ms | Candidate wake lock, ms | Handler deliveries before and after |
| --- | ---: | ---: | ---: |
| Stationary, complete windows | 10,040 | 10,040 | 1 → 1 |
| Rotated, complete windows | 10,040 | 10,040 | 1 → 1 |
| Partial windows | 11,000 | 11,000 | 3 → 3 |
| Wake lock already released before result | 7,520 | 7,520 | 1 → 1 |
| No sensor events | 30,000 | 30,000 | 8 → 8 |
| Old watchdog delivered after restart, no sensor events over either check | 30,000 | 60,000 | 7 → 15 |
| Explicit stop between windows | 4,000 | 4,000 | 0 → 0 |
| First registration fails | 30,000 | 0 | 2 → 0 |
| Second registration fails | 30,000 | 7,520 | 3 → 1 |
| First registration fails, then a new check succeeds | 40,040 | 10,040 | 3 → 1 |
| Accelerometer absent, direct detector call | 30,000 | 0 | 1 → 0 |

Both complete-window cases deliver 126 samples across two registrations. They report stationary or
moved at the same modeled timestamp in all three versions. The first failure's zero elapsed time
reflects the synchronous replay stub. The production wake lock still covers the registration call.
The recovery case attempts a new check immediately and tries again at 40 s if it has received no
result. It shows the detector becoming available immediately after failure without waiting for
the watchdog. This call sequence is a direct detector test and does not add a controller retry.
The replay also asserts watchdog cancellation with the detector lock held for both result paths.
The successful paths go from two removal calls to one when the wake lock is held. When the wake
lock is already released, the one removal call now runs with the detector lock held. In a stop
test, a dequeued watchdog that runs after shutdown sees that it is no longer the current one and
skips cleanup. The restart case starts a new check at 30 s and immediately dispatches the old
watchdog. The candidate keeps the new registration and its wake lock until the new watchdog
expires at 60 s. In both baselines the stale watchdog stops the new check immediately. The extra
30 s of wake-lock time in this forced restart with no sensor data gives the fresh check its full
timeout and is the cost of preserving that check.

In a full configured Android build, run `atest FrameworksMockingServicesTests:com.android.server.AnyMotionDetectorTest`
and `atest FrameworksMockingServicesTests:com.android.server.DeviceIdleControllerTest`. The sparse
checkout has no Android build or device access, so these platform tests were not run here.
