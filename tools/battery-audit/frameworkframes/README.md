# Choreographer later-phase VSYNC investigation

The patch adds an opt-in trace for immediate, owner-thread posts into a strictly later phase when those posts cause the first next-VSYNC request. It preserves callback scheduling on both frame clock paths. To collect the diagnostic in an AOSP test build, change the compile-time `TRACE_LATER_PHASE_VSYNC` constant to true and enable the view trace tag. The patch keeps it false. The corresponding follow-up marker says whether any callback was due **at accepted frame entry**. An empty queue at entry is weaker evidence than an entirely idle frame, since another thread may post after entry.

## Why generic suppression is unsafe

In the isolated case, input and its later callback both ran at 16 ms. Stock requested two VSYNCs and accepted an empty frame at 32 ms. Suppression removed that request. Overlapping work still used the next frame. Equal-phase, delayed, and foreign-thread requests retained their stock scheduling.

- If the posting callback throws, dispatch can abort before the later phase. Stock has a next VSYNC to service the pending callback. Naive suppression strands it.
- When an input callback first posts later-phase work, then spends 19 ms before posting earlier-phase work, the earlier post can use the already-requested 32 ms VSYNC. Suppression requests too late in the virtual timeline, moving that callback from 32 ms to 48 ms. End-of-frame fallback cannot recover the earlier request time.
- Legacy exposes the accepted last-frame timestamp through `getLastFrameTimeNanos()`. Removing the empty frame changes it from 32 ms to 16 ms. In the `noMoreResync` path, the actual `AnimationTime` sees `onVsyncScheduled()` when the request is made. In the replay, a between-frame clock read at wall time 21 ms returned 16 ms on stock and 21 ms after suppression. The clock also tracks animation IDs and jank history.
- ViewRootImpl traversal synchronization barriers order ordinary Handler messages relative to layout work. Renderer notifications and buffer-stuffing recovery add further obligations. The patch leaves those paths, nested and external scheduling, callback removal, and exception propagation on stock behavior.

These results favor source-specific filtering when a producer can establish there is no actual consumer. The suggested generic suppression remains a host counterfactual. [Choreographer scheduling and clocks](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/Choreographer.java#644) · [AnimationTime](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/animation/AnimationUtils.java#564) · [ViewRootImpl traversal barrier](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/ViewRootImpl.java#3518)

## Reproduce

The JDK 21 host runner checks exact Git blob IDs at AOSP revision `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, checks patch applicability, and extracts the real callback queue, posting, scheduling, and dispatch methods plus the real `AnimationTime`. A virtual display and Handler supply deterministic times and events. The 18 ordinary shadow-vs-stock comparisons match requests, callback order/timing, and sampled clock values.

```sh
python3 replay.py /path/to/Choreographer.java /path/to/AnimationUtils.java > results.txt
```

On the host, seven warmed per-thread CPU samples for the isolated chain had medians of 169 ns stock, 171 ns shadow, and 113 ns for the unsafe omission. Shadow tracing uses host recorder stubs, so this excludes device tracing, Binder, and graphics costs. Android framework build, Looper and renderer behavior, battery, and physical display activity require device validation.
