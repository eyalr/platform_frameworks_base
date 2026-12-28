# Fewer host wakeups on quiet Wi-Fi

**Potential wakeups fell from 36 to 8 in one simulated hour** on an eligible 2 KiB APF v6 station. With no application traffic, the chip answered 29 periodic IPv6 multicast queries. A router-only control saw no benefit. The [query change](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/531cd72845b3a65192e628ea56eb5bf2b19b05ac) and the separate [prefix lifetime change](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/83479f7d94db0fabf62d636e57021ed9a01dc190) leave app APIs and the APF ABI intact.

## One-hour replays

Each row is a separate synthetic workload comparing [Android 17 QPR2](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/tree/86761b27ac465267c08ad1d722651890ea6a6bc4), the [previous fork](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/691b126c8a3ed1be419e75ce4455cd4190e8c410) and both changes together. AOSP interpreters ran generated APF bytecode. The harness supplies link state, membership snapshots, settings, clock and install callbacks. It records verdicts, counters, reply bytes and instruction counts. Deliveries within 100 ms of each other count as one potential wake. **Physical resumes, charge and rail energy remain unmeasured.**

| Potential wakes per hour | Upstream | Previous fork | New fork | Change vs either |
| --- | ---: | ---: | ---: | ---: |
| APF v6, 2 KiB, one router and periodic MLDv2 queries | 36 | 36 | 8 | −77.8% |
| Same station, router traffic only | 8 | 8 | 8 | 0% |
| Same station, one query plus router traffic | 9 | 9 | 8 | −11.1% |
| Periodic queries alone, no learned router | 29 | 29 | 0 | −100% |
| APF v4, one router and periodic queries | 36 | 36 | 36 | 0% |
| Repeated advertisement of a kernel-ignored prefix, 4 KiB | 120 | 120 | 13 | −89.2% |
| Ordinary accepted prefix, same 30-second cadence | 10 | 10 | 10 | 0% |
| Same short prefix with kernel minimum disabled | 120 | 120 | 120 | 0% |

The [query output](quiet-results.txt) calls the previous and new arms `previous` and `quiet`. The [router output](quiet-ra-results.txt) calls them `combined` and `candidate`.

## Periodic multicast queries

