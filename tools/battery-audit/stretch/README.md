# Original ScrollView held-stretch experiment

This directory reproduces the first experiment at `67211ed`, including its ordinary scrolling cost. The [revised implementation and three-way comparison](../stretch3/README.md) supersede it.

[Isolated source commit](https://github.com/eyalr/platform_frameworks_base/commit/67211ed2233c45230090e7ac9ca0fa1e7de7f16d) · [Device checks](../device-validation.md)

Stock vertical ScrollView requests another draw while a stretch is held, even though only a receding stretch advances the spring. This patch waits for a confirming draw with no new pull and then parks the repeated invalidation. The cached RenderNode retains the stretch until the view re-records its display list. [EdgeEffect draw](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/EdgeEffect.java#L589-L691) · [RenderNode reuse](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/View.java#L24689-L24711)

The patch restores a redraw on pull reversal, including exact-zero and nested dispatch cases. Catch, release, absorb, mode disable, duration-scale disable, and software drawing also cover corresponding wakeups. Public EdgeEffect drawing and finishing behavior stays the same. The optimization is limited to exact ScrollView and EdgeEffect instances in apps targeting newer than Android P. Older apps can mutate the hidden edge fields without invalidating the view. Unsupported direct mutation in a modern app can still leave a held vector cached until the next view invalidation. [Reverse-pull handling](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/ScrollView.java#L913-L970) · [Legacy field access](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/ScrollView.java#L124-L155)

Four booleans and a listener reference track eligibility, confirmation, paused invalidation, and visibility. A duration-scale observer registers only when a still hold is confirmed. It unregisters on a non-hold draw, hide, or detach. A view hidden during a hold requests a redraw when shown again. A confirmed hold allocates the listener and weak registration. [Duration-scale registration](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/animation/ValueAnimator.java#L343-L398)

## Verify

Apply `0008-scroll-view-stop-reinvalidating-held-stretch.patch` at the frameworks/base root. With Git, Python 3, and JDK 21, supply the original `EdgeEffect.java` and `ScrollView.java` in one directory from commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`.

```sh
python3 verify_stretch.py /path/to/pinned-sources
python3 verify_stretch.py /path/to/pinned-sources --benchmark --forks 3
```

The verifier checks exact blob IDs and `git apply --check`, compiles the pinned EdgeEffect, and extracts ScrollView drawing, input, lifecycle, and wakeup methods. It compares the recorded vector, glow, distance, velocity, and spring state at each simulated tick. It also checks that independent EdgeEffect.draw() still returns true during a held stretch.

## Results

| Scenario | 60 Hz recordings, stock → patch | 120 Hz recordings, stock → patch |
| --- | ---: | ---: |
| One-second stationary hold, either edge | 60 → 2 | 120 → 2 |
| Release afterward, release window only | 11 → 11 | 21 → 21 |
| Continuously moving pull | 60 → 60 | 120 → 120 |
| Ordinary scroll | 20 → 20 | 40 → 40 |
| Glow pull and release | 66 → 66 | 132 → 132 |
| Custom ScrollView, custom edge and target-P controls | 60 → 60 | 120 → 120 |

The replay matched stock for partial and exact-zero reverse pull, nested dispatch, absorb, catch, wheel input, resize, overscroll and duration-scale disable, software draw, and hide/disable/show. [Replay](verification.txt)

| 60 Hz host workload | CPU ns, stock → patch | Bytes, stock → patch |
| --- | ---: | ---: |
| normal | 321 → 402 | 0 → 0 |
| moving | 3540 → 3486 | 0 → 0 |
| short-hold | 1761 → 1823 | 0 → 0 |
| held | 5986 → 2183 | 0 → 48 |

CPU and allocation are per workload, using the median of three warmed JDK 21 JVM medians. Normal and moving use 20 input ticks. Short hold uses one held tick and long hold uses 60, followed by release. The first implementation registered immediately and added 48 modeled bytes even to moving and short holds. The confirmation check removes those allocations. Ordinary-scroll host CPU still increased after the draw and move refactors, so keep the patch on an experimental branch. [Final samples](benchmark.txt) · [Immediate-hold baseline](immediate-hold-benchmark.txt) · [Confirmed hold before idle fast path](confirming-hold-before-idle-fast-path.txt) · [Idle fast path before move refactor](confirming-hold-before-move-refactor.txt)

In a [five-process repeat](repeat-five.txt) pinned to CPU 2, the long hold took 5.46 → 2.03 µs per sequence. The ordinary 20-move control took 312 → 369 ns. All five paired comparisons showed more CPU time for ordinary scroll, with a median paired increase of 3.8 ns per move. Moving pulls were slightly slower in all five repeats as well. These follow-up results support keeping the source change isolated.

The host JIT originally inlined the 313-byte stock draw method and declined to inline a 351-byte version of the confirming-draw patch. Increasing the inlining threshold alone did not erase the ordinary-scroll overhead. Separating the edge drawing logic reduced the host draw method to 55 bytes. The host then inlined both methods at default settings. The timing difference persisted.

The host simulates input dispatch, canvas transforms, retained RenderNode properties and View scheduling. It does not measure Android runtime CPU, HWUI work, physical frames, or energy. This patch should remain experimental pending hardware validation at fixed 60/120 Hz.
