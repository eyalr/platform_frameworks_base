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
