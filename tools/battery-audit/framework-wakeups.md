# Framework wakeups during screen-off use

These checks compare Android 17 QPR2 at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`,
the previous battery branch at `f8b030bf3e7a7be00897169fecee3bc3605e2255` and the
candidate. The relevant production input files matched between the first two
commits. The replays use a host JVM with deterministic clocks and service substitutes.

| Scenario | Upstream | Previous branch | Candidate |
|---|---:|---:|---:|
| [Wakeup deliveries for ten isolated clips](audioalarms/README.md) with legacy monitoring disabled | 10 | 10 | 0 |
| Required monitored headphone checks, three intervals and stop | 4 | 4 | 4 |
| [Stationary observer alarm deliveries](idlealarms/README.md) across ten scenarios per alarm style | 11 | 11 | 5 |
| [Notifications with 16 overdue expirations](notificationttl/README.md), alarm deliveries | 16 | 16 | 1 |
| Notification callbacks for 16 distinct keys sharing a deadline | 1 | 1 | 16 |
| [Hardware triggers still armed](dozesensors/README.md) after disable and teardown, one per affected trigger | 2 | 2 | 0 |
| [Nominal AOD wake lock time](aodrefresh/README.md) after display hides at 150 ms | 600 ms | 600 ms | 250 ms |

## What the changes preserve

Audio still checks listening time when the safe-volume limit is overridden. If configuration
restores that state, a pending check becomes a wakeup alarm at its original deadline.
Changing alarm type can require an extra replacement. Already sent broadcasts may still run
a stream query. A superseded broadcast cannot update the current accounting timer.

The stationary alarms belong to observers. A last unsubscribe cancels those alarms without
turning off a sensor that ordinary Doze needs. Deep and light maintenance, sensing fallback
and location timeouts retain their deadlines. Current job activity cannot establish whether
work will become eligible when the idle gate opens. The ten scenarios include synthetic
motion without a usable sensor and a timeout already dispatched when its listener leaves.

The [notification worker check](notificationttl/worker/README.md) covers both values of
the flag-checking switch. Expiration claims become invalid when a notification is reposted.
Time-based batching drains only entries already due. It preserves future deadlines.

Quick pickup and under-display fingerprint long press unregister when no longer configured.
Events already queued can finish. An older callback cannot clear a newer registration.
The regular visible display tick and 100 ms release grace are unchanged. A canceled
500 ms refresh saves lock time only when no other hold covers it.

## Relating alarm counts to energy

[Packet overlap sensitivity](energy/frameworkmix/README.md) combines the isolated audio
workload with 41 previously normalized captures, each at 120 starting offsets. With one
second of assumed activity per packet and alarm, deferring the unnecessary wakeup to
the next modeled active interval gives these mean differences per placement.

| Background | Capture duration | Fewer modeled resumes | Less modeled CPU awake time |
|---|---:|---:|---:|
| Cellular idle traffic | 900 s | 4.21 | 4.56 s |
| Cellular mixed traffic | 900 s | 2.19 | 2.71 s |
| Wi-Fi downlink | 600 s | 1.32 | 1.51 s |

An already-awake control shows no change. At 250 ms one Wi-Fi placement saved 13 ms
and added one modeled resume. This occurred at exact endpoint equality and vanished
with a one-millisecond shift in either direction. The sensitivity report retains the case.

These are conditional estimates of host activity. No radio behavior changed in this replay.
No hardware resume count, energy reading or typical battery percentage follows from it.
Use the [nine-tag diagnostic](energy/frameworkalarms/README.md) to count selected deliveries
and the [measurement protocol](energy/README.md#count-kernel-suspend-cycles-and-selected-alarm-deliveries)
to measure suspend cycles, screen-off awake time and available rails in paired device runs.
Use separate traces for attribution. Count a shared suspend exit once.
