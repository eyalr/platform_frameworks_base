# Where Android could save battery on a Pixel

**Start with cellular job scheduling.** Android can forget its default cellular batch size after refreshing a different connectivity setting. If the phone uses this policy, a lone eligible background job can enter the queue even when the network is inactive. The next most promising experiment concerns how much of a frame Android redraws after small changes in distant parts of the screen.

This review uses public Android 17 QPR2 sources. No retail phone was connected, no device settings were changed and no Android image was built. The source changes are on [the framework branch](https://github.com/eyalr/platform_frameworks_base/tree/perf/android17-battery) and [the Launcher3 branch](https://github.com/eyalr/platform_packages_apps_Launcher3/tree/perf/android17-battery). The public launcher is Launcher3 with Quickstep. Google's [proprietary Pixel Launcher](https://9to5google.com/2022/07/19/lawnchair-takes-pixel-launcher-code/) and the shipping device's runtime configuration could differ.

The patch files here are reproducible inputs to the tests. Use clean snapshots at the revisions listed below when running the verifiers. The corresponding production files on these two branches already include the five original patches. The graphics experiment runs entirely on the host.

## Check whether the first finding applies

On a computer with Python 3.10+ and Android SDK Platform Tools, connect the phone through an authorized ADB session. Run the following from this directory after a representative mix of use. USB is fine for this first read.

```sh
python3 energy/battery_baseline.py
```

This reads existing counters without resetting them. It prints a small aggregate JSON report and keeps raw diagnostic dumps in memory. The [measurement guide](energy/README.md) covers missing readings, limitations and a second tool for measuring hardware energy counters where supported. The scripts were tested against simulated outputs.

| Observation | Interpretation |
| --- | --- |
| Per-network batching is off | The lost threshold cannot explain drain through this policy under the current configuration. |
| Batching is on, the transport map is empty and the override is absent | This matches the configuration bug. A trace would establish whether jobs cause extra network activity. |
| Batching is on and the cellular threshold is 3 | The default is intact at the time of the read. The two other scheduling paths below can still admit single jobs. |
| Flag or configuration unavailable | The result is inconclusive. A missing field differs from an explicitly empty map. |

Compare charge used while the screen was on and off. Divide each by its duration in hours to get the mean current for that state. These are whole-device figures. Screen-off charge includes screen doze. Screen-off uptime is time awake. Cellular active time spans the accounting period and includes foreground traffic. Neither timer identifies which job caused an activation.

## How much improvement would matter?

Google lists [19.22 Wh for the Pixel 9 Pro XL](https://support.google.com/product-documentation/answer/9682653?hl=en). For illustration, imagine a phone that lasts 24 hours on that energy, repeating the same mix of use. Extending runtime to 28.8 hours requires average power to fall from about 801 to 667 mW. That means saving roughly 3.2 Wh over the original 24 hours. Actual usable capacity and usage vary.

Multiply the number of truly avoided events by net energy saved per event. At 1,000 avoided events a day, saving 1% of this pack would require 0.69 J per event. Getting the entire illustrative 20% runtime gain from those same events would require 11.5 J each. These are break-even calculations. Actual event counts and modem costs need measurement.

## 1. Cellular jobs

The [scheduler tests and patch](scheduler/README.md) cover a specific configuration problem. A [change to any of seven connectivity properties](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#618), including the use of cellular signal strength, reloads the transport map. This can also happen at initialization if one of these properties is present.

The reload clears the map. When the threshold property is absent, the parser accepts null as zero entries, so the error handler that restores defaults never runs. A missing integer entry returns zero and the queue decision sets a minimum of one. The original code queued the lone eligible job in the host test. The patch kept the default of three and held it. Restoring defaults only for an absent property preserves intentional overrides, including an explicitly empty string.

This behavior matters only when per-network batching is enabled. [Android's flag mechanism](https://source.android.com/docs/setup/build/feature-flagging/set-values) defaults to disabled unless overridden. I found no enablement for this flag in the public [CP4A job flag directory](https://android.googlesource.com/platform/build/release/+/refs/heads/android17-qpr2-release/aconfig/cp4a/com.android.server.job/). The device's current flag is the useful check.

Two other decisions deserve a trace even when the threshold is intact. A newly scheduled job with a cached eligible network can be queued immediately. An ordinary scheduler check can also queue all ready jobs because unrelated CPU-only work is pending or running. The tests reproduce both queue choices. The network controller's activity judgment is only a proxy for radio state. Queue entry need not lead to immediate execution, a transfer or a separate radio activation.

**The first device experiment** would count occasions when the current decision differs from the intact per-network rule, without delaying any work. Match actual starts and transfers to extra modem activity. [Radio activation and time spent in a higher power state](https://developer.android.com/develop/connectivity/network-ops/network-access-optimization) are the potential cost. Compare matched runs with and without the narrow patch. Include CPU wake time, job delay and total energy through completion of the same work. Deferral past the end of a test window would create a false win.

If that trace shows a material cost, test applying the same per-network rule at more entry points. Keep urgent, user-initiated, foreground, expedited, retry, deadline, maximum-wait and Doze maintenance behavior intact, including the immediate wake-lock contract for zero deadlines. Reuse existing activity and timeout signals. A new periodic wake-up could outweigh any saving.

## 2. Sparse visual changes

Android's renderer combines changed areas into one enclosing rectangle. Updating a cursor and a distant indicator can include the unchanged area between them. The [C++ experiment](graphics/README.md) keeps up to four rectangles and falls back on a single bounding box for dense or complex updates.

| Synthetic sequence | Reduction in modeled tile-covered pixels |
| --- | ---: |
| One cursor | 0% |
| Nearby cursor and handle | 44.80% |
| Cursor and distant indicator | 99.21% |
| Three alternating update locations with triple buffering | 98.56% |
| Full-screen scrolling or dense updates | 0% |

These results measure geometric coverage with simulated 32 × 32 tiles. The model added CPU work in every workload. It does not simulate the Pixel GPU, its tile layout, memory compression, frame rate or power.

The smallest device experiment would keep the existing one rectangle for each frame and preserve disjoint rectangles only while repairing a reused buffer from earlier frames. The alternating-site workload is particularly relevant here. This first step would miss two distant changes already joined within a single frame. Compare a single traversal with a region clip against the stock path. Test pixel equality, shadows, filters, transforms, resize and buffer loss, then GPU time, memory traffic, energy and slow frames. Discard it if real clips rarely benefit or GPU overhead offsets the smaller coverage.

## 3. Redundant work with smaller expected impact

- [Notifications](notifications/README.md) includes three independent patches. Launcher3's ranking-only worker fetches active notifications to update private group maps that no longer drive a UI action in this revision. The host replay eliminated all three keyed fetches, retained both full refreshes and produced the same seven dot updates. The framework patch removes an intermediate byte array and copy on shared-memory ranking reads. The SystemUI patch avoids copying and scanning ordered keys for membership. The latter two have source checks only.
- [Alarms](alarms/README.md) avoids re-sorting future alarms. All deferred alarms are due, so they can be stably sorted separately and appended. Across 36,000 randomized deliveries, the delivered sequence and remaining store order matched. With 1,024 future alarms a delivery and fixture re-add used 2.49 µs before and 0.085 µs after in one host JVM run. At 16 future alarms the difference was just 145 ns. The patch does not reduce the number of scheduled wakes.

## 4. Other paths reviewed

- The always-on display [minute tick](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/packages/SystemUI/src/com/android/systemui/doze/DozeUi.java#194) uses a wake-up alarm. The [delayed wake-lock release](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/packages/SystemUI/src/com/android/systemui/util/wakelock/DelayedWakeLock.java#34) is a tempting target. Over 12 hours, 720 ticks times 100 ms is 72 seconds. Assuming a full extra watt throughout that delay, the delay alone would account for 0.020 Wh, around 0.1% of the pack. This calculation excludes the rest of each wake and display power. Some ticks could coincide with other activity. Shortening the delay risks interrupting rendering.
- Connected screen-on Wi-Fi link statistics have a [three-second base interval](https://android.googlesource.com/platform/packages/modules/Wifi/+/ad9e09123cdc332e21b4e66186d2b71d9a097f7c/service/ServiceWifiResources/res/values/config.xml#800) in the public configuration. These are link samples. Counting them as access-point scans or device resumes would overstate the cost. A [screen-on transition](https://android.googlesource.com/platform/packages/modules/Wifi/+/ad9e09123cdc332e21b4e66186d2b71d9a097f7c/service/java/com/android/server/wifi/ClientModeImpl.java#2875) is worth checking for closely spaced duplicate reads of the same connection. Verify vendor behavior and sample freshness before changing link-quality decisions.

## Source revisions and reproduction

The review used [frameworks/base](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451), [Launcher3](https://android.googlesource.com/platform/packages/apps/Launcher3/+/91b64952f67240db038e90bfeed2c7e297697d9c), [frameworks/native](https://android.googlesource.com/platform/frameworks/native/+/593e3052380a5890d9c5fcefcda1e7275f6a2c01) and [Wi-Fi](https://android.googlesource.com/platform/packages/modules/Wifi/+/ad9e09123cdc332e21b4e66186d2b71d9a097f7c). Each folder has its own instructions. The Java checks use source snapshots at the pinned revisions, Android service substitutes and a host JDK. System builds, Android platform tests, on-device integration and actual energy savings remain unverified.
