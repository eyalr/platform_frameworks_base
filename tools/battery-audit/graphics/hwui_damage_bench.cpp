#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <random>
#include <string_view>
#include <time.h>
#include <vector>

namespace {

constexpr int kTile = 32;
constexpr int kMergeExtraPixels = kTile * kTile;
constexpr int kHistory = 8;
constexpr int kWidth = 1344;
constexpr int kHeight = 2992;
constexpr int kFrames = 2400;

struct Rect {
    int left = 0, top = 0, right = 0, bottom = 0;

    bool empty() const { return left >= right || top >= bottom; }
    int area() const { return empty() ? 0 : (right - left) * (bottom - top); }

    bool contains(int x, int y) const {
        return x >= left && x < right && y >= top && y < bottom;
    }
};

constexpr Rect kViewport{0, 0, kWidth, kHeight};

Rect intersection(Rect a, Rect b) {
    return {std::max(a.left, b.left), std::max(a.top, b.top),
            std::min(a.right, b.right), std::min(a.bottom, b.bottom)};
}

// Both inputs are nonempty.
Rect hull(Rect a, Rect b) {
    return {std::min(a.left, b.left), std::min(a.top, b.top),
            std::max(a.right, b.right), std::max(a.bottom, b.bottom)};
}

template <int Limit>
struct Region {
    std::array<Rect, Limit> rects{};
    int count = 0;
    bool collapsed = false;

    Rect bounds() const {
        if (count == 0) return {};
        Rect result = rects[0];
        for (int i = 1; i < count; ++i) result = hull(result, rects[i]);
        return result;
    }

    void add(Rect rect, Rect viewport) {
        if (rect.empty()) return;
        if (count == 0) {
            rects[count++] = rect;
        } else if (Limit == 1 || collapsed) {
            rects[0] = hull(rects[0], rect);
            return;
        } else {
            // Treat a single rect spanning >=70% of the viewport as dense.
            if (isDense(rect, viewport)) {
                collapse(rect);
                return;
            }
            for (int i = 0; i < count; ++i) {
                const Rect combined = hull(rects[i], rect);
                const int unionArea = rects[i].area() + rect.area() -
                        intersection(rects[i], rect).area();
                if (combined.area() - unionArea <= kMergeExtraPixels) {
                    rects[i] = combined;
                    if (isDense(combined, viewport)) collapse(combined);
                    return;
                }
            }
            if (count == Limit) {
                collapse(rect);
                return;
            }
            rects[count++] = rect;
            return;
        }
        if constexpr (Limit > 1) collapsed = isDense(rect, viewport);
    }

    // Drop outside rectangles after collection, as HWUI does with its bound.
    void clip(Rect viewport) {
        if (count < 2) {
            if (count == 1) {
                rects[0] = intersection(rects[0], viewport);
                count = rects[0].empty() ? 0 : 1;
            }
            return;
        }
        const Rect originalBounds = bounds();
        int write = 0;
        for (int i = 0; i < count; ++i) {
            Rect clipped = intersection(rects[i], viewport);
            if (!clipped.empty()) rects[write++] = clipped;
        }
        count = write;
        // If all pieces are offscreen but their bound intersects, keep the
        // baseline's window damage instead of treating it as empty/full.
        if (count == 0) {
            const Rect clippedBounds = intersection(originalBounds, viewport);
            if (!clippedBounds.empty()) rects[count++] = clippedBounds;
        }
    }

    bool contains(int x, int y) const {
        for (int i = 0; i < count; ++i) {
            if (rects[i].contains(x, y)) return true;
        }
        return false;
    }

  private:
    static bool isDense(Rect rect, Rect viewport) {
        return 10LL * intersection(rect, viewport).area() >= 7LL * viewport.area();
    }

    void collapse(Rect additional) {
        rects[0] = hull(bounds(), additional);
        count = 1;
        collapsed = true;
    }
};

struct FrameInput {
    std::vector<Rect> changes;
    int age = 1;
    bool newSurface = false;
};

template <int Limit>
class DamageTracker {
  public:
    explicit DamageTracker(Rect viewport) : viewport_(viewport) {}

    Region<Limit> advance(const FrameInput& frame) {
        Region<Limit> current;
        for (Rect rect : frame.changes) current.add(rect, viewport_);
        current.clip(viewport_);
        if (frame.newSurface) count_ = 0;
        if (frame.newSurface || frame.age == 0 || current.count == 0) {
            current = fullDamage();
        }

        Region<Limit> repaint = current;
        if (frame.age > 1 && frame.age > count_) {
            repaint = fullDamage();
        } else {
            for (int i = 1; i < frame.age; ++i) {
                const auto& prior = history_[(next_ + kHistory - i) % kHistory];
                for (int j = 0; j < prior.count; ++j) {
                    repaint.add(prior.rects[j], viewport_);
                }
            }
        }

        // Save this frame's window damage, including full window damage after
        // new-surface recovery. A stale buffer's repair does not enter history.
        history_[next_] = current;
        next_ = (next_ + 1) % kHistory;
        count_ = std::min(count_ + 1, kHistory);
        return repaint;
    }

