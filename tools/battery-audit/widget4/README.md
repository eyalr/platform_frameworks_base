# Platform tests for held ScrollView stretch

The full-index patch adds `HeldStretchRecordingTest` to Android's existing `FrameworksCoreTests`. It applies to `perf/android17-battery` at `e4383d5`. Run the test with the stretch4 horizontal extension applied.

```sh
git apply --check test-held-stretch-recording.patch
git apply test-held-stretch-recording.patch
atest FrameworksCoreTests:android.widget.HeldStretchRecordingTest
```

The tests feed touch events to real ScrollView and HorizontalScrollView instances with tall or wide children. They verify all four edges, motion after a hold, partial reversal, cancel and release, foreign RenderNode recording, subclass behavior, animator scale zero and its restoration, and software drawing. Each view's draw uses its own native RenderNode and a hardware RecordingCanvas. The test checks the native stretch property's presence separately from EdgeEffect's continuation return. No production accessor or reflection was added. The cases are offscreen and synchronous, with no time-based waits or assertions about the number of display frames. Animation scale is forced only in the test process and restored in a finally block.

The new test blob passed `git diff --cached --check` and the patch passed `git apply --check` against the available perf source tree. The test source uses the existing public hidden edge fields and RenderNode methods. This environment has no Android build, `atest`, ADB, or device. Compilation against the full platform and execution remain to be verified. The assertions cover actual recording and native property state when run on Android. They do not verify ViewRoot wakeup counts, rendered pixel values, or performance.
