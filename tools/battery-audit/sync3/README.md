# Content sync on connectivity recovery

This directory records the first [isolated implementation](https://github.com/eyalr/platform_frameworks_base/commit/9d4c9b81db11e95cce522afa7274a2bad051068a). The [updated tests and measurements](../sync4/README.md) cover the implementation now on the performance branch. The net energy effect depends on the rate of reconnects while a transfer remains bound, whether the old transfer would have retried, and how much radio activity those retries would add.

The primary patch keeps a bound sync adapter running if the reconnect sweep finds its own job in the SyncManager JobScheduler namespace. A single invocation can avoid canceling one active transfer per matching job. The scope is the framework's ContentResolver sync adapters.

[0001-sync-preserve-live-adapters-on-reconnect.patch](0001-sync-preserve-live-adapters-on-reconnect.patch) applies to AOSP frameworks/base at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The patch uses the existing handler's active-job lookup, requires a bound adapter, and matches the serialized operation key, saved runtime, periodic source, UID, and package before leaving the job in place. Reconnect still clears the stored backoff for every authority and follows the existing cancel-and-repost path for queued, restored, and unbound nonperiodic jobs. Initial and repeated reconnects retain the same trigger and zero minimum passed to the scheduling handler. Retries use the cleared storage state. JobScheduler's real constraint-loss STOP, explicit manager cancellation, periodic sync handling, server delays, and other calls to the rescheduling helper use their existing code paths.

The stock reconnect handler enumerates every job in the namespace, including running jobs. Explicitly canceling a running job stops the adapter. SyncManager also posts a replacement. If the stop is handled first, that replacement can launch the adapter again. If the replacement is handled first, SyncManager can drop it as a duplicate of the still-active job, after which the explicit-cancellation stop can end the original operation. When connectivity loss independently triggers a STOP, `SyncJobService` asks SyncManager to defer the stopped operation through its normal retry path.

## Verification

Run from the delivery directory with Python 3, Git, and a JDK (tested with OpenJDK 21). The runner checks the SHA-256 digests of the stock sources and checks all three patches before applying them to separate fixtures.

```sh
python3 run_host.py \
  /path/to/frameworks/base/services/core/java/com/android/server/content \
  /path/to/frameworks/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java
```

The runner compiles exact extracted connectivity receiver, backoff clear and rescheduling, scheduler namespace enumeration and active-job lookup, and the relevant cancellation and delay methods. Storage containers, adapter binding and network, scheduler cancel/post delivery, operation serialization and downstream adapter behavior use host fixtures. The replay covers both asynchronous stop/repost orders, an independent loss STOP before and after reconnect, explicit cancellation, persisted jobs, already-due periodic work, outstanding posts, unbound adapters, null package metadata, same-ID replacements, and ordinary delay changes.

The bound-adapter replay reduced reconnect cancels and reposts from two to one and adapter stops from one to zero in each callback ordering. Both builds released the queued local job through the zero-delay path. The results also report namespace enumerations, job cancellations, schedule messages, and fixture adapter transitions. One mock restart contributes 65,536 fixture bytes by construction. A synthetic local-upload test compares launch opportunities against an assumed 5-second active window at reconnect. Actual job readiness and modem timing can differ. No phone, full Android build, adapter implementation, TCP transfer, modem trace, or battery measurement was used.

The host microbenchmark includes the replay and resetting its fixture for each cycle. It rotates invocation order and reports the CPU median and range and the median per-thread allocated bytes, including two instances of the same stock code. The 64-job CPU control compares 0, 2, and 64 changed backoffs with no bound adapter, plus one bound adapter with no changed backoffs. In the delivered run with no bound adapter, patch medians were 8.02–9.88 µs and stock medians were 7.85–9.19 µs across backoff cases. The one-bound case was 9.81 µs for the patch and 8.27 and 8.29 µs for the two stock controls, with 48 fewer net allocated bytes per modeled reconnect. An earlier run of this case gave 8.43 µs for the patch and 7.84 and 8.07 µs for stock. This benchmark includes fixture operations, and the CPU ranges overlap. Android uses the existing active-list search only when at least one adapter is tracked.

## Active-job lookup follow-up

The primary patch retains the existing lookup. I compared it against indexing the active-context list and against indexing with a fast path that reuses the single active context across the sweep. Each variant passed the bound identity, explicit cancellation, and independent STOP fixtures. Three fresh, CPU-7-pinned OpenJDK forks compared 1, 2, or 64 queued jobs and 0, 1, or 4 bound adapters, with two stock instances per cell. Each fork ran seven timed batches per variant after three warm-up batches.

With 64 queued jobs and one bound adapter, the original patch's three fork medians were 9.73, 21.83, and 13.86 µs. Indexed medians were 10.16, 21.61, and 14.36 µs. Cached medians were 9.67, 22.50, and 13.83 µs. The stock controls varied from 9.56 to 25.06 µs across those same forks. Both variants reduced fixture allocation in some small-queue cases, while allocation was equal in all three variants for the 64-queued, one-bound case. The alternate lookups offered no consistent CPU improvement across the matrix. This host run does not measure ART allocation or Android CPU behavior.

```sh
python3 run_host.py \
  /path/to/frameworks/base/services/core/java/com/android/server/content \
  /path/to/frameworks/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java \
  --lookup-runs 3
```

[lookup-results.csv](lookup-results.csv) contains every fork's median, range, and median allocation. The runner derives both alternate lookup bodies from the exact patched source and uses a fixed-size heap with Serial GC for this follow-up.

### Independent controls

An independent [two-process repeat](control-repeat.csv) and [five-process non-tiered run](control-c2.csv) also produced mixed results across job counts. In the five-process run with 64 queued jobs and one bound adapter, the median of process medians was 17.08 µs for the live-only patch and 16.96 and 17.51 µs for the two stock controls. In the [separate 64-job control](control-c2.txt) with one bound adapter, the patch took 21.16 µs against 19.20 and 17.97 µs. The fixture omits the actual costs of Binder calls, terminating an adapter and replaying a transfer. The timings do not establish a CPU or energy saving.

These runs used CPU 3. Repeat the lookup command with `--lookup-runs 2` for the first file. For the non-tiered results set `JAVA_TOOL_OPTIONS="-Xbatch -XX:-TieredCompilation -XX:CompileThreshold=1500"` and run the ordinary command and the lookup command with `--lookup-runs 5`.

## Broader experiments

Two independent alternatives are included for review. Each applies directly to stock. The boolean variant skips a reconnect rebuild when no backoff changed. The exact-target variant restricts rebuilds to altered targets. Both retain the first stock reconnect sweep for persisted jobs and retain a broad sweep when cancellation resets a surviving job's stored backoff. The first variant still sweeps every job when any backoff changes. The second adds per-target snapshot overhead in a densely changed sweep.

Both can alter queued local sync timing. The source's default local sync delay is 30 seconds. The stock reconnect sweep can clear the job's remaining original delay when it posts a replacement. A local job whose launch could share an active radio window at reconnect can instead launch after that window under either broad experiment. This counterexample is one reason the live-adapter patch preserves the stock queued-job path.

- [experimental-sync-skip-no-op-reconnect-pass.patch](experimental-sync-skip-no-op-reconnect-pass.patch)
- [experimental-sync-exact-backoff-targets.patch](experimental-sync-exact-backoff-targets.patch)
- [results.txt](results.txt)

Source links for [SyncManager](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/content/SyncManager.java), [SyncJobService](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/content/SyncJobService.java) and [JobSchedulerService](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java).
