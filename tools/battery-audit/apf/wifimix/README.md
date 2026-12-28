# Mixed Wi-Fi replay

The benchmark runs generated Ethernet traffic through Android NetworkStack's APF compiler and AOSP's native APF interpreters. It reports host deliveries, firmware replies, executed APF instructions and RA-driven program installations. A separate timing model estimates application-processor resumes and awake residence using the actual delivery timestamps from each replay. Physical suspend transitions, power, charge and Wi-Fi airtime are unmeasured.

## Results

Across 11 profiles and eight matched generated hours per profile, the three arms processed 267,000 packet arrivals. All interpreter fixtures and nine timing tests passed. The main quiet, mixed and busy profiles each had a median of 29 fewer host deliveries against the pre-quiet fork. With a 250 ms residence, the median paired reduction in modeled resumes was 29, 27.5 and 13 per hour respectively. The underlying background schedule already accounted for a median 9.8 seconds awake in quiet, 150 seconds in mixed and 1,937 seconds in busy.

| Profile | Host deliveries upstream / pre-quiet / current | Modeled resumes saved vs upstream | Modeled resumes saved vs pre-quiet | Awake seconds saved vs pre-quiet | Illustrative mJ saved vs pre-quiet |
| --- | ---: | ---: | ---: | ---: | ---: |
| Quiet | 73 / 67 / 38 | 33 | 29 | 7.250 | 64.96 |
| No querier | 44.5 / 38 / 38 | 4.5 | 0 | 0.000 | 0.00 |
| Mixed | 500 / 453.5 / 425 | 63 | 27.5 | 6.875 | 61.58 |
| Busy | 2252 / 2045.5 / 2016.5 | 72.5 | 13 | 3.250 | 28.96 |
| Mixed querier | 501 / 454.5 / 444.5 | 45 | 9 | 2.250 | 20.15 |
| Capacity | 667 / 660 / 660 | 7 | 0 | 0.000 | 0.00 |
| Short PIO | 611.5 / 565 / 429.5 | 158 | 125.5 | 31.919 | 284.87 |
| Short PIO, minimum off | 611.5 / 565 / 536.5 | 61.5 | 27 | 6.857 | 61.00 |
| Full MLD v6 | 425 / 425 / 425 | 0 | 0 | 0.000 | 0.00 |
| Full MLD v6.1 | 425 / 425 / 425 | 0 | 0 | 0.000 | 0.00 |
| Legacy v4 | 595.5 / 595.5 / 595.5 | 0 | 0 | 0.000 | 0.00 |

The table reports medians across seeds. Savings are calculated within each seed before taking the median. The upstream comparison includes the pre-quiet fork's MLDv2 report filtering. That accounts for host delivery changes even when the current query offload finds nothing to do. The pre-quiet and current arms match on packet deliveries and APF work in the no-querier, capacity, full MLD and legacy controls. Compared with upstream, the full MLD and legacy controls have the same deliveries and reply counts and execute 16–18 additional APF instructions per generated hour. The first seed's event log attributes all 18 to nine delivered RAs at two instructions each. At the illustrative opcode cost, that is 0.000016–0.000018 mJ per hour.

In the mixed-querier run the firmware answered ten MLDv2 queries before the MLDv1 arrival and handed the remaining queries to Android through subsequent RA-driven installations. The capacity test admitted three of ten learned router filters in the current arm at startup and passed all general queries to Android. In the short-prefix test the median RA deliveries fell from 120 to 13. With the kernel minimum disabled, all three arms delivered a median of 120 RAs and the isolated query improvement remained.

The 250 ms estimate for the main profiles spans 27–29 fewer modeled resumes per hour across quiet seeds, 26–29 in mixed and 8–15 in busy. These are ranges across the generated schedules. Longer assumed residence changed how packet deliveries overlapped.

| Profile | 50 ms | 250 ms | 1 s | 5 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Quiet | 29 | 29 | 29 | 28 |
| Mixed | 27.5 | 27.5 | 26.5 | 22 |
| Busy | 13 | 13 | 11 | 6 |
| Mixed querier | 9 | 9 | 8 | 7 |
| Short PIO | 129.5 | 125.5 | 121 | 91.5 |

The table gives median avoided resumes per hour against the pre-quiet fork. At 250 ms the three principal profiles executed about 2,349 additional APF instructions and requested 29 additional firmware reports in a median run. Under the illustrative firmware rates these cost 0.292 mJ per hour. With awake residence treated as free, the median fixed resume break-even cost is about 0.010 mJ in quiet, 0.011 mJ in mixed and 0.023 mJ in busy. If every removed delivery is covered by existing host activity and no awake time is saved, the illustrative firmware increment remains.

The run artifacts include the [timing and counter summary](results/runs.tsv), [paired differences](results/deltas.tsv) and [replay log](results/replay.txt). The command below also regenerates the awake intervals and first seed's packet outcomes locally.

## Workloads

Each profile runs eight generated one-hour schedules on the same Ethernet station. A schedule is shared by all three revisions. Router and querier phases vary independently of incoming peer traffic and locally scheduled application work. Ordinary RAs average 200 seconds with ±25 seconds of jitter. MLDv2 queries arrive every 125 seconds. Local work generates incoming UDP packets during already-awake intervals. Separate incoming unicast bursts and background LAN traffic include peer MLD reports, ARP, neighbor solicitation and mDNS. The network fixtures use dual-stack addressing, multicast filtering, two solicited-node groups, ND offload and IPv4 echo offload where supported. The programs pass DHCP and EAPOL controls.

