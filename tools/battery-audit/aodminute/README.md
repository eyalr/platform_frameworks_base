# AOD minute tick replay

DozeUi calculates the next wall-clock minute with integer arithmetic on the
same minute grid as the framework's `TIME_TICK` broadcast. It retains the
one-shot `ELAPSED_REALTIME_WAKEUP` alarm, the visible and pulse state behavior,
and the main-thread host call for burn-in, UDFPS, and ambient indication.
The KeyguardUpdateMonitor time broadcast provides the separate clock-face
updates and carries system wall-clock and time-zone changes. The AOD entry
refresh still sends an immediate frame and the follow-up at 500 ms. The shared
wake lock still releases through its 100 ms grace period.

Each active interval owns a listener and a main-thread delivery runnable. Main
invalidates the listener when leaving visibility or destroying DozeUi. Alarm
delivery and cancellation use the existing background Looper. The listener
identity guards both an already-dispatched alarm and work queued on main. A
main-handler rejection releases the reference through the normal wake-lock
path. Rapid exit and return still need one replacement registration and one
cancellation.

## Reproduce

Run with Python 3 and JDK 21 from the candidate framework checkout.

```sh
python3 tools/battery-audit/aodminute/replay.py \
    --upstream "$UPSTREAM_FRAMEWORK" \
    --baseline "$PREVIOUS_FORK_FRAMEWORK" \
    --candidate "$CANDIDATE_FRAMEWORK" > results.tsv

python3 tools/battery-audit/aodminute/replay.py \
    --upstream "$UPSTREAM_FRAMEWORK" \
    --baseline "$PREVIOUS_FORK_FRAMEWORK" \
    --candidate "$CANDIDATE_FRAMEWORK" --benchmark > cpu.tsv
```

The controls are upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the
prior fork `fc47cfc969b471dbfbc4f59bccc283af7fca5047`. The behavior replay uses
`DozeUi.java`, `AlarmTimeout.java`, `WakeLock.java` and `DelayedWakeLock.java`
from their production SystemUI paths in each source root. It verifies the
control DozeUi blobs and the shared alarm and wake-lock blobs. The fixture
compiles the complete DozeUi and AlarmTimeout classes, runs the production
wake-lock wrapper and delayed-release methods, and drives model Handler queues
with elapsed and wall time. The delivered-alarm cases explicitly detach a
one-shot from the scheduler before invoking its callback, to represent
delivery already enqueued by AlarmManager.

## Behavior results

The two controls matched. Times are elapsed milliseconds within each fixture.
The replay checks the entire callback sequence including all 480 timestamps
for the visible eight-hour run. The long row reports the first and last times
for readability.

| Scenario | Host callbacks, prior → candidate | Alarm arms / cancels, prior → candidate | Nominal lock held, prior → candidate |
|---|---:|---:|---:|
| Eight hours with AOD visible | 480 → 480 | 481 / 0 → 481 / 0 | 48,000 → 48,000 ms |
| Eight hours after pausing | 0 → 0 | 1 / 1 → 1 / 1 | 0 → 0 ms |
| Reenter before background cancel | 3 → 3 | 3 / 1 → 3 / 1 | 700 → 700 ms |
| Dispatched alarm after hide | 1 → 0 | 1 / 0 → 1 / 0 | 100 → 0 ms |
| Old dispatched alarm after reentry | 4 → 3 | 4 / 1 → 3 / 1 | 700 → 700 ms |
| Five minutes after direct destroy | 5 → 0 | 6 / 0 → 1 / 1 | 500 → 0 ms |

Pulsing, bright pulsing, pulsing without UI, and auth UI pulsing each retain
the minute callback. Docked and pausing states retain live ticks. When the
minute boundary falls between the immediate frame and the delayed follow-up,
the fixture receives all three callbacks. The replay also covers late main
delivery after finish, a rejected main-handler post, a time-zone change while
armed, and forward and backward corrections to the wall clock.

The OpenJDK Calendar resolves the ambiguous local minute in the first
fall-back hour to the later offset. In that fixture, old rounding skips all
three observed minute boundaries. The candidate fires at elapsed 31, 91, and
151 seconds, matching the cadence in the spring-forward fixture, the second
fall-back hour, and the 45-minute-offset zone.

## Calculation cost

The benchmark extracts the wall-minute calculation from each DozeUi source.
It warms up five batches and reports the median of seven 100,000-iteration
batches in a contemporary zone. OpenJDK thread allocation counters recorded
560 bytes per prior calculation and zero bytes per candidate calculation.
The result file records host JVM timing and equal checksums. This isolates the
calculation from alarm registration, coroutine work, display, and radio costs.

The replay reports modeled lock ownership for DozeUi references. Android's
AlarmManager delivery lock and other shared Doze references are outside the
fixture. Device energy, suspend residency, and rendered frames require device
validation. The Android coverage is in the existing `DozeUiTest` platform
suite.
