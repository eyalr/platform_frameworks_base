# Repeating alarm replay

Run from the checkout containing this directory. Pass the upstream AOSP tree,
the prior timer-programming tree, and the candidate tree in that order. The
replay uses Python 3 and JDK 17 or later.

```sh
python3 tools/battery-audit/recurrence/replay.py /path/to/upstream /path/to/prior .
```

The replay compiles the alarm-thread evaluation block, the fallback ALARM_EVENT
case, and the service’s trigger, removal, insertion, replacement,
blocked-release, screen-state, dispatch, and timer-programming methods from each
tree. It also compiles the relevant LazyAlarmStore methods and recurrence window
arithmetic. Install and cancel calls go directly to the locked service methods.
Logical one-shot timers model absolute elapsed-time deadlines and an expired
timer becomes unarmed before the evaluation. The harness can fail one
programming attempt. Alarm policy, Binder, metrics, delivery tracking, and the
native timer driver are represented by host substitutes.

The independent assertions cover recipient, dispatch time, and repeat count at
the dispatch boundary. They also check selected deadlines, pending queues, and
per-UID alarm accounting. The staggered screen-off case runs two genuine due
events and checks that an earlier occurrence with the same PendingIntent is
replaced while an unrelated deferred entry is retained. A separate case
exercises a previously deferred repeat becoming background-restricted before
release. The handler path does not send an alarm-count extra and the trace uses
`-1` in that case. Burst recipient comparisons permit either order for tied
alarms. The failure case requires an immediate retry. Two timer checks cover a
wakeup becoming the first deadline and the last deferred occurrence being
replaced. All times in the trace are elapsed milliseconds from scenario setup.

Counters include setup activity. Timer sets count attempts, including any
failure. Reschedules count entries to the timer recomputation method. Store
queries count calls to the next-deadline or due-by queries. Match visits count
PendingIntent checks in replacement and cancellation. Removal clock reads count
only wall-clock and elapsed-realtime reads made directly by removal methods.
Timer and handler counts are host-side decisions.

For a Linux host CPU comparison, add `--cpu N --samples 5` with an available,
otherwise idle logical CPU. Each timing sample runs in a fresh pinned JVM,
rotating the order of the three versions. The replay times 8,192 due-event
passes per workload after 16,384 warm-up passes with the current-thread CPU
clock. Alarm setup is outside the timed sections. The timing JVM disables
operation counters and delivery trace collection. The control uses one-shots.
The repeat workloads use one or sixteen concurrent repeating operations, with an
extra case retaining 48 far-future alarms in the store. The deferred cases bring
the screen back on after every second event, so the later occurrence replaces
the earlier deferred one. The second CSV section contains the raw CPU samples.
These timings describe the extracted host Java path. Device scheduler,
system-server runtime, suspend behavior, and energy use require separate
measurements.

## Randomized comparison

Run the following command with the same three trees. This check also needs
Python 3.10 or later.

```sh
python3 tools/battery-audit/recurrence/random_replay.py /path/to/upstream /path/to/prior . --trials 60000
```

The generator starts two to twelve operations and simulates 15 minutes of timer
events, screen changes, restrictions, unblocking, cancellations and
replacements. A timer rearmed for an elapsed time gets a new turn at least one
millisecond later. Each user action checks the per-UID counts against the actual
store, background queue and deferred queue. The test compares the ordered
delivery records including repeat counts, the remaining queue entries after
screen-on, and the ordered wakeup and non-wakeup expiry times against the prior
fork. Output includes a count of differing seeds for upstream. The prior fork
includes earlier changes to canceled timers that affect when alarms can run.

The inputs for this comparison are AOSP
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and prior fork
`c0ae2f6dea8c864bd75f17ab9cf48618aa34a488`.

## Recorded results

For [60,000 schedules](random.csv), the number of timer scheduling passes fell
from 3,208,195 on the prior fork to 2,273,805. Non-wakeup timer set attempts
fell from 920,263 to 698,929. Both versions issued 467,796 wakeup timer sets.
All 1,641,860 deliveries matched the prior fork in recipient, order, count and
time. The expiry sequences and remaining queue records matched as well.

The [focused fixtures](recurrence.csv) include staggered repeats, which
required ten non-wakeup sets on upstream, six on the prior fork and three
with batching. The 16-wakeup case keeps the previous scheduling order.
These counts describe the host simulation. A timer set is a programming
operation and does not count as a device wakeup.

## Deadline scan counts

Add `--scan-report /tmp/deadline-scans.csv` to the randomized comparison to
record the number of full getter evaluations and indexed list reads inside each
deadline scan. Hit paths return before the counters. The counter instrumentation
is confined to the behavioral replay and is absent from CPU timings.

With `25d17c2621c2f50665f80cf0eb018bc32146ff5e` as the prior tree and
`cc82336d21c804955ec40153192f9f0d24320b2b` as the candidate, the same 60,000
schedules produced these totals.

| Metric | Prior | Candidate |
| --- | ---: | ---: |
| Wakeup deadline scans | 837,133 | 528,722 |
| General deadline scans | 1,534,759 | 572,932 |
| Entries examined in wakeup scans | 3,421,957 | 2,368,794 |
| Entries examined in general scans | 5,744,852 | 2,040,484 |

The delivery and queue records and both timer expiry sequences matched. There
were 301,758 simulated wakeup expirations and 452,330 non-wakeup expirations
on both versions. The lower scan count measures framework work.
