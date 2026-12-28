# DHCPv4 renewal batching experiment

Hold back the IPv4 patch from default rollout. In the replay, a one-time early ACK shifted subsequent renewals onto a different phase. That helped when other periodic traffic lined up with the new phase and added wake timestamps when it lined up with the original phase. A disconnect between early delivery and T1 also added one unnecessary DHCPREQUEST.

The [experiment patch](experiment.patch) gives the first default IPv4 renewal on Wi-Fi a window ending at the existing T1. It applies only to an initial ACK with neither T1 nor T2 and at least two hours of effective lease life remaining. The window is the smaller of two minutes and one sixty-fourth of the remaining lease. It uses the existing wakeup alarm slot, keeps T2 and expiry at their existing times for that lease, and arms exact alarms after a refresh, rebind, or renewal. An alarm callback posted before leaving Bound is ignored after cancellation, including after a new connection installs its own listener.

The NetworkStack manifest uses the core `android.uid.networkstack` UID. AlarmManagerService exempts core callers from minimum inexact windows and grants unrestricted delivery while idle to core alarms without a work source. Exact direct alarms receive `FLAG_STANDALONE`. A windowed direct alarm can share delivery when a compatible wakeup deadline falls inside its window. A non-wakeup event or a standalone wakeup in the window does not qualify. The application UID check uses exact alarms on builds where the package runs outside the core UID range. The IpClient experiment identifies Wi-Fi by the initial BSSID already captured in provisioning state. Provisioning without a BSSID uses the exact path.

## Replay

Stage the inputs as described in the [radio study](../radio-study.md#reproduce). Run from the fork root. The replay reads the baseline trees, applies the experiment patch to temporary copies, and removes the copies on exit.

```sh
python3 tools/battery-audit/txbatch/replay.py \
  --upstream-networkstack "$tmp/radio/upstream" \
  --previous-networkstack "$tmp/radio/previous" \
  --upstream-framework "$tmp/upstream" \
  --previous-framework "$tmp/framework-previous"
```

The host replay compiles scheduling, state exits, and renewal/retry excerpts from the previous, upstream, and patched DhcpClient sources with the actual WakeupMessage and both LazyAlarmStore versions. The fixture supplies the handler, clock, state transitions, and scripted DHCP replies. It counts distinct scheduled wake timestamps and transmit bursts, using a hypothetical three-second radio tail. Actual device wake and radio behavior depend on suspend state, firmware, and other traffic.

[Recorded replay output](results.txt) shows identical results for the two baseline clients and both alarm stores.

| Scripted case | Baseline → candidate wake times | Baseline → candidate modeled radio bursts | Baseline → candidate DHCPREQUESTs |
| --- | ---: | ---: | ---: |
| Compatible Wi-Fi wake 60 seconds before original T1 | 2 → 1 | 2 → 1 | 1 → 1 |
| Standalone wake at the same early offset | 2 → 2 | 2 → 2 | 1 → 1 |
| Compatible wake, then disconnect before original T1 | 1 → 1 | 1 → 1 | 0 → 1 |
| Compatible wake, pre-DHCP action delays transmission by six seconds | 2 → 1 | 2 → 2 | 1 → 1 |
| Six renewals with other Wi-Fi traffic aligned to the early phase | 12 → 6 | 12 → 6 | 6 → 6 |
| Six renewals with later Wi-Fi traffic aligned to the original phase | 7 → 11 | 7 → 11 | 6 → 6 |
| Unanswered renewal with slow retransmissions through rebind and expiry | 18 → 17 | 17 → 16 | 16 → 16 |

Controls cover absent partners, a non-wakeup event, threshold and very long leases, infinite leases, explicit T1 and T2, other transports, application UIDs, disconnect before the compatible wake, roam refresh, and a stale listener delivered after restart. The unanswered lease control checks the existing T2, expiry, and retry calculation.

The bundled Kotlin window boundary test requires Android instrumentation and was unrun. The replay uses an alarm service and network fixture, so the counts describe the scripted scenarios. Device energy, battery life, and the prevalence of either periodic alignment remain unmeasured.
