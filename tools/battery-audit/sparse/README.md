# Opt-in Vulkan sparse damage trace

This patch measures how much of a Vulkan window's stock repaint rectangle is covered by up to four current/history rectangles. It observes the existing `computeDirtyRect` path without changing draw clips, clears, renderer traversal, or swap behavior. The current frame contributes one already-collapsed window rectangle. The signal measures temporal separation across aged buffers, leaving same-frame separation outside its scope.

## What the patch records

Define `HWUI_ENABLE_SPARSE_DAMAGE_TRACE=1` in a local platform build for all translation units that use HWUI's `Frame` type. Leave the flag undefined in normal builds. The trace payload and method calls compile out of that configuration. Keep the flag consistent because it adds frame-local state when enabled. The patch supplies no build configuration changes.

The probe arms only on a Vulkan native window when the existing trace tag is enabled. It excludes hardware buffers, capture, dirty-region overlays, profiling, overdraw debugging, and non-identity pretransforms. Collect a graphics trace and look for `HWUI sparse damage` instant events. Each sample records buffer `age`, stock repaint pixels `base`, bounded estimate pixels `bounded`, retained `rects`, and `status`.

| Status | Meaning |
| ---: | --- |
| 0 | Exact union area of the retained, outward-rounded rectangles |
| 1 | The stock path forced a full repaint |
| 2 | The rectangle capacity was exceeded |
| 3 | There was invalid geometry, out-of-bounds history, or an inconsistent estimate |

Fallback frames report equal baseline and bounded area. Aggregate `sum(bounded) / sum(base)` over all emitted frames and report the number of samples and status frequencies. This gives visible pixel area. GPU tile count, bandwidth, frame latency, and power require device measurement.

The original method provides the already-clipped current rectangle and each existing history rectangle in the same loop that builds the stock dirty bound. The probe uses a fixed array, removes contained rectangles, and computes exact union area using at most 15 intersection terms. It adds no timers or heap allocations. In particular, age-zero, empty/offscreen, resize, new-surface, insufficient-history, and failed-swap behavior remain stock. [CanvasContext.cpp](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.cpp#1291) · [Swap history](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.cpp#857)

## Why this stops at measurement

HWUI uses a device clip restriction around its transparent clear and rendering. Vulkan functors receive an integer rectangle and can record native secondary command buffers. The existing interface supplies no complex region to constrain those commands. A rendering patch would also need to show that attachment preservation, clears, and clip/restore behavior preserve the excluded pixels. In the OpenGL path, EGL partial-update behavior raises separate buffer-preservation issues. [SkiaPipeline.cpp](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/pipeline/skia/SkiaPipeline.cpp#372) · [Vulkan functor](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/pipeline/skia/VkFunctorDrawable.cpp#57) · [OpenGL partial update](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/pipeline/skia/SkiaOpenGLPipeline.cpp#117)

## Host verification

From this directory, run against a checkout of `frameworks/base` at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, or an exported directory containing the three pinned source files. The harness requires Python 3, Git, and a C++17 compiler with UndefinedBehaviorSanitizer.

```sh
python3 verify_patch.py /checkout/frameworks/base > results.txt
```

It verifies the source blob hashes, runs `git apply --check`, and compiles the exact original and patched `computeDirtyRect` methods with a small Skia geometry model. Across 16,013 cases, stock window and repaint output checksums matched with the feature both off and on. The default `Frame` size remained 24 bytes on this host. The enabled variant's measured cases matched an independent pixel-coverage oracle. Representative aged-buffer cases measured 129 or 153 covered pixels out of a 3,078-pixel baseline. Full and invalid fallbacks reported no savings. The complete Android Vulkan pipeline and the trace capture still require a platform build and device run.
