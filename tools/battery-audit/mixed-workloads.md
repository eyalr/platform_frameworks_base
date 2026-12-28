# How much of the battery signal survives other traffic?

The isolated tests are useful for catching a missed deadline, a duplicate packet or an obsolete timer. They deliberately trigger each condition. They cannot tell us how often it occurs or whether the processor and modem were already awake. The largest percentages describe the cost of individual operations. Applying them to the whole phone would overstate the savings.

This rerun uses the existing Android changes without modifying app APIs or production behavior.

| Evidence | What it establishes | What still needs a phone |
| --- | --- | --- |
| Host execution of Android logic, APF bytecode and UDP loopback | Which requests, callbacks and packets change, and whether required work survives | Actual app usage, supported hardware and incident rates |
| Shared timelines for network traffic and processor activity | How much modeled active time overlaps, including cases where a change costs more | Actual suspend transitions, carrier policy, transmit power and energy |
| [Counterbalanced study](energy/README.md#counterbalanced-phone-study) | The analysis and rejection rules passed tests with fixture data | All physical measurements |

## Cellular

The [periodic sync stress test](periodicsync/README.md) forces an ineligible request to interrupt each of six transfers. Both baselines start the adapter 12 times. The candidate starts it six times and completes the same six transfers with the same content digest. The five-second-tail estimate falls from 26.99 J to 17.19 J for the six conflicts on an otherwise idle modem. That 36% figure describes the forced workload.

The [mixed replay](mixedradio/README.md) places **one** such conflict into each observed packet timeline. It compares the same placement in both arms and merges overlapping periods of modeled radio activity. The primary windows span 15 minutes. Each device receives equal weight. The dense check averages 1,200 possible placements within each trace before comparing devices. Those placements are repeated analyses of one capture.

| Background, five-second tail | Mean active seconds before → after | Change in modeled radio starts | Modeled radio energy saved per conflict |
| --- | ---: | ---: | ---: |
| No background traffic | 14.000 → 9.000 | −1.000 | 1,600 mJ |
| Idle capture | 505.429 → 503.322 | −0.273 | 659 mJ |
| Mixed-use capture | 784.925 → 784.291 | +0.030 | 187 mJ |

The last two rows include background activity. The model uses the clustered placement grid, 300 mW during modeled activity and 100 mJ per start. This comparison excludes payload costs. The original stress estimate also charged per byte. Modeled active time falls about 0.42% on idle traces and 0.08% on mixed traces. These fractions apply to radio activity within a window containing a conflict. The ordinary sync control is unchanged.

The mean active time decreased on all ten devices in each condition on the dense grid. Individual placements can still cost more. A transfer that finishes sooner can leave a gap before the next packet, causing a second radio start. With only 12 placements, one device mean in each condition increased. The [full captures](mixedradio/results/probait_full/sync_phases.csv) showed mean savings of 2.25 seconds idle and 1.02 seconds mixed. In mixed use, the modeled start count changed by −0.018 instead of +0.030. The direction of this small count difference depends on the observation window.

The [four-service replay](mixedradio/README.md#results) also exercises network time, GPS assistance data and IPsec. Fixing failed keepalive migration restores required packets to the current endpoint. With clustered events and a five-second tail, those restored transmissions add a mean 6.76 active seconds on idle traces and 2.14 seconds on mixed traces. Ordinary and failure-recovery controls are unchanged. A hypothetical mix with 1% stale-work and 1% restored-keepalive cases changes sign when the services move apart. There is no stable aggregate saving to extrapolate from that mix.

### Input data and scope

The [ProBait authors](https://github.com/questorbyte/cellular_network_dataset/tree/86d6c1ddb1f444816fe3a6049e10925a58fa1825) released the packet dataset under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It covers ten devices on 4G and 5G, with stationary and moving participants and both Android and Apple hardware. We used elapsed packet times as a common background for the Android replay. The [importer](probait/README.md) verified all 20 source blobs and kept 999,641 arrivals across the first 900 seconds of each capture and 1,833,959 across the full set. Millisecond ties are preserved. The original files and individual packet traces stay local.

The windows begin with each capture's first packet. The longest gap between retained arrivals exceeds seven minutes in the fixed windows and fourteen minutes in the full traces. A gap could reflect silence or incomplete observation. Packet times alone cannot establish Android event eligibility, signal strength, modem state or battery drain. The full windows reuse the same captures and provide a sensitivity check.

## Wi-Fi and the application processor

The [timed packet replay](apf/wifimix/README.md) uses generated Wi-Fi traffic, the production APF compiler and AOSP's native interpreters. It tests 11 profiles, eight timing seeds each and three revisions, for 267,000 packet interpretations. It checks responses, required deliveries, fallback behavior and filter replacements. A separate model merges delivery times with unrelated awake windows. These are median paired reductions per generated hour with 250 ms residence per delivered packet.

| Profile | Fewer host deliveries vs earlier fork | Fewer modeled resumes vs upstream | Fewer modeled resumes vs earlier fork | Less awake time vs earlier fork |
| --- | ---: | ---: | ---: | ---: |
| Quiet, MLDv2 queries present | 29 | 33 | 29 | 7.25 s |
| Mixed | 29 | 63 | 27.5 | 6.875 s |
| Busy | 29 | 72.5 | 13 | 3.25 s |
| Quiet without queries | 0 | 4.5 | 0 | 0 s |
| Full existing MLD offload or legacy APF | 0 | 0 | 0 | 0 s |

The earlier APF fork already filters unrelated multicast reports. Raising the assumed processor residence to five seconds reduces incremental savings to 28, 22 and 6 modeled resumes per hour in the first three profiles. For legacy and fully offloaded profiles, the candidate executes 16–18 more APF instructions per hour than upstream without changing delivered packets or replies. Actual firmware and host energy remain unmeasured.

The [combined screen-off replay](energy/wakemix/README.md) uses one 612-second location session, a no-demand idleness check and one canceled last alarm in a synthetic two-hour window. The candidate delivers the same 122 fixes. With one-second residence it reduces modeled resumes from 26 to 8 and awake time from 37.5 to 19 seconds. Most of the benefit comes from GNSS batching. A packet arrives half a second after the canceled alarm's deadline, so disarming that alarm saves half a second and no additional resume. Moving the deadline clear of the packet saves one more resume. Short-idle, explicit-demand, no-opportunity and always-awake controls show no gain.

## Regression checks

The rerun covered 13,440 matched cellular comparisons for each capture length plus 4,704 synthetic comparisons. A repeat after tightening the NTP event export reproduced all 31,584 comparison rows. These totals span parameter choices and reused inputs. They are useful for detecting drift in the benchmark and do not represent independent phone trials. The dense phase checks run separately.

All 77 Python tests across the following six directories passed. Run each directory separately so its host fixtures and Python imports are isolated.

```sh
set -eu
for suite in energy probait apf/wifimix energy/wakemix mixedradio apf; do
  python3 -B -m unittest discover -s "tools/battery-audit/$suite"
done
```

| Source replay | Rerun result |
| --- | --- |
| [JobScheduler deadlines](deadlines/README.md) | 35 → 4 simulated wakeup callbacks with all five completion times unchanged |
| [Idleness](idledemand/README.md) and [last alarm](disarm/README.md) | 100 → 0 idleness deliveries without demand, 100 → 100 with explicit or flexible demand. Disarm removes the stale expiry and preserves the non-wakeup timer. |
| [GNSS FIFO](gnssbatch/README.md) | Over the steady hour, 120 software wake signals become 12 FIFO reports. The complete 3,630-second replay delivers 726 fixes in all three arms. |
| [Network time](ntpwire/README.md) | Across ten successful localhost trials per arm, 20 → 10 requests. Both rejected-reply and timeout controls retain 20 requests. |
| [GPS assistance](mobiledata/README.md) | Each stale reconnect avoids one duplicate 65,536-byte cellular download. The [retry suite](psds/run_host.py) also passes. |
| [IPsec](keepalive/README.md) | A late callback after replacement sends 4 → 0 packets to the retired endpoint. Failed replacement fallback restores packets at 50, 100 and 150 seconds on the current endpoint. |
| [APF capacity](apf/README.md) | 1,827 programs checked across 203 budgets, three APF targets and three arms. At 2 KiB, APF v6 retains 3 → 6 router filters in the isolated fit test. |
| [DTIM and IPv6 registration](radio-study.md) | In the first qualifying minute, 200 → 22 modeled listens, or 66 with a 900 ms firmware limit. Deferred expiry and the settled hour are unchanged. Unsupported IPv6 registration needs one fewer wakeup alarm for cleanup. |
| [Experimental DHCPv4 batching](txbatch/README.md) | Six renewals yield 12 → 6 modeled radio bursts with early traffic and 7 → 11 with traffic at the original phase. This experiment remains separate. |
| [Experimental recurring alarm alignment](heartbeats/README.md) | The favorable case drops from 108 to 60 modeled radio seconds. The overlap counterexample rises from 126 to 162 seconds while both arms complete 18 events with zero modeled resumes. This experiment also remains separate. |
| [Framework and Launcher host checks](smoke4/README.md) | The suite passed using pinned sparse sources. A held 120 Hz stretch still uses 120 → 2 recordings, while the ordinary scrolling case stays at 40. |

Use the linked folders for exact inputs and rerun commands. The tested production revisions are [framework](https://github.com/eyalr/platform_frameworks_base/commit/099dc18919e35d0432fab157d771bc3689cd92eb), [NetworkStack](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/61e79586ceb1f46bb369225d758334e39611f353) and [IPsec](https://github.com/eyalr/platform_packages_modules_IPsec/commit/3c039a98639cabb0036dcc83db3294185882bf12). Upstream is Android 17 QPR2. Each earlier-fork comparison uses the source revision relevant to that feature. Summing rows would count some of the same wakeups and radio time more than once.

## What would establish a battery-life improvement?

Run the [field study](energy/README.md#counterbalanced-phone-study) on one unplugged phone with matched workloads and a prespecified primary metric. The default two cycles cover each order of the three builds twice, or 12 blocks and 36 windows. The harness checks boot and host chronology, temperature, charge, job identities, offer timing and completed work. It also reports completion latency and budget misses. Inspect those outcomes even when the energy metric improves. An unchanged meter reading cannot resolve consumption. The study suppresses such readings and refuses a primary result with a missing metric.

For an everyday estimate, record how often the optimizations actually fire during a representative idle and mixed-use workload. Include sessions with no eligible work. Use paired whole-device charge or calibrated energy over the same completed work, and report uncertainty against each baseline. No Android image, hardware power rail, physical modem or handset battery result is part of this host run.
