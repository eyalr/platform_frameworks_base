# Recurring alarm wakeup replay

AlarmManager already batches overlapping alarm windows. For the wakeup alarms
currently in the store, it selects the earliest window end, which is the
latest possible common delivery time for the first batch. When a wakeup
deadline is reached, Android can also send the other ripe wakeup alarms.
This is the standard minimum-point greedy algorithm for a set of known
intervals. A separate delivery rule isolates standalone alarms, including
exact alarm-clock alarms.

One remaining opportunity occurs when a non-wakeup timer expires while the
CPU is already running. Android uses a non-resuming clock for that timer and
registers its file descriptor with `EPOLLWAKEUP`. An alarm dispatch also holds
a service wake lock while its delivery is in flight. The experiment checks
whether an existing deliverable, ordinary, inexact repeating non-wakeup
alarm offers an earlier dispatch for the **entire** next wakeup batch. Every
member of that batch must be an ordinary inexact repeat, be ready according
to its existing policies, pass the background restriction check and stay in
the same repeat interval. The existing wakeup deadline must be within ten
seconds. The experiment passes over non-wakeup deferral and standalone,
alarm-clock, and privileged wakeup alarms. No new timer or polling is used.

## Results

| Six-cycle workload | Wakeup timer expiries, controls → experiment | Modeled CPU resumes, controls → experiment | Alarm dispatches, each | Modeled radio active time, controls → experiment |
| --- | ---: | ---: | ---: | ---: |
| Two overlapping wakeup repeats alone | 6 → 6 | 6 → 6 | 12 | 60 s → 60 s |
| Non-wakeup repeat while CPU is awake | 6 → 0 | 6 → 0 | 18 | 108 s → 60 s |
| CPU asleep at non-wakeup deadline | 6 → 6 | 6 → 6 | 18 | 60 s → 60 s |
| A member of the next wakeup batch is still ineligible | 6 → 6 | 6 → 6 | 18 | 108 s → 108 s |
| Late registration reuses the original deadline | 6 → 6 | 6 → 6 | 24 | 108 s → 60 s |
| Exact standalone wakeups | 12 → 12 | 12 → 12 | 24 | 108 s → 108 s |
| Delayed packets overlap independent traffic at their old time | 6 → 0 | 0 → 0 | 18 | 126 s → 162 s |

Both controls give the same results. [results.csv](results.csv) also reports
the policy, background restriction, and non-wakeup deferral cases. The replay
compares occurrence identifiers and repeat counts, checks wakeup delivery
windows and exact alarm timestamps, and checks that the experimental
advancement stays within ten seconds. The maximum observed advance was eight
seconds. The background-restricted repeat remains held in the fixture. After
its original deadline, subsequent batches can contain only the unrestricted
repeat.

Each period is 60 seconds. The regular non-wakeup deadline is at second 50,
with an independent one-second CPU-active period. The two wakeup repeats
normally share a deadline at second 58. For the radio calculation, the
modeled senders generate a packet at dispatch, and the model merges ten-second
intervals starting at each packet. Additional active radio power is assumed
to be a constant 0.5 W. In the awake-anchor example, this is 54 J → 30 J of
modeled incremental radio energy. In the regression example, the wakeup app
packets start eight seconds after dispatch, an independent packet is sent at
second 67, and the CPU is independently awake at the original deadline.
Moving the recurring deliveries forward extends the first radio-active
period into the independent packet's tail, raising incremental radio energy
from 63 J to 81 J with zero modeled CPU resumes in both variants.

Actual modem state transitions, packet timings, AP resume overhead, app
completion, alarm quotas, and Doze are device-dependent. This replay does
not use a suspend-capable kernel timer or measure physical power. It counts
completions at alarm dispatch and uses deterministic events to represent the
kernel timers and device activity. App wakeup attribution also changes
with dispatch time, which can affect other alarms sharing that app's quota.
The experiment stays in the replay. A generic AlarmManager alarm carries no
reliable signal that its recipient will send network traffic or when that
traffic will occur.

## Reproduce

Use Python 3 and a JDK supporting Java records. Supply frameworks/base
checkouts of AOSP Android 17 QPR2
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the fork at
`69370fa7df33d9098089894d4a58dc3d2fea3b38`.

```sh
python3 tools/battery-audit/heartbeats/replay.py /path/to/aosp /path/to/prior-fork
```

The runner compiles each revision's `Alarm.java`, `AlarmStore.java`,
`LazyAlarmStore.java`, and the relevant scheduling and dispatch methods from
`AlarmManagerService.java`. The experimental selector wraps the production
store selection only in the fork's experiment run. Fixture implementations
provide Android dependencies, application state, CPU activity and timers.
