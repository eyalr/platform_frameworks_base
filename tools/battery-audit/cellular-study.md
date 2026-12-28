# Cellular activity during a network switch

Android's GNSS helper and time detector can both decide that a network time sample is stale.
The first request may still be in flight when the second caller starts waiting for the same lock.
The [framework change](https://github.com/eyalr/platform_frameworks_base/commit/1a425b25b4cac55a77dffbf80e57ae1f4e4028a1)
lets the waiting caller use a newly published sample that satisfies **its own** freshness limit.
This can avoid a cellular transfer if the first request succeeded over Wi-Fi. Both services
still run. Explicit refreshes remain unconditional. App APIs and polling intervals are unchanged.

## Measured packet counts

The [loopback test](ntpwire/README.md) uses Android's SNTP client and a local UDP server.
Each entry is the number of requests received and replies sent in ten forced overlaps.
Each datagram carried 48 bytes of UDP payload. GNSS started first.

| First exchange | AOSP Android 17 QPR2 | Prior fork | Updated fork |
| --- | ---: | ---: | ---: |
| Valid time | 20 / 20 | 20 / 20 | 10 / 10 |
| Unsynchronized server | 20 / 20 | 20 / 20 | 20 / 20 |
| No response | 20 / 10 | 20 / 10 | 20 / 10 |

The valid case saved 960 bytes of request and reply payload in ten overlaps.
The time detector received a valid suggestion in all 90 trials. In both failure cases
the second exchange succeeded and GNSS retained its retry. See the [raw counts](ntpwire/results.csv).

## Modeled cellular exposure

The [source replay](ntp/README.md) runs both caller orders with a mixture of stale and empty
caches. Across all three trees, two orders, four route pairs and three tail assumptions,
it forced 7,200 successful overlaps. The table uses 100 overlaps per row per build for one
order with a five-second tail. Reversing the callers gave the same counts. Both baselines
produced identical results. The [full matrix](ntp/results.csv) includes one- and ten-second tails.

| First request → waiting caller | Cellular requests, either baseline → updated | Modeled idle-to-active transitions | Modeled active time | Illustrative extra energy |
| --- | ---: | ---: | ---: | ---: |
| Wi-Fi → cellular | 100 → 0 | 100 → 0 | 515 → 0 s | 92.7 → 0 J |
| Cellular → cellular | 200 → 100 | 100 → 100 | 530 → 515 s | 95.4 → 92.7 J |
| Cellular → Wi-Fi | 100 → 100 | 100 → 100 | 515 → 515 s | 92.7 → 92.7 J |
| Wi-Fi → Wi-Fi | 0 → 0 | 0 → 0 | 0 → 0 s | 0 → 0 J |

Each trial starts with an idle modem. A cellular exchange takes 150 ms. Each request and
reply restarts the assumed tail. Multiplying the union of active intervals in seconds by
an illustrative 0.18 W above idle gives the last column. A modem already active for other
traffic may save no transitions or energy. A fresh cache or a single caller has no duplicate
request to remove. The frequency of this race on a real phone is unknown.

These tests measured neither CPU resumes nor modem energy. Both workers still start and the
GNSS wake lock is still acquired and released. Any effect on wakeups depends on when replies
arrive relative to suspend. No daily battery-life percentage follows from this test.

## Why ready jobs still run

A separate [JobScheduler experiment](https://github.com/eyalr/platform_frameworks_base/tree/perf/android17-cellular-handoff/tools/battery-audit/jobcoalesce)
checked a job that was ready on Wi-Fi and switched to idle cellular before dispatch.
With an unrelated transfer at 40 seconds, waiting let the job share the radio and saved
17 modeled active seconds, at a cost of 39.9 seconds of completion latency. When the job
ran alone it took 1,863 seconds instead of 1.1 seconds, kept one wakeup-capable deadline
delivery and saved no radio time. Both cases completed the same 128 KiB transfer.
The battery branch keeps the prior dispatch policy.

## Reproduce and validate

Use JDK 21 and Python 3.10 or later. From a checkout of this branch containing the tools,
point the three variables at separate `frameworks/base` checkouts of the revisions below.
The stock tree also supplies the three pinned SNTP client source files.

| Variable | Commit |
| --- | --- |
| `stock` | `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` |
| `prior` | `1a5a8b512e0662a139b25159df166baaa8b39d93` |
| `candidate` | `1a425b25b4cac55a77dffbf80e57ae1f4e4028a1` |

```sh
python3 -B tools/battery-audit/ntp/replay.py "$stock" "$prior" "$candidate" --rounds 100
python3 -B tools/battery-audit/ntpwire/replay_udp.py "$stock" "$stock" "$prior" "$candidate" --rounds 10
python3 -B -m unittest discover -s tools/battery-audit/energy
```

For a device comparison, run [the Android tests](ntp/README.md) first. Use matched builds
on one device and match the number of successful time suggestions and GNSS injections.
Include a steady cellular connection, a route change, isolated callers, and a failed first
request. Measure ordinary screen-off runs separately to establish how often overlap occurs.
The [measurement procedure](energy/README.md#wi-fi-and-modem-activity) now records mobile
radio timer starts, active time, and directional traffic counters alongside available energy
meters. Compare those with suspend cycles and wakeup attribution. BatteryStats timer starts
alone cannot establish physical modem transitions. No device or Android system build was
available for this study.
