# Wi-Fi wakeup opportunities in Android Packet Filter

**[Quiet Wi-Fi results](quiet.md)** compare upstream, the preceding fork and the new [NetworkStack branch](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/perf/android17-battery) on periodic IPv6 multicast queries and router refreshes. The [previous comparison](available-space.md) covers equivalent router advertisements and multicast listener reports with room for every filter. The capacity experiment below reproduces the original sizing fix in isolation.

## Fitting more router advertisements

Android can teach the Wi-Fi chip to discard repeated IPv6 router advertisements (RAs) for a limited time. The compiler budgets up to four bytes per jump displacement, even for short jumps within one RA rule. Devices with little program space can miss out on several rules as a result.

[The NetworkStack patch](0001-apf-fit-ra-filters.patch) retries sizing when the next RA would be skipped. It only credits resolved jumps in RA code. Forward distances within that block can only decrease as assembly proceeds. The estimate accounts for immediates that share a width, keeps external targets conservative and preserves the mDNS, counter and default handling reservations.

If the retry admits a rule, the compiler moves the existing ICMPv6 type check ahead of the additional rules so unrelated traffic skips them. The original RA match, priority, age and lifetime tests still decide what firmware may discard. If no additional rule fits, the compiler emits the original bytecode. App APIs and the firmware ABI are unchanged.

## Capacity results

The production Java generators and selected [NetworkStack methods](host/README.md) ran with a fixed dual-stack link configuration. The AOSP C interpreters executed the resulting programs offline. Upstream and the prior fork produced identical results.

The table counts **host deliveries of ten exact repeats**, one per learned advertisement, while the filters are valid. Each cell shows baseline → patched. Lower is better. The listed RAM includes 292 bytes for counters. The clamp limits executable size separately.

| APF RAM | v4 | v6 | v6.1 |
| --- | ---: | ---: | ---: |
| 1,024 bytes | 10 → 10 | 10 → 10 | 10 → 10 |
| 1,536 bytes | 9 → 8 | 8 → 7 | 8 → 7 |
| 2,048 bytes | 7 → 5 | 7 → 4 | 6 → 4 |
| 4,096 bytes, clamped to 1,024 | 9 → 9 | 9 → 8 | 9 → 8 |
| 4,096 bytes | 0 → 0 | 0 → 0 | 0 → 0 |

Ten learned advertisements stress the program limit. With one learned advertisement and 1,536 bytes of RAM, all three versions produced identical bytecode across builds. With the two advertisements from the upstream test at that size, v4 went from one repeat delivered to zero. Both newer versions already suppressed both.

### Network behavior and cost

The [run output](results.txt) includes 53 independent probes per full profile. Each probe starts with clean counters and its own filter age. The mix deliberately stresses RA handling. These are counts per test run, with no assumption about real-world packet frequency.

| APF with 2,048 bytes | Rules retained | Host passes, upstream | Host passes, prior fork | Host passes, patched | Extra instructions across all 53 probes | Instruction change on unrelated traffic |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v4 | 3 → 5 | 40 | 40 | 38 | +298 | −2 |
| v6 | 3 → 6 | 39 | 39 | 36 | +358 | 0 |
| v6.1 | 4 → 6 | 38 | 38 | 36 | +273 | −1 |

The additional RA comparisons cost firmware work. No unrelated frame used more instructions. All 42 expected ARP replies matched byte for byte. DHCP, IPv4 and IPv6 unicast and multicast, mDNS, neighbor solicitation, router solicitation and EAPOL retained their expected behavior. Only eligible duplicate RAs could change from host delivery to a firmware drop. We checked changed flags, prefixes and DNS addresses, router withdrawal, lifetime thresholds, the exact 150-second filter boundary and the first second after expiry. The test profile enables ARP offload on v6 and v6.1 and leaves optional mDNS offload disabled.

The native replay passed 2,700 packet and program combinations across 63 programs plus five AOSP interpreter fixtures. A separate sweep generated 1,827 programs at 203 executable budgets per version and arm. No trial lost an admitted rule or exceeded its budget. Programs with equal coverage remained byte-identical. The compiler retained additional rules at 168 of the v4 budgets, 167 of the v6 budgets and 166 of the v6.1 budgets.

### Energy interpretation

A host delivery can wake the application processor. It can also arrive when the processor is already awake or share a wakeup with other traffic. For `D` avoided deliveries, an assumed isolated fraction `f` and cost `E` mJ per additional resume, the modeled saving is `D × f × E` mJ. The 2,048-byte v6 case saves 0, 0.75 or 3 mJ in this model at an illustrative 1 mJ per resume and isolated fractions of 0%, 25% and 100%. Change the inputs with `--resume-cost-mj` and repeated `--isolated-fraction` arguments.

This model excludes firmware, radio, installation and host processing costs. We did not measure physical resumes, hardware energy or battery life. The host build uses shims for Android services. The Android test target and a physical Wi-Fi interoperability run remain outstanding.

## Reproduce the capacity comparison

