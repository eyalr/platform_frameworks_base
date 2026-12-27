# SyncManager pending-job decode and duplicate sweep

[0002-sync-skip-unused-pending-work.patch](0002-sync-skip-unused-pending-work.patch) applies after [0001-sync-preserve-bound-adapters.patch](../sync4/0001-sync-preserve-bound-adapters.patch) on frameworks/base `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. It contains the source changes and Android regression tests.

- The reschedule sweep and duplicate check already ignore periodic operations. For those two callers, an entry whose JobInfo and serialized SyncManager record both say periodic still goes through payload reads and account validation. It then skips allocating an unused SyncOperation, its defensive extras copy, and its key. One-shot jobs and all other callers use the existing parser entry point.
- The second duplicate scan runs if the first found a matching eligible key. The matching predicate and pending snapshot are the same in both passes. With any matches, the existing order, runtime tie-break, exemption propagation, and multi-duplicate diagnostic still apply.
- A JobInfo whose periodic flag disagrees with its serialized record still follows the serialized rules. Markerless records retain the existing diagnostic. Malformed top-level and nested account records retain the parser's validation and exceptions. The periodic branch reads the same scalar getters as the original path, with no change to handling of pending, periodic, or running jobs.

## Verification

The runner applies both patches to pinned inputs and extracts the actual decoder, key formatter, pending-job query, reconnect, reschedule, and schedule methods. Host fixtures supply persisted bundle containers, job construction, backoff storage, handler delivery, and Android services. They do not measure Binder, on-device execution cost, radio, bytes transferred, or battery.

```sh
python3 run_host.py \
  /path/to/base/services/core/java/com/android/server/content \
  /path/to/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java \
  ../sync4/0001-sync-preserve-bound-adapters.patch --forks 5
```

Host assertions cover zero duplicates, earlier and tied runtimes, exemptions in both directions, multiple matches and cancel order, both native/serialized flag disagreements, a missing SyncManager marker, missing account fields, malformed nested account bundles, reconnect replay, restored work, cancellation, and network loss. Each timed reconnect checks the expected number of handler reposts and the same queued schedule count. Each cell also compares the exact scheduled IDs outside the timed loop. The replay dispatches reposts before asynchronous stop delivery, so each extra stock repost for a still-active adapter takes the actual duplicate-active path and is dropped. This models one allowed ordering while keeping completed queued work equal. The Android tests cover serialized one-shot behavior when JobInfo is periodic, exemption inheritance on replacement, and filtered parsing with an invalid account or marker. The Android tests require a platform build and were not run here.

## Measurements

This is the intermediate optimization for periodic jobs and duplicate scans. The [next comparison](../sync6/README.md) includes the cost of filtering by account and a control with matching account names.

Five CPU-6-pinned OpenJDK 21 JVMs ran 2 or 16 queued jobs, 0/1/4 bound adapters, and 0/4/32 periodic jobs. Each cell used unmodified AOSP, separately compiled sync4 A/A classes, and sync5. Every variant receives the same parsed-record fixture. It ran four warm-up batches and seven timed batches, reversing invocation order on alternating forks and rotating the first variant across batches. Each datapoint includes resetting fixture state. The table reports medians of fork medians.

| Scenario with 16 queued jobs | AOSP CPU / bytes | Sync4 A/B CPU / bytes | Sync5 CPU / bytes |
| --- | ---: | ---: | ---: |
| Ordinary, 0 bound, 0 periodic | 6.43 µs / 18,240 B | 6.68 µs / 18,216 B<br>7.20 µs / 18,216 B | 8.36 µs / 18,240 B |
| Ordinary, 1 bound, 0 periodic | 6.65 µs / 19,296 B | 6.29 µs / 19,272 B<br>5.73 µs / 19,272 B | 6.16 µs / 19,296 B |
| Ordinary, 4 bound, 4 periodic | 11.53 µs / 26,776 B | 9.66 µs / 26,752 B<br>10.88 µs / 26,752 B | 10.24 µs / 23,320 B |
| Ordinary, 1 bound, 32 periodic | 16.43 µs / 53,200 B | 16.24 µs / 53,176 B<br>15.79 µs / 53,176 B | 10.67 µs / 25,552 B |
| Reconnect + dispatch, 1 bound, 0 periodic | 55.06 µs / 166,896 B | 62.70 µs / 182,712 B<br>58.90 µs / 182,712 B | 59.29 µs / 183,096 B |
| Reconnect + dispatch, 4 bound, 0 periodic | 68.66 µs / 170,392 B | 86.84 µs / 237,152 B<br>80.41 µs / 237,152 B | 82.98 µs / 237,152 B |
| Reconnect + dispatch, 1 bound, 32 periodic | 240.27 µs / 743,400 B | 249.88 µs / 759,816 B<br>234.83 µs / 759,816 B | 134.84 µs / 289,800 B |

The retained adapters stay visible to each queued job's duplicate scan. In the no-periodic dispatch fixture with 16 queued jobs, stock removes those records before the scans. Sync5 therefore parses 16 extra records with one bound adapter and 64 more with four. Allocated bytes rose by 16,200 and 66,760 respectively. These host totals include the cost of preserving bound jobs in this replay. Skipping unused periodic decodes more than offset it in the 32-periodic example. The [raw results](results.txt) include all first-to-last sample ranges and medians.

The no-bound, no-periodic ordinary case had a higher Sync5 CPU median than either control, with allocation equal to AOSP. Plain cases do not support a uniform CPU improvement claim. The fixture does not establish an ART regression or measure the adapter restarts avoided by retaining an in-flight job.

In a [three-fork repeat](sync5-c2.txt) with non-tiered C2, 16 queued jobs and one bound adapter, full dispatch with zero periodic jobs cost 56.97 µs on AOSP and 61.99 µs with this patch. With 32 periodic jobs it cost 261.82 µs on AOSP and 139.87 µs here. To reproduce it, use the same command with `--forks 3` and the prefix `env JAVA_TOOL_OPTIONS="-Xbatch -XX:-TieredCompilation -XX:CompileThreshold=1000" taskset -c 2`.
