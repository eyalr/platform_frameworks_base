# Alarm store deadlines

`LazyAlarmStore` caches the next delivery time and the next wakeup delivery time separately. An alarm starting after the end of the current batch cannot shorten it. Adding or removing such an alarm leaves the cached deadline valid. A wakeup result of zero may mean no wakeups were found, so a new wakeup must always invalidate that result. Ordinary deliveries can reuse the wakeup deadline.

The store still computes deadlines using the existing scan on a miss. The duration statistics count scans, including the time to compute the result. Cache hits return before timing starts. The cache adds two long fields per store and no per-alarm fields.

## Run the checks

Use Python 3 and JDK 21 on a Linux host. Run from a frameworks/base checkout with this directory. The input trees can be sparse as long as they include the alarm store and interface under `apex/jobscheduler/service/java/com/android/server/alarm`.

```bash
set -e
a=tools/battery-audit/storedeadlines
upstream=../aosp-base
prior=../previous-base
python3 "$a/check.py" "$upstream" "$prior" . --seed 824603 --steps 60000
export JAVA_TOOL_OPTIONS="-XX:-UsePerfData -Xmx96m -XX:ActiveProcessorCount=2 -Xbatch -XX:-TieredCompilation"
taskset -c 4 python3 "$a/benchmark.py" "$upstream" "$prior" . --trials 24 --updates 16384 > /tmp/store-raw.csv
python3 "$a/summary.py" /tmp/store-raw.csv > /tmp/store-summary.csv
```

Choose an available logical CPU for `taskset`. The checker compiles the full store and interface from each tree with host substitutes for Android dependencies. It checks both query orders, repeated reads, insertion, bulk addition, cancellation, partial removal callbacks, policy edits, deferred alarms, standalone delivery and the 500 ms slop boundary. It also exercises zero-time ties and maximum deadlines. Use `atest FrameworksMockingServicesTests:AlarmStoreTest` in a configured Android tree to exercise the platform tests.

## Recorded host comparison

| Version | frameworks/base revision |
| --- | --- |
| AOSP | `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` |
| Prior fork | `23ca7478ef5c91891fc3e093ff2a2fe10c3bae39` |
| Cached deadlines | `12bd36ee8ef97026d9ebe6b4261c969085d29ad5` |

[results.csv](results.csv) contains selected columns from the 36-scenario summary. The captured run used three warm-up rounds and 24 paired trials, rotating all six version orders in one JVM. It checked equal checksums for the three stores. Each row shows the median thread CPU time per operation in nanoseconds and the median of the paired percentage changes. Negative percentages mean lower CPU. The separate medians need not have the same ratio as the paired median. The slower-than-prior column counts trials.

Each read queries the wakeup deadline followed by the general deadline. The read-only cases vary the presence, density and overlap of wakeups. The scheduling cases insert a near or far alarm, query the deadlines, cancel it and query them again. Churn inserts and delivers an ordinary alarm before a queue with sparse wakeups, querying both deadlines after each mutation. Policy cases include a no-op and changes to the end or start of a window.

The operation count is capped at 16,384 and at 1,048,576 divided by queue size for reads or 262,144 divided by queue size for updates. A separate instrumented pass counts indexed accesses to the alarm list per operation, including the initial cold query after setup. It caps the count at 128 operations and excludes comparator and iterator access.

With 512 ordinary alarms, repeated deadline reads took 98.4% less CPU than the prior fork. Inserting and delivering ordinary alarms with sparse wakeups took 69.4% less CPU at 128 entries and 70.5% less at 2,048. The largest increases against the prior fork were 4.9% for near insertion and cancellation with one existing alarm and 4.7% for changing policies at 128 entries.

The benchmark excludes Android logging overhead, Binder, the kernel alarm driver and physical suspend. It measures host CPU and store work. Physical wakeups and battery consumption require separate device measurements.
