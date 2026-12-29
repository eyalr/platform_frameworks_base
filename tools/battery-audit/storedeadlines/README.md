# Alarm store deadlines

LazyAlarmStore caches the general and wakeup deadlines separately. For the general
deadline, every window starts no later than its own end. The earliest end therefore
closes the first overlapping batch. An insertion can tighten this deadline directly.
A cancellation can change the minimum only when it removes a window ending there.

The wakeup scan uses zero both for an exact deadline and for the absence of a
deadline. Start times at zero can make tie order matter. The cache falls back to
the scan on ambiguous changes. Store statistics time actual scans. Cache hits
bypass the logger.

An alarm outside the current range can go directly to the appropriate end of the
list. Equal times still use the original binary search. A policy pass visits every
alarm and repositions a single changed entry without moving it past a tie. Multiple
changes or repeated references use the original stable sort. When the entire due
batch can go out together, reversing the pending list preserves dispatch order.

## Reproduce the host comparison

Use JDK 21 and Python 3.10 or later. Run from the candidate frameworks/base tree.
The other trees need only the alarm store and interface for these checks. Choose
an available logical CPU for taskset.

```bash
set -e
a=tools/battery-audit/storedeadlines
upstream=../aosp-base
prior=../published-base
python3 "$a/check.py" "$upstream" "$prior" . --seed 824603 --steps 60000
export JAVA_TOOL_OPTIONS="-XX:-UsePerfData -Xmx88m -XX:ActiveProcessorCount=2 -XX:+UseSerialGC -Xbatch -XX:-TieredCompilation"
taskset -c 7 python3 "$a/benchmark.py" "$upstream" "$prior" . --rotate --trials 12 --updates 16384 > /tmp/store-raw.csv
python3 "$a/summary.py" /tmp/store-raw.csv > /tmp/store-summary.csv
```

The checker compiles each complete store with host substitutes for Android
dependencies. It exercises both query orders, bulk operations, removal callbacks,
zero-time ties, saturation, standalone alarms, deferrals and the 500 ms boundary.
It compares 4,096 policy moves with a full stable sort and checks structural
mutation during the callback. For the Android test target use
`atest FrameworksMockingServicesTests:AlarmStoreTest` in a configured platform tree.

## Recorded comparison

| Version | frameworks/base revision |
| --- | --- |
| AOSP | `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` |
| Prior fork with cached deadlines | `25d17c2621c2f50665f80cf0eb018bc32146ff5e` |
| Candidate | `cc82336d21c804955ec40153192f9f0d24320b2b` |

[results.csv](results.csv) gives all 40 cases. Each timing JVM warms up for three
rounds and runs 12 paired trials. The six invocation orders are balanced. With
`--rotate`, each tree occupies each generated class name once across three JVMs.
All three checksums must match in every trial. Each CPU column is a median of
thread CPU nanoseconds per operation. The percentage columns are medians of
paired differences. Negative values indicate less CPU. Separate medians can give
a different ratio. The slower-than-prior column counts trials.

A read queries both deadlines. The scheduling cases insert an alarm before or
after the current range, query both deadlines, cancel the alarm and query again.
Churn delivers an ordinary alarm before a queue with sparse wakeups. Policy
cases cover a single edit near either end, delaying and releasing a group of
alarms, and an unchanged pass.

Trials cap operations at 16,384 and at 1,048,576 divided by queue size for reads
or 262,144 divided by queue size for updates. A separate pass counts direct
indexed list reads for up to 128 operations including cold queries. These counts
exclude library traversal, comparisons and iterator access. For counts specific
to deadline scans use the [service replay](../recurrence/README.md).

In this run, scheduling and cancelling an earlier alarm with one alarm already
queued took 28.0% less CPU than the prior fork. Single policy edits at 128 and
2,048 entries used 84.6% and 87.7% less CPU. Read-only timings varied in both
directions, with a maximum increase of 4.0%. Both deadline getters and the
bulk setup method have identical normalized host bytecode across the two forks.

The host checks exclude Android logging overhead, Binder, the alarm driver and
physical suspend. A device run is required for energy and physical wakeup data.
