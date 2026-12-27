# Launcher All Apps fast-scroller width

A user can end or cancel a fast-scroll drag before the track visibly widens. Stock cancels the widen animation, then starts a 150 ms collapse animator from the minimum width to the same minimum width. The private track-width setter already returns on equal widths. The patch keeps the cancellation, reads the width after cancellation, and skips the replacement animator if the width already matches the requested width. It clears the retired reference in that case. There are no listeners on this private animator. Popup or A–Z visibility fades, scrollbar touch handling, and completion callbacks use the existing paths. A reversal after any width movement still animates normally. [RecyclerViewFastScroller.java](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/views/RecyclerViewFastScroller.java#L337-L387)

The full-index patch uses a file blob shared by pinned Launcher3 at `91b64952f67240db038e90bfeed2c7e297697d9c` and fork revision `8b741cfbe76245a939b357c3ec2ecbfff3627e9e`. [Fork source](https://github.com/eyalr/platform_packages_apps_Launcher3/blob/8b741cfbe76245a939b357c3ec2ecbfff3627e9e/src/com/android/launcher3/views/RecyclerViewFastScroller.java#L459-L468)

## Verification and benchmark

The host harness compiles the exact patched and stock width, drag-start, and drag-completion methods. It models an integer-width animator and separate popup-frame demand. Directed checks cover release before width movement, real reversal, and subclass invalidation. At 60 and 120 Hz, 51,200 seeded event comparisons matched width, invalidation count, thumb and drag state, and popup lifecycle. There is no Android build or on-device trace in this deliverable.

Run with Python 3, Git, and JDK 21. Set the CPU to an available core for pinned measurement.

```sh
python3 verify_fast_scroll.py /checkout/Launcher3 --verify-only
for run in 1 2 3; do
  taskset -c 4 python3 verify_fast_scroll.py /checkout/Launcher3 > "benchmark-$run.csv"
done
taskset -c 4 python3 verify_fast_scroll.py /checkout/Launcher3 --stock-control > benchmark-control.csv
```

The table reports medians of three process medians. The mixed trace is 25% releases without width movement and 75% reversals after movement. Allocation counts refer to the Java host fixture, not Android animator object sizes.

| Rate | Workload | Width callbacks, stock → patched | Host allocated bytes per gesture | Host CPU ns per gesture |
| ---: | --- | ---: | ---: | ---: |
| 60 Hz | Quick release | 9 → 0 | 80 → 40 | 323 → 58 |
| 60 Hz | Real reversal | 12 → 12 | 80 → 80 | 406 → 405 |
| 60 Hz | Full drag | 18 → 18 | 80 → 80 | 584 → 593 |
| 60 Hz | Mixed | 11.25 → 9.00 | 80 → 70 | 383 → 313 |
| 120 Hz | Quick release | 18 → 0 | 80 → 40 | 576 → 83 |
| 120 Hz | Real reversal | 24 → 24 | 80 → 80 | 762 → 755 |
| 120 Hz | Full drag | 36 → 36 | 80 → 80 | 1,135 → 1,120 |
| 120 Hz | Mixed | 22.50 → 18.00 | 80 → 70 | 702 → 573 |

Every removed callback overlapped the independently modeled popup fade in these traces. Modeled width-only frame slots stayed at zero. This demonstrates less work within shared animation frames. It gives no display-frame or battery savings estimate. The genuine controls produced identical allocations and callback counts. Minor host CPU variation also appears across the stock controls. [Raw runs](benchmark.csv) · [Identical-stock control](benchmark-control.csv)

## Separate All Apps search-scale candidate

The All Apps search-exit path starts a scale restore even if it is at 1. A 1→1 animator can still own that property for 200 ms. A subsequent predictive-back progress write changes the scale to 0.95. A stock pulse then restores it to 1 while hypothetical suppression would leave 0.95. The public `getAllAppScale()` accessor also exposes the animation state. An installed end listener adds another lifecycle dependency. The narrow fast-scroller patch leaves this path alone. The fixture demonstrates the interruption at the exact controller-method level and does not measure how often a real device produces it. [Search exit caller](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/allapps/ActivityAllAppsContainerView.java#L450-L464) · [Scale controller](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/allapps/AllAppsTransitionController.java#L214-L287)

```sh
python3 probe_search_scale.py /directory/with/pinned/AnimatedFloat-and-AllAppsTransitionController
```

[Interruption result](search-scale-counterexample.csv)
