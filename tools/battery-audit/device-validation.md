# Distinguishing fewer callbacks from longer battery life

These are proposed device checks. The host results in this directory do not measure a Pixel, the proprietary Pixel Launcher, physical frames or cellular power states.

## Establish the comparison

Start with matching Android 17 QPR2 builds. To isolate just the frame and network changes, use the preceding [framework baseline](https://github.com/eyalr/platform_frameworks_base/tree/ddbabcf7bf954665617ae80e53c06ca5030a0016) and [Launcher3 baseline](https://github.com/eyalr/platform_packages_apps_Launcher3/tree/7ba5f4b89b762391901b07f968cf2e1cd50560ed). Apply one source change at a time. Use the same vendor image, signal conditions, brightness, refresh-rate policy, thermal starting point and app data. Alternate the order of baseline and candidate runs. Measure ordinary sessions separately from deliberately adverse cases.

For the isolated [ScrollView experiment](https://github.com/eyalr/platform_frameworks_base/commit/67211ed2233c45230090e7ac9ca0fa1e7de7f16d), compare directly against its [unmodified AOSP parent](https://github.com/aosp-mirror/platform_frameworks_base/tree/008444ab4b0b846a884dcbe6de97d8d5cd4e7451). The performance branch excludes this change.

In a configured AOSP tree, the [scheduler tests](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/tests/mockingservicestests/Android.bp#L219) and [Launcher3 tests](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/tests/Android.bp#L135) are starting points for platform testing.

```sh
atest FrameworksMockingServicesTests:com.android.server.job.controllers.ConnectivityControllerTest
atest FrameworksMockingServicesTests_com_android_server_job
atest Launcher3Tests
```

## Measure the work that reached the screen

1. Use a vertical platform ScrollView. Pull to the top and bottom, hold for one second, then release. Repeat at 60 and 120 Hz where supported. Include a continuously moving gesture, a nested parent, a child that animates independently, a mid-spring catch, fling, cancellation, exact return to zero, resize, and disabling animations during the hold.
2. Log view recordings and compare images at identical points in the gesture, including the first moving frame after the hold and the last clear frame. Collect screenshots in a separate run to avoid perturbing the timing run. A hardware display list can be reused while a child or another window still produces frames.
3. In Launcher3, exercise a notification appearing and disappearing before its first scale change, a visible reversal after motion begins, ordinary binds and folder updates. Check the dot and accessibility count. Count how often the immediate reversal actually happens in mixed use.
4. Use [Perfetto FrameTimeline](https://perfetto.dev/docs/data-sources/frametimeline) to associate app frames with display frames for the tested layer. Compare frame counts, late frames and the distribution of input-to-present times. Include UI-thread, RenderThread and GPU work. Fail a candidate if it leaves a stuck effect, misses a real frame or makes the first movement after a pause consistently later.

## Measure transfers through completion

1. Check [the batching flag and thresholds](energy/README.md) first. A disabled flag rules out the handoff change as a source of savings on that build. Keep the stock flag value for any actual-use estimate.
2. In a controlled scheduler test, queue a default-network activity notification on Wi-Fi. Switch to an inactive cellular default before handling it. Include a job directly using cellular and one using a VPN over it. Repeat with verified cellular activity, a new activation callback, a lost and reused network, and an ordinary maximum-wait release. The [activity signal](https://developer.android.com/reference/android/net/ConnectivityManager.OnNetworkActiveListener) carries no network ID. Trace the default at receipt, at dispatch and at the actual transfer.
3. For GNSS, use a test provider with a failing assistance request followed by a successful same-type request before the earlier retry. Observe through the original retry deadline. Compare actual requests, bytes, download wake locks, successful assistance injection and time to first fix. Include normal first-try success, repeated failures, a second data type and an explicit request after recovery.
4. Correlate job offers with job starts, transferred bytes, modem activity and energy. Continue until both runs have completed the same useful work and returned to idle. Count extra late jobs, dropped completions, retry storms and extra wakeups as regressions. One offer may result in no transfer, and several jobs may share one radio activation.

## Attribute the change

Use the [existing energy window tool](energy/README.md) on a supported device. For separate diagnostic runs, [Perfetto power rails](https://perfetto.dev/docs/data-sources/battery-counters) can help relate power changes to the trace. Verify the device's rail labels before assigning a channel to the modem or display. Avoid adding rail energy to a whole-device total that already includes it.

Report paired energy differences per completed workload, event frequency in ordinary use and variation across repeats. If only an isolated stress case improves, report that case separately. A daily estimate needs both the observed event frequency and net device energy per event, with overlapping activity counted once.
