# SyncManager duplicate-key decode filter

This intermediate version tests the provider and account-name prefix. In the [independent three-fork repeat](c2-repeat.txt), the 16-job distinct-account dispatch with one bound adapter and no periodic work used 32.5 µs and 62,712 host bytes, versus 55.5 µs and 166,640 bytes on AOSP. With a common account name across profiles, the same case rose from 54.6 to 66.4 µs and 168,280 to 185,248 bytes. Reproduce with the command below prefixed by `env JAVA_TOOL_OPTIONS="-Xbatch -XX:-TieredCompilation -XX:CompileThreshold=1000" taskset -c 2`.

[combined-after-reconnect.patch](combined-after-reconnect.patch) applies after [sync4](../sync4/0001-sync-preserve-bound-adapters.patch). It includes the sync5 periodic decode and duplicate-scan improvements, the sync6 key filter, and both Android test files. [0003-sync-filter-impossible-duplicate-keys.patch](0003-sync-filter-impossible-duplicate-keys.patch) is the incremental form after [sync5](../sync5/0002-sync-skip-unused-pending-work.patch). Both routes were applied to the pinned tree and produced byte-identical blobs across the four edited files.

Duplicate lookups still compare full keys. Before allocating a reconstructed operation, the parser checks that the requested key begins with the candidate record's literal provider and account name, including the exact surrounding delimiters used by the formatter. It compares in place with `startsWith`. Field punctuation does not alter the rule. If the two raw fields can be divided in multiple ways that yield the same legacy key, a valid comparison still reaches full equality. A null provider uses the same literal representation as the old formatter. The check runs after the original payload reads and account validation. Foreign records still invoke the existing namespace diagnostic. Other pending-job consumers do not request a prefix filter.

## Verification

```sh
python3 run_host.py \
  /path/to/base/services/core/java/com/android/server/content \
  /path/to/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java \
  ../sync4/0001-sync-preserve-bound-adapters.patch \
  ../sync5/0002-sync-skip-unused-pending-work.patch --forks 3
```

The host extracts the actual Android parser, formatter, duplicate and reconnect paths, and scheduler namespace enumeration. Its bundle, job, binding, and service fixtures substitute Android runtime services. AOSP, two sync4 controls, sync5, and sync6 use the same records and fixture APIs. The candidate formatter is shared by the host construction fixture, with the extracted prior formatter tested against it for the adversarial keys. The host measures three CPU-6-pinned OpenJDK 21 JVMs with rotated order reversed on alternating forks, four warm-up batches and seven timed batches per case.

The matrix uses 16 queued jobs, zero, one, or four bound adapters, and zero, four, or 32 periodic jobs. In the distinct-account layout, queued jobs share the provider but have different account names. In the same-account/provider layout, every record passes the prefix check and full keys can still differ by user and extras. Each timed dispatch verifies the expected repost count and equal completed queued scheduling work. An untimed assertion verifies exact scheduled job IDs. The replay dispatches posts before asynchronous stops.

The host and native test cases cover account-name length, mismatched providers, embedded delimiters and intentional aliases, null provider representation, and the existing duplicate, mixed-flag, malformed-record, and expired-job fixtures. The Android tests were reviewed against the pinned source. No Android build, ART run, or device energy measurement was available.

## Results

Median-of-fork-medians comparisons and [raw results](results.txt) follow.

| Case, 16 queued | AOSP | Sync4 A / B | Sync5 | Sync6 |
| --- | ---: | ---: | ---: | ---: |
| ordinary schedule, distinct, 1 bound, 0 periodic | 9.63 µs / 19,472 B | 14.19 µs / 19,472 B<br>12.69 µs / 19,472 B | 10.16 µs / 19,440 B | 5.99 µs / 4,888 B |
| ordinary schedule, same, 1 bound, 0 periodic | 5.27 µs / 19,432 B | 5.77 µs / 19,432 B<br>5.79 µs / 19,432 B | 5.74 µs / 19,432 B | 5.83 µs / 19,048 B |
| ordinary schedule, distinct, 1 bound, 32 periodic | 21.32 µs / 53,376 B | 22.31 µs / 53,376 B<br>24.21 µs / 53,376 B | 11.83 µs / 25,552 B | 14.75 µs / 11,400 B |
| reconnect and dispatch, distinct, 1 bound, 0 periodic | 51.08 µs / 166,704 B | 56.23 µs / 183,160 B<br>58.39 µs / 183,160 B | 58.81 µs / 183,160 B | 29.52 µs / 62,368 B |
| reconnect and dispatch, same, 1 bound, 0 periodic | 49.84 µs / 168,280 B | 53.35 µs / 184,864 B<br>55.06 µs / 184,864 B | 56.09 µs / 184,864 B | 57.25 µs / 181,576 B |
| reconnect and dispatch, same, 4 bound, 0 periodic | 50.86 µs / 171,800 B | 68.88 µs / 239,072 B<br>72.32 µs / 239,072 B | 76.53 µs / 239,072 B | 73.35 µs / 234,560 B |
| reconnect and dispatch, distinct, 1 bound, 32 periodic | 216.33 µs / 743,144 B | 222.27 µs / 759,816 B<br>232.52 µs / 759,816 B | 137.22 µs / 289,800 B | 95.23 µs / 155,696 B |

The filter gives the largest allocation reduction when accounts differ. In the same-account/provider control it cannot eliminate those records, and the retained-job cost remains visible against AOSP. The CPU findings are mixed, including a slower periodic-heavy ordinary cell. More control measurements are appropriate before broadly promoting the filter.
