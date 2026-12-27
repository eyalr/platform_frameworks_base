# Compact notification ranking keys

`RankingHelper.sort()` builds a global string key per notification after it determines individual ranks and group proxies. This patch stores fixed fields in a long and retains a reference to the app's immutable sort key when present. The ranking sort no longer constructs a composite string per record. The diagnostics getter renders the exact legacy string on demand. [Pinned ranking implementation](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/notification/RankingHelper.java#L112-L179)

The packed order preserves the low 16 bits of criticality and both ranks, the summary ordering, and the distinction between empty, nonempty, and null app keys. When one app key prefixes another, the comparator checks the shorter key's virtual rank suffix against the longer key and its suffix. That suffix comparison checks at most 11 character positions and allocates no strings. Comparisons with an arbitrary key passed to `setGlobalSortKey(String)` use the original string semantics. Each ranking captures its fields when the key is assigned. The optimization adds one long to each notification record. [Pinned comparator](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/notification/GlobalSortKeyComparator.java#L23-L40)

## Verify

Apply `0005-notification-ranking-compact-sort-key.patch` at the frameworks/base root. The verifier checks the original and patched blobs and runs `git apply --check` against commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`.

Use Python 3, Git, JDK 21, and a directory containing the pinned `RankingHelper.java`, `NotificationRecord.java`, `GlobalSortKeyComparator.java`, and `GlobalSortKeyComparatorTest.java`.

```sh
python3 verify_ranking.py /path/to/pinned-sources
python3 verify_ranking.py /path/to/pinned-sources --benchmark --forks 3
```

The host differential compiles the original and patched sort, lookup, comparator, and record key methods. It covers exact diagnostics, summary and group proxies, negative and wrapped values, empty and missing keys, prefixes and Unicode, arbitrary explicit keys, binary search, and mutation followed by reranking. A 65,560-record case forces individual and proxy ranks past `0xffff`. An Android-side regression verifies the exact key string, wrapped rank fields, a prefix case, explicit keys and a missing key. Run `atest GlobalSortKeyComparatorTest RankingHelperTest` in the Android build environment.

## Host measurements

The harness runs actual sort and comparison methods with a stand-in preliminary comparator and Java `HashMap` in place of Android `ArrayMap`. It measures current-thread CPU and allocated bytes per sort. Each process warms both implementations, alternates measurement order, and reports the median of five samples. The steady-state workload changes one notification's preliminary priority before sorting the existing list. The reshuffle workload starts each sort from the same unsorted list. The share of nonempty app keys is a seeded input probability. The allocation totals include temporary list and map work and exclude the one-time `NotificationRecord` size increase.

Across the 18 workloads, the median of three independent JVM results reduced CPU time by 32–69% and allocation by 92–97%. Raw process results are in `benchmark.txt`.

| Workload | Records | Nonempty app keys | CPU µs/sort, stock → patch | Bytes/sort, stock → patch |
| --- | ---: | ---: | ---: | ---: |
| reshuffle | 16 | 0% | 4.46 → 2.28 | 3,360 → 160 |
| reshuffle | 16 | 20% | 4.36 → 2.23 | 3,472 → 160 |
| reshuffle | 16 | 100% | 4.98 → 1.88 | 5,256 → 160 |
| reshuffle | 64 | 0% | 19.30 → 11.54 | 13,984 → 1,184 |
| reshuffle | 64 | 20% | 19.41 → 10.98 | 15,088 → 1,184 |
| reshuffle | 64 | 100% | 20.89 → 11.68 | 20,608 → 1,184 |
| reshuffle | 256 | 0% | 140.57 → 68.04 | 55,200 → 4,000 |
| reshuffle | 256 | 20% | 118.16 → 57.89 | 60,360 → 4,000 |
| reshuffle | 256 | 100% | 132.29 → 63.01 | 86,576 → 4,000 |
| one-change | 16 | 0% | 3.88 → 1.60 | 3,360 → 160 |
| one-change | 16 | 20% | 4.07 → 1.57 | 3,472 → 160 |
| one-change | 16 | 100% | 6.18 → 1.91 | 5,256 → 160 |
| one-change | 64 | 0% | 25.36 → 14.49 | 13,984 → 1,184 |
| one-change | 64 | 20% | 31.68 → 14.30 | 15,088 → 1,184 |
| one-change | 64 | 100% | 31.30 → 21.18 | 20,608 → 1,184 |
| one-change | 256 | 0% | 112.67 → 69.51 | 55,200 → 4,000 |
| one-change | 256 | 20% | 144.15 → 70.06 | 60,360 → 4,000 |
| one-change | 256 | 100% | 185.06 → 89.28 | 86,576 → 4,000 |

### Repeat with CPU affinity

In a [second three-process run](benchmark-affinity.txt) restricted to one logical CPU, CPU time fell 38–56% across the 18 workloads. The 64-record, 20% nonempty, one-change workload took 21.95 µs before and 10.92 µs after the patch. The allocation counts were again 15,088 and 1,184 bytes. Absolute timings vary substantially across runs. The direction of improvement agreed in every workload. To repeat on Linux, prefix the benchmark command above with `taskset -c 3`, substituting an available logical CPU.

The regression tests and measurements were run on x86-64 OpenJDK 21. Android builds, ART performance, and Pixel energy remain unverified.
