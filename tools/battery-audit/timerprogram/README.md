# AlarmManager timer programming CPU benchmark

Run from the framework tree with Python 3, a Linux C++ compiler, and Java 17 or newer.
The inputs are three framework source trees or source snapshots.

```bash
python3 tools/battery-audit/timerprogram/benchmark.py \
  ../timer-checks/upstream ../timer-checks/prior . \
  --updates 262144 --trials 15 > timerprogram.csv
```

Each row reports four timer programming counters and the benchmark thread's total,
user, and system CPU time in nanoseconds. Divide by `updates` to get CPU time per
logical scheduling update. Compare versions within a trial and workload before
taking the median across trials. JVM warmup, fixture creation, I/O, and timer
creation and teardown are outside the timed loop. Total CPU comes from
`CLOCK_THREAD_CPUTIME_ID`. User and system CPU come from separate
`getrusage(RUSAGE_THREAD)` samples for diagnosis, with microsecond precision.

The benchmark extracts `rescheduleKernelAlarmsLocked`, its helpers, and the
Java-to-native setters from each source snapshot. A JNI bridge calls the extracted
C++ `AlarmImpl::set` and `AlarmImpl::disarm` methods on Linux. Every trial runs a
real timerfd backend and a control that returns success at the native boundary
without a syscall. The control still counts the operations the Java path requests.
The benchmark rotates versions and backends within each paired trial and checks
that each version's counts match between backends and across trials.

| Scenario | Alarm state after each synthetic update |
| --- | --- |
| Empty | No deadlines, including the initial state |
| Steady front | Changes behind one steady wakeup and one steady non-wakeup deadline |
| Mixed replacements | Both deadlines change, at different rates |
| Deferred burst | An earlier deferred deadline covers several groups of updates alongside a store alarm |
| Deferred drain | An isolated deferred deadline is repeatedly installed and the screen-on drain clears the queue |
| Cancel last | A wakeup and non-wakeup deadline are alternately installed and removed, with the same deadlines on rearm |
| Cancel and rearm at a different time | The wakeup deadline stays fixed and the non-wakeup deadline changes on rearm |
| Periodic | Two staggered deadlines change after different numbers of updates |
| Moving front | Both deadlines change at every update |

The store supplies precomputed synthetic deadline summaries. This isolates the
timer programming path from store traversal, policy updates, app callbacks,
locking, and recurrence bookkeeping. All deadlines in the timed loop stay in the
future. Both types use `CLOCK_BOOTTIME` to run unprivileged. These are host
timerfd CPU costs. Device battery savings, suspend behavior, and the cost of
`CLOCK_BOOTTIME_ALARM` wakeups require on-device measurement. The empty and
JNI-only controls help distinguish the cost of the loop and Java/native calls
from the work inside `timerfd_settime`. The cancel-last workload deliberately
shows both the cost of a disarm and when an ordinary native timer can be reused.
The deferred drain uses the scheduling call from each version's screen-on handler
when that version has one.
