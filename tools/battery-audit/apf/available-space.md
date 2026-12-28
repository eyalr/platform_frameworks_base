# Reducing Wi-Fi host deliveries when all the rules fit

**The useful case is a network that sends redundant control traffic while the phone sleeps.** A quiet network with stable router advertisements already did well. The new rules preserve the time at which Android needs to see a refresh. Neither change requires app or firmware API changes.

These are offline results from the Android Packet Filter (APF) compilers and AOSP C interpreters. A host delivery is a chance to wake the application processor. Several packets can share a wakeup and an awake phone might need none. The workloads deliberately exercise these two changes. Their percentages cannot be extrapolated to general Wi-Fi traffic or battery life.

## Host deliveries

The table counts packets passed to Android after setup. Each row is a separate test. The first three rows produced the same counts on APF v4, v6 and v6.1.

| Workload | Upstream | Prior branch | Current | Avoided |
| --- | ---: | ---: | ---: | ---: |
| 12 stable repeats of one learned router advertisement | 0 | 0 | 0 | 0 |
| 12 repeats alternating between two capture lengths | 1 | 1 | 0 | 1 |
| 12 repeats in six pairs with varying trailers and reserved bytes | 6 | 6 | 0 | 6 |
| 153 independent packet probes, ten rules, v6 or v6.1 | 134 | 134 | 114 | 20 |
| Same probes, v4 | 135 | 135 | 115 | 20 |
| Four MLDv2 reports, eligible v6 or v6.1, 2 KiB with one router or 4 KiB with ten | 4 | 4 | 0 | 4 |
| Four MLDv2 reports, 2 KiB with ten routers, v6 or v6.1 | 4 | 4 | 4 | 0 |
| Four MLDv2 reports, v4 or any tested policy opt-out | 4 | 4 | 4 | 0 |

### Router advertisements

