# Where Android could save battery on a Pixel

**The revised overscroll change keeps the 98.3% reduction in isolated redraws.** The ordinary-scroll CPU penalty from the first version no longer stood out from measurement noise. The framework branch also fixes a repeating zero-delay timer when a user chooses a solid text cursor. How often these paths run in mixed use is unknown. There is no measured battery-life percentage yet.

This review uses public Android 17 QPR2 sources. No retail phone was connected, no device settings were changed and no Android image was built. The source changes are on [the framework branch](https://github.com/eyalr/platform_frameworks_base/tree/perf/android17-battery) and [the Launcher3 branch](https://github.com/eyalr/platform_packages_apps_Launcher3/tree/perf/android17-battery). The public launcher is Launcher3 with Quickstep. Google's [proprietary Pixel Launcher](https://9to5google.com/2022/07/19/lawnchair-takes-pixel-launcher-code/) and the shipping device's runtime configuration could differ.

The five original changes cover Launcher3, ranking transport, SystemUI, JobScheduler and alarm delivery. The framework branch also includes [compact notification ranking keys](https://github.com/eyalr/platform_frameworks_base/commit/e298ade4654dcc31dc8820d87a19bd4f016b57e4). Patch files in the test folders are inputs for the verifiers. Use the clean revisions specified in each folder. The separate experiment branches start at the pinned framework revision so each change can be evaluated on its own.

## Animation frames and cellular transfers

The following changes were added to the two performance branches. Each row describes a particular host test. These counts measure different kinds of work and cannot be added together.

| Change | What happened in the replay | What limits the saving |
| --- | --- | --- |
| [Vertical ScrollView](stretch3/README.md) · [code](https://github.com/eyalr/platform_frameworks_base/commit/69469bca92c368f69daabe9011209510f6cd897d) | A one-second stationary pull at either edge went from 120 view recordings to 2 at 120 Hz, and 60 to 2 at 60 Hz. The model matched the visible stretch vector and spring state on every tick. | With an independent 250 ms scrollbar fade, the 120 Hz hold needed 32 recordings. With another redraw every tick it still needed 120. Applies to unmodified platform ScrollViews in apps targeting Android 10 or newer. |
| [Solid text cursor](cursor3/README.md) · [code and test](https://github.com/eyalr/platform_frameworks_base/commit/db8ceab5eda702769df4e3f4f0a88a9894aaa919) | A focused, editable field with a collapsed selection reached the 512-callback test limit and still had a callback queued. The fix requests one redraw with a layout, then queues no blink callbacks. | This requires the zero interval accessibility option. The ordinary 500 ms interval still produced four callbacks in two seconds. Callbacks can share a display frame. |
| [Launcher3 All Apps](everydayframes/README.md) · [code](https://github.com/eyalr/platform_packages_apps_Launcher3/commit/c59b50a73046edb3100a361912e69746cfc61769) | Releasing a fast scroll before the track widens now skips 9 width updates at 60 Hz or 18 at 120 Hz. Genuine reversals and full drags retained their widths and update counts. | A concurrent popup fade kept all those frame slots busy. The savings are animator work and allocation. |
| [GNSS assistance retries](psds/README.md) · [code](https://github.com/eyalr/platform_frameworks_base/commit/502fbb6d8af5269863cba46cdc83b7f455cbd707) | A GPS assistance download failed and another request of the same type succeeded before the retry. Downloader invocations and download wake-lock acquisitions both fell from three to two. | Requires PSDS assistance downloads and an overlapping recovery. A callback already merged into the offline reconnect set stays there to protect explicit requests. Network I/O was simulated. |
| [Default network handoff](activehandoff/README.md) · [code and platform test](https://github.com/eyalr/platform_frameworks_base/commit/0708272e40d6fa3a48c742684cb1a3fafc80447b) | An old Wi-Fi signal caused two job offers on an inactive cellular replacement, one direct and one via VPN. Both were suppressed. A genuinely active replacement retained both offers. A separate burst of 256 activity signals queued one message. | Requires per-network batching. The controller can only identify the default observed when the untagged signal arrives. The ordinary maximum-wait policy still applies. A job offer need not cause any radio use. |
| [Launcher3 notification dots](launcherframes/README.md) · [code](https://github.com/eyalr/platform_packages_apps_Launcher3/commit/8b741cfbe76245a939b357c3ec2ecbfff3627e9e) | Reversing before the first visible movement went from 19 modeled animator updates to zero. A synthetic mix averaged 19.75 before and 17.38 after. Genuine reversals and initial binds retained the same update counts. | Other views can keep the frame running. The frequency of such reversals on a real launcher is unknown. Smaller CPU differences on ordinary paths varied across repeated JVMs. |

The updated [isolated ScrollView branch](https://github.com/eyalr/platform_frameworks_base/tree/experiment/android17-held-stretch) and the performance branch use identical source files. Both keep the complete stock touch and draw methods. The view's own edge effect now decides when to stop requesting redraws. The [12-round host benchmark](stretch3/benchmark-summary.md) measured 224.6 ns per 20 ordinary moves on stock, 248.4 ns for the [old experiment](stretch/README.md) and 222.9 ns for the revision. On a second compiler configuration the revision took 228.7 ns against 226.2 ns stock. Both paired intervals include zero, as does the [extended interpreter control](stretch3/interpreter-check.md). A confirmed hold still requires a duration-scale observer and adds 32 modeled bytes of allocation. The new edge objects have extra fields.

**[Reconnect experiment](sync3/README.md) · [source](https://github.com/eyalr/platform_frameworks_base/commit/9d4c9b81db11e95cce522afa7274a2bad051068a)**. When connectivity returns, a namespace scan can include a running content sync. Preserving that matching transfer removed one adapter stop in both tested callback orders and a potential restart in one. Queued syncs kept their timing. Two broader alternatives moved an immediate launch outside a modeled five-second active window. The narrower change remains separate because host CPU results varied and actual radio activations have not been measured.

Two other ways to skip work changed visible behavior. Stopping a [scrollbar fade on short content](scrollfade/README.md) left a public drawable at a different opacity and could hide the thumb after content grew. Removing a [constant scale animation](everydayframes/README.md) changed the interaction with a new predictive-back gesture. The performance branches keep the original behavior for both cases.

Two broader proposals failed the controls. [Suppressing next-frame requests from later-phase callbacks](frameworkframes/README.md) shifted a real callback from 32 to 48 ms in one replay and lost a callback on an exception path. [Delaying a ready cellular job](cellular/README.md) added 4.5 seconds without reducing cold starts in one case and increased them from one to two in another. Both changes are confined to test inputs.

The [device validation plan](device-validation.md) covers the matching baseline builds, platform tests, frame timing, cellular activity and measurement through completion of the same useful work.

## Algorithm experiments

**Notification ranking.** Android [re-sorts the active list](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/notification/NotificationManagerService.java#11540) during notification processing. The [new implementation and benchmark](ranking/README.md) apply a technique used in [DuckDB's 2025 sort redesign](https://duckdb.org/2025/09/24/sorting-again). Pack the fixed fields in comparison order and keep a reference to any app-supplied text. In Android, a shorter app key can sort *after* a longer one because a formatted rank follows the text. Comparing that suffix on demand preserves the original order without building the string on each pass.

With a single priority change in a list of 64 and a 20% probability of nonempty app keys, median host CPU fell from 31.68 to 14.30 µs and temporary allocation fell from 15,088 to 1,184 bytes per sort. The patch adds one long per record. The benchmark substitutes a simple preliminary comparator and a Java map. Even 10,000 such sorts would save only about 0.17 CPU seconds at this measured rate. The operation is much cheaper, but a substantial change in battery life would require larger sources of waste.

| Separate test | What the replay found | Decision |
| --- | --- | --- |
| [Frame callback queue](choreographer/README.md) · [branch](https://github.com/eyalr/platform_frameworks_base/tree/experiment/android17-frame-callbacks) | A checked pointer reduces the work to post a burst of equal deadlines from quadratic to linear. At 64 callbacks, CPU fell 74% in the initial test and 82% in a repeat restricted to one logical CPU. | Keep experimental. Several small and reverse-ordered queues slowed down. Measure callback counts per frame on a phone before deciding. |
| [Delayed animations](animation/README.md) | With a 350 ms delay at 120 Hz, an isolated animator requested 14 frame callbacks and one timer in place of 53 callbacks. An active neighbor eliminated the benefit. | Keep the timer change in replay only. A 65 ms late timer changed the animation in five out of six stress cases. |
| [Vulkan repaint probe](sparse/README.md) · [branch](https://github.com/eyalr/platform_frameworks_base/tree/experiment/android17-vulkan-damage-trace) | The original and instrumented damage calculations agreed in 16,013 host cases. Two disjoint areas covered just 129 of 3,078 pixels in one test. | Measure real frame history first. The opt-in trace leaves drawing and presentation unchanged. |
| [Automatic brightness](display/README.md) · [branch](https://github.com/eyalr/platform_frameworks_base/tree/experiment/android17-ambient-lux) | With no further sensor readings, timer callbacks fell from 450 to 4 in 30 minutes. With 2,000 noisy readings they fell from 3,092 to 3,084. | Keep stock behavior. A late callback can change the light estimate. Handler callbacks do not count device wakes. |
| [SIEVE XML cache](xmlcache/README.md) · [branch](https://github.com/eyalr/platform_frameworks_base/tree/experiment/android17-xml-sieve) | The [NSDI 2024 policy](https://www.usenix.org/conference/nsdi24/presentation/zhang-yazhuo) saved one open out of 159 over [172 requests derived from 59 layouts](xmltraces/README.md). A synthetic adverse sequence increased opens from 2,404 to 3,804. | Keep the four-slot FIFO default. |
| [Network batching simulator](radio/README.md) | A policy based on [2026 research on online acknowledgment](https://arxiv.org/abs/2604.13428) reduced modeled cold launches from 12 to 9 in the mixed workload. The 95th percentile wait rose from 41 to 53 seconds. | Keep current scheduling. The result depends on assumed radio activity and uses synthetic jobs. The paper's performance bound does not extend to this replay. |

## Check whether cellular batching affects this phone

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
