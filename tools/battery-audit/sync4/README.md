# SyncManager reconnect sweep

The reconnect patch preserves a bound sync adapter when the namespace snapshot still contains that exact job. Android's namespace enumeration includes running jobs, so the stock sweep can stop an adapter, then either start a replacement or drop its repost as a duplicate while the adapter is still marked active. Queued jobs continue through the same cancel-and-repost path with the original zero minimum delay. The patch applies to ContentResolver sync adapters, including work-profile instances.

- [0001-sync-preserve-bound-adapters.patch](0001-sync-preserve-bound-adapters.patch) applies to stock frameworks/base at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the corresponding SyncManager sources on `perf/android17-battery` at `e4383d5b6508c8114e7d58c5a7e0e9d8197d7394`.
- [0002-sync-reconnect-platform-test.patch](0002-sync-reconnect-platform-test.patch) is the incremental form for `experiment/android17-sync-reconnect` at `9d4c9b81db11e95cce522afa7274a2bad051068a`. Both patch routes produce byte-identical source.
- The no-Android host replay applies the patch and compiles the extracted methods. The source-level `SyncManagerTest` lives in `FrameworksServicesTests` and requires an Android build and test device. It was reviewed against the pinned APIs and could not be compiled or run in this environment.

The merge candidate keeps the original experiment's exact handler lookup and owner, key, saved runtime, and periodic-source match. The incremental patch exposes two methods to the platform test. Duplicate context IDs retain the existing first-match behavior. Ordinary reschedules retain their existing behavior. The [64-bit prefilter comparison](experimental-reconnect-id-prefilter.patch) checks collisions with the same exact lookup. Its host timings showed no consistent advantage, so it remains an experiment.

A real constraint-loss STOP still cancels the current adapter and schedules a retry when indicated by `SyncJobService`. The reconnect path does not suppress STOP, disconnection, binder death, explicit cancellation, or the existing sync progress monitor. An adapter that is still bound can therefore continue if JobScheduler considers its constraints satisfied. A subsequent adapter-side or network-side failure follows the ordinary stop or retry path. Native scheduling order and real transfer continuity are not measured here.

## Host verification

Run with Python 3, Git, and OpenJDK 21. The final build used three fresh JVMs pinned to CPU 6 with fixed heaps, Serial GC, and separately compiled A/A stock classes. Each variant had three warm-up and seven timed batches. The runner validates pinned input digests and patch applicability.

```sh
python3 run_host.py \
  /path/to/base/services/core/java/com/android/server/content \
  /path/to/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java \
  ../sync3/0001-sync-preserve-live-adapters-on-reconnect.patch \
  --forks 3
```

The host uses exact extracted reschedule, backoff, scheduler namespace enumeration, active lookup, and `scheduleSyncOperationH` code. Android services, record serialization, handler delivery, and underlying scheduler and adapter state substitute host bindings. The reconnect-only measurement covers enumeration, cancellation, and handler posting. The dispatch measurement consumes the real scheduler method and verifies that every variant completes the same number of queued schedule calls. The fixture dispatches reposts before modeled stop callbacks for this comparison. There are no sleeps or artificial costs. The ordinary mode measures the original non-reconnect reschedule entry point. Times include fixture reset and vary with JVM compilation. The stock controls and the equivalent original experiment and merge candidate have separately compiled Java classes.

Behavior fixtures cover first reconnect with restored jobs, duplicate broadcasts, original zero-delay repost, periodic jobs, active versus unbound, a 64-bucket collision, duplicate context IDs, replacement with a reused ID, null package, explicit cancellation, and actual STOP before and after reconnect. The earlier stop/repost model records one avoided stop in each ordering and one possible avoided restart. Its 65,536 fixture bytes are illustrative, with no measured transfer, modem airtime, hardware power, or ART cost.

## Dispatch allocation boundary

Keeping an adapter's job in the namespace also keeps its nonperiodic record visible to duplicate scans. With Q queued reposts and B retained active jobs, a full drain parses Q × B additional records in this fixture. That is 64 extra records for 64 queued jobs and one retained adapter, or 256 with four. All variants complete equal queued scheduling work. Periodic filtering can reduce the surrounding decode cost while retaining the nonperiodic records used in duplicate checks.

