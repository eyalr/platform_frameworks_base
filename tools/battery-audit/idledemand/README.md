# JobScheduler idleness alarm replay

Run with Python 3 and a JDK 17 or newer. Pass the roots of three frameworks/base snapshots.

```sh
python3 tools/battery-audit/idledemand/replay.py /path/to/upstream /path/to/prior /path/to/candidate
```

The replay compiles each snapshot's `IdleController`, `DeviceIdlenessTracker` and idle interfaces.
It uses the snapshot's flexibility configuration and constraint history methods unchanged inside a
dependency shell. The alarm backend models one alarm per listener, delivery at either edge of the requested window
during simulated suspend, and elapsed time independent of suspend. The real alarm service can
batch within a scheduling window. Each output row contains the version, scenario, number of screen-off
intervals and number of wake-capable alarm deliveries during simulated suspend.

| Device replay scenario | AOSP 008444ab4b0b | Prior 080151fb57a0 | Candidate |
| --- | ---: | ---: | ---: |
| No explicit idle job, flexibility disabled | 100 / 100 | 100 / 100 | 0 / 100 |
| Explicit idle job | 100 / 100 | 100 / 100 | 100 / 100 |
| Flexibility enabled, no explicit idle job | 100 / 100 | 100 / 100 | 100 / 100 |

The replay also checks late jobs, restricted job additions and removals, flexibility policy changes,
flexible constraint history before connectivity changes and policy enablement, stable power,
projection, dock state, dreaming transitions and unplugging during a coalesced stable-power alarm.
Standalone tracker integration tests cover
alarm-type changes, deadline/window preservation, stale callback handling and deferred timestamps.

A non-wakeup alarm delivered within its original window records the actual delivery time.
After the original window has elapsed, a deferred transition is recorded at the window end before a
later conflicting state change. This preserves a pending alarm's ability to move to a longer
threshold when stable power drops during the window. Demand arriving during the window promotes the
remaining portion to a wakeup alarm. The log notification is emitted when the process observes the
transition. The replay exercises modeled alarms and job constraints. Device suspend counts, wake
overlap, elapsed handler delays and energy are outside the host replay.
