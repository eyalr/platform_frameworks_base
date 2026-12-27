# Stop rescheduling the solid text cursor

Android exposes a zero blink interval for the accessibility setting that keeps the text cursor solid. The stock Editor renders that value as continuously visible, but also uses it as the Handler delay. A focused editor with a collapsed selection can continuously repost the runnable at the same uptime, including before a layout exists.

The patch uses the existing suspension path when starting a solid cursor. If the cursor is eligible and a layout exists, it invalidates the cursor once so a previously hidden blink phase becomes visible. A runnable queued under a positive interval also enters the solid path if the interval is zero when it runs. If invalidation reentrantly starts a positive interval from that terminal callback, only the new positive schedule remains. The positive interval path retains the existing timing and focus, visibility, selection, screen state, and window lifecycle checks. [Editor.java](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/Editor.java#2990) · [ViewConfiguration interval](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/ViewConfiguration.java#913) · [AOSP defaults](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/res/res/values/integers.xml)

## Verify

The full-index patch applies to AOSP `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. Run with Python 3, Git, and JDK 21. Supply the pinned checkout or exported source files `Editor.java`, `TextViewTest.java`, `Handler.java`, `ViewConfiguration.java`, `integers.xml`, and `arrays.xml`.

```sh
python3 replay.py /checkout/frameworks/base > results.csv
```

The verifier checks source and output Git blobs, runs `git apply --check`, and compiles the exact Editor blink, render, and lifecycle methods plus the pinned configuration and Handler delay methods. A deterministic host queue and cursor invalidation observer stand in for the Android UI runtime. Every dispatch in a segment is bounded. The 512-call limit exposes the stock recurrence without executing an unbounded loop.

| Case | Stock callbacks | Patched callbacks | Patched cursor redraws |
| --- | ---: | ---: | ---: |
| Solid cursor, layout present | 512, another queued | 0 | 1 |
| Solid cursor, no layout | 512, another queued | 0 | 0 |
| Resume into solid mode from a hidden blink phase | 513, another queued | 1 | 2 total, including the earlier positive blink |
| Already queued callback after interval becomes zero | 513, another queued | 2 | 2 total, including the earlier positive blink |
| Ordinary 500 ms blink over two seconds | 4 | 4 | 4 |

All 12 scenarios passed, including positive restart, screen suspend/resume, zero interval without layout, noncollapsed selection, hidden window, and a reentrant positive restart. The patched paths queued zero zero-delay messages. The callback limit is a test budget rather than an estimate of callbacks per second or display frames saved.

The patch also adds a native `TextViewTest` that calls the public `setCursorVisible` API and captures posts on the test view. It dispatches one previously scheduled callback directly. The test never puts the old zero-delay loop on the UI queue and makes no timing-dependent assertions. The Android test itself still needs a platform test run. No on-device CPU, graphics, or energy results were collected.
