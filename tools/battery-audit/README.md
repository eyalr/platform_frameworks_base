# Where Android could save battery on a Pixel

See [framework wakeups](framework-wakeups.md) for audio checks, Doze motion alarms, notification expiry, gesture registration and always-on display refreshes.

Start with the [mixed workload rerun](mixed-workloads.md) for a comparison of the isolated tests, shared wakeups, captured traffic and the limits of the energy estimates. The [phone protocol](energy/README.md#counterbalanced-phone-study) checks work completed and order effects when comparing three builds.

**Both platform scroll directions now reuse the last hardware recording during a stationary stretch.** In an isolated one-second hold at 120 Hz, the host replay needed 2 recordings instead of 120. The performance branch also preserves a matching bound content sync when connectivity returns. No Pixel battery-life improvement has been measured.

This review uses public Android 17 QPR2 sources. No retail phone was connected, no device settings were changed and no Android image was built. The source changes are on [the framework branch](https://github.com/eyalr/platform_frameworks_base/tree/perf/android17-battery) and [the Launcher3 branch](https://github.com/eyalr/platform_packages_apps_Launcher3/tree/perf/android17-battery). The public launcher is Launcher3 with Quickstep. Google's [proprietary Pixel Launcher](https://9to5google.com/2022/07/19/lawnchair-takes-pixel-launcher-code/) and the shipping device's runtime configuration could differ.

The five original changes cover Launcher3, ranking transport, SystemUI, JobScheduler and alarm delivery. The framework branch also includes [compact notification ranking keys](https://github.com/eyalr/platform_frameworks_base/commit/e298ade4654dcc31dc8820d87a19bd4f016b57e4). Patch files in the test folders are inputs for the verifiers. Use the clean revisions specified in each folder. The separate experiment branches start at the pinned framework revision so each change can be evaluated on its own.

## Periodic syncs and keepalives

The [sync change](https://github.com/eyalr/platform_frameworks_base/commit/f42660164012ea9c00a2ec6f3961d8ddd0e0d6db)
checks whether a higher-priority request can still run before it interrupts another account's
transfer. The [IPsec change](https://github.com/eyalr/platform_packages_modules_IPsec/commit/3c039a98639cabb0036dcc83db3294185882bf12)
prevents retired hardware callbacks from starting obsolete keepalives and keeps software
fallback available on the current network. Build the two branches at `frameworks/base` and
`packages/modules/IPsec` respectively. Both preserve the app APIs.

| Controlled case | Android 17 QPR2 | Previous battery build | Updated build |
| --- | ---: | ---: | ---: |
| [Adapter starts for six completed periodic syncs](periodicsync/README.md) with ineligible interruptions | 12 | 12 | 6 |
| Modeled cellular activations in those six conflicts with an idle modem and five-second tail | 12 | 12 | 6 |
| Same calculation with a fifteen-second tail | 6 | 6 | 6 |
| [Loopback packets sent to the obsolete destination](keepalive/README.md) during a system-UID migration and offload failure | 4 | 4 | 0 |
| Obsolete software alarm expiries in the same 160-second simulation | 3 | 3 | 0 |

The previous framework commit was `69370fa7df33d9098089894d4a58dc3d2fea3b38`. Both controls
used the same stock IPsec module. These tests deliberately trigger races. Ordinary syncs
and keepalives retained their schedules. Successful recovery can send additional packets
on the correct network. The host does not measure firmware transmissions, CPU resumes,
modem energy or how often these races happen on a phone.

The [recurring alarm experiment](heartbeats/README.md) stays in the replay. Moving a batch
earlier eliminated six timer expiries in two scenarios. In one, the CPU would already
have been awake at the original deadline and the new timing increased modeled radio
activity from 126 to 162 seconds. Android's alarm policy remains unchanged.

For a [device comparison](energy/README.md#wi-fi-and-modem-activity), separate idle and
already-active networks, and keep successful transfers and connection continuity constant.
Record ordinary sessions separately from forced races. Check timer starts, suspend cycles,
radio active time, and rail energy per completed transfer where the device reports them.

## Wi-Fi and cellular activity

The [cellular study](cellular-study.md) covers concurrent clock updates during
a switch from Wi-Fi to cellular. Android's location and time services now share
a fresh response. In ten successful overlaps the host received ten time requests
instead of twenty. Failed requests still triggered the second exchange. The
study also explains why this branch leaves ready jobs free to run after a switch.

The [radio study](radio-study.md) compares upstream, the previous fork and the new changes.
It covers Wi-Fi listening after suspend, IPv6 registration traffic, and a duplicate GPS assistance
download that can use cellular data. The [measurement harness](energy/README.md#wi-fi-and-modem-activity)
now records controller activity and charge when the device reports them.

## Wi-Fi packet filtering

In a [quiet one-hour replay](apf/quiet.md), the [NetworkStack branch](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/perf/android17-battery)
reduced potential host wakeups from 36 to 8 on an eligible 2 KiB APF v6 station.
The chip answered 29 periodic IPv6 multicast queries. With those queries removed,
all three builds had eight potential wakeups. Larger devices with full multicast
offload already handle these queries. An independent test covers a router advertising
a short-lived prefix that Android's kernel ignores. Phone energy remains unmeasured.

The [previous replay](apf/available-space.md) covers equivalent router advertisements
and router-directed multicast listener reports when every filter fits.

The [earlier capacity study](apf/README.md) covers devices with less program space.
Use the NetworkStack branch in `packages/modules/NetworkStack` when building Android.
This framework fork contains the replay and measurement tools.

## Screen-off wakeups

These three changes are enabled in the framework. They preserve the app-facing APIs.
The host comparisons use [AOSP Android 17 QPR2](https://github.com/aosp-mirror/platform_frameworks_base/tree/008444ab4b0b846a884dcbe6de97d8d5cd4e7451),
the [fork immediately before these changes](https://github.com/eyalr/platform_frameworks_base/tree/080151fb57a0237e1917680aab92bd17c7d0076d)
and this revision. Each row measures a separate workload.

| Workload | Upstream | Prior fork | Current | What was counted |
| --- | ---: | ---: | ---: | --- |
| [GPS batching](gnssbatch/README.md) over the hour after the first flush | 120 | 120 | 12 | Timer-driven flushes plus hardware buffer reports in a simulated receiver |
| [Last wakeup cancelled](disarm/README.md) in 20 trials | 20 | 20 | 0 | Expiries on the wakeup slot using Linux `CLOCK_BOOTTIME` timerfds |
| Same cancellation with a separate non-wakeup timer | 20 | 20 | 0 | Wakeup slot expiries. The other timer still fired 20 times in each build |
| [Idle checks](idledemand/README.md) over 100 simulated screen-off intervals with no idle jobs and flexibility disabled | 100 | 100 | 0 | Wake-capable idleness alarm deliveries |
| Idle checks with a job requiring idle, or with flexibility enabled | 100 | 100 | 100 | Wake-capable deliveries in each control |

The GPS receiver takes a fix every five seconds. It initially flushes every 30 seconds. After
the allowed delay increases, the framework preserves the first deadline for buffered locations
and lets the 60-fix hardware buffer fill thereafter. Counting that first flush gives 121 signals
on either baseline and 13 on the candidate. All three delivered the same 726 fixes in order.
The replay assumes the receiver accepts the new configuration and retains its buffered fixes.

The idle check can still run if the processor is already awake. When work arrives during a
deferred alarm's delivery window, JobScheduler keeps the original end of the window. The tests
also cover unplugging during a pending charging window and registering work after the window.

### Reproduce the comparison

Use Linux, a C++17 compiler, Python 3.10 or newer and JDK 21. From the candidate checkout,
pass three framework source directories in the order above. The [offline suite](smoke4/README.md)
can also stage the sources from Git and check the production files against their recorded hashes.

```sh
python3 tools/battery-audit/energy/wake_cost.py /path/to/upstream /path/to/prior . --mj-per-resume 1
```

The input of 1 mJ is a unit scale for a sensitivity calculation. If an isolated resume costs
`E` mJ, the GPS replay saves `108 × E` mJ in resume energy when each signal wakes the processor
independently. If each signal overlaps an existing wake, the incremental resume saving is zero.
The calculation excludes processing, sensor and radio energy. It cannot establish phone power
or predict how often these workloads occur.

For hardware tests, use the [paired screen-off study](energy/README.md#count-kernel-suspend-cycles-and-selected-alarm-deliveries)
with `--wake-details` on all builds. Compare successful suspend cycles, alarm deliveries,
screen-off awake time, charge and individual rails separately. Keep the number and timing of
requested fixes or jobs fixed, verify delivery deadlines, and retain the controls above.
Check that no other wakeup remains armed during the cancellation test. A kernel timer that
expires after cancellation can wake the processor without any corresponding alarm delivery.

## JobScheduler wakeups and radio activity

The [deadline change](deadlines/README.md) is enabled by default. A periodic deadline only removes the time constraint. For example, a job that still needs charging cannot use that wakeup while the phone is unplugged. The scheduler keeps one-off override deadlines, revisits blocked work when constraints change, and selects the earliest eligible job even when the head of the deadline queue is blocked. Apps keep the same JobScheduler API.

These host replays compare [Android 17 QPR2](https://github.com/eyalr/platform_frameworks_base/tree/008444ab4b0b846a884dcbe6de97d8d5cd4e7451), the [preceding battery branch](https://github.com/eyalr/platform_frameworks_base/tree/060bfa8cdb62efb3359229883a97ad06cfa649a2), and this revision. The last column enables an additional [network activity experiment](activation/README.md) on this revision.

| Scenario | Upstream | Prior fork | Current default | Experiment enabled |
| --- | ---: | ---: | ---: | ---: |
| Wake-capable deadline callbacks with prompt delivery | 35 | 35 | 4 | 4 |
| Wake-capable deadline callbacks with staggered blocked jobs and delivery at the end of the alarm window | 29 | 29 | 1 | 1 |
| Modeled incremental radio energy when a late minimum-latency timer misses an active network | 3,060 mJ | 3,060 mJ | 3,060 mJ | 18 mJ |
| Modeled incremental radio energy when a later transfer already covers the job and the first offer waits 750 ms | 0 mJ | 0 mJ | 0 mJ | 135 mJ |

The deadline replay exercises the same time controller in both configurations. All five simulated dispatch times matched in the prompt-delivery scenario. Each staggered run delivered the same one-off job. The counts are simulated alarm deliveries. The device may already be awake or multiple alarms may share a resume.

Registering the useful alarm earlier can give Android more time to defer it. The scheduler uses the skipped timestamps to limit that effect without waking the device at those timestamps. This adds work when programming a new alarm behind many blocked jobs. Unrelated alarms and changing constraints can still alter actual delivery times. The [deadline results](deadlines/results.txt) include the registration and queue scan costs.

The radio replay uses one 128 KiB transfer and a 16-second tail model. A fresh signal can let eligible work use the current network activity, but it cannot tell the scheduler that another transfer would have covered that work later. The experiment stays off by default. The minimum-latency alarm itself cannot wake the phone.

Use the [offline suite](smoke4/README.md) to verify the source revisions and replay the scenarios. The [screen-off measurement guide](energy/README.md#benchmark-screen-off-jobscheduler-changes) covers matched phone runs, CPU wakeup attribution, suspend time, charge and per-rail energy. Device measurements are pending.

## Animation frames and cellular transfers

The following changes were added to the two performance branches. Each row describes a particular host test. These counts measure different kinds of work and cannot be added together.

| Change | What happened in the replay | What limits the saving |
| --- | --- | --- |
| [ScrollView and HorizontalScrollView](stretch4/README.md) · [code and tests](https://github.com/eyalr/platform_frameworks_base/commit/4721b74e866dda3c20d150d053981c08c5ef1c84) | At all four edges, an isolated held pull went from 120 recordings to 2 at 120 Hz, and 60 to 2 at 60 Hz. The modeled stretch vector and spring state matched on every tick. | A 250 ms scrollbar fade raised the 120 Hz count to 32. Continuous movement or a redraw on every tick still needed 120. Requires the exact platform classes, an app targeting Android 10 or newer and a stretch in the view's own hardware recording. |
| [Content sync on reconnect](sync4/README.md) · [code and tests](https://github.com/eyalr/platform_frameworks_base/commit/fd893a2a54e13c15702335a11990f944a9117c6f) | An already bound transfer avoided one cancellation in both callback orders. One order also avoided a potential restart. Queued operations were still posted immediately. | This requires a connectivity recovery while an adapter remains bound. JobScheduler constraint loss and explicit cancellation still stop work. Actual radio activations were not measured. |
| [Solid text cursor](cursor3/README.md) · [code and test](https://github.com/eyalr/platform_frameworks_base/commit/db8ceab5eda702769df4e3f4f0a88a9894aaa919) | A focused, editable field with a collapsed selection reached the 512-callback test limit and still had a callback queued. The fix requests one redraw with a layout, then queues no blink callbacks. | This requires the zero interval accessibility option. The ordinary 500 ms interval still produced four callbacks in two seconds. Callbacks can share a display frame. |
| [Launcher3 All Apps](everydayframes/README.md) · [code](https://github.com/eyalr/platform_packages_apps_Launcher3/commit/c59b50a73046edb3100a361912e69746cfc61769) | Releasing a fast scroll before the track widens now skips 9 width updates at 60 Hz or 18 at 120 Hz. Genuine reversals and full drags retained their widths and update counts. | A concurrent popup fade kept all those frame slots busy. The savings are animator work and allocation. |
| [GNSS assistance retries](psds/README.md) · [code](https://github.com/eyalr/platform_frameworks_base/commit/502fbb6d8af5269863cba46cdc83b7f455cbd707) | A GPS assistance download failed and another request of the same type succeeded before the retry. Downloader invocations and download wake-lock acquisitions both fell from three to two. | Requires PSDS assistance downloads and an overlapping recovery. A callback already merged into the offline reconnect set stays there to protect explicit requests. Network I/O was simulated. |
| [Default network handoff](activehandoff/README.md) · [code and platform test](https://github.com/eyalr/platform_frameworks_base/commit/0708272e40d6fa3a48c742684cb1a3fafc80447b) | An old Wi-Fi signal caused two job offers on an inactive cellular replacement, one direct and one via VPN. Both were suppressed. A genuinely active replacement retained both offers. A separate burst of 256 activity signals queued one message. | Requires per-network batching. The controller can only identify the default observed when the untagged signal arrives. The ordinary maximum-wait policy still applies. A job offer need not cause any radio use. |
| [Launcher3 notification dots](launcherframes/README.md) · [code](https://github.com/eyalr/platform_packages_apps_Launcher3/commit/8b741cfbe76245a939b357c3ec2ecbfff3627e9e) | Reversing before the first visible movement went from 19 modeled animator updates to zero. A synthetic mix averaged 19.75 before and 17.38 after. Genuine reversals and initial binds retained the same update counts. | Other views can keep the frame running. The frequency of such reversals on a real launcher is unknown. Smaller CPU differences on ordinary paths varied across repeated JVMs. |

The [two-axis implementation](https://github.com/eyalr/platform_frameworks_base/commit/3cddb543acbf402c903dbf0fcc0e3395e71d0c9b) keeps the stock touch and draw methods. The edge effect itself decides when to stop requesting redraws. In [eight rotated rounds](stretch4/benchmark-summary.md) and [a second 12-round run](stretch4/README.md), neither axis had a consistent ordinary-scroll CPU penalty. A confirmed hold allocated 32 modeled bytes for its duration-scale observer. The [earlier vertical tests](stretch3/README.md) document the original regression and fix.

The [release comparison](compat4/README.md) covers the [Android 17 release patch](compat4/ports/held-stretch-android17-release.patch) and [Android 16 QPR2 patch](compat4/ports/held-stretch-android16-qpr2-release.patch). Both scroll directions, the solid-cursor fix and Launcher3 fast-scroll behavior passed host replays on both earlier snapshots. These ports cover scrolling only. Android 16 QPR2 has a separate [reconnect threading caveat](sync4/README.md#portability). The [Launcher3 tests](launcher4/README.md) exercise touch and animator behavior on Android.

**[ListView and GridView](lists4/README.md) stay on a [separate branch](https://github.com/eyalr/platform_frameworks_base/tree/perf/android17-list-stretch).** The 120 Hz top-edge hold including release went from 141 to 23 recordings. All 192 scenarios and eight fallback checks passed. At 60 Hz, the long-hold workload used 63.1% less host CPU, while a six-tick hold used 14.2% more. The [attached-view benchmark](device4/README.md) can compare root draws on stock and modified system images.

The [original reconnect study](sync3/README.md) found that two broader strategies moved a queued launch outside the modeled active window. The adopted change preserves the original scheduling policy. Retained jobs still appear in subsequent duplicate checks. The [follow-up source and tests](https://github.com/eyalr/platform_frameworks_base/commit/9b24bf9cdc47b92dfc182eeb781823813c6a1921) skip constructing operations that cannot match, preserve full equality checks for possible duplicates and avoid repeated key-buffer growth.

In [11 paired host runs](sync8/README.md) with 16 queued jobs and one active adapter, reconnect through dispatch across distinct accounts used 40.9% less CPU and allocated 65.2% fewer bytes than stock at the median. For the same account and profile, allocation fell 15.5%. CPU improved in seven runs and regressed in four, so the CPU effect for that case remains uncertain. The same-account ordinary scheduling test used 12.5% less CPU at the paired median.

Two other ways to skip work changed visible behavior. Stopping a [scrollbar fade on short content](scrollfade/README.md) left a public drawable at a different opacity and could hide the thumb after content grew. Removing a [constant scale animation](everydayframes/README.md) changed the interaction with a new predictive-back gesture. The performance branches keep the original behavior for both cases.

Two broader proposals failed the controls. [Suppressing next-frame requests from later-phase callbacks](frameworkframes/README.md) shifted a real callback from 32 to 48 ms in one replay and lost a callback on an exception path. [Delaying a ready cellular job](cellular/README.md) added 4.5 seconds without reducing cold starts in one case and increased them from one to two in another. Both changes are confined to test inputs.

Use the [offline host runner](smoke4/README.md) to check the pinned production sources, apply the patches in temporary directories and run the widget, Launcher3, network and GNSS replays. The [device validation plan](device-validation.md) covers baseline builds, platform tests, frame timing, cellular activity and measurement through completion of the same useful work.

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
