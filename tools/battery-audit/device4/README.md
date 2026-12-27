# Device benchmark for held overscroll stretch

The [stock platform](https://github.com/eyalr/platform_frameworks_base/tree/008444ab4b0b846a884dcbe6de97d8d5cd4e7451), [two-axis version](https://github.com/eyalr/platform_frameworks_base/tree/3cddb543acbf402c903dbf0fcc0e3395e71d0c9b) and [additional ListView and GridView version](https://github.com/eyalr/platform_frameworks_base/tree/cb522832a461f8300a798efcec3d856c8f092f99) isolate the widget changes from unrelated performance work. Each requires a corresponding platform build on the device. Installing the test APK alone leaves the underlying framework unchanged.

Apply `held-stretch-device-benchmark.patch` to frameworks/base on stock and patched Android 17 QPR2. It only adds a test under `FrameworksCoreTests` and uses public framework behavior. The same test exercises ScrollView, HorizontalScrollView, ListView, and GridView, including builds without the experimental ListView or GridView change. Standard test invocations skip it unless they enable the benchmark explicitly.

Run this on the same unlocked physical device for both builds. Keep display and refresh-rate settings, accessibility settings, and screen orientation fixed. Use shell instrumentation so the activity can enter touch mode. The harness saves and restores touch mode and the test process's animator scale.

```sh
git apply --check /path/to/held-stretch-device-benchmark.patch
git apply /path/to/held-stretch-device-benchmark.patch
atest -b -i FrameworksCoreTests

adb shell am instrument -w -r \
  -e class android.widget.HeldStretchDeviceBenchmark \
  -e heldStretchBenchmark true -e heldStretchTrials 3 \
  com.android.frameworks.coretests/androidx.test.runner.AndroidJUnitRunner > stock.txt
```

Repeat on the patched system image and save its output as `patched.txt`. Confirm the test finished successfully on both. Use `heldStretchTrials` from 1 to 10. Each capture includes CSV rows under the `held_stretch_csv` instrumentation status key, and the same rows are mirrored in logcat under `HeldStretchBenchmark`.

```sh
python3 compare.py stock.txt patched.txt > comparison.csv
```

The comparison reports trial medians for raw root draw counts and draws per elapsed second. It checks that captures contain the same number of complete trials and viewport dimensions. Preserve the raw captures so ranges and individual trial behavior are available.

## Measured intervals

| Phase | Input and observation |
| --- | --- |
| Idle | Observe the quiet attached activity for 1 second. |
| Ordinary | Swipe into the content over 24 moves at 20 ms intervals, then cancel to exclude fling. The test checks that content moved. |
| Held | Install a fresh widget in the same activity. Start at the leading edge, drag outward, and observe for 1 second without moving or lifting. |
| Release | Lift at the same position and observe for 800 ms. |

The benchmark feeds local touchscreen events on the main thread. It counts activity-root `ViewTreeObserver.OnDrawListener` callbacks. The listener increments a counter and never invalidates the UI, polls frames, or posts a Choreographer callback. Measured intervals use actual elapsed time, from start to end on the UI thread. Cold activity setup, widget replacement, and pacing between phases are outside the reported intervals.

For a useful A/B run, stock held counts should be clearly above idle, with ordinary movement present on both builds. Compare the held phase alongside the ordinary and release controls. A quiet stock trial can signal that no stretch was produced or that the device or build uses different overscroll behavior. Drawing elsewhere in the root can increase counts. Keep the device focused and quiet.

These are app activity-root draws, which can include child and decor work. They do not directly give widget display-list recordings, vsync requests, compositor frames, frame timing, visual equivalence, or energy. The harness uses an isolated activity and directed touch gestures. Its counts will differ in an app with concurrent effects. The patch passed a full-index apply check. Android compilation and execution require a platform build and an attached device and were unavailable in this workspace.