Run from the framework fork in a Linux AOSP checkout with Git, Python 3.10+, JDK 21 and a C compiler. Upstream and the [prior framework branch](https://github.com/eyalr/platform_frameworks_base/tree/7dd1d6ad7482048dc2f717323bd0d449497adcf8) use the same [NetworkStack revision](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/tree/86761b27ac465267c08ad1d722651890ea6a6bc4). The replay compiles them separately. All three arms use the same [AOSP interpreter revision](https://github.com/aosp-mirror-neo/platform_hardware_google_apf/tree/23df5c5b9013be2fe08a40a3981a202d4cd037fd).

These offline commands stage only the needed source files. The two Android 17 QPR2 revisions must already be present locally.

```sh
set -eu
audit="$PWD/tools/battery-audit/apf"
net="$PWD/../../packages/modules/NetworkStack"
apf="$PWD/../../hardware/google/apf"
tmp=$(mktemp -d)
mkdir "$tmp/upstream" "$tmp/interpreter"
git -C "$net" archive 86761b27ac465267c08ad1d722651890ea6a6bc4 \
    src/android/net/apf tests/unit/src/android/net/apf > "$tmp/net.tar"
tar -xf "$tmp/net.tar" -C "$tmp/upstream"
git -C "$apf" archive 23df5c5b9013be2fe08a40a3981a202d4cd037fd \
    v4 v6 v6.1 next testdata > "$tmp/apf.tar"
tar -xf "$tmp/apf.tar" -C "$tmp/interpreter"
cp -R "$tmp/upstream" "$tmp/prior"
cp -R "$tmp/upstream" "$tmp/candidate"
git -C "$tmp/candidate" apply --check "$audit/0001-apf-fit-ra-filters.patch"
git -C "$tmp/candidate" apply "$audit/0001-apf-fit-ra-filters.patch"
python3 -B "$audit/host/build-replay.py" --budget-sweep --output "$tmp/programs" \
    "$tmp/upstream" "$tmp/prior" "$tmp/candidate"
python3 -B "$audit/run.py" "$tmp/interpreter" "$tmp/upstream" "$tmp/prior" \
    "$tmp/candidate" --fixtures "$tmp/programs" --details "$tmp/packets.tsv" --resume-cost-mj 1
```

The TSV records verdicts, APF counter changes, transmitted bytes and executed opcodes per frame. The three compilers use isolated class loaders in one JVM so the iteration order of Java immutable sets is shared. Absolute instruction totals can change between JVM starts. Compare paired differences within each run.

## Apply to Android

Build with the [NetworkStack branch](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/perf/android17-battery) in `packages/modules/NetworkStack`. The framework checkout alone leaves the installed network module unchanged. The patch used above is already in the NetworkStack branch. From an AOSP root with a configured Android build environment, run the module tests.

```sh
atest NetworkStackTests:android.net.apf.ApfFilterTest \
    NetworkStackTests:android.net.apf.ApfGeneratorTest NetworkStackTests:android.net.apf.ApfTest
```

## Measure on a phone

Use one authorized, unplugged phone on the same Wi-Fi network, with equal traffic, screen-off state, signal strength and fixed software settings. Record the installed NetworkStack revision, APF version and usable memory for each arm. Use distinct build fingerprints for the matched [three-build energy study](../energy/README.md). Rotate build order across repeated trials. Check ordinary connectivity, DHCP renewal, route and DNS changes, service discovery and incoming traffic separately.

The read-only APF helper uses the Android 17 [wlan0 counter command](https://github.com/aosp-mirror-neo/platform_packages_modules_NetworkStack/blob/86761b27ac465267c08ad1d722651890ea6a6bc4/src/android/net/ip/IpClient.java). It requires an active filter with recorded packets and less than 24 hours of uptime. This example brackets a short, stable-program interval. Run from this directory with an authorized ADB transport. Keep the host silent between samples and control for traffic from the transport itself.

```sh
umask 077
python3 device.py snapshot before-apf.json &&
    python3 ../energy/idle_window.py snapshot before before-power.json &&
    sleep 60 &&
    python3 ../energy/idle_window.py snapshot after after-power.json &&
    python3 device.py snapshot after-apf.json
python3 device.py compare before-apf.json after-apf.json
python3 ../energy/idle_window.py compare before-power.json after-power.json
```

APF reads sit outside the power window so their collection overhead stays outside it. Only count test traffic inside the common interval. Match the boot digest and check the timestamps. The helper reports total packets and passed and dropped RAs. Version 2 adds `PASSED_IPV6_HOPOPTS` and `DROPPED_IPV6_MLD_REPORT`. The former includes other hop-by-hop traffic. The latter can include v1 reports and Done messages under full MLD offload. Version 3 also records `DROPPED_IPV6_MLD_V1_GENERAL_QUERY_REPLIED` and `DROPPED_IPV6_MLD_V2_GENERAL_QUERY_REPLIED`. These count queries answered by APF. Verify report delivery independently on the access point. The helper still accepts matched pairs of version 1 or version 2 captures.

The comparison rejects mixed versions, a changed program ID, boot changes, backwards counters and stale-program warnings. A reset that reuses the same program ID and recovers all counter values between reads can escape detection. Repeat shorter stable intervals if the filter is frequently reinstalled. A stable-program comparison excludes relearning events. Use the independent power window across the full traffic sequence to include the cost of reinstalls.

Use longer matched windows for charge and rail energy. Compare Wi-Fi-attributed CPU wakeups, screen-off awake time, charge and exposed rail energy separately. Include a quiet one-router control and a network with verified APF capacity pressure. A Wi-Fi-attributed wake can have other causes. Report the spread across runs and treat changes within that spread as inconclusive.
