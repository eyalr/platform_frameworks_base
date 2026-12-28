# Wi-Fi DTIM grace expiry

IpClient measures the IPv6 provisioning grace period in elapsed time. The original expiry message uses uptime, which stops advancing during suspend. A filtered Wi-Fi link with an IPv4 address can keep the conservative cap after the elapsed grace period if the processor resumes without a link or multicast-filter update.

IpClient keeps the time and caps from the existing provisioning policy. With a known BSSID, IPv4 address, multicast filtering, and no non-link-local IPv6 address, it also requests a non-wakeup elapsed alarm for the existing deadline. The alarm runs on IpClient's handler and reevaluates current link and multicast state. Lock acquisition, IPv6 acquisition, loss of IPv4, and stop cancel the alarm. Re-entering the eligible state before the deadline can rearm it for the same deadline. Listener identity guards callbacks already queued when an alarm is canceled. DHCP or static IPv4 success also reevaluates DTIM because the subsequent netlink snapshot can be identical.

The uptime fallback remains available because AlarmManager can batch non-wakeup alarms when the screen is off or postpone delivery in idle. The fallback starts in RunningState using the time remaining on the original deadline, so preconnection and stale-address cleanup do not restart grace. The winning expiry path cancels the other. The fast path adds up to one concurrent AlarmManager request, with allocation and Binder work to schedule it and potentially cancel it. It may deliver on an unrelated resume. An AlarmManager listener can hold ordinary dispatch resources while processing its callback. There is no new wakeup alarm. Wi-Fi's callback and native driver still decide how the maximum multiplier is implemented.

## Replay

Follow the [radio study](../radio-study.md#reproduce) to prepare the three source snapshots. Run from the framework fork root with Python 3 and JDK 21.

```sh
python3 tools/battery-audit/dtim/replay.py "$tmp/radio"
```

The [recorded replay](results.txt) shows the DTIM counts and energy estimates. The runner checks the pinned upstream and previous IpClient source hashes and compiles the cap selection, callback SDK guard, and relevant lifecycle, DHCP-success and expiry branches from all three source trees. It models Android's elapsed and uptime clocks and alarm delivery. The model covers first unrelated resume, indefinitely deferred alarm, stale listeners, stop and restart, late RunningState, overlays, missing BSSID, link-local mode, IPv6 disabled, ULA and GUA, IPv6 loss, and multicast lock acquisition and release.

A modeled quiet station receives 300 ms DTIMs and suspends after 3 s of uptime. It resumes at 23 s elapsed, with its 18 s grace expired. After a 1 s unrelated awake interval, it suspends for 60 s. The candidate applies the configured cap of 9 if the non-wakeup alarm is delivered at the first resume. The references still have cap 1 until uptime reaches 18 s.

| 60 s idle fixture | Upstream | Prior fork | Candidate |
| --- | ---: | ---: | ---: |
| Periodic DTIM listens | 200 | 200 | 22 |
| Periodic DTIM listens with 900 ms driver limit | 200 | 200 | 66 |
| Periodic DTIM listens with deferred alarm | 200 | 200 | 200 |
| Wakeup alarm requests | 0 | 0 | 0 |

At an assumed 10 ms awake per listen and 100 mW above sleep, the first two candidate rows correspond to 200→22 mJ and 200→66 mJ respectively. All variants model 1,333 listens and 1,333 mJ across a quiet hour once the cap has settled (4,000 listens at a 900 ms driver limit). Frame arrival, retry behavior, listening duration, and firmware support vary across networks and devices. No device power, audio/video traffic, or packet-loss measurement was made. The Android instrumentation regression checks the non-wakeup alarm and its deadline, lock cancellation and rearming, stale callback handling, and teardown. Running that test requires an Android test environment.
