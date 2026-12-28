# Periodic sync preemption replay

A queued sync can lose eligibility between scheduling and dispatch. For example, disabling
automatic sync for one account updates `SyncStorageEngine` without deleting its queued jobs.
The legacy `SYNC_EXTRAS_EXPEDITED` flag gives a one-shot request higher SyncManager bias.
`SyncManager.scheduleSync` applies `IGNORE_SETTINGS` and `IGNORE_BACKOFF` for manual requests.
An expedited request can be non-manual and still depend on the account's automatic-sync setting.
The legacy bias flag and the JobScheduler expedited-job flag are separate.

When JobScheduler starts a higher-bias job on a non-parallel adapter, it can conflict with an
ongoing periodic sync for another account of the same type, user and authority. Both baselines
cancel the running transfer and defer it by ten seconds before checking the incoming job's
eligibility. An ineligible request then finishes without dispatch, and the periodic transfer
can restart from the beginning. The replay exercises this path on three independent app adapters
over two cycles. A conflict occurs within each adapter.

The change runs the existing eligibility checks before preemption and keeps the original check
before dispatch. The latter handles an account or policy change while Binder cancellation is in
progress. Valid higher-bias requests still cancel and retry the old job in the same order.
Requests with equal or lower priority still take the existing defer path. The check reads
account and adapter eligibility, app start and account access, and sync settings. It performs no
adapter start, cancellation or scheduling. `IGNORE_SETTINGS` still bypasses sync settings, with
the existing checks for account presence and access. The periodic interval, flex and retry
rules use their existing code paths.

## Reproduce

Use OpenJDK 21 and Python 3 with source trees or source exports.

```sh
python3 tools/battery-audit/periodicsync/run_host.py UPSTREAM FORK CANDIDATE
```

The upstream SHA is `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` (AOSP Android 17 QPR2).
The prior fork SHA is `69370fa7df33d9098089894d4a58dc3d2fea3b38`
(`eyalr/platform_frameworks_base`, `perf/android17-battery`). The runner verifies the SHA-256
hashes of both baselines' `SyncManager.java`, `SyncOperation.java` and `SyncJobService.java`
and accepts a complete candidate tree or an overlay on the fork. It compiles the three
versions separately. Java package/type references are adapted for the host. The host runs the
real `SyncOperation` and `SyncJobService` plus the production eligibility, start, stop, defer,
schedule, backoff and completion paths extracted from `SyncManager`. The job store, timer,
account-access lookup and adapter transport are deterministic fixtures. The scheduler fixture
starts jobs in a configured 15-minute period with a five-minute flex, with capacity for the
two conflicting jobs to reach SyncManager. The periodic deadlines and network traffic are
scenario inputs. Kernel, Binder scheduling and modem behavior are outside the fixture.

The replay verifies each successful feed's bytes and extras, owner, target, completion order,
retry lineage, and the retry minimum latency and backoff. Eligible higher-bias requests,
settings override, equal-bias deferral, a non-overlapping stale request, parallel-account
dispatch, access revoked during cancellation, scheduler timeout and adapter I/O failure
are controls. The change also includes
`SyncManagerTest#testIneligibleExpeditedSyncDoesNotPreemptRunningPeriodicSync` for
FrameworksServicesTests.

## Replay results

The [complete results](results.txt) include the source digests and all 11 scenarios.
The [SyncManager change](https://github.com/eyalr/platform_frameworks_base/commit/f42660164012ea9c00a2ec6f3961d8ddd0e0d6db)
does one additional eligibility lookup when a valid higher-priority job preempts a running
adapter. The second check protects against a change in access during cancellation.

The three stale-preemptor cases (disabled automatic sync, removed account, and revoked account
access) each produced the same per-case result across six opportunities. JobScheduler starts
the stale jobs, then SyncManager rejects them before they reach an adapter. All eight controls
matched across the three trees.

| Metric per case | AOSP | Prior fork | Candidate |
|---|---:|---:|---:|
| Adapter starts | 12 | 12 | 6 |
| Adapter cancels | 6 | 6 | 0 |
| Successful completions | 6 | 6 | 6 |
| Digest of delivered content | `69d869e1` | `69d869e1` | `69d869e1` |
| Modeled transferred bytes | 589,824 | 589,824 | 393,216 |
| Modeled AP wake intervals | 12 | 12 | 6 |
| Modeled idle radio promotions, 5 s tail | 12 | 12 | 6 |
| Modeled idle radio energy, 5 s tail | 26.990 J | 26.990 J | 17.193 J |
| Modeled idle radio promotions, 15 s tail | 6 | 6 | 6 |
| Modeled idle radio energy, 15 s tail | 55.190 J | 55.190 J | 35.193 J |
| Modeled marginal energy with competing traffic | 0.590 J | 0.590 J | 0.393 J |

In the replay, the periodic transfer sends 32 KiB at start and 32 KiB four seconds later.
A stale higher-bias request arrives one second after start. If preempted, the fixture adapter
retransmits the first chunk after the existing ten-second conflict delay. A resumable adapter
may retransmit fewer bytes. Modeled wake intervals count disjoint intervals of adapter activity
and 1 ms of job callback processing. Kernel wakeups, alarm delivery, unrelated CPU work and
late callbacks are outside that model.

The radio calculation assumes 100 mJ per idle-to-active promotion, 300 mW for each unioned active
interval through the selected inactivity tail, and 1 µJ per byte. With a five-second tail the
retry promotes the idle radio a second time and modeled energy falls 36%. With a fifteen-second
tail the initial and retry bursts share an activation, while the retry extends time in the high
power state. The competing-traffic case sends additional fixture packets every two seconds
throughout each opportunity. These fully cover both sync bursts and their tails, leaving only
the modeled per-byte cost. In the no-overlap control, all variants send 393,216 bytes with six
promotions and the same modeled energy. The replay deliberately injects stale conflicts to
exercise reachable branches. It supplies no estimate of how often they occur on devices or of
device battery savings, and the radio coefficients are illustrative.
