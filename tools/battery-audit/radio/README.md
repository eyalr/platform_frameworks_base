# Single-network JobScheduler batching replay

This offline replay compares immediate dispatch, a fixed three-job threshold, additive waiting-time greedy, and global top-`k` waiting-time greedy. The event stream and five workload shapes are synthetic. A cold dispatch is a proxy for one activation opportunity, with no modem, packet, transfer-duration, or energy measurement behind it.

## Rules

The comparison takes its fixed-count policy from the shape of the per-network batching code in AOSP at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. AOSP's cellular default is the smaller of three and one-third of its default concurrency limit. A runnable unbatched job can bring along other jobs on the same network. This replay fixes the threshold at three and represents one eligible network, with synthetic guardrails shared by all policies. [Cellular threshold](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#803) · [Per-network batching and piggyback](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#4065)

Section 5 of Bhore, Pawłowski, and Umboh's *Online TCP Acknowledgment under General Delays* evaluates each request's final delay in one global vector. The replay adapts that greedy rule. At a check, it computes the sum of the `k` largest delays among already launched jobs and pending jobs, then subtracts the sum of the `k` largest delays among already launched jobs alone. Each launched job's delay is frozen at launch. The finished vector persists across every dispatch in the session. The default top-`k` policy uses `k=3` and launches when the increment is at least 36 job-seconds. Additive greedy uses the same budget against the sum of current pending waits. The paper's competitive bound concerns its continuous-time TCP problem. This event-driven adaptation has different costs, forced releases, and free launch opportunities. [Paper, §5.2](https://arxiv.org/pdf/2604.13428#page=18)

- **Check events.** A job becoming eligible, a radio-active interval starting, or an explicitly supplied pre-existing scheduler check can trigger evaluation. Each policy sees the same events. Thresholds are sampled at checks. A threshold crossing between checks schedules no callback.
- **Urgency, deadline, and age.** Urgent arrivals launch at their own event and carry other eligible jobs. Each job's absolute deadline and a default 65-second cap constrain its wait after eligibility. At a check, the simulation only relies on an already-known, guaranteed future check. If that check is absent or comes after a pending job's deadline or cap, the whole pending batch launches at the current event. The required reliable knowledge of that check is a simulator assumption and is not asserted for AOSP.
- **Radio accounting.** A non-urgent dispatch outside a modeled active window adds one incremental cold batch. A dispatch during an active window or one already required for an urgent job adds zero. The total cold column also counts cold urgent launches. The default assumes no activity beyond the dispatch or explicitly supplied windows. Sensitivity includes a 12-second window after each cold dispatch, without extension from warm dispatches.
- **Eligibility.** Once a job enters the trace it stays eligible until launch. Every launch serves all pending jobs with no slot limit, execution duration, reconnect, retry, or cancellation. The replay models launch time. It does not simulate job completion, network availability, modem state, multipath, or app-specific scheduling constraints.

## Results

Each cell gives incremental cold batches and the 95th-percentile wait in seconds. The CSV also reports p50, maximum wait, and realized top-three delay for audit. Percentiles use nearest rank over all jobs in a trace, including urgent jobs.

| Workload | Immediate | Fixed count 3 | Additive | Global top 3 |
| --- | ---: | ---: | ---: | ---: |
| Mixed foreground activity and background work | 42 / 0s | 12 / 41s | 11 / 36s | 9 / 53s |
| Sparse jobs | 8 / 0s | 6 / 60s | 6 / 48s | 6 / 60s |
| Bursty arrivals | 23 / 0s | 17 / 1s | 5 / 23s | 5 / 63s |
| Near-deadline arrivals | 16 / 0s | 11 / 10s | 11 / 10s | 11 / 10s |
| Adversarial gaps between guaranteed checks | 18 / 0s | 7 / 44s | 7 / 50s | 7 / 63s |

On the mixed trace, top-three avoids three incremental cold batches versus fixed-count and two versus additive, with a higher wait tail than either. On bursty and adversarial traces, top-three delays jobs longer than additive at the same cold count. A smaller cap reduces waiting and can give up savings. The mixed top-three case goes from 15 cold and 28s p95 at a 30s cap to 6 cold and 83s p95 at a 120s cap. `sensitivity.csv` also varies the budget, `k`, and the assumed radio window.

An audit example is the adversarial trace at second 108. Its earlier launches froze delays of 50, 49, and 48 seconds. The pending delays are 54, 53, and 49 seconds. The global top three are 54, 53, and 50, an increase of 10 job-seconds over the finished vector. The batch launches despite an increment below 36 because the oldest job's cap is at second 119 and the next guaranteed check is at 125.

## Reproduce

Run with Python 3.10 or later from this directory.

```sh
python3 radio_batch_replay.py --verify-only
python3 radio_batch_replay.py
```

The script checks optimized top-`k` increments against a full-sort oracle and verifies event-only launches, exact threshold behavior, retained delay history, urgency, active opportunities, deadlines, and age caps. Every benchmark dispatch is checked for legality. `dispatches.csv` records each default-policy launch, decision reason, observed score, next guaranteed check, job IDs, and waits. Jobs, activity windows, and existing scheduler checks are defined in `traces()`.
