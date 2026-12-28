# Avoid sorting future alarms on delivery

`lazy_alarm_store.patch` optimizes `LazyAlarmStore.removePendingAlarms()` at AOSP `frameworks/base` revision `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The alarm service calls this method from its locked delivery path. [LazyAlarmStore.java](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/alarm/LazyAlarmStore.java#158) · [AlarmManagerService.java](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/alarm/AlarmManagerService.java#4097)

The store is sorted in decreasing trigger-time order. The delivery pass removes the due suffix, leaving future entries whose trigger times are strictly greater than `nowElapsed`. Every deferred alarm came from the due suffix, so its trigger time is at most `nowElapsed`. The future list therefore already precedes the deferred list in comparator order. Stable sorting the deferred list and appending it preserves the original whole-list stable sort's order, including equal-time ties. An empty deferred list requires neither an append nor a sort. The patch leaves the existing wakeup, deadline slop, standalone, and public `addAll()` logic in place.

## Reproduce

Run these commands from this directory with Python 3, Git, and JDK 21. Use a checkout of `frameworks/base` containing the pinned revision.

```sh
git -C /path/to/frameworks/base show \
  008444ab4b0b846a884dcbe6de97d8d5cd4e7451:apex/jobscheduler/service/java/com/android/server/alarm/LazyAlarmStore.java \
  > /tmp/LazyAlarmStore.java
python3 verify_alarm_store.py /tmp/LazyAlarmStore.java --verify-only
python3 verify_alarm_store.py /tmp/LazyAlarmStore.java > results.csv
```

The runner checks the source blob, applies the patch in a temporary directory, and compiles extracted methods and fields directly from both versions of the Java source. The harness supplies a minimal alarm data object and the pinned standalone flag. The patch passed `git apply --check`, targeted fixtures, and 36,000 randomized differential deliveries comparing the exact delivered order and remaining store order, including wakeup and standalone filtering, time ties, and deadlines at the slop boundary.

To verify a candidate source file directly against the pinned upstream source, pass `--candidate`. The targeted checks include a standalone wakeup singleton that stays pending 501 ms before its deadline and is delivered at 500 ms.

```sh
python3 verify_alarm_store.py /tmp/LazyAlarmStore.java --candidate /path/to/candidate/LazyAlarmStore.java --verify-only
```

## Results

The checked-in CSV reports median per-call thread CPU time across seven warmed samples on Linux x86-64 with OpenJDK 21. The synthetic workloads hold the configured number of future alarms and exercise three cases. The one-delivery case includes re-adding the consumed alarm during the timing window to keep queue size stable. The other cases keep their size without a re-add. The largest queues stress scaling with future entries. The source-level host harness isolates the store operation.

| Future alarms | Pattern | Baseline CPU | Patched CPU |
| ---: | --- | ---: | ---: |
| 16 | One delivered and re-added | 309 ns | 164 ns |
| 16 | Four deferred | 350 ns | 314 ns |
| 1,024 | One delivered and re-added | 2.49 µs | 0.08 µs |
| 1,024 | Four deferred | 2.71 µs | 0.14 µs |
| 8,192 | One delivered and re-added | 32.91 µs | 0.09 µs |

The absolute differences at small queue sizes are measured in tens to low hundreds of nanoseconds and are sensitive to JVM warmup and compilation. With many future alarms, removing the whole-list sort avoids scanning their already-sorted prefix. Android/ART integration, how often Pixel devices enter this path at each queue size, lock hold time, and battery impact require on-device measurement.