  private:
    Region<Limit> fullDamage() const {
        Region<Limit> full;
        full.add(viewport_, viewport_);
        return full;
    }

    Rect viewport_;
    std::array<Region<Limit>, kHistory> history_{};
    int next_ = 0;
    int count_ = 0;
};

void check(bool condition, std::string_view message) {
    if (condition) return;
    std::cerr << "Verification failed: " << message << '\n';
    std::exit(EXIT_FAILURE);
}

class PixelOracle {
  public:
    explicit PixelOracle(Rect viewport) : viewport_(viewport) {}

    // Maintain required damage as individual pixels. Track the raw bound
    // independently for the upstream fallback when it misses the viewport.
    std::vector<bool> advance(const FrameInput& frame) {
        Rect rawBounds{viewport_.right + 1, viewport_.bottom + 1, -1, -1};
        bool hasDamage = false;
        for (Rect rect : frame.changes) {
            if (rect.empty()) continue;
            rawBounds = hasDamage ? hull(rawBounds, rect) : rect;
            hasDamage = true;
        }
        if (frame.newSurface) history_.clear();
        const bool full = frame.newSurface || frame.age == 0 || !hasDamage ||
                intersection(rawBounds, viewport_).empty();
        const bool stale = frame.age > 1 && frame.age > static_cast<int>(history_.size());
        std::vector<bool> current(viewport_.area(), full);
        std::vector<bool> repaint(viewport_.area(), full || stale);
        for (int y = 0; y < viewport_.bottom; ++y) {
            for (int x = 0; x < viewport_.right; ++x) {
                const int pixel = y * viewport_.right + x;
                for (Rect rect : frame.changes) {
                    if (rect.contains(x, y)) {
                        current[pixel] = true;
                        break;
                    }
                }
                if (repaint[pixel] || current[pixel]) {
                    repaint[pixel] = true;
                    continue;
                }
                for (int i = 1; i < frame.age; ++i) {
                    if (history_[history_.size() - i][pixel]) {
                        repaint[pixel] = true;
                        break;
                    }
                }
            }
        }
        history_.push_back(std::move(current));
        if (history_.size() > kHistory) history_.erase(history_.begin());
        return repaint;
    }

  private:
    Rect viewport_;
    std::vector<std::vector<bool>> history_;
};

class Verify {
  public:
    explicit Verify(Rect viewport)
        : viewport_(viewport), oracle_(viewport), baseline_(viewport),
          cap2_(viewport), cap4_(viewport) {}

    void advance(const FrameInput& frame) {
        const auto exact = oracle_.advance(frame);
        const auto baseline = baseline_.advance(frame);
        const auto cap2 = cap2_.advance(frame);
        const auto cap4 = cap4_.advance(frame);
        for (int y = 0; y < viewport_.bottom; ++y) {
            for (int x = 0; x < viewport_.right; ++x) {
                const bool expected = exact[y * viewport_.right + x];
                const bool one = baseline.contains(x, y);
                const bool two = cap2.contains(x, y);
                const bool four = cap4.contains(x, y);
                check(!expected || (one && two && four), "lost current/history damage");
                check(one || !(two || four), "exceeded baseline damage");
                if (frame.age == 0 || frame.newSurface) {
                    check(one && two && four, "missing full redraw after invalidation");
                }
            }
        }
    }

