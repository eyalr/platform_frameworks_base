# Launcher3 fast-scroller Android regression test

The [Launcher3 performance branch](https://github.com/eyalr/platform_packages_apps_Launcher3/commit/63a5b821c5c9e3f38f957c61616c4c016bd84e3b) includes the tests. Run the `atest` command directly on that revision. The patch below is for replay against the preceding revision.

Apply `fast-scroller-android-regression.patch` to the Launcher3 fork at `c59b50a73046edb3100a361912e69746cfc61769`. The baseline contains the existing width optimization. The only production addition is a package-private, read-only test accessor for the current width animator.

The instrumentation test sends real MotionEvents into RecyclerViewFastScroller. Immediate release and cancellation must stop the expansion and leave no replacement animator at minimum width. A completed expansion must reach the wider thumb bounds and a release must restore the minimum. Cancelling an in-progress expansion after widening must preserve the current width as the new animator starts. Replaying an unchanged animator value must leave the view's invalidation count unchanged.

Each sequence runs in one main-loop task. Synthetic input timestamps pass the drag threshold without sleeping. The test explicitly seeks and ends ObjectAnimator instances, so it does not wait on frame timing or change the device's animator duration scale.

## Run in a platform checkout

```sh
git -C packages/apps/Launcher3 apply --check /path/to/fast-scroller-android-regression.patch
git -C packages/apps/Launcher3 apply /path/to/fast-scroller-android-regression.patch
atest Launcher3Tests:com.android.launcher3.views.RecyclerViewFastScrollerTest
```

The exact-source host check verifies the patch and confirms that removing the accessor recovers the original production source. It then replays the width methods against the pre-fix stock blob from AOSP `91b64952f67240db038e90bfeed2c7e297697d9c`.

```sh
python3 verify_fast_scroller_test.py /path/to/fork /path/to/pre-fix-source /path/to/everydayframes
```

The host check passed 51,200 differential steps and the directed release, reversal, and subclass cases. Android compilation and instrumentation were not run in this workspace.
