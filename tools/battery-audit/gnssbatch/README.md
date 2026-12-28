# GNSS batching reconfiguration

A successful GNSS batch configuration can switch from timer-driven delivery to waking when the hardware FIFO fills. An earlier framework alarm previously remained active and kept requesting short HAL flushes, which could keep that FIFO from filling. With the fix, each software alarm belongs to the active configuration. An earlier pending deadline can flush once after a switch to hardware batching, since the HAL can retain locations across reconfiguration. When both configurations use software alarms, the shorter pending deadline is preserved and later alarms follow the new interval.

## Replay

Run from the candidate checkout with Python 3 and OpenJDK 17 or later. Pass three framework checkout roots or paths to the individual `GnssLocationProvider.java` files. For example, with all three commits available locally:

```sh
provider=services/core/java/com/android/server/location/gnss/GnssLocationProvider.java
sources=$(mktemp -d)
git show "008444ab4b0b846a884dcbe6de97d8d5cd4e7451:$provider" > "$sources/upstream.java"
git show "080151fb57a0237e1917680aab92bd17c7d0076d:$provider" > "$sources/prior.java"
python3 tools/battery-audit/gnssbatch/replay.py \
    "$sources/upstream.java" "$sources/prior.java" "$provider"
```

The replay extracts and compiles the request, batching, flush and batch-report methods from each revision. A deterministic clock, identity-keyed alarms and a 60-location HAL FIFO let the same scenario run against all three versions. The original work source and alarm tag are checked. The simulated HAL retains locations across successful starts and leaves its state intact if a start fails.

The main workload starts with a five-second location interval and a 30-second maximum delivery delay. At 12 seconds the delay rises to 300 seconds, so 60 locations fit within the requested delay. At 18 seconds it rises again to 330 seconds. At 612 seconds the workload stops and checks all buffered locations are delivered in order.

| Revision | Alarm programs | Software wakeup alarm deliveries | Timer-driven HAL flushes | FIFO-full reports | HAL starts | HAL stops | Locations received |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Upstream | 21 | 20 | 20 | 0 | 3 | 1 | 122 |
| Existing fork | 21 | 20 | 20 | 0 | 3 | 1 | 122 |
| Candidate | 2 | 1 | 1 | 1 | 3 | 1 | 122 |

A second replay runs through 3,630 seconds, including an hour after the carry-over flush. All 726 locations were delivered in each revision before stopping the provider.

| Revision | Software wakeup alarm deliveries | FIFO-full reports | Total software alarm deliveries plus FIFO-full reports |
| --- | ---: | ---: | ---: |
| Upstream | 121 | 0 | 121 |
| Existing fork | 121 | 0 | 121 |
| Candidate | 1 | 12 | 13 |

The two locations buffered before the first transition are delivered at 30 seconds in all revisions. The replay also checks steady software batching, hardware-to-hardware reconfiguration, failed starts, explicit flush callbacks including empty batches, shorter and longer deadlines, repeated requests, and stale delivery after replacement, stop and restart.

Counts describe activity in the host replay. Device suspend behavior, vendor HAL behavior and energy consumption require device measurements.
