# SyncManager duplicate filtering with a pre-sized key builder

The [production change and Android tests](https://github.com/eyalr/platform_frameworks_base/commit/9b24bf9cdc47b92dfc182eeb781823813c6a1921) are on the performance branch. To compare transfer behavior with and without retaining an active adapter, see the [reconnect study](../sync4/README.md). All figures here cover host CPU and allocation in the scheduler fixture. No real adapter bytes or radio activations were measured.

## Results across 11 JVM runs

Each case below has 16 queued jobs, one live adapter and no periodic jobs. During reconnect the harness completes every queued scheduling request, checks the scheduled IDs and models the repost arriving before STOP. Android can also deliver STOP first. Keeping a running job in the namespace makes it visible in the subsequent duplicate scans. The account and profile checks aim to avoid paying to reconstruct unrelated operations in each scan.

| Workload | CPU vs AOSP | Allocated bytes vs AOSP | CPU vs reconnect fix alone | Runs with lower CPU vs AOSP |
| --- | ---: | ---: | ---: | ---: |
| Ordinary schedule, same account and profile | −12.5% | −25.2% | −11.9% | 9/11 |
| Ordinary schedule, distinct accounts | −56.8% | −78.6% | −56.0% | 11/11 |
| Reconnect and dispatch, same account and profile | −5.5% | −15.5% | −12.2% | 7/11 |
| Reconnect and dispatch, same account across profiles | −37.0% | −55.0% | −44.1% | 11/11 |
| Reconnect and dispatch, distinct accounts | −40.9% | −65.2% | −47.7% | 11/11 |

The same-account reconnect CPU result is inconclusive. Individual paired changes ranged from −10.5% to +22.2%. The two equivalent reconnect-only controls also varied, with a median difference of −6.4% in this case. The final code used less CPU than the mean of the two reconnect-only controls in all 11 runs, and fewer bytes than AOSP in all 11. Cross-profile and distinct-account dispatch used less CPU than AOSP in every run. Actual device frequency and energy effects are unknown.

Four bound jobs for the same account, profile and authority gave a 22.0% median CPU increase and 5.9% higher allocation vs AOSP. This stress case inserts contexts directly. Normal dispatch checks [isConflict](https://github.com/eyalr/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/content/SyncOperation.java#L368) and [defers or preempts conflicting jobs](https://github.com/eyalr/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/content/SyncManager.java#L3460). Multiple accounts in one profile can overlap only when parallel syncs are permitted.

### Calculation and reproduction

For each JVM and matching workload, divide the median for `Capacity142` by the median for `AOSP`, subtract one, and multiply by 100. Report the median of those paired percentages. The additional CPU comparison uses the arithmetic mean of `Sync4-A` and `Sync4-B` for that JVM as its denominator. The two controls both preserve the live adapter. The AOSP extra repost incurs no network charge in this host harness.

Use the command in Queue verification below with the following settings. The two three-run batches used identical code apart from a clarification of one Java comment in the final five-run batch. The final patch and source/test blob checks use that reviewed version.

| Raw output | Reproduction settings |
| --- | --- |
| [Focused](focused-c2-results.txt) | CPU 6, `--focused-c2 --forks 3` |
| [Mixed, with and without periodic work](mixed-c2-results.txt) | CPU 5, omit `--focused-c2`, use `--forks 3` with `JAVA_TOOL_OPTIONS="-Xbatch -XX:-TieredCompilation -XX:CompileThreshold=1000"`. Use the zero-periodic rows for the table. |
| [Reviewed source repeat](repeat-c2-results.txt) | CPU 3, `--focused-c2 --forks 5` |

Prefix commands with `taskset -c N` to select a CPU on Linux. The focused run uses eight warm-up rounds and the mixed run uses four. Using within-JVM ratios reduces sensitivity to changes in machine load between runs. As an illustration, the five-run same-account dispatch medians alone were 55.09 µs on AOSP and 66.86 µs for the candidate. That ratio differs from the paired statistic, and the sign changed across batches. Small timing differences require device profiling.

[combined-after-reconnect.patch](combined-after-reconnect.patch) applies after [sync4](../sync4/0001-sync-preserve-bound-adapters.patch). It contains the periodic decode and duplicate-scan changes, the profile-aware prefix filter and chained key formatter, and a 142-character initial capacity. The original key contents and full equality check are preserved. Groups with equal provider and account name compare their next delimited field, the numeric profile ID. Other records use the conservative literal-prefix fallback.

The formatter emits roughly 80 fixed characters before authority, account, and extras content. Android 17 QPR2's default StringBuilder starts at 16 characters and grows by twice the prior capacity plus two when enough, yielding 16, 34, 70, 142 and 286. Starting at 142 avoids the earlier backing arrays and retains those next common growth boundaries. This follows the pinned Android source. [StringBuilder](https://android.googlesource.com/platform/libcore/+/ede156937d5b3214b33b6089dcf908d3003262ad/ojluni/src/main/java/java/lang/StringBuilder.java) · [AbstractStringBuilder](https://android.googlesource.com/platform/libcore/+/ede156937d5b3214b33b6089dcf908d3003262ad/ojluni/src/main/java/java/lang/AbstractStringBuilder.java)

The [isolated probe](BuilderProbe.java) compares default capacity A/A against independently timed 128 and 142-character builders and checks all three format identical keys. At lengths 129, 142, 259, and 286, the 128-char builder allocated more than default. The 142-char builder used fewer bytes than default at all seven tested sizes. [Raw capacity results](capacity.csv)

| Key length | Default bytes/key | Capacity 128 | Capacity 142 |
| ---: | ---: | ---: | ---: |
| 91 | 496 | 304 | 320 |
| 129 | 536 | 624 | 360 |
| 142 | 568 | 632 | 368 |
| 149 | 856 | 640 | 680 |
| 259 | 968 | 1,288 | 792 |
| 286 | 992 | 1,312 | 816 |
| 331 | 1,632 | 1,360 | 1,456 |

## Queue verification

```sh
python3 run_host.py \
  /path/to/base/services/core/java/com/android/server/content \
  /path/to/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java \
  ../sync4/0001-sync-preserve-bound-adapters.patch \
  ../sync5/0002-sync-skip-unused-pending-work.patch \
  ../sync6/0003-sync-filter-impossible-duplicate-keys.patch \
  ../sync7/combined-after-reconnect.patch --focused-c2 --forks 3
```

The runner executes extracted scheduling, decoder, and formatter methods while substituting fixture JobInfo, bundle, scheduler and adapter bindings. It checks key parity and exact equal completed queued IDs, while counting the extra AOSP reposts. The focused C2 cases use 16 queued one-shot jobs, zero/one/four bound adapters and three account layouts. Four simultaneous active adapters on one profile/account/authority are synthetic because normal dispatch conflict checks prevent that case. Distinct accounts in one profile require parallel syncs to overlap. Cross-profile activity can overlap. An Android platform build, ART run, real adapter, and device power measurements were unavailable.

## Queue results

Median of three warmed CPU-6-pinned C2 fork medians.

| Scenario, 16 queued | AOSP | Sync7 default capacity | Sync8 capacity 142 |
| --- | ---: | ---: | ---: |
| ordinary schedule, same-profile, 0 bound | 6.75 µs / 18,896 B | 6.11 µs / 16,960 B | 5.64 µs / 14,160 B |
| ordinary schedule, same-profile, 1 bound | 6.45 µs / 20,000 B | 5.87 µs / 17,960 B | 5.76 µs / 14,968 B |
| reconnect and dispatch, same-profile, 1 bound | 63.99 µs / 172,736 B | 67.71 µs / 172,368 B | 57.79 µs / 145,440 B |
| reconnect and dispatch, cross-profile, 1 bound | 57.95 µs / 172,664 B | 39.36 µs / 85,032 B | 39.84 µs / 77,112 B |
| reconnect and dispatch, distinct, 1 bound | 86.46 µs / 171,280 B | 53.62 µs / 62,120 B | 52.23 µs / 59,128 B |

The larger initial builder reduced allocations in the measured same-profile queue. When the prefix filter eliminates most reconstructed keys, the incremental savings are smaller. Individual CPU cells vary across forks and the tests do not measure ART or phone performance. [Raw queue results](focused-c2-results.txt)
