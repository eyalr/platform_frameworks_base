# Share held-stretch redraw parking with HorizontalScrollView

This incremental frameworks/base patch applies to the performance branch at `e4383d5`. It moves the existing vertical ScrollView implementation into package-private `ScrollStretchEdgeEffect` and uses it for horizontal ScrollView too. The existing protected View recording-ownership check and EdgeEffect helper are unchanged. The standalone patch applies directly to the Android 17 QPR2 stock pin. The verifier applies both paths and compares the resulting blobs. Both widgets keep their entire original AOSP `draw()` and `onTouchEvent()` bodies. An owned edge runs the parking logic during an actual edge draw and parks only after a confirming draw with no new pull.

Only exact ScrollView and HorizontalScrollView instances in apps targeting newer than Android P create private edges. Existing subclasses and replaced/custom EdgeEffects retain their own scheduling. The shared edge retains stock behavior when drawing into a foreign RenderNode, including another ScrollView's recording. Legacy glow draws keep their animation scheduling. The two owned edges replace the two ordinary edge objects, preserve one weak duration-scale registration through pull jitter, and unregister on release, exact zero, visibility loss, detach, or mode disable. Unsupported direct mutation of modern hidden edge fields remains outside the compatibility guarantee.

Both axes re-arm drawing when a retracting pull consumes all input, and when touch interception stops a drag. The shared observer watches duration-scale disable, while the widgets separately handle their existing input and lifecycle methods. Nested-dispatch scenarios apply to vertical ScrollView. Losing the only child, or changing its visibility away from VISIBLE, wakes the paused edge and restores ordinary scheduling. In horizontal ScrollView a parked stretch retains the X direction recorded on the owning RenderNode. The test fixture rotates the canvas matrix 90 or 270 degrees for the two horizontal edges.

## Reproduce

Use Git, Python 3, and JDK 21, with the flat AOSP source snapshots or the two repository roots supplied as arguments. The AOSP input provides `View.java`, `EdgeEffect.java`, `ScrollView.java`, and `HorizontalScrollView.java` from commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The perf input provides the published `View.java`, `ScrollView.java`, and `EdgeEffect.java`. The verifier checks both source sets, the incremental patch, and the output blobs.

```sh
python3 verify_stretch.py /path/to/aosp /path/to/perf --axis horizontal
python3 verify_stretch.py /path/to/aosp /path/to/perf --axis vertical
taskset -c 4 python3 verify_stretch.py /path/to/aosp /path/to/perf --axis horizontal --benchmark --cpu 4 --forks 8
taskset -c 4 python3 verify_stretch.py /path/to/aosp /path/to/perf --axis vertical --benchmark --cpu 4 --forks 8
```

The functional replay compiles pinned draw, move, and edge methods and checks vector and spring state at each simulated tick. It covers partial and exact-zero reversal, catch, absorb, cancellation/release, the wheel pull/release fragment, size changes, disabled overscroll and animator duration, hidden and re-shown views, jitters, and external recording or software canvases. The host models ViewRoot invalidation, Canvas transforms, and display-list retention. The direct wheel fragment during a hold is a method-level stress check. The horizontal generic-motion entry point dispatches wheel events only when the view is not dragging. Hardware-backed Android regression tests are separate.

## Results

At 120 simulated Hz an isolated one-second horizontal hold falls from 120 recordings to 2. Thirty independent recordings in that window produce 31 including confirmation, and an independent recording on every tick still produces 120. An isolated one-second hold at 60 Hz falls from 60 to 2. The vertical results remain the same as perf. The 98% number describes the isolated 120 Hz edge-driven case. With a modeled 250 ms scrollbar fade, the same test records 32 times at 120 Hz. Fading scrollbars, input events, and other invalidations can cause independent redraws. Continuous edge movement records every tick in both versions.

In eight rotated CPU4 rounds, the horizontal hold costs 1.89 µs per sequence in the new code compared with 4.55 µs for stock and 5.37 µs for perf. The paired median reduction versus stock is 2.75 µs (median interval 1.34–4.80 µs reduction). Vertical hold costs 1.79 µs compared with 4.82 µs for stock and 1.75 µs for perf.

For ordinary movement, the paired new-minus-stock median is +0.97 ns per horizontal move and +0.89 ns per vertical move. The intervals include zero and span about −2.1 to +4.5 ns horizontally and −3.5 to +4.6 ns vertically. Relative to perf, medians are +0.06 and +0.09 ns per move respectively, with intervals including zero. Moving-edge and one-frame hold intervals also include zero. These samples have insufficient resolution to rule out small changes.

The host model charges 32 bytes to the weak duration-scale registration during a newly confirmed hold. The vertical build already paid that cost. No comparable allocation appears in ordinary movement, moving pulls, or one-frame holds. Horizontal instances now use two owned edges with extra state in place of the two regular EdgeEffect objects. The host allocation measurement excludes view construction and cannot establish their object sizes on ART.

See `benchmark-summary.md` and the two raw CPU4 logs for workload and A/A comparisons. The benchmark uses OpenJDK 21.0.13.1 and a simulated 60 Hz clock. An ordinary operation runs 20 moves. The other operations include the release and up to 36 simulated decay ticks.

CPU measurements describe host-thread work in a simulated recording loop. Device ART, HWUI frames, and power are unmeasured. Stock, perf, and new variants use the same JVM binary names in separate warmed processes on CPU4, with a rotated order and a repeat of the identical stock compiled class. Raw A/A values show process variability. Recorder objects and frame clocks are simulated, and reported allocations describe the host fixture.

## Ordinary scrolling with a second compiler configuration

The [horizontal](horizontal-c2.txt) and [vertical](vertical-c2.txt) repeats use 12 rotated rounds per axis on a second CPU with non-tiered C2 compilation. Reproduce by adding `--benchmark --cpu 2 --jvm c2 --only normal --forks 12` to each functional command above. Pass each log to `python3 summarize_cpu.py`. All four variants allocated zero bytes per ordinary move in the fixture.

| Paired median per move | Horizontal | Vertical |
| --- | ---: | ---: |
| Stock repeat minus stock | +0.06 ns | +0.06 ns |
| New minus stock | −0.19 ns | −0.11 ns |
| New minus previous perf | −0.13 ns | −0.21 ns |

All median intervals include zero. The [platform tests](../widget4/README.md) are included alongside the production source.

## Earlier release application checks

The [tested ports](../compat4/README.md) address the differences below.

The standalone patch does not apply directly to the staged Android 17 release or Android 16 QPR2 release sources. Both differ in the View documentation context and `@Hide` import. Android 17 release also differs in the ScrollView intercept-down trace context. Android 16 QPR2 additionally lacks the ScrollView state fields near the constructor feature constant. The edge and horizontal hunks apply in both checkouts. See `older-release-apply.txt`.