  private:
    Rect viewport_;
    PixelOracle oracle_;
    DamageTracker<1> baseline_;
    DamageTracker<2> cap2_;
    DamageTracker<4> cap4_;
};

void verify() {
    constexpr Rect a{10, 10, 20, 20};
    constexpr Rect b{600, 800, 630, 830};
    constexpr Rect c{970, 2000, 1000, 2040};
    constexpr Rect d{300, 2700, 330, 2740};
    constexpr Rect e{900, 2850, 940, 2900};
    DamageTracker<4> sparse(kViewport);
    check(sparse.advance({{a, b, c, d}, 1}).count == 4, "cap 4 should keep distant pieces");
    check(sparse.advance({{a, b, c, d, e}, 1}).count == 1, "over-cap damage should collapse");
    check(sparse.advance({{a, {21, 10, 31, 20}}, 1}).count == 1,
          "nearby pieces should merge");
    check(sparse.advance({{a, {0, 0, 1344, 2700}, e}, 1}).count == 1,
          "dense damage should collapse");

    DamageTracker<4> recovery(kViewport);
    recovery.advance({{a}, 1});
    check(recovery.advance({{a}, 3}).contains(500, 500), "stale buffer needs full repair");
    auto repaired = recovery.advance({{b}, 2});
    check(repaired.count == 2 && !repaired.contains(500, 500),
          "stale-buffer repair must not enter window history");
    recovery.advance({{a}, 0});
    check(recovery.advance({{b}, 2}).contains(500, 500),
          "age-zero window invalidation must enter history");

    constexpr Rect small{0, 0, 3, 3};
    std::vector<Rect> choices(1);
    for (int x = 0; x < 3; ++x) {
        for (int y = 0; y < 3; ++y) {
            for (int right = x + 1; right <= 3; ++right) {
                for (int bottom = y + 1; bottom <= 3; ++bottom) {
                    choices.push_back({x, y, right, bottom});
                }
            }
        }
    }
    std::size_t exhaustive = 0;
    for (Rect a : choices) {
        for (Rect b : choices) {
            for (Rect c : choices) {
                // Age 3 with three saved frames is the first eligible age-3
                // draw. Only the last two history entries must be replayed.
                Verify test(small);
                test.advance({{b}, 1});
                test.advance({{a}, 1});
                test.advance({{b}, 1});
                test.advance({{c}, 3});
                ++exhaustive;
            }
        }
    }

    // This window is larger than the merge budget, so randomized checks
    // exercise sparse multi-rect repair as well as early fallback and wrap.
    constexpr Rect large{0, 0, 103, 79};
    std::mt19937 rng(19417);
    Verify test(large);
    constexpr int randomFrames = 5500;
    for (int i = 0; i < randomFrames; ++i) {
        FrameInput frame;
        const int count = rng() % 10;
        frame.age = rng() % 10;
        frame.newSurface = (rng() % 89 == 0);
        for (int r = 0; r < count; ++r) {
            const int x = static_cast<int>(rng() % 150) - 20;
            const int y = static_cast<int>(rng() % 115) - 20;
            const int w = static_cast<int>(rng() % 40) - 2;
            const int h = static_cast<int>(rng() % 33) - 2;
            frame.changes.push_back({x, y, x + w, y + h});
        }
        test.advance(frame);
    }
    std::cerr << "Verified " << exhaustive << " exhaustive four-frame sequences and "
              << randomFrames << " randomized frames against exact pixel masks.\n";
}

using Trace = std::vector<FrameInput>;
constexpr std::array<std::string_view, 9> kWorkloads{
    "single_caret", "nearby_caret_and_handle", "caret_and_indicator",
    "full_scroll", "dense_updates", "double_buffer_age_2", "triple_buffer_age_3",
    "triple_buffer_age_0_recovery", "four_distant_updates",
};

Trace generateTrace(int workload) {
    Trace frames(kFrames);
    std::array<int, 3> lastPresented{-1, -1, -1};
    int previousOffset = 0;
    for (int i = 0; i < kFrames; ++i) {
        FrameInput& frame = frames[i];
        const int offset = 95 - std::abs(95 - i % 190);
        const int leftOffset = std::min(offset, previousOffset);
        const int rightOffset = std::max(offset, previousOffset);
        const Rect caret{212 + leftOffset, 618, 217 + rightOffset, 648};
        const Rect indicator{975 + leftOffset, 2046, 1023 + rightOffset, 2094};
        previousOffset = offset;
        switch (workload) {
        case 0:
            frame.changes = {caret};
            break;
        case 1:
            frame.changes = {caret, {276 + leftOffset, 670, 329 + rightOffset, 706}};
            break;
        case 2:
            frame.changes = {caret, indicator};
            break;
        case 3:
            frame.changes = {kViewport};
            break;
        case 4:
            frame.changes = {{18, 48, 1287, 2460}, caret, indicator, {18, 2500, 1320, 2900}};
            break;
        case 5:
        case 6:
        case 7: {
            const int slots = workload == 5 ? 2 : 3;
            const int slot = i % slots;
            const Rect footer{400, 2660, 480, 2735};
            constexpr Rect caretSite{211, 618, 218, 648};
            constexpr Rect indicatorSite{974, 2046, 1024, 2094};
            const std::array<Rect, 3> sites{caretSite, indicatorSite, footer};
            frame.changes = {sites[slot]};
            if (workload == 7 && i % 12 == 0) lastPresented[slot] = -1;
            const int previous = lastPresented[slot];
            frame.age = previous < 0 ? 0 : i - previous;
            lastPresented[slot] = i;
            break;
        }
        case 8:
            frame.changes = {caret, indicator, {400, 2660, 480, 2735}, {36, 96, 72, 124}};
            break;
        }
    }
    return frames;
}

struct Coverage {
    std::int64_t tiles = 0;
    std::int64_t pixels = 0;
};

template <int Limit>
Coverage measureCoverage(const Trace& frames) {
    DamageTracker<Limit> tracker(kViewport);
    constexpr int columns = (kWidth + kTile - 1) / kTile;
    constexpr int rows = (kHeight + kTile - 1) / kTile;
    static_assert(columns < 64, "each row must fit in a uint64_t");
    Coverage coverage;
    for (const auto& frame : frames) {
        const auto repaint = tracker.advance(frame);
        std::array<std::uint64_t, rows> tileRows{};
        for (int i = 0; i < repaint.count; ++i) {
            Rect rect = repaint.rects[i];
            const int first = rect.left / kTile;
            const int last = (rect.right - 1) / kTile;
            const auto mask = ((std::uint64_t{1} << (last - first + 1)) - 1) << first;
            for (int row = rect.top / kTile; row <= (rect.bottom - 1) / kTile; ++row) {
                tileRows[row] |= mask;
            }
        }
        for (int row = 0; row < rows; ++row) {
            const int count = __builtin_popcountll(tileRows[row]);
            coverage.tiles += count;
            coverage.pixels += count * kTile * std::min(kTile, kHeight - row * kTile);
        }
    }
    return coverage;
}

std::int64_t threadCpuNs() {
    struct timespec now {};
    check(clock_gettime(CLOCK_THREAD_CPUTIME_ID, &now) == 0, "thread CPU timing");
    return std::int64_t{now.tv_sec} * 1000000000 + now.tv_nsec;
}

volatile std::uint64_t timingSink = 0;

template <int Limit>
double timeTracker(const Trace& frames) {
    constexpr int repeats = 100;
    std::uint64_t checksum = 0;
    const auto start = threadCpuNs();
    for (int run = 0; run < repeats; ++run) {
        DamageTracker<Limit> tracker(kViewport);
        for (const auto& frame : frames) {
            const auto repaint = tracker.advance(frame);
            for (int i = 0; i < repaint.count; ++i) {
                checksum += repaint.rects[i].area();
            }
        }
    }
    const auto elapsed = threadCpuNs() - start;
    timingSink += checksum;
    return static_cast<double>(elapsed) / (repeats * frames.size());
}

void benchmark() {
    std::cout << "workload,capacity,frames,tiles_per_frame,tile_pixels_per_frame,"
                 "tile_pixel_reduction_pct,tracking_cpu_ns_per_frame\n";
    for (std::size_t workload = 0; workload < kWorkloads.size(); ++workload) {
        const Trace frames = generateTrace(workload);
        const std::array<Coverage, 3> coverage{
            measureCoverage<1>(frames), measureCoverage<2>(frames), measureCoverage<4>(frames)};
        std::array<std::array<double, 7>, 3> times{};
        for (std::size_t sample = 0; sample < times[0].size(); ++sample) {
            // Rotate the run order to reduce systematic warmup and drift.
            for (std::size_t offset = 0; offset < times.size(); ++offset) {
                const auto variant = (sample + offset) % times.size();
                switch (variant) {
                case 0: times[variant][sample] = timeTracker<1>(frames); break;
                case 1: times[variant][sample] = timeTracker<2>(frames); break;
                case 2: times[variant][sample] = timeTracker<4>(frames); break;
                }
            }
        }
        constexpr std::array<int, 3> limits{1, 2, 4};
        for (std::size_t variant = 0; variant < limits.size(); ++variant) {
            const auto& c = coverage[variant];
            auto& samples = times[variant];
            std::sort(samples.begin(), samples.end());
            std::cout << std::fixed << std::setprecision(2)
                      << kWorkloads[workload] << ',' << limits[variant] << ','
                      << frames.size() << ',' << double(c.tiles) / frames.size() << ','
                      << double(c.pixels) / frames.size() << ','
                      << 100.0 * (1.0 - double(c.pixels) / coverage[0].pixels) << ','
                      << samples[samples.size() / 2] << '\n';
        }
    }
}

}  // namespace

int main(int argc, char** argv) {
    if (argc > 2 || (argc == 2 && std::string_view(argv[1]) != "--verify-only")) {
        std::cerr << "Usage: " << argv[0] << " [--verify-only]\n";
        return EXIT_FAILURE;
    }
    verify();
    if (argc == 1) benchmark();
}
