#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace android::uirenderer::renderthread {

// Models only already-rounded damage on the window back buffer. This probe
// has no renderer policy and is compiled out in normal builds.
class SparseDamageTrace {
public:
    static constexpr int kCapacity = 4;
    static constexpr int kMaxExtent = 32768;

    enum class Status { Measured = 0, FullFallback = 1, CapacityFallback = 2, Invalid = 3 };

    struct Rect {
        int left;
        int top;
        int right;
        int bottom;

        bool empty() const { return left >= right || top >= bottom; }

        bool contains(const Rect& other) const {
            return left <= other.left && top <= other.top && right >= other.right &&
                    bottom >= other.bottom;
        }

        int64_t area() const {
            return empty() ? 0 : int64_t(right - left) * (bottom - top);
        }
    };

    struct Estimate {
        int64_t baseline;
        int64_t bounded;
        int rectCount;
        Status status;
    };

    bool enabled() const { return mEnabled; }
    void enable() { mEnabled = true; }
    bool collecting() const { return mEnabled && mStatus == Status::Measured; }

    void fallback(Status status) {
        if (mEnabled) mStatus = status;
    }

    void add(Rect rect) {
        if (!collecting() || rect.empty()) return;

        for (int i = 0; i < mCount; ++i) {
            if (mRects[i].contains(rect)) return;
        }
        int remaining = 0;
        for (int i = 0; i < mCount; ++i) {
            if (!rect.contains(mRects[i])) mRects[remaining++] = mRects[i];
        }
        if (remaining == kCapacity) {
            fallback(Status::CapacityFallback);
            return;
        }
        mRects[remaining++] = rect;
        mCount = remaining;
    }

    Estimate estimate(Rect baseline) const {
        const int64_t stockArea = baseline.area();
        if (mStatus != Status::Measured) return {stockArea, stockArea, 0, mStatus};
        if (!mCount) return {stockArea, stockArea, 0, Status::Invalid};
        for (int i = 0; i < mCount; ++i) {
            if (!baseline.contains(mRects[i])) return {stockArea, stockArea, 0, Status::Invalid};
        }

        // Inclusion-exclusion visits at most 15 nonempty subsets, with a
        // 64-bit accumulator ample for four rectangles in kMaxExtent.
        int64_t area = 0;
        for (int subset = 1; subset < (1 << mCount); ++subset) {
            Rect overlap = baseline;
            int sign = -1;
            for (int i = 0; i < mCount; ++i) {
                if ((subset & (1 << i)) == 0) continue;
                const Rect& rect = mRects[i];
                overlap.left = std::max(overlap.left, rect.left);
                overlap.top = std::max(overlap.top, rect.top);
                overlap.right = std::min(overlap.right, rect.right);
                overlap.bottom = std::min(overlap.bottom, rect.bottom);
                sign = -sign;
            }
            area += sign * overlap.area();
        }
        return {stockArea, area, mCount, Status::Measured};
    }

private:
    std::array<Rect, kCapacity> mRects{};
    int mCount = 0;
    Status mStatus = Status::Measured;
    bool mEnabled = false;
};

}  // namespace android::uirenderer::renderthread
