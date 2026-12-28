# Disarm an orphaned elapsed-realtime wakeup

AlarmManager programs both RTC and elapsed-realtime wakeup alarms on the
elapsed-realtime wakeup timerfd. Removing the last wakeup from the alarm store
used to leave its deadline in the kernel. The service now disarms an outstanding
wakeup deadline when neither an alarm nor a user-start request needs it. An
elapsed one-shot deadline needs no disarm syscall. A replacement alarm is
inserted and its alarm-clock information is refreshed before reprogramming the
kernel. The existing user-start policy still decides whether to retain a start
request when its associated alarm clock is removed.

The JNI disarm operation uses a zero `itimerspec`. Normal scheduling still
interprets a zero deadline as immediate delivery. The native wait path still
evaluates notifications already returned by epoll, including a cancellation
racing the read. A failed set leaves the previously programmed deadline tracked.
A failed disarm leaves it tracked for a subsequent reschedule. The handler
fallback does not issue a native disarm.

## Replay

Run on Linux with Python 3, Java and javac, and a C++17 compiler. Supply source
trees for upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, the prior fork
`080151fb57a0237e1917680aab92bd17c7d0076d`, and the candidate.

```sh
python3 tools/battery-audit/disarm/replay.py /path/to/upstream /path/to/prior /path/to/candidate
```

The replay compiles each revision's Java reschedule method against fixture
stores and routes its timer operations through that revision's C++ timer
methods. It measures epoll expiries on independent Linux `CLOCK_BOOTTIME`
timerfds. Java injects arm and disarm errors to test the service's accounting.
Each case also checks that a normal zero deadline still expires immediately.

| Case | Upstream | Prior fork | Candidate |
| --- | ---: | ---: | ---: |
| Cancel last wakeup | 20 wakeup expiries | 20 | 0 |
| Cancel last wakeup with a non-wakeup alarm pending | 20 wakeup expiries | 20 | 0 |
| Non-wakeup expiries in the same case | 20 | 20 | 20 |
| Cancel one of two wakeups | 20 wakeup expiries | 20 | 20 |
| Preserve previously armed user-start deadline | 20 wakeup expiries | 20 | 20 |
| Already elapsed and queued | 20 wakeup expiries | 20 | 20 |
| Disarm operations after natural expiry | 0 | 0 | 0 |

The replay runs 20 rounds per case and revision by default. See
[results.csv](results.csv) for timer set, disarm, retry, and fallback controls.
The host timerfds measure expiration and readiness. Measuring suspend wakeups or
battery energy requires a device with the native Android wakeup clock.

Platform tests in `AlarmManagerServiceTest` exercise cancellation alongside a
non-wakeup alarm, replacement, user-start preservation and removal, and natural
delivery.
Run them from an Android build environment with
`atest FrameworksMockingServicesTests:AlarmManagerServiceTest`.

## Retiring a deferred non-wakeup deadline

AlarmManager can set a `CLOCK_BOOTTIME` timer to check a batch of alarms
deferred while the screen is off. When the last deferred alarm is canceled or
the batch is delivered earlier, the service reconciles that deadline with the
remaining work. A future deadline stays available when it can still deliver
another alarm whose window has opened. An elapsed one-shot can still have a
readiness event queued for normal alarm evaluation.

Both elapsed-realtime timer types can reuse an identical future deadline
after a successful native set. The service retains ordinary canceled non-wakeup
deadlines, allowing a replacement at the same time to reuse the timer without
a disarm and another set.

Use upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, prior fork
`752dd975582772bd55a3814d444b14d5f818a041`, and the working tree with this change.

```sh
python3 tools/battery-audit/disarm/nonwakeup_replay.py /path/to/upstream /path/to/prior /path/to/candidate
```

The replay compiles each revision's service and alarm-store methods for alarm
scheduling, cancellation, replacement, screen transitions, background release,
and kernel-event evaluation. Stubbed Android services provide alarm dispatch
callbacks and a manual elapsed clock. The fixtures assert dispatch order and
elapsed delivery times, including the inexact-window case and wakeup batching
slop. Injected failures check earlier sets, same-deadline retry, and disarm
retry. The driver-absent fixture verifies handler scheduling.

The C++ replay uses that revision's native timer methods and independent Linux
`CLOCK_BOOTTIME` timerfds. It verifies the kernel's armed state, makes due
timerfds ready on each synthetic clock step, and checks the readiness mask
returned by the native wait method. CSV readiness counts are per timer type.
The empty evaluation column records increments to the service's existing
false-wakeup counter on its delivery branch. This setup measures avoidable
timer readiness and alarm-thread work in the host fixtures. A non-wakeup timer
does not resume a suspended processor. Device suspend transitions, power, and
battery runtime require device measurements.

| Scenario | Upstream non-wakeup readiness | Prior | Candidate |
| --- | ---: | ---: | ---: |
| Deferred batch delivered with a wakeup alarm | 40 | 40 | 20 |
| Deferred batch delivered when the screen turns on | 40 | 40 | 20 |
| Last deferred alarm canceled | 40 | 40 | 20 |
| Background release drains the deferred batch | 40 | 40 | 20 |
| Screen turns on with a remaining window already open at the old deadline | 40 | 40 | 40 |
| Screen turns on with a remaining window that opens after the old deadline | 60 | 60 | 40 |

There are 20 rounds per scenario. With two retained alarm deadlines,
the repeated-reschedule fixture reduced successful native sets from 220 to
80 across those rounds. The fixture includes both unchanged future deadlines
and deadlines already due. See [nonwakeup-results.csv](nonwakeup-results.csv)
for all scenarios and counters. The [timer programming benchmark](../timerprogram/README.md)
compares thread CPU cost with real Linux timerfds, including repeated cancellation
and workloads where every deadline changes.
