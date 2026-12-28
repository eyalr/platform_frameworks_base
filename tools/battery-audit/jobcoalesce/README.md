# Ready JobScheduler offers across a Wi-Fi to cellular handoff

Keep the existing scheduling behavior. This experiment avoids some unnecessary cellular dispatches but can delay completion by the full existing deadline interval, retain a wakeup-capable alarm, and save no modeled radio time when the job runs alone.

The existing stale-activity protection checks the default network when the connectivity handler consumes the signal. That handler then issues individual job offers on the scheduler handler. Both use the same looper, so a default or UID callback already queued behind the connectivity handler can change a ready job's assigned network before the scheduler handles its offer. A direct Wi-Fi job can remain ready and then start on cold cellular. No separate UID constraint notification is needed when network satisfaction stays true.

The experimental guard applies only to a ready, direct Wi-Fi offer that has a one-off deadline and switches to a direct cellular system default. It only returns the job to existing batching if the new network lacks a positive activity confirmation, the threshold and batch age still allow withholding that job, the job is outside the ordinary deadline bypass horizon, and it owns the still-tracked deadline alarm. Existing dispatch remains available to no-deadline and near-deadline work, EJs, UIJs, foreground work, high-priority jobs, retries, prefetch, restricted and exempt jobs, VPNs, and ordinary offers. It uses the existing individual message, ordering, greedy message removal and assignment pass. It creates no alarm. Waiting can retain the original wakeup-capable alarm until delivery, whereas immediate completion can remove it.

## Deterministic host results

| Workload | Upstream and prior | Experiment |
| --- | --- | --- |
| Cold handoff, independent cellular transfer at 40 s, 16 s modeled tail | One cold start, 17,000 ms incremental cellular time, 1,100 ms completion | Zero cold starts, 0 ms incremental cellular time, 41,000 ms completion |
| Same handoff and later transfer, 2 s tail | One cold start, 3,000 ms incremental cellular time, 1,100 ms completion | Zero cold starts, 0 ms incremental cellular time, 41,000 ms completion |
| Isolated cold handoff with a 31-min deadline | One cold start, 17,000 ms incremental cellular time, 1,100 ms completion | One cold start, 17,000 ms incremental cellular time, 1,863,000 ms completion and one retained deadline delivery |
| An independent job triggers cellular activity 100 ms after the stale offer | One cold dispatch by the offered job, 700 ms incremental cellular time, 1,100 ms completion | Zero cold dispatches by the offered job, 700 ms incremental cellular time, 1,200 ms completion |
| Three ready independent UIDs on the same warm cellular network | Three starts in offer order, no cold starts | Three starts in the same order, no cold starts |
| Sparse cold handoff without a deadline | One cold start and 1,100 ms completion | Same |

The output includes equal completed work at 128 KiB per job, with cancellation as an explicit exception. It also covers usable original routes, cached and live activity on a replacement, loss and reused IDs, mixed UID assignments, VPN underlay changes, replacement/cancellation of jobs, readiness and policy bypasses. Applying the ordinary force-batch predicate to the sparse control shows why the unrestricted experimental approach is unsafe. It would hold the ready singleton under a threshold of three with no guaranteed future trigger.

The replay compiles the controller activity receiver, callback, state predicate and handler case from each revision. It compiles the individual scheduler release arm from each revision and the candidate's deadline ownership and fallback batching predicates. The host supplies network events, transfer duration, ordinary scheduling opportunities and deadline alarm delivery. The incremental occupied time is a union of transfer-plus-tail intervals compared with independent traffic alone. The illustrative energy column multiplies that time by a 180 mW idle-to-tail delta. The default and opt-in columns refer to the previous branch's separate elapsed-minimum-latency experiment. The new narrow handoff check is active in both candidate columns. Android integration tests, modem and AP energy, and real alarm delivery remain unmeasured.

## Reproduce

Run with Python 3 and JDK 21. The three inputs are AOSP Android 17 QPR2
(`008444ab4b0b846a884dcbe6de97d8d5cd4e7451`), the prior battery branch
(`1a5a8b512e0662a139b25159df166baaa8b39d93`) and this experiment.
The [battery branch](https://github.com/eyalr/platform_frameworks_base/commit/69370fa7df33d9098089894d4a58dc3d2fea3b38)
keeps the prior scheduling behavior. Both experimental modes enable the handoff change.

```sh
python3 tools/battery-audit/activation/replay.py \
  /checkout/upstream /checkout/prior /checkout/experiment --ready-handoff
```

Run the same command without `--ready-handoff` for the prior elapsed-minimum-latency replay. The Android mocking test covers direct route revalidation and preserves the ordinary offer for a VPN with two underlays.

```sh
atest FrameworksMockingServicesTests:com.android.server.job.controllers.ConnectivityControllerTest
```

The host measurements are in [results.csv](results.csv).
