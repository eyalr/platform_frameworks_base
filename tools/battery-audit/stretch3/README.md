# Stop repeated recordings of a stationary ScrollView stretch

Stock vertical ScrollView records the same stretch vector on subsequent frames while a finger holds still. The new implementation keeps AOSP's `ScrollView.onTouchEvent()` and `ScrollView.draw()` exactly. Only the private ScrollView-owned edge can park repeated invalidations, after a confirming draw with no pull. A hidden protected View helper identifies its own hardware recording by RenderNode identity. Draw calls into a foreign recording canvas, including another ScrollView's RenderNode, retain the stock continuation behavior. [Pinned ScrollView](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/ScrollView.java#L2163-L2220) · [Pinned EdgeEffect](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/EdgeEffect.java#L589-L691)

This applies to exact vertical ScrollViews in apps targeting newer than Android P. Legacy-target views, ScrollView subclasses and replacement EdgeEffects retain stock scheduling. A parked edge re-arms drawing when a reverse pull consumes the whole scroll delta or a nested parent handles the remainder. Release, absorb, overscroll disable, an external software draw and duration-scale disable also restore redraws. Hide and detach remove observation, and restored visibility can redraw previously parked state. Unsupported direct replacement of modern hidden edge fields while a hold is parked can still leave cached pixels until another view invalidation.

The two private edges replace, rather than supplement, the stock EdgeEffect objects. Each has an owner reference and three booleans. Regular scrolling and unconfirmed pulls never register an observer. A confirmed hold registers the edge itself as a duration-scale listener, avoiding a separate listener object. Registration survives small touch adjustments and ends with the stretch, including exact-zero reversal. The View retains one visibility bookkeeping boolean. Object alignment and device heap bytes were not measured.

## Reproduce

The standalone patch applies to frameworks/base commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The incremental patch applies to the published experiment at `67211ed2233c45230090e7ac9ca0fa1e7de7f16d`. Apply one patch. The verifier validates pinned and output Git blobs, runs both apply checks and verifies the two patches produce identical sources.

```sh
python3 verify_stretch.py /path/to/pinned/aosp/sources /path/to/published/experiment
python3 verify_stretch.py /path/to/pinned/aosp/sources /path/to/published/experiment --benchmark --forks 12 --cpu 6
```

Supply AOSP EdgeEffect.java, ScrollView.java, and View.java as flat files or an Android source root. The published experiment input needs its EdgeEffect.java and ScrollView.java. The verifier takes unchanged View.java from the pinned AOSP input when it is absent in that snapshot. It requires Git, Python 3 and JDK 21. Functional replay compares the exact stock and candidate EdgeEffect/ScrollView logic at 60/120 Hz against the same retained-display-list model. It checks vectors and spring state on every tick, including both edges, partial and exact-zero reversals, nested scrolling, release/intercept/catch/absorb, wheel, resize, settings, software drawing, visibility, jitter, and legacy/custom cases and direct or whole-view draws into another ScrollView's hardware recording. CPU runs use the same class names, separate fresh JVMs, CPU6 affinity, `-Xbatch`, rotating order, and an unchanged AOSP repeat using the same compiled classes. Raw samples are labeled by round and variant.

## Results

The [original harness](../stretch/verify_stretch.py) [reproduced the earlier slowdown](prior-five-runs.txt) in all five runs. On CPU 2, the median time for 20 ordinary moves rose from 253.6 to 333.6 ns. The comparison below uses the revised harness, which puts each implementation in its own JVM and rotates run order. Compare times within a harness.

The four-round interpreter test was inconclusive. A [24-round follow-up](benchmark-normal-int-24-cpu2.txt) on the final annotated sources yielded 17,616 ns per 20 moves for stock and 17,247 ns for the revision. The [paired difference interval](interpreter-check.md) includes zero. Use `--jvm int --cpu 2 --only normal --forks 24` to reproduce this run.

| Host replay | AOSP → old → new recordings |
| --- | --- |
| Isolated one-second hold, 60 Hz | 60 → 2 → 2 |
| Isolated one-second hold, 120 Hz | 120 → 2 → 2 |
| No new moves, 120 Hz with 30 independent redraws | 120 → 31 → 31 |
| No new moves, 120 Hz with one modeled 250 ms scrollbar fade | 120 → 32 → 32 |
| Redraw independently requested every 120 Hz tick, with or without moves | 120 → 120 → 120 |
| Continuous moving pull, 120 Hz | 120 → 120 → 120 |
| Release after the hold, 120 Hz release phase only | 21 → 21 → 21 |

The old and new candidates matched AOSP on visible vectors and spring state each tick. The new patch also preserves AOSP scheduling during a foreign hardware recording. [Replay](verification.txt)

In the 12-round CPU6 tiered JIT test, ordinary CPU was 225 ns for AOSP, 236 ns for its byte-identical repeat, 248 ns for the published experiment, and 223 ns for the new patch per 20-move sequence. The paired new-versus-AOSP median was −0.04 ns per move, with a median interval of −2.28 to +1.09 ns per move. The A/A paired median was +0.20 ns per move, with an interval of −1.70 to +1.72. In the 16-round non-tiered C2 control, the new paired median was +0.20 ns per move, with an interval of −0.77 to +2.75. The compiled host tests detected no ordinary-path regression. The four-round interpreter sensitivity had a higher positive estimate and too few rounds for a bounded 95% interval.

Moving and short holds added no host allocation and their paired CPU intervals included zero. A confirmed long hold allocated 32 modeled bytes (old experiment: 48). Under jitter, the original experiment repeatedly re-registered and allocated 720 modeled bytes per sequence. The new edge registered once and allocated 32 bytes. See the [benchmark summary](benchmark-summary.md) and raw runs [tiered CPU6](benchmark-cpu6.txt), [C2 CPU2](benchmark-normal-c2-cpu2.txt), and [interpreted CPU6](benchmark-normal-interpreted-cpu6.txt).

The C2 and interpreted controls use the same verification command with `--jvm c2 --cpu 2 --only normal --forks 16` and `--jvm int --cpu 6 --only normal --forks 4`, respectively. Use `python3 summarize_cpu.py` with a raw file to regenerate the tables. CPU runs preceded adding only the Android `@Hide` and `@NonNull` annotations to the View helper. The final annotated blobs passed the replay and patch-application checks.

Host timings, allocations, and recording counts describe this fixture. They do not measure actual ViewRoot/ART or HWUI work, hardware refresh, Pixel power, or app-level frequency. Stock ScrollView shows a scrollbar by default. A still finger can therefore be accompanied by independent redraws during scrollbar fading or continued zero-delta events that awaken scrollbars. The 98% figure applies to isolated 120 Hz edge-driven recordings, not to all display frames.
