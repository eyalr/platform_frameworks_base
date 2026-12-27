/*
 * Copyright (C) 2006 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

package android.widget;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.RecordingCanvas;
import android.util.AttributeSet;
import android.view.View;

/** EdgeEffect that can park an idle pull in its scroll view's retained display list. */
abstract class ScrollStretchEdgeEffect extends EdgeEffect
        implements ValueAnimator.DurationScaleChangeListener {
    private boolean mPulledSinceDraw;
    private boolean mWatchingScale;
    private boolean mParked;

    ScrollStretchEdgeEffect(Context context, AttributeSet attrs) {
        super(context, attrs);
    }

    abstract View getOwner();
    abstract boolean isDragging();
    abstract boolean isRecordingOwner(RecordingCanvas canvas);

    private static boolean stopObserving(View owner, EdgeEffect edge) {
        return edge instanceof ScrollStretchEdgeEffect stretch && stretch.getOwner() == owner
                && stretch.stopScaleObserver();
    }

    static boolean stopObserving(View owner, EdgeEffect first, EdgeEffect second) {
        return stopObserving(owner, first) | stopObserving(owner, second);
    }

    static void pullAndRelease(View owner, EdgeEffect edge, float distance) {
        // The wheel path already invalidates after the pull and release.
        stopObserving(owner, edge);
        edge.onPullDistance(distance, 0.5f);
        edge.onRelease();
        owner.invalidate();
    }

    @Override
    public float onPullDistance(float deltaDistance, float displacement) {
        final boolean catching = deltaDistance == 0 && !isPullingStretch();
        final float consumed = super.onPullDistance(deltaDistance, displacement);
        if (consumed != 0 || (catching && isPullingStretch())) {
            mPulledSinceDraw = true;
            if (deltaDistance < 0) {
                // ScrollView may skip its normal edge invalidation when this pull
                // consumes the entire delta or the remainder goes to a nested parent.
                wakeParkedDraw();
                if (mWatchingScale && isFinished()) {
                    stopScaleObserver();
                }
            }
        }
        return consumed;
    }

    @Override
    public void onRelease() {
        super.onRelease();
        resumeParkedDraw();
    }

    @Override
    public void onAbsorb(int velocity) {
        super.onAbsorb(velocity);
        resumeParkedDraw();
    }

    @Override
    public void finish() {
        super.finish();
        resumeParkedDraw();
    }

    @Override
    public boolean draw(Canvas canvas) {
        final boolean needsFrame = super.draw(canvas);
        if (!(canvas instanceof RecordingCanvas recordingCanvas)
                || !isRecordingOwner(recordingCanvas)) {
            if (!needsFrame) {
                resumeParkedDraw();
            }
            return needsFrame;
        }

        final boolean pulled = mPulledSinceDraw;
        mPulledSinceDraw = false;
        if (needsFrame && isDragging() && (!pulled || mWatchingScale)
                && isPullingStretch()) {
            if (pulled) {
                // Keep the observer through touch jitter after a confirmed hold.
                mParked = false;
                return true;
            }
            if (!mWatchingScale) {
                mWatchingScale = true;
                ValueAnimator.registerDurationScaleChangeListener(this);
                // A scale change may have raced with draw and observer registration.
                if (!ValueAnimator.areAnimatorsEnabled()) {
                    stopScaleObserver();
                    return true;
                }
            }
            mParked = true;
            return false;
        }
        stopScaleObserver();
        return needsFrame;
    }

    @Override
    public void onChanged(float scale) {
        if (scale == 0f) {
            getOwner().postInvalidateOnAnimation();
        }
    }

    private void wakeParkedDraw() {
        if (mParked) {
            mParked = false;
            getOwner().postInvalidateOnAnimation();
        }
    }

    private void resumeParkedDraw() {
        wakeParkedDraw();
        stopScaleObserver();
    }

    private boolean stopScaleObserver() {
        mParked = false;
        if (!mWatchingScale) {
            return false;
        }
        ValueAnimator.unregisterDurationScaleChangeListener(this);
        mWatchingScale = false;
        return true;
    }
}
