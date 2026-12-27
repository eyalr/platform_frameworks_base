# JobScheduler active-CPU bypass study

Keep the existing behavior. Ordinary `MSG_CHECK_JOB` takes the greedy path when `mReportedActive` is true, even when the activity is a CPU-only job. This source issue is real, but targeting it with a short deferral until an existing deadline introduces a latency regression and can increase cold dispatches. The patch is a reproducer to illustrate why it should not be applied to production.

This experiment uses [the earlier threshold fix](https://github.com/eyalr/platform_frameworks_base/blob/ddbabcf7bf954665617ae80e53c06ca5030a0016/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java) as its baseline. The JobSchedulerService source blob is `fc00dfced7d5a710cd648819b4268cfddb9b37c9`. Its narrow pass looks for an ordinary check, actual CPU-only running work, an empty pending queue, and a single ready connectivity job. It additionally requires an interactive non-idle session, an effective cellular threshold greater than one, one cellular transport, no urgent/exempt/deadline override or retry traits, and the job's own already-armed deadline within five seconds. It leaves same-network piggybacking, multiple ready network jobs, explicit individual/greedy releases, and Doze exit checks outside the filter. It uses the existing ConnectivityController predicate, whose eligible signals include foreground work, a presumed-active default network, and an age fallback. The predicate is a scheduler hint. Controller network identity and modem PHY/RRC state are separate. [AOSP scheduler](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#L3651) · [Connectivity controller](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/controllers/ConnectivityController.java#L1633)

The default connectivity maximum batch delay is 31 minutes. The existing normal batching path releases a qualifying job when its deadline is no more than half that value away. A five-second deferral therefore reverses the existing near-deadline policy. Requiring both a five-second existing deadline horizon and the normal deadline guard would eliminate the candidate under default settings. The alarm is an existing `ELAPSED_REALTIME_WAKEUP` with `WINDOW_HEURISTIC`. It gives a nominal re-evaluation opportunity while the job remains tracked and eligible. Its delivery is inexact, and earlier completion would have canceled it in some cases. Completion of the unrelated CPU job cannot guarantee re-evaluation. The prototype adds no alarm or speculative polling, yet can keep an existing wakeup-class alarm alive. [Normal deadline guard](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#L3980) · [Time controller](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/controllers/TimeController.java#L387)

## Host findings

| Scenario | Stock / branch | Prototype |
|---|---|---|
| Already armed deadline, no network activity | One cold start, 0 s wait | One cold start, 4.5 s wait, one deadline callback |
| Default-network activity before release | One cold start, 0 s wait | Warm dispatch, 2.5 s wait |
| Deadline callback delivered 2 s late | Starts at 0 s | Starts at 6.5 s, after the 4.5 s nominal deadline |
| Job loses readiness during the wait | One completion | No start/completion in the modeled window |
| Urgent start with no active notification to the waiting job, 2.5 s modeled tail | One cold and one warm start | Two cold starts |
| Same urgent case, 5 s or 12 s tail | One cold and one warm start | Same cold and warm count, 4.8 s wait |
| Sparse arrival without deadline, cellular threshold off, or policies outside the filter | Same | Same |

The replay compares actual extracted handler arms, ready-queue traversal and deadline predicates from the stock, previously patched and experimental files. Other controllers, alarm dispatch, network readiness, execution capacity and completion are stubs. Existing inactivity batching is not reimplemented, and the extracted active-path results should not be read as system-wide release rates. The experiment uses no external traffic or retail device. Cold starts are JobScheduler dispatch opportunities, warm starts are overlap with synthetic active windows, and deadline callbacks are proxy events. Positive energy savings, real wakeups, and battery-life effects require direct measurement.

A warmed normal-path CPU test uses OpenJDK x86-64 thread time and a candidate whose alarm is outside the experimental window. The 63.59 ns and 64.91 ns medians for branch and prototype have overlapping ranges. This fixture avoids native services and cannot bound Android overhead. Off-path controls cover foreground work, exemptions, retry, override, zero or periodic deadlines, Doze, already-pending/running jobs, other transports/networks, explicit dispatches, threshold and flag disabled, and missing or unarmed deadlines.

## Reproduce

Run with Python 3, Git and OpenJDK 21. Supply the untouched AOSP service Java file, the previous threshold-fix version of that file, and untouched `TimeController.java` from AOSP `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`.

```sh
python3 run_host.py /path/to/stock/JobSchedulerService.java /path/to/branch/JobSchedulerService.java /path/to/stock/TimeController.java
```

The verifier runs `git apply --check` and compiles the selected bodies in a temporary tree. A native service test or on-device validation was not run. The patch is kept for reproducing the failure modes above.
