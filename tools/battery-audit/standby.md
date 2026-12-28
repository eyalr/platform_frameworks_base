# Screen-off display and sensor work

The regular minute tick still runs while the always-on display is visible. The host replay
checked all 480 minute boundaries over eight hours. It also checked that no ticks ran over
eight hours with the display paused. The changes affect late deliveries, unnecessary sensor
retries and registration failures.

The controls are Android 17 QPR2 at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` and the
previous battery branch at `fc47cfc969b471dbfbc4f59bccc283af7fca5047`. Both controls gave the
same results below. Each linked replay runs production Java code with deterministic clocks
and substitutes for Android services.

| Controlled input | Upstream and previous branch, each | Updated branch |
|---|---:|---:|
| [Minute callbacks](aodminute/README.md) over five minutes after direct service destruction without a finish transition | 5 | 0 |
| Alarm callback dispatched after the display hides, nominal display wake lock | 100 ms | 0 ms |
| [Proximity deadlines](proximity/README.md) delivered after 120 prompt sensor results | 120 | 0 |
| Secondary activations over 60 disagreements cleared by the primary sensor | 120 | 60 |
| [Motion detector lock](stationary/README.md) when initial registration fails synchronously | 30 s | 0 s |
| Motion detector lock when the second registration fails | 30 s | 7.52 s |
| Successful stationary or rotated check | 126 samples in 10.04 s | 126 samples in 10.04 s |

These motion rows use the original Handler restart. The later
[motion gap replay](motiongap/README.md) tests the controller's suspend policy separately.
On an eligible check with on-time delivery, the detector holds its lock for 5.04 s of the
same 10.04 s interval. This adds one wakeup alarm between measurements.

The display alarm can wake the processor. Discarding a callback that has already been
dispatched cannot undo that wakeup. The proximity timers use a Handler and can wait through
suspend. The replay counts their callbacks and sensor activations separately. It also
checks that persistent disagreement still triggers retries at five-second intervals and that
an old timeout cannot consume a newer check.

The detector now retires its 30-second watchdog once under its lock. A queued watchdog
from a stopped check cannot shut down its replacement. In a separate stress test with no
sensor readings, the previous code cut off the replacement immediately. Giving the second
request its own full timeout increased combined lock time from 30 to 60 seconds.

## Device validation

Use the [paired measurement protocol](energy/README.md) with the same device and builds from
all three revisions. Separate ordinary standby from forced failures. Keep display visibility,
proximity transitions and notifications matched. Compare completed motion decisions, visible
minute updates, gesture results, partial wake lock duration, suspend exits and power rails.
Use the [alarm diagnostic](energy/frameworkalarms/README.md) to check `doze_time_tick`
deliveries separately from physical resumes. Check a normal finish as well as direct teardown.

The host fixtures establish callback counts, lock lifetimes and decision timing in the given
scenarios. They cannot determine how frequently these conditions occur or how much energy
a phone would save.