| Profile | APF | Workload |
| --- | --- | --- |
| Quiet | v6, 2 KiB | 8 independently awake windows, 6 incoming UDP bursts, 16 bursts of LAN chatter and one router |
| No querier | v6, 2 KiB | Quiet with the periodic queries removed |
| Mixed | v6, 2 KiB | 38 awake windows, 65 incoming UDP bursts, 100 bursts of LAN chatter and one router |
| Busy | v6, 2 KiB | 130 awake windows, 180 incoming UDP bursts, 250 bursts of LAN chatter and one router |
| Mixed querier | v6, 2 KiB | Mixed with a single MLDv1 general query after the tenth MLDv2 query |
| Capacity | v6, 2 KiB | Mixed with ten learned routers on independent RA clocks |
| Short PIO | v6, 2 KiB | Mixed with a 30-second RA cadence, ±2.5 seconds of jitter, and a prefix below the fixture's 180-second kernel minimum |
| Short PIO, minimum off | v6, 2 KiB | The same short-prefix packets with the kernel minimum set to zero |
| Full MLD | v6 or v6.1, 4 KiB | Mixed with existing full MLD offload enabled |
| Legacy | v4, 2 KiB | The same mixed arrivals on a processor without v6 response support |

The generated traffic does not estimate the prevalence of these profiles. It omits real Wi-Fi capture effects such as loss, client isolation, AP multicast-to-unicast conversion, driver batching and DTIM scheduling. Each station starts with routers already learned. Replay invokes the production RA processing methods for each passed RA, models the installation callback at that packet's timestamp, and preserves APF counters across installations. Program state for the new arm also includes the guard that hands later queries to Android after an MLDv1 query reaches the host. The Java fixture supplies a deterministic clock and a 20-token installation limiter that refills every three seconds. The workload does not exhaust that limiter.

## Timing and energy

Each host-delivered packet keeps the processor active for a fixed residence from that packet's arrival. Every profile uses four residence assumptions of 50, 250, 1,000 and 5,000 ms. The model merges overlapping and adjacent packet intervals together with the independently awake windows. It counts one transition per connected awake interval, except at time zero when a background interval marks the host already awake. A packet can bridge two formerly separate awake intervals. The energy comparison uses both arms' total transitions and awake time, so overlap with existing work and other arrivals is counted once. Time beyond the replay hour is clipped.

For each paired seed, modeled energy saved is the number of avoided transitions times the transition cost, plus awake time saved times the incremental awake power, minus the extra APF operation and firmware reply costs. Illustrative inputs are 1 mJ per transition, 5 mW of incremental awake power, 1 nJ per APF operation and 10 µJ per firmware reply. The fixed-resume break-even column uses zero cost for residence. The TSV uses `NA` when the current arm has no reduction in transitions. Absolute APF operation counts can vary with Java set iteration order between JVMs. All arms in a comparison load into the same JVM.

Firmware reports are observable as interpreter output requests. The cost model gives no credit for displacing a report Android might otherwise have transmitted. The fixture runs no host application work, measures no firmware energy and includes no estimate for host parsing, filter installation energy or changes in air transmissions. The Wi-Fi residence estimates share the same AP time with other system work and cannot be added directly to independently modeled subsystem savings.

## Reproduce

Run with Python 3.10+, JDK 21 and a C compiler. Pass NetworkStack source roots for the three revisions and an AOSP APF interpreter source root with `v4`, `v6`, `v6.1`, `next` and `testdata`.

| Source | Revision used for the comparison |
| --- | --- |
| Android 17 QPR2 NetworkStack | `86761b27ac465267c08ad1d722651890ea6a6bc4` |
| Pre-quiet fork | `691b126c8a3ed1be419e75ce4455cd4190e8c410` |
| Current fork NetworkStack | `61e79586ceb1f46bb369225d758334e39611f353` |
| AOSP APF interpreter | `23df5c5b9013be2fe08a40a3981a202d4cd037fd` |

The older fork arm is the pre-quiet APF revision from the quiet Wi-Fi study. The immediately preceding radio comparison branch already includes the current Wi-Fi APF changes. Its `src/android/net/apf` tree matched the current fork's directory file for file. The `ApfFilter.java` SHA-256 hashes for the replayed source snapshots are `436aa3af7e4b0996ba5d17e06eb219c540b19c96fd99332d09d59ce1d624f6b1`, `56fc8b3c5955faaa753e9875fe4bab3c3ec71a146d54f500691e49a3ca7f4e14` and `8336dd115c7363cb3a3cf108b2a8a0ec472439a0726b2755e043b68fbb053c36` in table order.

```sh
bench=tools/battery-audit/apf/wifimix
python3 -B "$bench/run-mixed.py" /path/to/apf /path/to/upstream /path/to/prior \
    /path/to/current --output /tmp/wifi-mixed --packet-log
python3 -B -m unittest discover -s "$bench"
```

Use `--audit /path/to/tools/battery-audit/apf` when the existing APF host harness lives outside the benchmark's parent directory. The first seed's APF packet log is optional. An external awake schedule can replace the generated awake windows with `--awake-tsv` and a two-column tab-separated file headed `start_ms` and `end_ms`. The packet schedule stays generated even if the awake intervals come from a trace. The supplied intervals should represent activity that would occur in every arm.
