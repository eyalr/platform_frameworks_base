# Wi-Fi and cellular radio study

The [NetworkStack](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/perf/android17-battery) and [framework](https://github.com/eyalr/platform_frameworks_base/tree/perf/android17-battery) changes preserve app APIs. These host replays compare the Android 17 QPR2 sources with the fork immediately before and after this change. The counts are conditional on the traffic and suspend patterns below. No device was connected. The energy values are scenario estimates. None is a prediction of all-day battery savings.

| Test case | Upstream | Previous fork | Candidate |
| --- | ---: | ---: | ---: |
| [Wi-Fi DTIM](dtim/README.md) listens over 60 s after a qualifying resume | 200 | 200 | 22 |
| With a 900 ms firmware listen limit | 200 | 200 | 66 |
| With non-wakeup alarm delivery deferred | 200 | 200 | 200 |
| Quiet hour after provisioning settles, no firmware limit | 1,333 | 1,333 | 1,333 |
| Unsupported IPv6 registration, wakeup alarms fired for the 15 s cleanup | 1 | 1 | 0 |
| Healthy two-address refresh 2 s apart, scheduled transmit wakes on the main performance branch | 2 | 2 | 2 |
| Same refresh on the [separate batching branch](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/perf/android17-wifi-refresh-batching), scheduled transmit wakes | 2 | 2 | 1 |
| [GPS assistance](mobiledata/README.md) duplicate cellular response bytes in each stale reconnect case | 65,536 | 65,536 | 0 |

## What the numbers mean

**Wi-Fi listening.** The [IpClient change](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/aaf29efcf81317d991694776eea30a6702a78d54) follows the original IPv6 grace deadline across suspend. On a known, multicast-filtered Wi-Fi link with IPv4 and no usable IPv6 address, a non-wakeup alarm can restore the normal cap at the next unrelated resume. The uptime timer remains a fallback. The fixture uses 300 ms DTIMs and a normal cap of nine. At 10 ms awake per listen and 100 mW over sleep, the first row represents 2.00 s versus 0.22 s of radio activity, or 200 versus 22 mJ. The clamped case saves 134 mJ. Deferred delivery or a driver that ignores the request can remove the benefit. The additional alarm has scheduling and dispatch costs. DTIM listens and CPU resumes are different events.

**IPv6 registration.** The [support timeout](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/61e79586ceb1f46bb369225d758334e39611f353) performs housekeeping after unsuccessful discovery. The fork preserves the elapsed deadline and checks it before processing a new registration event, even if the cleanup alarm is deferred. It removes one potential CPU wake per unanswered discovery session. If the CPU is already awake, there may be no saving. This alarm transmits no packets. The [replay](addrreg/README.md) compares the tracker on both branches and both baselines.

**Experimental transmission batching.** The [separate commit](https://github.com/eyalr/platform_packages_modules_NetworkStack/commit/6fc2983a6594b0b8f9224f7087cccd0058b0291d) can send one scheduled IPv6 refresh during the radio activity from another refresh. It waits for a validated first-attempt reply within 50 ms. The companion must be due 2–5 s later, and both addresses must have succeeded on simultaneous first attempts in the past. The packets keep distinct source addresses and transactions. There is no batching of app traffic.

The model treats each transmission as starting a 300 ms radio tail and counts overlapping intervals once. With the original refreshes 2.5 s apart, the modeled awake time is 600 ms on both references and the main battery branch. A 10 ms reply reduces this to 310 ms on the test branch. At an illustrative extra 100 mW that is 60 → 31 mJ. A 50 ms reply gives 35 mJ and a 51 ms reply leaves the schedule unchanged.

Loss of the first reply leaves the original schedule intact. An outage **after** that reply still matters. In a two-second-gap test that blocked further replies until 1,150 ms, the experimental branch sent four packets instead of two and scheduled three transmit wakes instead of two. The modeled tail rose to 900 ms. Rate-limited responses and disconnects can also cost extra packets. This is why the change remains separate from the battery branch.

**Cellular data.** The [GNSS provider change](https://github.com/eyalr/platform_frameworks_base/commit/ae816ff678ae7e3fdb965e2f2c137fa2a8cd046e) retires an already fulfilled boot or offline request for predicted satellite data. Both earlier versions replayed the same demand after reconnect. Each stale case now has one successful Wi-Fi download, one injection and one download wakelock. Separate types, later requests, failed transfers and watch scheduling have their own controls. The model removes 4.2 s of connected time for a cold start or 0.45 s when an earlier packet has started the tail. At an illustrative 500 mW over idle that is 2.10 J or 0.225 J. Unrelated traffic can make the marginal saving zero. The fixture counts response body bytes and excludes transport overhead. The production code keeps the existing network selection policy.

## Rejected experiments

- [Early DHCPv4 renewals](txbatch/README.md) reduced two scheduled wake times to one in the aligned case. In a longer replay, changing the phase of future renewals increased the count from seven to eleven. An early disconnect could add a request. Only the test archive contains this experiment.
- Sharing the first retry time of two IPv6 registrations saved approximately one alarm in a no-reply replay. With one response per retry burst, completion moved from 1,043 to 2,941 ms on an already supported link. Both branches keep independent retransmission timing.
- Sending two scheduled refreshes together without waiting for the first reply made both vulnerable to the same short outage. With a three-second gap and a 1,150 ms outage the earlier prototype raised the mean modeled radio time from 1,055.8 to 1,183.5 ms. The final experiment uses the first reply as evidence that the network is responsive.

## Reproduce

Use Bash, Git, Python 3.10 or newer, OpenJDK 21, tar, GNU patch and the Android 17 QPR2 Connectivity sources. Run from the framework fork root in an Android checkout with the NetworkStack fork at `packages/modules/NetworkStack`. The two Git repositories must contain the following revisions. A shallow checkout may require fetching the missing history.

| Component | Android 17 QPR2 | Earlier fork | Tested code |
| --- | --- | --- | --- |
| NetworkStack | `86761b27ac46` | `83479f7d94db` | `61e79586ceb1` (battery), `6fc2983a6594` (batching) |
| Framework | `008444ab4b0b` | `1260bd168963` | `ae816ff678ae` (GNSS), `94ec93af4d89` (counters) |

The commands read the pinned sources without switching branches. The checked-out framework supplies the test drivers. The `timeout` directory holds the main performance branch and `net` holds the batching experiment. Both contain the identical DTIM change. The IPv4 driver applies its experiment patch to a temporary copy of the earlier NetworkStack.

```bash
set -euo pipefail
net="$PWD/../../packages/modules/NetworkStack"
audit="$PWD/tools/battery-audit"
tmp=$(mktemp -d)
gnss=services/core/java/com/android/server/location/gnss
stage_net() {
    mkdir -p "$tmp/radio/$1"
    git -C "$net" archive "$2" src/android/net/ip/IpClient.java \
        src/android/net/dhcp6/Dhcp6AddrRegTracker.java \
        src/android/net/dhcp/DhcpClient.java tests/unit/src/android/net/ip/DhcpClientTest.kt |
        tar -x -C "$tmp/radio/$1"
}
stage_framework() {
    mkdir -p "$tmp/$1"
    git archive "$2" "$gnss/GnssLocationProvider.java" "$gnss/ExponentialBackOff.java" \
        apex/jobscheduler/service/java/com/android/server/alarm/LazyAlarmStore.java \
        core/java/com/android/internal/util/WakeupMessage.java |
        tar -x -C "$tmp/$1"
}
stage_net upstream 86761b27ac465267c08ad1d722651890ea6a6bc4
stage_net previous 83479f7d94db0fabf62d636e57021ed9a01dc190
stage_net timeout 61e79586ceb1f46bb369225d758334e39611f353
stage_net net 6fc2983a6594b0b8f9224f7087cccd0058b0291d
stage_framework upstream 008444ab4b0b846a884dcbe6de97d8d5cd4e7451
stage_framework framework-previous 1260bd168963224bf8c7d9b95e9e46cd78c02348
stage_framework framework-net ae816ff678ae7e3fdb965e2f2c137fa2a8cd046e

python3 -B "$audit/dtim/replay.py" "$tmp/radio"
python3 -B "$audit/addrreg/replay.py" "$tmp/radio"
python3 -B "$audit/wire/replay.py" "$PWD/../../packages/modules/Connectivity" --radio "$tmp/radio"
python3 -B "$audit/txbatch/replay.py" \
    --upstream-networkstack "$tmp/radio/upstream" \
    --previous-networkstack "$tmp/radio/previous" \
    --upstream-framework "$tmp/upstream" \
    --previous-framework "$tmp/framework-previous"
python3 -B "$audit/mobiledata/replay.py" "$tmp/upstream" \
    "$tmp/framework-previous" "$tmp/framework-net"
python3 -B "$audit/psds/run_host.py" "$tmp/upstream/$gnss" \
    --candidate-provider "$tmp/framework-net/$gnss/GnssLocationProvider.java"
python3 -B -m unittest discover -s "$audit/energy"
python3 -B -m unittest discover -s "$audit/apf"
```

The [wire replay](wire/README.md) also uses the Android 17 QPR2 Connectivity checkout. It checks the source blobs before using its production DHCPv6 packet encoder and decoder. The other replays run without this checkout.

## Device validation still needed

Run `atest NetworkStackTests NetworkStackIntegrationTests` on Android builds with the corresponding framework and NetworkStack revisions. The host checks simulate service callbacks and clocks. They cannot establish driver behavior, live packet delivery, GPS acquisition latency or physical power.

Use the [paired measurements](energy/README.md) with wake details on matched upstream, previous and candidate builds. Alternate run order over at least three blocks. Record the same access point, DTIM period, screen state, traffic, signal quality, thermal state, modem conditions and test duration. Separate provisioning and reconnect trials from settled idle. Keep ADB traffic outside each measurement interval.

1. Check Wi-Fi firmware and access point logs for actual listen intervals, multicast delivery and retries. Repeat with IPv4-only, dual stack, multicast locks, late IPv6 provisioning, roaming and deferred alarm delivery.
2. Capture registration messages and replies on a controlled network. Compare each source address, transaction, lifetime, retry and completion time. Include missing replies and a server that handles only one packet from a burst.
3. Test Wi-Fi fulfillment followed by cellular reconnection. Verify per-type GNSS requests and injections, response bytes, time to first fix, mobile radio active time and wake attribution under cold and occupied modem conditions.
4. Compare actual suspend cycles and per-rail mJ where available. Keep [controller activity](energy/README.md#wi-fi-and-modem-activity), modeled modem charge, fuel-gauge drain and rail energy separate. Discard windows with counter resets or inconsistent workload completion.
