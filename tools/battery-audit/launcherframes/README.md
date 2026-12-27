# Launcher notification-dot animation

[Launcher3 source commit](https://github.com/eyalr/platform_packages_apps_Launcher3/commit/8b741cfbe76245a939b357c3ec2ecbfff3627e9e)

A visible notification dot can be added and then removed before the scale moves. The second update cancels the first animator while its scale is still zero, and stock Launcher starts a new 0→0 animator. The inverse can occur at scale one. The patch routes these updates through the existing immediate state path, which still cancels the previous animator, assigns the final scale, and invalidates once. Real motion and public animator calls, including the explicit 0→1 unhide keyframes, use their existing paths. [BubbleTextView dot update](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/BubbleTextView.java#L1350-L1382) · [FolderIcon dot update](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/folder/FolderIcon.java#L524-L541)

The guard applies to exact BubbleTextView, DoubleShadowBubbleTextView, and FolderIcon instances. Subclasses retain the normal virtual animation path, including any custom animation side effects. The fast path compares the current scale directly with the target, which is either positive zero or one. When equal, the existing immediate path still assigns the target, including normalizing negative zero. The pinned workspace shortcut and taskbar layouts use DoubleShadowBubbleTextView. The single- and two-line All Apps icons and the icons inside a folder use BubbleTextView. Fresh BubbleTextView binds pass `animate=false`, so the patch targets notification updates rather than initial binding. [Workspace layout](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/res/layout/app_icon.xml#L17) · [All Apps layout](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/res/layout/all_apps_icon.xml#L15) · [DoubleShadowBubbleTextView](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/views/DoubleShadowBubbleTextView.java) · [Fresh bind](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/blob/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/BubbleTextView.java#L497-L522)

PageIndicatorDots and CellLayout remain outside this patch. The page indicator's paint alpha can change during a fade through color writes or drawing, and skipping a CellLayout outline animation can change the remaining duration of a later reversal.

## Repeatability checks

Five additional JVMs on CPU 3 compared [the final patch](launcher-final.txt) with [two copies of stock](launcher-control-final.txt). The rapid-toggle case saved 19 modeled callbacks per operation. On this repeat, medians for real reversals rose by about 1–3% and fresh binds by about 3–5%. The two stock copies also differed in timing and sometimes even allocated different amounts under the host JIT. Real motion still requires the same callbacks, and initial binds create no animator. The extra condition on animated state changes has a cost that these timings do not resolve reliably.

For another five runs per comparison, the same commands used CPU 1 with `JAVA_TOOL_OPTIONS=-XX:-DoEscapeAnalysis`. This prevents the compiler from optimizing away certain fixture allocations. The [two stock copies](launcher-same-allocation-check.txt) then allocated equal amounts. Across all three view types [the patch](launcher-main-allocation-check.txt) saved 472 bytes per immediate reversal and 59 bytes on average per synthetic mixed operation. The allocation change was zero for real reversals and fresh binds. Timing still varied. These byte counts describe the host fixture only.

## Verification and measurement

Apply `0007-launcher-skip-unchanged-notification-dot-scale.patch` at the Launcher3 root. The verifier compares stock and patched Git blob IDs and runs `git apply --check` against pinned Launcher3 commit `91b64952f67240db038e90bfeed2c7e297697d9c`. Supply unmodified `BubbleTextView.java` and `FolderIcon.java` in a single directory, with Python 3, Git, and JDK 21 available.

```sh
python3 verify_launcher_frames.py /path/to/pinned-sources
taskset -c 6 python3 verify_launcher_frames.py /path/to/pinned-sources --benchmark --forks 3
taskset -c 6 python3 verify_launcher_frames.py /path/to/pinned-sources --benchmark --stock-control --forks 3
```

The host fixture compiles the exact dot state and animator-management methods against a deterministic animation clock. It covers both zero-motion reversal directions, real reversal, subclass scale ownership, virtual FolderIcon overrides, signed-zero normalization, force-unhide, hidden views, cleanup, and seeded sequences of visibility, direct animator and notification events. The benchmark uses alternating stock and patched measurements after warmup. The three independent JDK 21 processes used blocking, non-tiered compilation and one pinned CPU. Use an available CPU on your host. CPU and allocation are current Java-thread measurements of this fixture. Pulses count the modeled animator callback, with a 16 ms step and simulated 300 ms duration. Actual Choreographer coalescing, rendering, Android runtime performance, and power remain unmeasured.

| View | Scenario | Host CPU ns, stock → patch | Allocated bytes, stock → patch | Modeled animator pulses, stock → patch |
| --- | --- | ---: | ---: | ---: |
| workspace | rapid-toggle | 371 → 45 | 640 → 168 | 19.00 → 0.00 |
| workspace | real-reversal | 261 → 259 | 656 → 656 | 20.00 → 20.00 |
| workspace | mixed | 403 → 275 | 631 → 572 | 19.75 → 17.38 |
| workspace | fresh-bind | 30 → 19 | 0 → 0 | 0.00 → 0.00 |
| all-apps | rapid-toggle | 305 → 37 | 640 → 168 | 19.00 → 0.00 |
| all-apps | real-reversal | 349 → 305 | 656 → 656 | 20.00 → 20.00 |
| all-apps | mixed | 343 → 287 | 631 → 572 | 19.75 → 17.38 |
| all-apps | fresh-bind | 20 → 21 | 0 → 0 | 0.00 → 0.00 |
| folder | rapid-toggle | 252 → 45 | 640 → 168 | 19.00 → 0.00 |
| folder | real-reversal | 262 → 260 | 656 → 656 | 20.00 → 20.00 |
| folder | mixed | 302 → 223 | 631 → 572 | 19.75 → 17.38 |
| folder | fresh-bind | 21 → 27 | 0 → 0 | 0.00 → 0.00 |

The table reports medians of three process medians. The rapid-toggle case removes the constant replacement animator and keeps cancellation of the first animator. Genuine reversals and fresh binds retained the same modeled starts, pulses, invalidations, and allocation totals. Folder fresh-bind process pairs had two small decreases and one increase despite the larger separately computed medians. Paired workspace reversal timings also changed direction between processes. The identical-stock controls show variation even for equal work. The fresh-bind and real-reversal host timings leave small CPU changes unresolved. [Patch samples](benchmark.txt) · [Identical-stock control samples](benchmark-control.txt)
