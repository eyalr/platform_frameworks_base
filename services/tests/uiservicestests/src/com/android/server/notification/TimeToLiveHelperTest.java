/*
 * Copyright (C) 2024 The Android Open Source Project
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
package com.android.server.notification;

import static com.android.server.notification.TimeToLiveHelper.EXTRA_KEY;
import static com.google.common.truth.Truth.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import android.annotation.SuppressLint;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Intent;
import android.os.UserHandle;
import android.service.notification.StatusBarNotification;
import android.util.Pair;
import androidx.test.filters.SmallTest;
import androidx.test.runner.AndroidJUnit4;
import com.android.server.UiServiceTestCase;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockitoAnnotations;

@SmallTest
@RunWith(AndroidJUnit4.class)
@SuppressLint("GuardedBy") // It's ok for this test to access guarded methods from the service.
public class TimeToLiveHelperTest extends UiServiceTestCase {

    TimeToLiveHelper mHelper;
    private long mNow = 1;
    @Mock
    NotificationManagerPrivate mNm;
    @Mock
    AlarmManager mAm;

    @Before
    public void setUp() {
        MockitoAnnotations.initMocks(this);
        mContext.addMockSystemService(AlarmManager.class, mAm);
        mHelper = new TimeToLiveHelper(mNm, mContext, () -> mNow);
    }

    @After
    public void tearDown() {
        mHelper.destroy();
    }

    private NotificationRecord getRecord(String tag, int timeoutAfter) {
        NotificationChannel channel = new NotificationChannel("id", "name",
                NotificationManager.IMPORTANCE_HIGH);
        Notification.Builder nb = new Notification.Builder(mContext, channel.getId())
                .setContentTitle("foo")
                .setSmallIcon(android.R.drawable.sym_def_app_icon)
                .setTimeoutAfter(timeoutAfter);

        StatusBarNotification sbn = new StatusBarNotification(mPkg, mPkg, 8, tag, mUid, 0,
                nb.build(), UserHandle.getUserHandleForUid(mUid), null, 0);
        return new NotificationRecord(mContext, sbn, channel);
    }

    @Test
    public void testTimeout() {
        mHelper.scheduleTimeoutLocked(getRecord("testTimeout", 1), 1);

        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(2L), any());
        assertThat(mHelper.mKeys).hasSize(1);
    }

    private Intent getAlarmIntent(long deadline) {
        final ArgumentCaptor<PendingIntent> alarm = ArgumentCaptor.forClass(PendingIntent.class);
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(deadline), alarm.capture());
        return alarm.getValue().getIntent();
    }

    private void deliver(Intent intent, long time) {
        mNow = time;
        mHelper.mNotificationTimeoutReceiver.onReceive(mContext, intent);
    }

    @Test
    public void testTimeoutExpires() {
        NotificationRecord record = getRecord("testTimeoutExpires", 1);
        mHelper.scheduleTimeoutLocked(record, mNow);

        deliver(getAlarmIntent(2), 2);

        verify(mNm).timeoutNotification(Pair.create(2L, record.getKey()));
        assertThat(mHelper.mKeys).isEmpty();
    }

    @Test
    public void testTimeoutExpires_drainsOverdueAndTiedEntries() {
        NotificationRecord first = getRecord("first", 1);
        NotificationRecord tied = getRecord("tied", 1);
        NotificationRecord second = getRecord("second", 2);
        NotificationRecord future = getRecord("future", 4);
        mHelper.scheduleTimeoutLocked(first, mNow);
        mHelper.scheduleTimeoutLocked(tied, mNow);
        mHelper.scheduleTimeoutLocked(second, mNow);
        mHelper.scheduleTimeoutLocked(future, mNow);
        assertThat(mHelper.mKeys).hasSize(4);

        deliver(getAlarmIntent(2), 4);

        verify(mNm).timeoutNotification(Pair.create(2L, first.getKey()));
        verify(mNm).timeoutNotification(Pair.create(2L, tied.getKey()));
        verify(mNm).timeoutNotification(Pair.create(3L, second.getKey()));
        verify(mNm, never()).timeoutNotification(Pair.create(5L, future.getKey()));
        verify(mAm, never()).setExactAndAllowWhileIdle(anyInt(), eq(3L), any());
        assertThat(mHelper.mKeys).hasSize(1);

        deliver(getAlarmIntent(5), 5);
        verify(mNm).timeoutNotification(Pair.create(5L, future.getKey()));
        assertThat(mHelper.mKeys).isEmpty();
    }

    @Test
    public void testTimeoutIgnoresCanceledAlarmWhenAnotherKeyIsPending() {
        NotificationRecord canceled = getRecord("canceled", 1);
        NotificationRecord current = getRecord("current", 2);
        mHelper.scheduleTimeoutLocked(canceled, mNow);
        Intent stale = getAlarmIntent(2);
        mHelper.scheduleTimeoutLocked(current, mNow);
        mHelper.cancelScheduledTimeoutLocked(canceled);

        deliver(stale, 2);

        verify(mNm, never()).timeoutNotification(any());
        assertThat(mHelper.mKeys).hasSize(1);
        deliver(getAlarmIntent(3), 3);
        verify(mNm).timeoutNotification(Pair.create(3L, current.getKey()));
    }

    @Test
    public void testTimeoutIgnoresOldAlarmAfterSameKeyExtension() {
        NotificationRecord original = getRecord("same", 1);
        NotificationRecord updated = getRecord("same", 3);
        mHelper.scheduleTimeoutLocked(original, mNow);
        Intent stale = getAlarmIntent(2);
        mHelper.scheduleTimeoutLocked(updated, mNow);

        deliver(stale, 2);

        verify(mNm, never()).timeoutNotification(any());
        assertThat(mHelper.mKeys).hasSize(1);
        deliver(getAlarmIntent(4), 4);
        verify(mNm).timeoutNotification(Pair.create(4L, updated.getKey()));
    }

    @Test
    public void testDispatchedTimeoutInvalidatedByReplacementOrCancelBeforeWorkerRuns() {
        NotificationRecord replaced = getRecord("replaced", 1);
        NotificationRecord canceled = getRecord("canceled", 1);
        NotificationRecord unchanged = getRecord("unchanged", 1);
        mHelper.scheduleTimeoutLocked(replaced, mNow);
        mHelper.scheduleTimeoutLocked(canceled, mNow);
        mHelper.scheduleTimeoutLocked(unchanged, mNow);
        deliver(getAlarmIntent(2), 2);

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Pair<Long, String>> expired = ArgumentCaptor.forClass(Pair.class);
        verify(mNm, times(3)).timeoutNotification(expired.capture());
        mHelper.scheduleTimeoutLocked(replaced, mNow);
        mHelper.cancelScheduledTimeoutLocked(canceled);

        for (Pair<Long, String> timeout : expired.getAllValues()) {
            assertThat(mHelper.claimTimeout(timeout)).isEqualTo(timeout.second.equals(
                    unchanged.getKey()));
            assertThat(mHelper.claimTimeout(timeout)).isFalse();
        }
    }

    @Test
    public void testTimeout_earlierEntryAddedSecond() {
        NotificationRecord later = getRecord("testTimeoutSecond", 2);
        mHelper.scheduleTimeoutLocked(later, 1);

        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(3L), any());
        assertThat(mHelper.mKeys).hasSize(1);

        NotificationRecord first = getRecord("testTimeoutFirst", 1);
        ArgumentCaptor<PendingIntent> captorSet = ArgumentCaptor.forClass(PendingIntent.class);
        ArgumentCaptor<PendingIntent> captorCancel = ArgumentCaptor.forClass(PendingIntent.class);

        mHelper.scheduleTimeoutLocked(first, 1);

        assertThat(mHelper.mKeys).hasSize(2);
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(2L), captorSet.capture());
        assertThat(captorSet.getValue().getIntent().getStringExtra(EXTRA_KEY))
                .isEqualTo(first.getKey());
        assertThat(mHelper.mKeys.first().second).isEqualTo(first.getKey());

        verify(mAm).cancel(captorCancel.capture());
        assertThat(captorCancel.getValue().getIntent().getStringExtra(EXTRA_KEY))
                .isEqualTo(later.getKey());
    }

    @Test
    public void testTimeout_earlierEntryAddedFirst() {
        NotificationRecord first = getRecord("testTimeoutFirst", 1);
        NotificationRecord later = getRecord("testTimeoutSecond", 2);

        mHelper.scheduleTimeoutLocked(first, 1);
        mHelper.scheduleTimeoutLocked(later, 1);

        assertThat(mHelper.mKeys).hasSize(2);
        assertThat(mHelper.mKeys.first().second).isEqualTo(first.getKey());
        verify(mAm, never()).cancel((PendingIntent) any());
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(2L), any());
    }

    @Test
    public void testTimeout_updateEarliestEntry() {
        NotificationRecord first = getRecord("testTimeoutFirst", 1);

        mHelper.scheduleTimeoutLocked(first, 1);
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(2L), any());

        NotificationRecord firstUpdated = getRecord("testTimeoutFirst", 3);
        ArgumentCaptor<PendingIntent> captorSet = ArgumentCaptor.forClass(PendingIntent.class);
        ArgumentCaptor<PendingIntent> captorCancel = ArgumentCaptor.forClass(PendingIntent.class);

        mHelper.scheduleTimeoutLocked(firstUpdated, 1);

        assertThat(mHelper.mKeys).hasSize(1);

        // cancel original alarm
        verify(mAm).cancel(captorCancel.capture());
        assertThat(captorCancel.getValue().getIntent().getStringExtra(EXTRA_KEY))
                .isEqualTo(first.getKey());

        // schedule later alarm
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(4L), captorSet.capture());
        assertThat(captorSet.getValue().getIntent().getStringExtra(EXTRA_KEY))
                .isEqualTo(first.getKey());
    }

    @Test
    public void testTimeout_twoEntries_updateEarliestEntry() {
        NotificationRecord first = getRecord("testTimeoutFirst", 1);
        NotificationRecord later = getRecord("testTimeoutSecond", 2);

        mHelper.scheduleTimeoutLocked(first, 1);
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(2L), any());

        mHelper.scheduleTimeoutLocked(later, 1);

        NotificationRecord firstUpdated = getRecord("testTimeoutFirst", 3);
        ArgumentCaptor<PendingIntent> captorSet = ArgumentCaptor.forClass(PendingIntent.class);
        ArgumentCaptor<PendingIntent> captorCancel = ArgumentCaptor.forClass(PendingIntent.class);

        mHelper.scheduleTimeoutLocked(firstUpdated, 1);

        assertThat(mHelper.mKeys).hasSize(2);
        assertThat(mHelper.mKeys.first().second).isEqualTo(later.getKey());

        // "first" was canceled because it's now later
        verify(mAm).cancel(captorCancel.capture());
        assertThat(captorCancel.getValue().getIntent().getStringExtra(EXTRA_KEY))
                .isEqualTo(first.getKey());

        // "later" is now the first entry, and needs the matching alarm
        verify(mAm).setExactAndAllowWhileIdle(anyInt(), eq(3L), captorSet.capture());
        assertThat(captorSet.getValue().getIntent().getStringExtra(EXTRA_KEY))
                .isEqualTo(later.getKey());
    }
}
