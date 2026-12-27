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

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import android.animation.ValueAnimator;
import android.app.Instrumentation;
import android.graphics.Color;
import android.graphics.RecordingCanvas;
import android.graphics.RenderNode;
import android.os.SystemClock;
import android.platform.test.annotations.DisabledOnRavenwood;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.rule.ActivityTestRule;

import org.junit.Rule;
import org.junit.Test;
import org.junit.runner.RunWith;

@DisabledOnRavenwood
@RunWith(AndroidJUnit4.class)
public class HeldListStretchRecordingTest {
    private static final int SIZE = 320;

    @Rule
    public final ActivityTestRule<TextViewActivity> mActivityRule =
            new ActivityTestRule<>(TextViewActivity.class);

    @Test
    public void listView() {
        verify(false);
    }

    @Test
    public void gridView() {
        verify(true);
    }

    private void verify(boolean grid) {
        final Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        final TextViewActivity activity = mActivityRule.getActivity();
        final boolean[] originalTouchMode = new boolean[1];
        instrumentation.runOnMainSync(() -> originalTouchMode[0] =
                activity.getWindow().getDecorView().isInTouchMode());
        instrumentation.setInTouchMode(true);
        try {
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                final AbsListView list;
                if (grid) {
                    final GridView gridView = new GridView(activity);
                    gridView.setNumColumns(2);
                    list = gridView;
                } else {
                    list = new ListView(activity);
                }
                exercise(activity, list);
            });
        } finally {
            instrumentation.setInTouchMode(originalTouchMode[0]);
        }
    }

    private static void exercise(TextViewActivity activity, AbsListView list) {
        list.setOverScrollMode(View.OVER_SCROLL_ALWAYS);
        list.setVerticalScrollBarEnabled(false);
        list.setBackgroundColor(Color.WHITE);
        list.setAdapter(new BaseAdapter() {
            @Override
            public int getCount() {
                return 40;
            }

            @Override
            public Object getItem(int position) {
                return position;
            }

            @Override
            public long getItemId(int position) {
                return position;
            }

            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                final View row = convertView == null ? new View(activity) : convertView;
                row.setLayoutParams(new AbsListView.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, SIZE / 5));
                return row;
            }
        });
        activity.setContentView(list);
        final int spec = View.MeasureSpec.makeMeasureSpec(SIZE, View.MeasureSpec.EXACTLY);
        list.measure(spec, spec);
        list.layout(0, 0, SIZE, SIZE);
        assertTrue(list.isAttachedToWindow());
        assertTrue(list.isInTouchMode());
        assertTrue(list.hasWindowFocus());
        assertTrue(list.getChildCount() > 0);
        final RenderNode owner = list.updateDisplayListIfDirty();
        final long downTime = SystemClock.uptimeMillis();
        final float savedScale = ValueAnimator.getDurationScale();
        ValueAnimator.setDurationScale(1f);
        try {
            touch(list, downTime, MotionEvent.ACTION_DOWN, SIZE / 4f);
            touch(list, downTime, MotionEvent.ACTION_MOVE, 3 * SIZE / 4f);
            assertTrue(list.mEdgeGlowTop.getDistance() > 0f);
            owner.clearStretch();
            final RecordingCanvas first = owner.beginRecording(SIZE, SIZE);
            try {
                list.draw(first);
            } finally {
                owner.endRecording();
            }
            assertTrue(owner.clearStretch());
            assertFalse(recordEdge(owner, list.mEdgeGlowTop, true));
            touch(list, downTime, MotionEvent.ACTION_CANCEL, 3 * SIZE / 4f);
            assertTrue(recordEdge(owner, list.mEdgeGlowTop, false));
        } finally {
            list.mEdgeGlowTop.finish();
            list.mEdgeGlowBottom.finish();
            ValueAnimator.setDurationScale(savedScale);
            activity.setContentView(new View(activity));
        }
    }

    private static void touch(AbsListView list, long downTime, int action, float y) {
        final MotionEvent event = MotionEvent.obtain(downTime, SystemClock.uptimeMillis(), action,
                SIZE / 2f, y, 0);
        event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
        try {
            assertTrue(list.onTouchEvent(event));
        } finally {
            event.recycle();
        }
    }

    private static boolean recordEdge(RenderNode owner, EdgeEffect edge, boolean mustStretch) {
        owner.clearStretch();
        final RecordingCanvas canvas = owner.beginRecording(SIZE, SIZE);
        final boolean needsFrame;
        try {
            canvas.drawColor(Color.WHITE);
            assertTrue(canvas.isHardwareAccelerated());
            needsFrame = edge.draw(canvas);
        } finally {
            owner.endRecording();
        }
        final boolean stretched = owner.clearStretch();
        if (mustStretch) {
            assertTrue(stretched);
        }
        return needsFrame;
    }
}
