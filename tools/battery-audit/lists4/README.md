# Held stretch in ListView and GridView

The [isolated list branch](https://github.com/eyalr/platform_frameworks_base/commit/cb522832a461f8300a798efcec3d856c8f092f99) adds the code and Android test to the [two-axis baseline](https://github.com/eyalr/platform_frameworks_base/commit/3cddb543acbf402c903dbf0fcc0e3395e71d0c9b). The main performance branch omits the list change pending short-hold and movement measurements. The [same device benchmark](../device4/README.md) works on both builds.

The candidate extends the shared ScrollView and HorizontalScrollView implementation to the framework's exact ListView and GridView classes when the application's target SDK is above P. A held touch at either vertical edge can reuse its stretch in the owning display list. A real pull, release, absorb, animation-scale change, or interrupted gesture restores the existing draw path as needed. The active pointer, window focus, and touch mode gate the optimization. Checking the SCROLL state as well as OVERSCROLL matters because the list can show stretch with the default zero overscroll distance. Wheel pulls use the shared single-invalidation path. Subclasses, including ExpandableListView, and apps targeting P or earlier still construct ordinary EdgeEffects. The helper leaves compatibility glow and drawing into a foreign or software canvas on the existing path.

The production patch is a full-index diff against the unchanged Android 17 QPR2 AbsListView blob `3a046aac61ec8ecf93860f7e53768973ed46957b` on the framework fork at `e4383d5`. Its precondition is the final shared helper from the vertical and horizontal held-stretch change. The second patch only adds a platform test.

## Host checks

With a pristine AbsListView source and the shared stretch change applied to a second checkout, run:

```sh
python3 replay.py /path/to/pristine/core/java/android/widget/AbsListView.java \
    /path/to/patched/core/java/android/widget
```

The runner checks both source trees' Git blob hashes, applies this patch in a temporary directory, and executes extracted original and patched methods and the full EdgeEffect and shared helper on Java 21. The harness supplies Android stand-ins for time, input state, invalidation, and recording properties. All 192 scenarios in `results.csv` compare stretch output and state across both widget shapes, two edges, 60 and 120 Hz, and the two supported touch modes. Eight additional checks exercise ListView and GridView subclasses, an older target, compatibility glow, missing window focus, non-touch mode, an invalid pointer, and a non-drag touch state. None registers a hold observer. The 192 scenarios include stationary holds, continuing motion, other work requiring frames, fine motion, reversal and exact-zero consumption, wheel interruption, foreign recording, changed animator duration scale, visibility change, overscroll mode change, absorb, and cancel followed by release.

At 120 Hz in the ListView top-edge SCROLL scenario, the isolated hold and release recorded 141 times in stock and 23 with the patch. Continuous movement recorded 151 times both ways. A hold interrupted by a wheel pull went from 143 to 25 recordings. Modeled render output matches within the stand-ins. These figures measure host work opportunities only. Device wakeups, HWUI output pixels, real allocations, and battery life remain unmeasured.

## Host CPU and allocation probe

```sh
python3 replay.py /path/to/pristine/core/java/android/widget/AbsListView.java \
    /path/to/patched/core/java/android/widget --benchmark --cpu 3 --rounds 12 > cpu.csv
```

Each round uses independent OpenJDK 21.0.13.1 processes with identical class names, fixed heap, one active CPU, non-tiered compilation and blocking JIT compilation. The two stock runs reuse the same class files. Run order rotates through all six permutations twice. After warming each workload, the benchmark samples thread CPU and Java allocation seven times. The table gives the median of the paired percentage changes in per-process sample medians across 12 rounds. CPU ratios compare each candidate or repeat with the stock run from its own round. Negative values mean less thread CPU.

| ListView gesture at modeled 60 Hz | Recordings stock → candidate | Candidate CPU vs stock | Stock repeat CPU vs stock | Candidate extra host bytes |
| --- | ---: | ---: | ---: | ---: |
| Interior scroll, 20 moves | 20 → 20 | +1.8% | −10.2% | 0 |
| Continuing edge stretch, 20 moves then release | 33 → 33 | +5.3% | −1.2% | 0 |
| Repeated edge reversal, 24 moves then release | 24 → 24 | +5.9% | −0.4% | 0 |
| Short hold, 6 ticks then release | 16 → 12 | +14.2% | +6.2% | 32 |
| Long hold, 60 ticks then release | 70 → 12 | −63.1% | −2.3% | 32 |

All 1,260 samples, including the stretch checksum, are in `cpu.csv`. Each workload produced the same checksum across all variants. The gesture loop drives the pinned `releaseGlow`, eligible top/bottom edge pull block from `scrollIfNeeded`, and draw and cancel methods. A small position model replaces child layout, recycling, and nested input dispatch. The host canvas is reused and records only the stretch vector. The measured hold allocation represents the modeled weak listener registration. No actual ViewRoot, render traversal, or ART is involved.

Long holds were faster in all 12 rounds, with paired CPU changes ranging from −70.6% to −49.2%. Movement timings vary across stock repeats. For example, the reversing workload's stock repeat ranged from −28.0% to +19.6%. The host results leave ordinary movement cost unresolved. Short holds save fewer recordings and can cost more CPU in this model. These are reasons to validate real touch and recording cost before enabling ListView and GridView by default.

## Android platform test

From the frameworks/base checkout containing the final shared stretch helper:

```sh
git apply --check 0012-park-held-stretch-in-list-and-grid.patch
git apply 0012-park-held-stretch-in-list-and-grid.patch
git apply --check 0012-list-grid-held-stretch-platform-tests.patch
git apply 0012-list-grid-held-stretch-platform-tests.patch
atest FrameworksCoreTests:android.widget.HeldListStretchRecordingTest
```

The test sends touch input synchronously to an attached ListView and GridView and checks their own native recording nodes for stretch. It checks continuation after cancelling the parked pull. It uses the existing manifest-declared TextViewActivity and restores the prior input mode and animation scale. Run on a device or emulator with a focused activity using shell instrumentation, which can set touch mode. The test asserts these conditions before it checks the stretch. The patches passed apply checks against applicable local materials. The Android test is staged for real-device execution because this environment has no platform build, ADB, or device. Native confirmation and ordinary interaction profiling remain appropriate before enabling ListView and GridView by default.
