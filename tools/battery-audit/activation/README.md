# Reevaluate elapsed minimum latency on network activity

The activity handler normally offers jobs whose cached readiness is already true. An inexact,
non-wakeup `job.delay` alarm may arrive after minimum latency has elapsed, leaving the job absent
from an otherwise usable activity window. The optional reevaluation checks direct jobs on the
same system default network during the first second after a notification, bounded by any shorter
configured expiry. The controller tracks default changes and network metadata identity so a
handoff, a return to the previous default, or a reused network ID cannot carry the offer forward.
It leaves VPN, periodic, prefetch, retry, restricted-bucket, and already-due deadline jobs on their
ordinary paths.

Only a job that would be ready with its elapsed delay satisfied gets an extra check. The scheduler
checks the signal and job again, runs controller evaluation and the ordinary readiness checks,
and revalidates the signal before enqueueing. If timing evaluation satisfies the delay but the
opportunistic dispatch fails, the scheduler reports the change through the ordinary batching
path. The one-second bound limits exposure to handler delays and devices with short radio tails.
Actual binding and transfer times still depend on scheduler capacity and app behavior, and
the radio state may change after enqueue.

## Test configuration

The new check defaults off. On a test build with the existing
`batch_connectivity_jobs_per_network` feature enabled, opt in via the private
`jobscheduler` DeviceConfig namespace. Use the same feature-flag and transport threshold state
for the control builds. These commands change only the new check.

```sh
key=conn_opportunistic_network_job_reevaluation
previous=$(adb shell device_config get jobscheduler "$key" | tr -d '\r')
adb shell device_config put jobscheduler "$key" true
adb shell dumpsys jobscheduler | grep "$key"
```

Confirm that the dump reports the setting before each enabled run. Restore the recorded setting
after the run and verify it in the same dump.

```sh
if [ "$previous" = null ]; then
  adb shell device_config delete jobscheduler "$key"
else
  adb shell device_config put jobscheduler "$key" "$previous"
fi
adb shell dumpsys jobscheduler | grep "$key"
```

## Reproduce the replay

Use Python 3 and JDK 21. Supply the upstream
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, prior battery branch
`060bfa8cdb62efb3359229883a97ad06cfa649a2`, and updated `frameworks/base` trees. The runner
extracts the activity receiver, default callback, suitability check and handler case from each
tree. It compiles the updated scheduler validation and timing methods with host stand-ins for
Android services, job state, Looper and radio behavior.

```sh
python3 replay.py /checkout/upstream /checkout/prior /checkout/updated
taskset -c 3 python3 replay.py /checkout/upstream /checkout/prior /checkout/updated --cpu
```

Pick an available core when using `taskset`. Android-side regression checks are in
`ConnectivityControllerTest` and can be run with
`atest FrameworksMockingServicesTests:com.android.server.job.controllers.ConnectivityControllerTest`
from a complete AOSP test environment. Those Android tests need an AOSP build and test device.

## Results

The replay compares upstream, the prior battery branch, the updated branch with its default
setting, and the same updated branch opted in. Its default-off assertions matched prior in
every deterministic fixture. The table reports the incremental union of connected windows
with the job versus external traffic alone. Each non-cancelled fixture uses the same 128 KiB
job transfer in all four versions. Late eligibility is supplied by an independently awake AP
and ordinary scheduling, such as a deadline approaching or another eligible transfer.

| Traffic scenario | Modeled tail | Upstream | Prior | Updated default | Updated opt-in |
| --- | ---: | ---: | ---: | ---: | ---: |
| Delay callback arrives after the first window | 16 s | 17,000 ms | 17,000 ms | 17,000 ms | 100 ms |
| Delay callback arrives after the first window | 2 s | 3,000 ms | 3,000 ms | 3,000 ms | 100 ms |
| A later transfer already covers the job, first offer evaluated after 4 s | 16 s | 0 ms | 0 ms | 0 ms | 0 ms |
| A later transfer already covers the job, first offer evaluated after 750 ms | 16 s | 0 ms | 0 ms | 0 ms | 750 ms |

The 16-second replay applies the 180 mW difference between the 292.5 mW default tail and
112.5 mW idle figures in Ding et al. (2024), Table 1, to the change in the union of occupied
windows. Transfer energy is held common. This gives an illustrative 3,060 to 18 mJ reduction
in the first scenario and a 135 mJ increase in the last scenario. The short-tail row uses
the same power delta as a sensitivity check. The same job starts
40 s after the first activity in the delay controls and 100 ms into that activity when opted in,
avoiding one modeled cold dispatch. The later-warm cases avoid a cold dispatch in every
version. The occupied-window calculation is a tail-energy proxy even when transfers overlap.
Device measurements would need to account for modem state and timers, AP energy, and the
workloads' actual traffic patterns. [Ding et al., Table 1](https://doi.org/10.1109/TMC.2024.3377696)

The replay asserts the one-second limit at both handler stages, shorter configured expiry,
a deadline passing before dispatch, cancellation, handoffs, reassignments and constraint
gates. A job that is already ready follows its ordinary network-activity path. The delay alarm
is verified as non-wakeup in each source snapshot and contributes zero simulated wake-capable
deliveries. A late callback can be skipped in the
isolated fixture after the only job has completed. Real devices may still have other jobs
sharing that alarm.

### Host CPU cost

The table gives thread CPU nanoseconds per activity notification, as medians of three
process medians. Each process ran seven samples, rotated version order, and used 120,000
notifications per sample after warmup. OpenJDK 21.0.13.1 ran on a pinned AMD EPYC 9V74
host core with blocking, non-tiered compilation. All jobs in these samples were blocked,
so the measurements cover receive and scan cost with zero scheduler offers.

| Blocking constraint | Tracked jobs | Upstream | Prior | Updated default | Updated opt-in |
| --- | ---: | ---: | ---: | ---: | ---: |
| Minimum latency | 1 | 38.7 | 41.1 | 45.9 | 60.4 |
| Minimum latency | 64 | 186.9 | 306.6 | 303.8 | 584.7 |
| Minimum latency | 256 | 727.0 | 1,275.9 | 1,354.2 | 2,481.3 |
| Flexibility | 1 | 37.4 | 44.3 | 44.0 | 58.3 |
| Flexibility | 64 | 195.8 | 356.4 | 344.7 | 781.2 |
| Flexibility | 256 | 730.5 | 1,249.7 | 1,213.9 | 2,745.3 |

The default uses the prior per-job scan with one extra flag check per message.
The opt-in adds a second scan of tracked network jobs and cost about 1.1 to 1.5 µs more per
signal than the updated default in the 256-job samples. Host timings include synthetic
queues and collections. Android handler, Binder and app execution costs require device tests.

The full deterministic outputs are in [results.csv](results.csv).
