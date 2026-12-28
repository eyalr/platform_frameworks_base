# Accelerometer sensing across suspend

An ordinary complete accelerometer check registers at elapsed 0 and 7,520 ms, collects 63 samples
per window, and makes its decision at 10,040 ms when delivery is on time. During an eligible gap
the detector schedules one exact elapsed-realtime wakeup alarm before releasing its partial wake
lock. It reacquires the lock before the next sensor registration. The controller requires a
screen-off, unplugged check with its trigger motion listener active, at least six seconds of suspend
observed during the preceding idle-pending interval, and the wakeup deep-alarm policy. The observed
suspend requirement covers the five-second measurement gap with one second of margin.

## Replay

Use Python 3.10 or newer and a JDK from the frameworks/base checkout. Supply checkouts or extracted
source trees for upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the battery branch at
`70cd20de` before this change.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tools/battery-audit/motiongap/replay.py /path/to/upstream /path/to/prior .
```

The replay compiles each full detector against small Android API fakes. Elapsed time continues
through synthetic sleep. Handler deadlines use uptime and pause during sleep. The alarm fixture
requires `ELAPSED_REALTIME_WAKEUP`, an absolute elapsed deadline 5,000 ms after the window ended,
the production Handler, and an unregistered accelerometer. A fake sensor refuses registration,
unregistration, or sample delivery without the detector's partial wake lock. The controller
checks verify constructor wiring, the sensing call, and detector cancellation on reset and entry
to deep idle. The eligibility fixture extracts the controller's actual fields, helper methods and
state-transition statements and checks 192 combinations. It tests zero and 15,000 ms idle-pending
delays, 0, 1,000, 5,000, 5,999, 6,000 and 6,001 ms of prior suspend, both deep-alarm policies, and all
eight screen, charging, and motion-listener states. It also checks reset and consumption of the snapshot.
An injected 6,200 ms awake scheduling delay between clock reads, at entry to idle pending or at
the later sensing decision, cannot count toward the suspend threshold.

[results.csv](results.csv) lists elapsed timestamps in milliseconds. A pipe separates multiple
timestamps and intervals. `alarm_deliveries` counts exact alarm dispatches including dispatch
while the CPU is already awake. `resumes` counts modeled resumes caused by an alarm. An explicit
stop during suspend represents a separate external wakeup. Active intervals outside a pending
gap run both clocks. The fixture measures elapsed lock ownership and models suspend opportunities.
Physical suspend, wakeup costs, current, and scenario frequency require device measurements.

| Scenario | Upstream / previous lock (ms) | Candidate lock (ms) | Candidate alarm deliveries / alarm resumes | Candidate result |
| --- | ---: | ---: | ---: | --- |
| Stationary, complete | 10,040 / 10,040 | 5,040 | 1 / 1 | Stationary at 10,040 ms |
| Rotated or noisy, complete | 10,040 / 10,040 | 5,040 | 1 / 1 | Moved at 10,040 ms |
| Eligible and already awake throughout | 10,040 / 10,040 | 5,040 | 1 / 0 | Stationary at 10,040 ms |
| Suspend disallowed | 10,040 / 10,040 | 10,040 | 0 / 0 | Stationary at 10,040 ms |
| Stop at 4,000 ms during gap | 4,000 / 4,000 | 2,520 | 0 / 0 | — |
| Partial windows | 11,000 / 11,000 | 11,000 | 0 / 0 | Stationary at 11,000 ms |
| No data | 30,000 / 30,000 | 30,000 | 0 / 0 | — |
| Complete first window, no further data | 30,000 / 30,000 | 25,000 | 1 / 1 | — |
| First registration fails | 30,000 / 0 | 0 | 0 / 0 | — |
| Second registration fails | 30,000 / 7,520 | 2,520 | 1 / 1 | — |

A fixed seed generates 256 pairs of complete windows. Every snapshot agrees on all 256 decisions,
their elapsed times, the sensing intervals, and the sample timestamps. The named angle and
energy tests bracket their thresholds independently. An injected 80 ms delivery delay shifts the
stationary decision to 10,120 ms and preserves the sample count and lock time.

A failed alarm arm exercises cancellation and the original Handler restart. A delivery at
28,000 ms gives the restarted sensor a bounded window ending at the 30,000 ms watchdog.
A delivery after 30,000 ms skips registration. If the alarm stays undelivered while the device
is awake, the uptime watchdog stops the check and cancels the pending alarm. An alarm from a
stopped check has no effect on a fresh pending gap, including when the old callback was already
dequeued. A stopped sensor listener's callbacks have no effect on a fresh measurement.

The existing [stationary replay](../stationary/README.md) exercises the five-argument
constructor and preserves its lock-duration and race-case results byte for byte. The
[idle observer replay](../idlealarms/README.md) covers the controller's stationary observers.

In a full platform build, run
`atest FrameworksMockingServicesTests:com.android.server.AnyMotionDetectorTest` and
`atest FrameworksMockingServicesTests:com.android.server.DeviceIdleControllerTest`.

## Checking the tradeoff on a phone

Use the [paired measurement protocol](../energy/README.md) on the same hardware and allow
idle entry to happen naturally. Forcing idle can bypass sensing or leave no suspend history.
Record completed checks and their decisions, time to enter Doze, actual suspend intervals,
and the [any_motion_resume delivery count](../energy/frameworkalarms/README.md).
Check a stationary phone and repeat with movement during the gap. Verify that motion still
aborts idle entry and that canceled checks do not restart.

The extra alarm can wake the CPU and can bring forward pending non-wakeup alarms. Traffic
can cause additional resumes while the detector has released its lock. Compare whole-window
energy, deferred work and radio activity, including the tail after sensing, before drawing
conclusions about battery life. A shorter lock can save no energy on a busy phone.
