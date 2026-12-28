# AOD follow-up frame replay

When the always-on display becomes visible from `DOZE` or `DOZE_AOD_PAUSED`,
`DozeUi` sends an immediate clock refresh and queues a second one for 500 ms
later. The second refresh holds a wake-lock reference while queued. The candidate
removes that callback and releases its reference when the display enters `DOZE`,
`DOZE_AOD_PAUSED`, `DOZE_SUSPEND_TRIGGERS`, or `FINISH`, or when the service is
destroyed. Release goes through the existing 100 ms grace period. The initial
visible refresh, the follow-up while visible, and the minute ticker keep their
original timing.

## Reproduce

Run from the candidate framework checkout with Python 3 and JDK 21.

```sh
python3 tools/battery-audit/aodrefresh/replay.py \
    --upstream "$UPSTREAM_FRAMEWORK" \
    --baseline "$PREVIOUS_FORK_FRAMEWORK" \
    --candidate "$CANDIDATE_FRAMEWORK" > results.tsv
```

The controls use upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the
previous fork `f8b030bf3e7a7be00897169fecee3bc3605e2255`. Both roots need
`packages/SystemUI/src/com/android/systemui/doze/DozeUi.java` at the stated
revision. The candidate root also supplies the existing `WakeLock.java` and
`DelayedWakeLock.java` files. The runner verifies the control `DozeUi` blob and
the shared wake-lock blobs. It compiles the complete `DozeUi` class of each root
with a deterministic Handler and alarm queue, the original wake-lock wrapper,
and the original delayed release. The host records calls to `dozeTimeTick` and
counts reference ownership intervals.

## Results

| Scenario | Refresh callbacks before → after | Nominal lock held before → after |
|---|---:|---:|
| AOD visible through the first minute tick | 3 → 3 | 700 → 700 ms |
| Transition to a hidden state after 150 ms | 2 → 1 | 600 → 250 ms |
| Reenter AOD during release grace, at 175 ms | 4 → 3 | 775 → 775 ms |
| Reenter AOD after release grace, at 300 ms | 4 → 3 | 900 → 850 ms |
| Destroy the service after 150 ms | 2 → 1 | 600 → 250 ms |

The two control runs matched. For rapid reentry at 175 ms, the old reference's
100 ms release grace overlaps the new reference. The time with any reference
held stays at 775 ms while summed reference time falls from 1,200 ms to 850 ms.
The reentry follow-up still occurs exactly 500 ms after the new immediate
refresh. Leaving visibility after a callback has run releases only once. The
replay also checks display pausing, a render exception and a rejected Handler
post. For the rejected post, the baseline's simulated reference remains held at
the end of the 1,000 ms observation; Android's underlying wake-lock timeout is
outside the replay.

The replay models time with a reference held for this feature. The production
wake lock is shared with other Doze parts, and this replay does not measure
display output, device suspend residency, or battery savings. `DozeUiTest` uses
a controlled Android Looper for the scheduled refresh and requires the platform
test environment.
