# DHCPv6 address registration replay

The stable change makes the 15-second support cleanup non-wakeup. The tracker still enforces the elapsed deadline before transmitting, processing a reply, or handling an address update. A timely valid reply cancels the deadline and can re-arm a pending retry. Session checks reject callbacks already queued for an earlier connection. Registration and retry alarms still wake the device when needed.

The separate refresh experiment can transmit one later lifetime refresh after the tracker accepts a valid first-attempt reply for an already-due refresh within 50 ms of its send. Both addresses must have succeeded on their first attempts with the same prior send timestamp and must have more than 15 seconds of preferred and valid lifetime remaining. The companion must be due 2–5 seconds after its proposed early send. The companion uses its own IPv6 source, transaction ID, and current lifetimes. A reply to the advanced refresh cannot trigger another companion. Retries continue to draw independent jitter. [RFC 9686 §4.5](https://www.rfc-editor.org/rfc/rfc9686.html#section-4.5) · [RFC 9686 §4.6](https://www.rfc-editor.org/rfc/rfc9686.html#section-4.6)

## Reproduce

Stage the four NetworkStack source trees as described in the [radio study](../radio-study.md#reproduce). Run from the framework fork root.

```sh
python3 tools/battery-audit/addrreg/replay.py "$tmp/radio"
```

The replay compiles the complete tracker from `upstream`, `previous`, `timeout`, and `net` against simulated Android alarms, handler delivery, packets, and link properties. The production refresh desynchronization expression uses a fixed seed on the host. Across 512 seeds per case, the confirmed-support and unconfirmed-support no-reply traces preserve all initial and retry datagram times and fields. The 1.2-second lead is an unchanged refresh control. Other checks cover one or two valid replies, address removal, late and stale callbacks, a reply transaction collision across sessions, suppression and re-arming of deadline-crossing wake alarms, refresh lead, lifetime, and ACK age boundaries, proof from a prior first attempt, and selection of at most one companion.

[Recorded output](results.txt) reports 512 seeds per refresh case. The upstream, previous, and timeout-only trees have identical refresh sweep metrics. The timeout-only and refresh trees each remove one support-timer wake after an unconfirmed session finishes retries and remains suspended. Awake cleanup still occurs at the 15-second deadline.

## Refresh experiment results

Mean per confirmed two-address fixture at a 2-second lead, with immediate replies where the scenario allows them. Completion is measured from the first refresh dispatch.

| Scenario | Wake alarms, baseline → experiment | Datagrams, baseline → experiment | Modeled radio tail, baseline → experiment | Mean completion, baseline → experiment |
| --- | ---: | ---: | ---: | ---: |
| Both replies arrive | 2 → 1 | 2 → 2 | 600.0 → 300.0 ms | 2,000 → 0 ms |
| One reply per burst | 2 → 2 | 2 → 3 | 600.0 → 600.0 ms | 2,000 → 1,001.2 ms |
| First burst lost | 3 → 3 | 3 → 3 | 900.0 → 900.0 ms | 2,000 → 2,000 ms |
| First two bursts lost, or outage starts at the first dispatch and lasts 1,150 ms | 4 → 4 | 4 → 4 | 1,200.0 → 1,200.0 ms | 3,003.0 → 3,003.0 ms |
| First reply arrives, then subsequent traffic is lost until 1,150 ms after first dispatch | 2 → 3 | 2 → 4 | 600.0 → 900.0 ms | 2,000 → 3,001.7 ms |
| One reply per burst, second alarm 500 ms late in each arm | 2 → 2 | 2 → 3 | 600.0 → 600.0 ms | 2,500 → 1,501.2 ms |

The 3-second lead gives the same healthy wake savings. At both leads, the first-burst, first-two-bursts, and initial 1,150 ms outage cases match baseline. In the separate 2.5-second-lead RTT controls, a reply at 10 or 50 ms puts the second transmission 10 or 50 ms after the first, for a modeled radio tail of 310 or 350 ms versus 600 ms. At 51 or 300 ms the two transmissions stay at their original deadlines and the modeled tail stays at 600 ms.

With a 1-second slip on the second alarm at the 2-second lead, the experiment completed after the original companion deadline in 258 of 512 seeds. With the same slip, baseline completion was 3 seconds in all 512. A disconnect shortly after a qualifying reply at a 5-second lead adds one companion datagram. A disconnect before any reply leaves the original companion unsent.

These are event counts and an illustrative 300 ms radio-tail union. Packet airtime, actual suspend and radio activity, network loss, energy, and the prevalence of qualifying refreshes were unmeasured. The burst-loss cases explicitly control which sends receive a reply. The ACK gate removes the modeled regression from outages beginning before a qualifying reply. The experiment can still increase radio work after delivery conditions change immediately after that reply, so the timeout-only change remains the stable candidate.