[The RA change](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/6a61be0cdaee084d4185be83a0f16958e51726a6) uses IPv6 Payload Length and requires enough captured bytes for the entire declared packet. It matches the length and source early to skip unrelated traffic. The learner rejects incomplete messages. Both the learner and the on-chip program ignore link-layer trailers and the four Reserved2 bytes of a correctly sized Prefix Information option, as specified by [RFC 4861 section 4.6.2](https://www.rfc-editor.org/rfc/rfc4861#section-4.6.2). Prefix lengths, flags, addresses, lifetime thresholds and expiry still matter.

The [AOSP test](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/blob/86761b27ac465267c08ad1d722651890ea6a6bc4/tests/unit/src/android/net/apf/ApfFilterTest.kt) supplies a 158-byte fixture whose Ethernet header and declared IPv6 packet occupy 126 bytes. We used the original trailer, a version without the trailer and synthetic variations. No frequency of such changes on home networks is assumed.

[The RA replay](host/run-roomy.py) starts each 12-frame burst with the unpadded packet learned. Each new host delivery selects the next program built by the production `processRa` code from the history of delivered packets. The simulation holds time within the filter lifetime and uses fewer than 20 initial installation tokens. Previously learned variants stop causing deliveries on the baselines. With six variations the baselines end with seven learned rules and the candidate with one. Every rule fits in 4 KiB.

The larger matrix probes one frame at a time against a fixed program. Its 20 avoided deliveries come from ten different-length trailers and ten Reserved2 changes. They represent independent opportunities, not a sustained rate after learning. [Full RA output](roomy-results.txt) includes unpadded, padded, nonzero Reserved2 and AOSP fixture profiles. In this run the multicast monitor was absent.

### Reports sent to multicast routers

[The report change](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/691b126c8a3ed1be419e75ce4455cd4190e8c410) handles Multicast Listener Discovery v2 (MLDv2) reports addressed to `ff02::16`. These reports inform multicast routers. Other v2 listeners do not suppress their own reports on receipt, unlike v1 listeners. See [RFC 9777 section 5.2.15](https://www.rfc-editor.org/rfc/rfc9777.html#section-5.2.15) and [Appendix A.2](https://www.rfc-editor.org/rfc/rfc9777.html#appendix-A.2).

The target is a station with multicast filtering requested and a membership monitor already in use, while full MLD offload is inactive. For example, [IpClient](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/blob/86761b27ac465267c08ad1d722651890ea6a6bc4/src/android/net/ip/IpClient.java) gates full MLD offload at 3,000 bytes of APF RAM. IGMP support can already provide the [shared monitor](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/blob/86761b27ac465267c08ad1d722651890ea6a6bc4/jni/network_stack_utils_jni.cpp) below that threshold. Full offload already handles reports. Some access points forward reports only to router ports. There is no incremental benefit from reports that never reach the station.

The optional check uses the exact Router Alert header, IPv6 version and hop limit, destination, ICMPv6 type and code, a complete declared payload and sufficient space for the fixed portion of each reported record. It does not parse the variable record bodies or validate checksums. It uses no extra socket. Missing monitor, missing all-nodes membership, a known router group subscription or a multicast lock retains the original fallback. A monitor callback refreshes memberships asynchronously. The host replay supplies the resulting states directly, so transition timing still needs device testing.

The compiler selects existing RA and mDNS rules first. The report rule uses spare program space only. [The MLD replay](host/run-mld.py) compares both baselines and an intermediate build with only the RA change. It uses the AOSP report fixture, a two-group report, a frame with a trailer and a frame converted to link-layer unicast. [Full MLD output](mld-results.txt) includes the opt-outs and constrained cases.

## Energy and firmware costs

The scripts compute **avoided resume energy** as avoided deliveries × isolated wake fraction × incremental resume cost. At an illustrative 1 mJ per isolated resume, the six-variant burst saves 0, 1.5 or 6 mJ at isolated fractions of 0%, 25% and 100%. The four eligible reports save 0, 1 or 4 mJ under the same assumptions. These scenarios use the same inputs for both baselines. The model excludes radio reception, firmware execution, program installation and packet processing on the host. It cannot establish net savings.

| APF work in one paired run | v4 | v6 | v6.1 |
| --- | ---: | ---: | ---: |
| Change in instructions across 12 stable repeats | 0 | 0 | 0 |
| Change across the 12 varying repeats | +150 | +144 | +150 |
| Change across the 153 independent probes | −300 | −320 | −300 |
| Extra bytes for the optional MLD rule relative to the RA-only build | 0 | 70 | 70 |
| Extra instructions for four MLDv2 reports | 0 | 72 | 76 |
| Extra instructions for 19 other hop-by-hop probes | 0 | 164 | 183 |
| Extra instructions for 13 ordinary network controls from adding the MLD rule | 0 | 0 | 0 |

Successfully suppressing a packet can require more instructions than passing it early. On a network carrying only other hop-by-hop traffic, the additional checks could have a net cost. Instruction counts are an indicator of work, with no conversion to joules. Compare runs within the same JVM because immutable set iteration order can affect instruction counts.

## Verification

- The RA replay checked 2,997 named packet and program combinations. Another 235,074 constrained packet checks covered 203 executable budgets per APF version on the previous branch and candidate. No learned rule was lost relative to the previous branch.
- The MLD replay checked 4,308 named combinations and swept the same 203 budgets per version across four builds. The optional rule fit at 85 tested caps on v6 and 88 on v6.1. All fallback programs were byte-identical to the RA-only build. At 2 KiB with ten advertisements, v6 and v6.1 each kept six rules, matching the previous branch.
- Checks included router withdrawal, changed router flags, prefixes, DNS addresses, lifetime thresholds, the 150-second boundary and expiry one second later. MLDv1 reports and Done messages, general and group-specific queries, different hop-by-hop headers, truncations and inconsistent record counts retained their expected handling.
- The harness checked packet verdicts, APF counters and transmitted bytes. Controls included ARP replies, DHCP, neighbor and router solicitation, mDNS, unicast, multicast and EAPOL. It used real ARP offload on v6 and v6.1. Full MLD reply generation, active mDNS offload, ND reply offload and live Android service callbacks were outside the host profile.

The host run did not execute Android instrumentation, test a live Wi-Fi connection or measure physical wakeups, charge or rails. Use [the Android tests and device procedure](README.md#apply-to-android) on the same phone and network with all three software builds. Include a stable-router control, a station with an active membership monitor, repeated group joins and leaves, a multicast lock and the full-offload path. Check that the access point actually delivers the test traffic. Compare Wi-Fi-attributed resumes, screen-off awake time and energy independently.

## Reproduce

Run in the framework fork at `frameworks/base` in a Linux Android tree with Python 3.10+, JDK 21, Git and a C compiler. The local NetworkStack repository must contain the [upstream revision](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/tree/86761b27ac465267c08ad1d722651890ea6a6bc4), [previous branch](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/133a9dba8cb8715ec29f79ef062d41dec9ec445d) and both new commits. Use the same [AOSP C interpreter revision](https://github.com/aosp-mirror-neo/platform_hardware_google_apf/tree/23df5c5b9013be2fe08a40a3981a202d4cd037fd) for all runs.

```sh
set -eu
audit="$PWD/tools/battery-audit/apf"
net="$PWD/../../packages/modules/NetworkStack"
apf="$PWD/../../hardware/google/apf"
tmp=$(mktemp -d)
for entry in \
    upstream=86761b27ac465267c08ad1d722651890ea6a6bc4 \
    work=133a9dba8cb8715ec29f79ef062d41dec9ec445d \
    ra_only=6a61be0cdaee084d4185be83a0f16958e51726a6 \
    candidate=691b126c8a3ed1be419e75ce4455cd4190e8c410
do
    target="$tmp/${entry%=*}"
    mkdir "$target"
    git -C "$net" archive "${entry#*=}" src/android/net/apf tests/unit/src/android/net/apf > "$tmp/net.tar"
    tar -xf "$tmp/net.tar" -C "$target"
done
mkdir "$tmp/interpreter"
git -C "$apf" archive 23df5c5b9013be2fe08a40a3981a202d4cd037fd \
    v4 v6 v6.1 next testdata > "$tmp/apf.tar"
tar -xf "$tmp/apf.tar" -C "$tmp/interpreter"

python3 -B "$audit/host/run-roomy.py" "$tmp/interpreter" "$tmp/upstream" "$tmp/work" \
    "$tmp/candidate" --details "$tmp/ra.tsv" --resume-cost-mj 1
python3 -B "$audit/host/run-mld.py" "$tmp/interpreter" "$tmp/upstream" "$tmp/work" \
    "$tmp/ra_only" "$tmp/candidate" --details "$tmp/mld.tsv" --resume-cost-mj 1
python3 -B -m unittest discover -s "$audit"
python3 -B -m unittest discover -s "$audit/../energy"
```

In the RA output, `roomy` names the candidate build. In the MLD output, `ra_only` is the intermediate commit and `candidate` is the combined build. Both tools accept repeated `--isolated-fraction` values between 0 and 1. Omit the cost argument to report packet counts without an energy assumption.
