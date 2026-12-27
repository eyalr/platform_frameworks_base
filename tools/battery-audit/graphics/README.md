# HWUI sparse damage feasibility

This host experiment compares one bounding rectangle with bounded two- and four-rectangle tracking. It models a 1344 × 2992 drawable surface at the Pixel 9 Pro XL's full resolution. Every workload is synthetic. The model reports repaint coverage and host bookkeeping cost. Pixel energy, GPU work, frame latency, and on-device CPU time require device measurements.

## Run

From this directory, use a Linux host with a C++17 compiler.

```sh
g++ -std=c++17 -O3 -Wall -Wextra -Werror hwui_damage_bench.cpp -o /tmp/hwui_damage_bench
/tmp/hwui_damage_bench > results.csv
/tmp/hwui_damage_bench --verify-only
```

The executable writes correctness status to stderr and benchmark data to stdout. The included results use GCC 14.2 on a Linux x86-64 AMD EPYC 9V74 host. Coverage is deterministic across hosts. Timing will vary.

The same correctness checks can run with AddressSanitizer and UndefinedBehaviorSanitizer.

```sh
g++ -std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
    -fno-omit-frame-pointer hwui_damage_bench.cpp -o /tmp/hwui_damage_bench_sanitize
/tmp/hwui_damage_bench_sanitize --verify-only
```

The hosted run used `ASAN_OPTIONS=detect_leaks=0` because LeakSanitizer requires an untraced process. AddressSanitizer and UndefinedBehaviorSanitizer completed the verification.

## AOSP behavior modeled

At frameworks/base revision `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, HWUI's damage accumulator joins mapped damage into a bounding rectangle and rounds its root result out. `CanvasContext::computeDirtyRect` clips current window damage and expands the repaint region with swap history for aged buffers. It uses an eight-entry ring and performs a full repaint when buffer age exceeds history size. On a successful swap, history receives current window damage. [DamageAccumulator.cpp](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/DamageAccumulator.cpp#305) · [CanvasContext::computeDirtyRect](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.cpp#1291) · [History update](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.cpp#857) · [History capacity](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.h#367)

Inputs are already mapped, outward-rounded integer rectangles. Each input frame represents a draw that reaches `computeDirtyRect` and completes a successful swap. Empty mapped damage that reaches this stage triggers a full window redraw. In the real draw path, HWUI may skip an empty frame before computing the dirty rectangle. Age zero and a new surface also force full current damage, which can carry through history on later aged frames. The model uses a fixed viewport and omits the profiler overlay, tree traversal, surface resizing, failed swaps, and rendering. [Empty-frame check](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.cpp#725) · [Surface setup](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/renderthread/CanvasContext.cpp#348)

## Prototype

Both caps use fixed-capacity arrays. Rectangles retain their separate bounds unless merging two adds at most 1,024 pixels to their union. This is a pixel budget equal to one simulated tile's area and is independent of tile alignment. One rectangle covering at least 70% of the viewport or an insertion beyond the capacity collapses that accumulation to its bounding rectangle. Both thresholds are experimental. The accumulated bounds preserve every input rectangle, and history keeps the same bounded representation.

The suite compares the repaint outputs against exact pixel masks across 50,653 exhaustive four-frame sequences and 5,500 deterministic randomized frames. The exhaustive 3 × 3 geometry fits inside the merge budget and checks history and conservative coverage. Randomized 103 × 79 frames and full-size targeted tests exercise multi-rectangle behavior. Every variant must cover required window and history pixels, and bounded results must stay inside the baseline repaint. Targeted tests exercise nearby merging, capacity fallback, dense fallback, and age-zero versus stale-history recovery.

## Workloads and metrics

Each workload contains 2,400 frames. The age-two trace alternates two buffer IDs. The age-three traces rotate three IDs. The first use of a buffer has age zero. The age-zero recovery trace replaces a buffer slot every 12 frames, with age derived from each slot's presentation history. Other traces model draws with age one and valid previous contents. Updates representing movement cover both previous and current bounds.

- **Single caret** models one small update.
- **Nearby caret and handle** models two updates in the same part of the window.
- **Caret and indicator** models two distant updates within one frame.
- **Full scroll** marks the full viewport in every frame.
- **Dense updates** include one large rectangle and smaller changes.
- **Double-buffer and triple-buffer rotation** alternate the changed site each frame and accumulate damage through valid buffer ages.
- **Triple-buffer age-zero recovery** exercises new-buffer redraws alongside normal age-three reuse.
- **Four distant updates** exercises the difference between the two- and four-rectangle caps.

Coverage counts each touched 32 × 32 simulated tile once and clips the final tile row to the display boundary when reporting tile-covered pixels. The CPU column is the median of seven per-thread CPU timings, each processing the trace 100 times. Timing includes accumulation, fixed-size history, and a return-value checksum. Trace generation, verification, and tile counting run outside the timing window.

## Device follow-up

The existing HWUI render pipelines receive a single dirty rectangle. Retaining disjoint damage requires preserving region semantics across transformed node bounds, HWUI's render and buffer-preservation paths, and EGL and Vulkan behavior. Pixel GPU validation should establish whether passing a region reduces raster, render-pass, or memory work and check visual equivalence across effects and geometry. Compare power and frame-time distributions in controlled on-device A/B traces before inferring battery impact. [OpenGL pipeline](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/pipeline/skia/SkiaOpenGLPipeline.cpp#116) · [Vulkan pipeline](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/libs/hwui/pipeline/skia/SkiaVulkanPipeline.cpp#74)

SurfaceFlinger also uses the bounding box of the damage region in `Layer::setIsSmallDirty` for eligible layers. A region can cover fewer pixels while keeping the same bounding box. Refresh-rate behavior needs separate verification. [SurfaceFlinger Layer.cpp](https://android.googlesource.com/platform/frameworks/native/+/593e3052380a5890d9c5fcefcda1e7275f6a2c01/services/surfaceflinger/Layer.cpp#1692)