## Sensitivity to compiler and scheduling order

The [five-fork repeat](sync-c2.txt) uses the same command with `--forks 5` and the prefix `env JAVA_TOOL_OPTIONS="-Xbatch -XX:-TieredCompilation -XX:CompileThreshold=1000" taskset -c 6`. Each number is the median of five host medians, in microseconds, for 64 queued operations.

| Mode | Bound | Stock A | Stock B | Patched |
| --- | ---: | ---: | ---: | ---: |
| Reconnect only | 1 | 11.76 | 11.00 | 13.96 |
| Reconnect and dispatch | 0 | 101.03 | 100.10 | 69.66 |
| Reconnect and dispatch | 1 | 96.01 | 92.22 | 72.54 |
| Reconnect and dispatch | 4 | 92.80 | 94.06 | 77.50 |
| Ordinary reschedule | 1 | 9.70 | 10.40 | 9.88 |

The no-bound case performs the same logical work and also shows a large timing difference. That makes the apparent dispatch speedup unreliable as a prediction for Android. The initial scan can cost more. With four bound adapters the dispatch fixture allocates 247,184 bytes versus 226,728 and 229,992 for stock. The reason to keep the change is the observed avoidance of a redundant cancellation and possible lost or repeated transfer. Measure device CPU and allocation through completion too.

## Portability

The production hunk applies to the original Android 17 release and Android 16 QPR2 snapshots. Only the Android 17 snapshots unconditionally deliver the connectivity broadcast on `mSyncHandler`. Android 16 QPR2 can instead deliver on the main thread when `syncmanagerOffMainThread()` is false. **Do not apply the unmodified reconnect patch on that configuration.** The active-context lookup requires handler ownership. The platform test also depends on the newer test setup. No automated backport of this change is installed.

## Independent periodic decode experiment

[experimental-periodic-decode-elision.patch](experimental-periodic-decode-elision.patch) applies independently to stock. It filters only the reconnect/ordinary reschedule and duplicate-check callers that already ignore periodic operations. The decoder still reads all fields and validates the top-level and nested account data. When JobInfo and serialized metadata both say periodic and the SyncManager marker is present, the filtered callers skip creating the unused operation, its defensive extras copy, and its string key. Plain jobs follow the original parser entry point. Mismatched flags and malformed marker use the original path. A disagreeing periodic JobInfo can still carry an eligible serialized one-shot, and markerless jobs still reach the existing error report.

`python3 run_periodic.py /path/to/base/services/core/java/com/android/server/content` compares the exact extracted parser and key formatting with host bundles, including malformed nested and top-level accounts, a wrong nested bundle type, missing markers, and disagreement between serialized and JobInfo periodic flags. The parser benchmark uses separately compiled stock controls and three fresh OpenJDK C2 forks. It measures host allocation and excludes Android Binder cost. It has no dependency on the reconnect retention patch.

[results.txt](results.txt) contains raw reconnect, dispatch, and ordinary CPU and allocation results. [periodic-results.csv](periodic-results.csv) contains the parser study.

### Measurements

At 64 queued jobs and one bound adapter, the median of three fork medians was 6.63/6.71 µs for A/A stock and 7.85 µs for the merge candidate's reconnect-only path. With repost dispatch and equal completed queued work, it was 103.56/100.31 µs for A/A stock and 73.15 µs for the merge candidate. Experiment and merge candidate execute equivalent source and still differ in the host runs, so these timings carry JVM and fixture noise. Dispatch allocated 226,648 bytes for the merge candidate and 224,552 for the stock controls in this cell. Ordinary reschedule with the same queue and bound count was 4.85/4.42 µs for stock and 4.95 µs for the candidate, with equal median allocated bytes.

With 16 one-shot records and no periodic records, the periodic candidate used 7.26–11.05 µs across the three fork medians, versus 7.69–11.92 µs across both stock controls. With 16 periodic and 16 one-shot records, median allocation was 37,552 bytes versus roughly 64,800 on stock. With 64 periodic and 16 one-shot records, it was 54,064 versus roughly 162,000 bytes, and CPU medians were 18.50–22.18 µs versus 38.62–69.09 µs. These measurements describe the decoder fixture only.
