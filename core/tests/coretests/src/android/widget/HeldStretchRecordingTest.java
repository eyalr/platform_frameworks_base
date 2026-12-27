/*
 * Copyright (C) 2026 The Android Open Source Project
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

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.RecordingCanvas;
import android.graphics.RenderNode;
import android.os.SystemClock;
import android.platform.test.annotations.DisabledOnRavenwood;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;

import androidx.test.annotation.UiThreadTest;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;
import org.junit.runner.RunWith;

@DisabledOnRavenwood
@RunWith(AndroidJUnit4.class)
public class HeldStretchRecordingTest {
    private static final int SIZE = 320;
    private static void withAnimations(Runnable exercise) {
        final float saved = ValueAnimator.getDurationScale();
        ValueAnimator.setDurationScale(1f);
        try {
            exercise.run();
        } finally {
            ValueAnimator.setDurationScale(saved);
        }
    }

    @Test
    @UiThreadTest
    public void verticalTopAndBottomParkAndResume() {
        withAnimations(() -> {
            verifyHeldStretch(false, false);
            verifyHeldStretch(false, true);
        });
    }

    @Test
    @UiThreadTest
    public void horizontalLeftAndRightParkAndResume() {
        withAnimations(() -> {
            verifyHeldStretch(true, false);
            verifyHeldStretch(true, true);
        });
    }

    @Test
    @UiThreadTest
    public void widgetSubclassesKeepContinuation() {
        withAnimations(() -> {
            for (boolean horizontal : new boolean[]{false, true}) {
                final Fixture f = new Fixture(horizontal, false, true);
                try {
                    f.pull();
                    f.recordWidget();
                    assertTrue(f.recordEdge(f.owner, true));
                } finally {
                    f.finish();
                }
            }
        });
    }

    @Test
    @UiThreadTest
    public void disabledAnimationsClearStretchAndCanStartAgain() {
        withAnimations(() -> {
            for (boolean horizontal : new boolean[]{false, true}) {
                final Fixture f = new Fixture(horizontal, false, false);
                try {
                    f.pull();
                    f.recordWidget();
                    assertParked(f);

                    ValueAnimator.setDurationScale(0f);
                    assertFalse(f.recordEdge(f.owner, false));
                    assertTrue(f.edge.isFinished());

                    f.send(MotionEvent.ACTION_CANCEL);
                    ValueAnimator.setDurationScale(1f);
                    f.pull();
                    f.recordWidget();
                    assertParked(f);
                } finally {
                    f.finish();
                    ValueAnimator.setDurationScale(1f);
                }
            }
        });
    }

    @Test
    @UiThreadTest
    public void softwareDrawClearsParkedStretch() {
        withAnimations(() -> {
            for (boolean horizontal : new boolean[]{false, true}) {
                final Fixture f = new Fixture(horizontal, false, false);
                final Bitmap bitmap = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888);
                try {
                    f.pull();
                    f.recordWidget();
                    assertParked(f);

                    f.view.draw(new Canvas(bitmap));
                    assertTrue(f.edge.isFinished());
                    assertFalse(f.recordEdge(f.owner, false));
                } finally {
                    f.finish();
                    bitmap.recycle();
                }
            }
        });
    }

    private static void verifyHeldStretch(boolean horizontal, boolean trailing) {
        final Fixture f = new Fixture(horizontal, trailing, false);
        try {
            f.pull();
            f.recordWidget();
            assertParked(f);
            assertParked(f);

            // Another widget of the same type is still a foreign recording target.
            final View other = newWidget(f.view.getContext(), horizontal, false);
            assertTrue(f.recordEdge(other.updateDisplayListIfDirty(), true));
            assertParked(f);

            final float beforeMove = f.edge.getDistance();
            f.pointer += trailing ? -SIZE / 16 : SIZE / 16;
            assertTrue(f.send(MotionEvent.ACTION_MOVE));
            assertTrue(f.edge.getDistance() > beforeMove);
            assertTrue("The new pull needs a confirmation frame", f.recordEdge(f.owner, true));
            assertParked(f);

            // Reverse partway using the same mutation the widget uses to consume a reverse pull.
            final float beforeReverse = f.edge.getDistance();
            f.edge.onPullDistance(-beforeReverse / 2, 0.5f);
            assertTrue(f.edge.getDistance() < beforeReverse);
            assertTrue(f.edge.getDistance() > 0f);
            assertTrue(f.recordEdge(f.owner, true));
            assertParked(f);

            f.send(MotionEvent.ACTION_CANCEL);
            assertFalse(f.edge.isFinished());
            // The spring may have elapsed by the time we record. EdgeEffect still requests its
            // terminal clear frame, so don't require nonzero stretch at this point.
            assertTrue(f.recordEdge(f.owner, null));
        } finally {
            f.finish();
        }
    }

    private static void assertParked(Fixture f) {
        final float distance = f.edge.getDistance();
        assertFalse("The hold must not request another frame", f.recordEdge(f.owner, true));
        assertEquals(distance, f.edge.getDistance(), 0f);
    }

    private static ViewGroup newWidget(Context context, boolean horizontal, boolean subclass) {
        if (horizontal) {
            return subclass ? new HorizontalScrollView(context) { }
                    : new HorizontalScrollView(context);
        }
        return subclass ? new ScrollView(context) { } : new ScrollView(context);
    }

    private static final class Fixture {
        final ViewGroup view;
        final EdgeEffect edge;
        final RenderNode owner;
        final boolean horizontal;
        final boolean trailing;
        long downTime;
        int pointer;

        Fixture(boolean horizontal, boolean trailing, boolean subclass) {
            this.horizontal = horizontal;
            this.trailing = trailing;
            final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
            view = newWidget(context, horizontal, subclass);
            view.setLayoutDirection(View.LAYOUT_DIRECTION_LTR);
            view.setOverScrollMode(View.OVER_SCROLL_ALWAYS);
            view.setHorizontalScrollBarEnabled(false);
            view.setVerticalScrollBarEnabled(false);
            view.setBackgroundColor(Color.WHITE);

            final View child = new View(context);
            final int width = horizontal ? 3 * SIZE : SIZE;
            final int height = horizontal ? SIZE : 3 * SIZE;
            child.setMinimumWidth(width);
            child.setMinimumHeight(height);
            view.addView(child, new FrameLayout.LayoutParams(width, height));
            final int spec = View.MeasureSpec.makeMeasureSpec(SIZE, View.MeasureSpec.EXACTLY);
            view.measure(spec, spec);
            view.layout(0, 0, SIZE, SIZE);
            view.scrollTo(horizontal && trailing ? 2 * SIZE : 0,
                    !horizontal && trailing ? 2 * SIZE : 0);
            assertEquals(trailing ? 2 * SIZE : 0,
                    horizontal ? view.getScrollX() : view.getScrollY());

            if (horizontal) {
                final HorizontalScrollView scroll = (HorizontalScrollView) view;
                edge = trailing ? scroll.mEdgeGlowRight : scroll.mEdgeGlowLeft;
            } else {
                final ScrollView scroll = (ScrollView) view;
                edge = trailing ? scroll.mEdgeGlowBottom : scroll.mEdgeGlowTop;
            }
            // Even an unattached View owns its real native RenderNode.
            owner = view.updateDisplayListIfDirty();
        }

        void pull() {
            downTime = SystemClock.uptimeMillis();
            pointer = trailing ? 3 * SIZE / 4 : SIZE / 4;
            assertTrue(send(MotionEvent.ACTION_DOWN));
            pointer = trailing ? SIZE / 4 : 3 * SIZE / 4;
            assertTrue(send(MotionEvent.ACTION_MOVE));
            assertTrue("The touch must pull the edge", edge.getDistance() > 0f);
        }

        void finish() {
            edge.finish();
        }

        boolean send(int action) {
            final MotionEvent event = MotionEvent.obtain(downTime, SystemClock.uptimeMillis(),
                    action, horizontal ? pointer : SIZE / 2f, horizontal ? SIZE / 2f : pointer, 0);
            try {
                return view.onTouchEvent(event);
            } finally {
                event.recycle();
            }
        }

        void recordWidget() {
            owner.clearStretch();
            final RecordingCanvas canvas = owner.beginRecording(SIZE, SIZE);
            try {
                assertTrue(canvas.isHardwareAccelerated());
                view.draw(canvas);
            } finally {
                owner.endRecording();
            }
            assertTrue(owner.hasDisplayList());
            assertTrue("Widget draw must set native stretch", owner.clearStretch());
        }

        boolean recordEdge(RenderNode target, Boolean expectedStretch) {
            target.clearStretch();
            final RecordingCanvas canvas = target.beginRecording(SIZE, SIZE);
            final boolean needsFrame;
            try {
                assertTrue(canvas.isHardwareAccelerated());
                canvas.drawColor(Color.WHITE);
                if (horizontal) {
                    canvas.rotate(trailing ? 90f : 270f);
                }
                needsFrame = edge.draw(canvas);
            } finally {
                target.endRecording();
            }
            assertTrue(target.hasDisplayList());
            final boolean stretch = target.clearStretch();
            if (expectedStretch != null) {
                assertEquals(expectedStretch.booleanValue(), stretch);
            }
            return needsFrame;
        }
    }
}
