# Distinguishing fewer callbacks from longer battery life

These are proposed device checks. The host results in this directory do not measure a Pixel, the proprietary Pixel Launcher, physical frames or cellular power states.

## Establish the comparison

Start with matching Android 17 QPR2 builds. To isolate just the frame and network changes, use the preceding [framework baseline](https://github.com/eyalr/platform_frameworks_base/tree/ddbabcf7bf954665617ae80e53c06ca5030a0016) and [Launcher3 baseline](https://github.com/eyalr/platform_packages_apps_Launcher3/tree/7ba5f4b89b762391901b07f968cf2e1cd50560ed). Apply one source change at a time. Use the same vendor image, signal conditions, brightness, refresh-rate policy, thermal starting point and app data. Alternate the order of baseline and candidate runs. Measure ordinary sessions separately from deliberately adverse cases.

For the latest changes, start at the [preceding framework revision](https://github.com/eyalr/platform_frameworks_base/tree/2fbbce8c1087d026bda009536a5efd27a008c291) and [preceding Launcher3 revision](https://github.com/eyalr/platform_packages_apps_Launcher3/tree/8b741cfbe76245a939b357c3ec2ecbfff3627e9e). For the isolated overscroll comparison use [stock AOSP](https://github.com/aosp-mirror/platform_frameworks_base/tree/008444ab4b0b846a884dcbe6de97d8d5cd4e7451), the [first experiment](https://github.com/eyalr/platform_frameworks_base/commit/67211ed2233c45230090e7ac9ca0fa1e7de7f16d) and the [revised version](https://github.com/eyalr/platform_frameworks_base/commit/a5e0d7fd7416adfa40ad9cea702acb0cf332588c).

In a configured AOSP tree, the [scheduler tests](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/tests/mockingservicestests/Android.bp#L219) and [Launcher3 tests](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/tests/Android.bp#L135) are starting points for platform testing.

```sh
atest FrameworksMockingServicesTests:com.android.server.job.controllers.ConnectivityControllerTest
atest FrameworksMockingServicesTests_com_android_server_job
atest FrameworksCoreTests:android.widget.TextViewTest
atest FrameworksServicesTests:com.android.server.content.SyncManagerTest
atest Launcher3Tests
```

## Measure the work that reached the screen

1. Use a vertical platform ScrollView. Pull to the top and bottom, hold for one second, then release. Repeat at 60 and 120 Hz where supported. Include a continuously moving gesture, a nested parent, a child that animates independently, a mid-spring catch, fling, cancellation, exact return to zero, resize, and disabling animations during the hold.
2. Log view recordings and compare images at identical points in the gesture, including the first moving frame after the hold and the last clear frame. Collect screenshots in a separate run to avoid perturbing the timing run. A hardware display list can be reused while a child or another window still produces frames.
3. In Launcher3, exercise a notification appearing and disappearing before its first scale change, a visible reversal after motion begins, ordinary binds and folder updates. Check the dot and accessibility count. Count how often the immediate reversal actually happens in mixed use.
4. Use [Perfetto FrameTimeline](https://perfetto.dev/docs/data-sources/frametimeline) to associate app frames with display frames for the tested layer. Compare frame counts, late frames and the distribution of input-to-present times. Include UI-thread, RenderThread and GPU work. Fail a candidate if it leaves a stuck effect, misses a real frame or makes the first movement after a pause consistently later.

### Separate independent redraws

- For the [stretch test](stretch3/README.md), compare a still finger with no incoming moves, ongoing zero-delta movement and small real adjustments. Repeat with normal scrollbars and with scrollbars disabled in the test view. Track recordings requested by the scrollbar separately. Include a foreign recording canvas, a software snapshot and hide/show during a hold. Check ordinary scrolling CPU and input latency after resuming.
- For the [cursor test](cursor3/README.md), keep an editable field focused with a collapsed selection. Count messages, CPU, cursor invalidations and displayed frames separately at 500 ms, at 333 ms and in the solid setting. Switch to solid during a hidden phase, lose and regain focus, and switch back. A solid cursor must appear and remain visible without a repeating timer.
- For the [All Apps test](everydayframes/README.md), start and release a fast scroll before the track width changes. Then repeat after a visible width change and after a full drag. Record width callbacks separately from popup animation and check the displayed section and final thumb position.

## Measure transfers through completion

1. Check [the batching flag and thresholds](energy/README.md) first. A disabled flag rules out the handoff change as a source of savings on that build. Keep the stock flag value for any actual-use estimate.
2. In a controlled scheduler test, queue a default-network activity notification on Wi-Fi. Switch to an inactive cellular default before handling it. Include a job directly using cellular and one using a VPN over it. Repeat with verified cellular activity, a new activation callback, a lost and reused network, and an ordinary maximum-wait release. The [activity signal](https://developer.android.com/reference/android/net/ConnectivityManager.OnNetworkActiveListener) carries no network ID. Trace the default at receipt, at dispatch and at the actual transfer.
3. For GNSS, use a test provider with a failing assistance request followed by a successful same-type request before the earlier retry. Observe through the original retry deadline. Compare actual requests, bytes, download wake locks, successful assistance injection and time to first fix. Include normal first-try success, repeated failures, a second data type and an explicit request after recovery.
4. Correlate job offers with job starts, transferred bytes, modem activity and energy. Continue until both runs have completed the same useful work and returned to idle. Count extra late jobs, dropped completions, retry storms and extra wakeups as regressions. One offer may result in no transfer, and several jobs may share one radio activation.

### Catch interrupted syncs

Run the [reconnect scenario](sync3/README.md) using a test sync adapter and a server that logs operation IDs, bytes and completion. Start one transfer and schedule a second local change. Cause an observed offline-to-online transition while the first adapter remains bound. Also test a real network loss that makes JobScheduler stop the job. Check both STOP/repost orders, a new job reusing an ID, explicit cancellation, a delayed server retry and periodic work. Verify the queued job retains its launch timing and that legitimate STOP and cancellation requests are honored. Record how often reconnects actually overlap a bound transfer during normal use. A seamless default-network handoff may never enter this path.

## Attribute the change

Use the [existing energy window tool](energy/README.md) on a supported device. For separate diagnostic runs, [Perfetto power rails](https://perfetto.dev/docs/data-sources/battery-counters) can help relate power changes to the trace. Verify the device's rail labels before assigning a channel to the modem or display. Avoid adding rail energy to a whole-device total that already includes it.

Report paired energy differences per completed workload, event frequency in ordinary use and variation across repeats. If only an isolated stress case improves, report that case separately. A daily estimate needs both the observed event frequency and net device energy per event, with overlapping activity counted once.