The main station has 2,048 bytes of APF memory, 292 bytes reserved for counters, two solicited-node groups, an existing membership monitor, ARP and neighbor offload, and IPv4 echo replies. It starts with a learned router. There are 17 router advertisements (RAs) at 200 through 3,400 seconds, and 29 queries at 0 through 3,500 seconds using the [125-second query interval](https://www.rfc-editor.org/rfc/rfc9777.html#section-9.2). Delivery of an identical RA after the 300-second filter window resets program age. A query and a delivered RA coincide at 2,000 seconds, so 37 deliveries produce 36 opportunities.

| Main APF v6 trace | Upstream | Previous fork | New fork |
| --- | ---: | ---: | ---: |
| Installed bytes | 960 | 1,026 | 1,380 |
| Admitted RA rules | 1 | 1 | 1 |
| Host deliveries | 37 | 37 | 8 |
| Firmware reports | 0 | 0 | 29 |
| APF instructions | 1,406 | 1,654 | 4,003 |
| Instructions with queries removed | 768 | 784 | 784 |

The previous small-memory path could filter listener reports but left queries to Android. Reply offload requires Android's MLD policy, multicast filtering, an existing monitor, a usable IPv6 link-local address, no tentative addresses and an exact match between memberships and the interface's solicited-node groups after excluding all-nodes memberships. The program verifies the query's length, addressing, hop limit, Router Alert, reserved fields, source count and ICMPv6 checksum. Firmware still requests one report per eligible query. The replay captures firmware output. It cannot count actual radio transmissions or host reports.

The compiler tries the extra block after fitting existing rules. Across 61 executable limits per interpreter the candidate retained all previously admitted RA rules. With ten routers at 2 KiB, v6 retained the previous three rules and handed queries to Android. Inactive profiles, capacity fallbacks and full MLD at 3,000 and 4,096 bytes produced byte-identical programs to the previous fork. Full MLD already answered the queries. Sub-3,000-byte v6.1 runs are boundary tests outside the [implementation's stated minimum](https://github.com/aosp-mirror-neo/platform_hardware_google_apf/blob/23df5c5b9013be2fe08a40a3981a202d4cd037fd/v6.1/apf_interpreter.c#L944).

### Timing and compatibility

Like AOSP's full MLD path, this rule requests transmission immediately. [MLDv2 host processing](https://www.rfc-editor.org/rfc/rfc9777.html#section-6.2) normally spreads replies over a response interval. Several stations could now request transmission together. Check delivery and bursts on a real access point before wide deployment.

An [older querier](https://www.rfc-editor.org/rfc/rfc9777.html#section-8.2.1) can change the host's reply mode. After any counted Hop-by-Hop pass, including an MLDv1 query, further queries stay with Android while that counter is nonzero. This conservative guard also gives up offload after unrelated Hop-by-Hop traffic. It survives a reinstall with preserved counters. It cannot infer traffic before filtering starts or across counter resets or wraparound. The test covers two successful v2 queries, a v1 query and two more v2 queries, including one after reinstall. Only the first two produce firmware replies.

## A short prefix on a stable router

The [Android kernel](https://android.googlesource.com/kernel/common/+/e66c58f743513119f703f3a47f0f93a8e82c0028/net/ipv6/addrconf.c) ignores a prefix information option (PIO) when its nonzero valid lifetime falls below `accept_ra_min_lft`. The old filter still refreshed for its preferred lifetime. With a minimum of 180 seconds, a 90-second valid lifetime and a 60-second preferred lifetime, the old window was 10 seconds. Every 30-second repeat passed.

Firmware now uses the other tracked lifetimes and keeps the normal one-sixth rule. A 255-second cap preserves the comparison size when the original age fits in one byte. Host expiry, matching and eviction use the original deadline. A rebuild after that deadline can lose the extension. The test learns one RA at time zero and replays 120 repeats at 30 through 3,600 seconds. Every ninth packet refreshes the rule. The initial training packet is excluded.

APF v4, v6 and v6.1 all delivered 13 packets. At v6 the previous and new programs each used 552 bytes. Firmware work increased from 4,080 to 6,113 instructions. Unknown options, PREF64, zero-length filter windows and missing finite refresh bounds retain the old behavior. The test with a three-second preferred lifetime still admits no rule. The existing comparisons handle new prefixes, withdrawals and lifetime thresholds. Moderate changes tolerated by those comparisons can now remain suppressed longer.

## Energy sensitivity

Modeled resume energy equals opportunities × isolated fraction × incremental resume energy. At 25% and 1 mJ respectively, the main trace changes from 9 to 2 mJ per hour and the ignored-prefix trace from 30 to 3.25 mJ per hour. If the processor is already awake for every delivery, the resume saving is zero. At 100% isolation the savings are 28 and 107 mJ per hour. These illustrative figures exclude host processing, firmware, radio use and filter installation.

A [second query run](quiet-cost-results.txt) also charges 1 nJ per additional opcode and 10 µJ per firmware report, without credit for replacing host reports. The remaining modeled difference is about 6.71 mJ per hour against either baseline. All costs and the isolation fraction are assumptions. Extra firmware work can outweigh savings when the host is already awake. Do not add these workloads together or convert them into phone battery percentages.

## Verification

- The query replay checks 256 valid and 256 checksum-corrupted queries on each of v6 and v6.1. Other cases include multicast-to-unicast conversion, group-specific queries, changed headers, truncation, multicast locks, missing membership and application groups. Synchronous allocation and transmit failures each return the input to Android. The next eligible query succeeds.
- A two-group IGMPv3 test retains both types of replies within 2 KiB. Controls include ARP, DHCP, neighbor discovery, IPv4 echo, mDNS traffic, unicast, multicast and EAPOL. The ordinary controls incurred no extra APF instructions relative to the previous fork. Noncanonical Hop-by-Hop packets can require extra checks. The harness does not run an active mDNS responder.
- The router replay covers 381 expiry and update probes and 21 paired size and admission comparisons at tight budgets. The [earlier replays](available-space.md) passed against the combined candidate, including 2,997 named RA combinations, 235,074 constrained RA packets and 4,308 multicast combinations. The original size study passed its 1,827 generated programs and 2,700 packet cases. The APF and energy helper suites passed 39 tests.

Android instrumentation and live network validation remain outstanding. Use the [device instructions](README.md#measure-on-a-phone) with each build on the same phone and access point. Check query arrival and compare the v1 and v2 firmware reply counters in snapshot version 3 with received reports. Exercise group joins and leaves, address changes, mixed queriers, multicast lock transitions, multiple stations and ordinary connectivity. Measure screen-off Wi-Fi-attributed resumes, suspend time, charge and available rail energy across the full interval, including program reinstalls. Keep shorter APF counter windows within one program installation.

## Reproduce

Run from `frameworks/base` in a Linux Android source tree with Git, Python 3.10+, JDK 21 and a C compiler. The NetworkStack and APF repositories must contain the revisions below.

```sh
set -eu
audit="$PWD/tools/battery-audit/apf"
net="$PWD/../../packages/modules/NetworkStack"
apf="$PWD/../../hardware/google/apf"
tmp=$(mktemp -d)
for entry in \
    upstream=86761b27ac465267c08ad1d722651890ea6a6bc4 \
    previous=691b126c8a3ed1be419e75ce4455cd4190e8c410 \
    candidate=83479f7d94db0fabf62d636e57021ed9a01dc190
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
set -- "$tmp/interpreter" "$tmp/upstream" "$tmp/previous" "$tmp/candidate" \
    --resume-cost-mj 1 --isolated-fraction 0.25
python3 -B "$audit/host/run-quiet.py" "$@" --details "$tmp/query.tsv"
python3 -B "$audit/host/run-quiet.py" "$@" --firmware-opcode-nj 1 --firmware-report-uj 10
python3 -B "$audit/host/run-quiet-ra.py" "$@"
python3 -B -m unittest discover -s "$audit"
python3 -B -m unittest discover -s "$audit/../energy"
```

Each comparison runs all arms in one JVM. Java set iteration order can change absolute instruction counts across JVMs. Both schedules assume successful relearning of identical delivered RAs. The tests send no live network traffic.
