# Event-driven start-delay replay for ValueAnimator

The prototype parks a handler that has only one eligible, self-pulsing, delayed plain ValueAnimator. It keeps the first pulse, which establishes the animator's scaled start time from the frame timestamp. Later frames are skippable only while the original method would return before any update, listener call, pause/resume mutation, or start-time change. The experiment changes no production scheduler.

AOSP's `ValueAnimator.start` registers with `addAnimationCallback(0)` even when the animator has its own start delay. The handler reposts a vsync while its list is nonempty. `doAnimationFrame` sets `mStartTime` on the first pulse and returns early on subsequent pulses before that time when the animator has not been seeked. [ValueAnimator start](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/animation/ValueAnimator.java#1128) · [Frame method](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/animation/ValueAnimator.java#1558) · [AnimationHandler](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/animation/AnimationHandler.java#110)

## Replay rules

The replay checks for the original no-op state after the first pulse. It arms one simulated timer two display periods before the established start time and only parks when there is time to skip a pulse. After the timer or an interruption, the animator stays on ordinary handler pulses. A seek, pause, resume, competing animation, or visible refresh-rate change cancels a pending timer and re-arms the handler at once. Canceling the only animator removes it without requesting another pulse. A second animator present from the first pulse prevents parking.

Every time, visible fraction bit pattern, and listener event is compared in order. The replay uses the exact pinned `doAnimationFrame`, `animateBasedOnTime`, and supporting start, seek, pause, resume, cancel, and end methods. Host shims provide the Animator base, identity value interpolation, listener recording, fixed duration scale, and callback plumbing. The harness models Choreographer slots at 60 or 120 Hz, converts frame times to milliseconds by truncation, and coalesces with independent work in the mixed case. It does not exercise Android's Looper, frame commits or jank correction, asynchronous traces, deferred end callbacks, or listener reentrancy.

The overlapping-animation control has a concrete analogue in AOSP Launcher3. Folder reorder staggers child animation delays from zero with a decaying increment, and `CellLayout` starts a plain ValueAnimator for each child. The first active animation can already need pulses while later children wait, so the single-animator guard should reject the overlap. The replay models this with an immediate neighbor, while the later competing-animation scenario exercises re-arming after parking. [FolderPagedView.java](https://android.googlesource.com/platform/packages/apps/Launcher3/+/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/folder/FolderPagedView.java#731) · [CellLayout.java](https://android.googlesource.com/platform/packages/apps/Launcher3/+/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/CellLayout.java#1150)

## Results

All 48 ordinary comparisons matched callback timestamps, event order, and animated values across 40, 150, and 350 ms delays, two refresh rates, and eight scenarios. Five of six deliberately late-timer cases changed observations. The remaining case was too short to park. These are representative rows from `results.csv`.

| Scenario | Refresh | Delay | Handler requests | Handler-only frames | Extra timers |
| --- | ---: | ---: | ---: | ---: | ---: |
| Idle | 60 Hz | 150 ms | 15 → 9 | 15 → 9 | 1 armed and fired |
| Independent work on half of slots | 60 Hz | 150 ms | 15 → 9 | 7 → 4 | 1 armed and fired |
| Idle | 120 Hz | 350 ms | 53 → 14 | 53 → 14 | 1 armed and fired |
| Independent work on half of slots | 120 Hz | 350 ms | 53 → 14 | 26 → 6 | 1 armed and fired |
| Active neighbor from the first pulse | 120 Hz | 350 ms | 53 → 53 | 53 → 53 | 0 |

“Handler-only” means that the synthetic timeline had no independent frame work at that slot. It measures the narrower chance to remove a frame dispatch, while the request column includes coalesced callbacks on frames already needed. Scheduled, fired, and canceled timers are separately counted. CPU timer overhead and physical display vsync or wakeup behavior were not measured.

At 60 Hz with a 150 ms delay, the first pulse at 16.667 ms sets the start time to 166 ms after frame-time truncation. The prototype skips the six slots from 33.333 through 116.667 ms, fires the timer at about 132.667 ms, and resumes pulses at 133.333 ms. Both runs deliver the first start and value update at the 166.667 ms slot.

Adding 65 ms to the timer moved the start callbacks by roughly 33.3 ms at 60 Hz and 50 ms at 120 Hz for the 150 ms delay. The longer overshoot at 120 Hz follows from using two shorter periods as lead time. A refresh change that is explicitly observed re-arms the handler and preserves the baseline callbacks in this model. This leaves on-device wake latency, refresh-transition observability, and interruption-hook coverage as prerequisites for any production policy.

## Reproduce

Use Python 3 and JDK 21. From this directory, pass a checkout of `frameworks/base` at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, or exported `ValueAnimator.java`, `AnimationHandler.java`, and `Choreographer.java` at that revision.

```sh
python3 replay.py /checkout/frameworks/base > results.csv
```

The runner verifies all three source blobs and compiles the extracted animator methods under the host shims. The CSV is deterministic. All counts are synthetic replay metrics. Battery or rendering impact on a Pixel remains unmeasured.
