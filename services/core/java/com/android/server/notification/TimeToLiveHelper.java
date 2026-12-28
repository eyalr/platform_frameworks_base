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

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.net.Uri;
import android.os.SystemClock;
import android.util.Pair;

import com.android.internal.annotations.GuardedBy;
import com.android.internal.annotations.VisibleForTesting;
import com.android.server.pm.PackageManagerService;

import java.io.PrintWriter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.TreeSet;
import java.util.function.LongSupplier;

/**
 * Handles canceling notifications when their time to live expires
 */
public class TimeToLiveHelper {
    private static final String ACTION = "com.android.server.notification.TimeToLiveHelper";

    private static final int REQUEST_CODE_TIMEOUT = 1;
    private static final String SCHEME_TIMEOUT = "timeout";
    static final String EXTRA_KEY = "key";
    private final Context mContext;
    private final NotificationManagerPrivate mNm;
    private final AlarmManager mAm;
    private final LongSupplier mElapsedRealtime;

    private record Alarm(long deadline, Uri data, PendingIntent intent) {}

    @GuardedBy("mLock")
    private Alarm mAlarm;
    @GuardedBy("mLock")
    private long mAlarmGeneration;

    // Contains only expirations dispatched to NMS that it has yet to claim.
    @GuardedBy("mLock")
    private final HashMap<String, Pair<Long, String>> mDispatchedTimeouts = new HashMap<>();

    @VisibleForTesting
    @GuardedBy("mLock")
    final TreeSet<Pair<Long, String>> mKeys;
    final Object mLock = new Object();

    public TimeToLiveHelper(NotificationManagerPrivate nm, Context context) {
        this(nm, context, SystemClock::elapsedRealtime);
    }

    @VisibleForTesting
    TimeToLiveHelper(NotificationManagerPrivate nm, Context context, LongSupplier elapsedRealtime) {
        mContext = context;
        mNm = nm;
        mElapsedRealtime = elapsedRealtime;
        mAm = context.getSystemService(AlarmManager.class);
        synchronized (mLock) {
            mKeys = new TreeSet<>((left, right) -> {
                final int byDeadline = Long.compare(left.first, right.first);
                return byDeadline != 0 ? byDeadline : left.second.compareTo(right.second);
            });
        }

        IntentFilter timeoutFilter = new IntentFilter(ACTION);
        timeoutFilter.addDataScheme(SCHEME_TIMEOUT);
        mContext.registerReceiver(mNotificationTimeoutReceiver, timeoutFilter,
                Context.RECEIVER_NOT_EXPORTED);
    }

    void destroy() {
        mContext.unregisterReceiver(mNotificationTimeoutReceiver);
    }

    void dump(PrintWriter pw, String indent) {
        synchronized (mLock) {
            pw.println(indent + "mKeys " + mKeys);
        }
    }

    @VisibleForTesting
    void scheduleTimeoutLocked(NotificationRecord record, long currentTime) {
        synchronized (mLock) {
            final String key = record.getKey();
            final long duration = record.getNotification().getTimeoutAfter();
            removeTimeout(key);
            if (duration > 0) {
                final long deadline = currentTime + Math.min(duration, Long.MAX_VALUE - currentTime);
                mKeys.add(Pair.create(deadline, key));
            }
            updateAlarm();
        }
    }

    @VisibleForTesting
    void cancelScheduledTimeoutLocked(NotificationRecord record) {
        synchronized (mLock) {
            removeTimeout(record.getKey());
            updateAlarm();
        }
    }

    // NMS calls this under its notification lock immediately before acting on the timeout.
    boolean claimTimeout(Pair<Long, String> timeout) {
        synchronized (mLock) {
            if (mDispatchedTimeouts.get(timeout.second) != timeout) {
                return false;
            }
            mDispatchedTimeouts.remove(timeout.second);
            return true;
        }
    }

    @GuardedBy("mLock")
    private void removeTimeout(String key) {
        mDispatchedTimeouts.remove(key);
        if (!mKeys.isEmpty() && key.equals(mKeys.first().second)) {
            mKeys.pollFirst();
            return;
        }
        final Iterator<Pair<Long, String>> entries = mKeys.iterator();
        while (entries.hasNext()) {
            if (key.equals(entries.next().second)) {
                entries.remove();
                return;
            }
        }
    }

    @GuardedBy("mLock")
    private void updateAlarm() {
        final Pair<Long, String> earliest = mKeys.isEmpty() ? null : mKeys.first();
        if (mAlarm != null) {
            if (earliest != null && earliest.first == mAlarm.deadline) {
                return;
            }
            mAm.cancel(mAlarm.intent);
            mAlarm = null;
        }
        if (earliest != null) {
            final Uri data = new Uri.Builder()
                    .scheme(SCHEME_TIMEOUT)
                    .appendPath(earliest.second)
                    .appendPath(Long.toString(++mAlarmGeneration))
                    .build();
            final PendingIntent pi = PendingIntent.getBroadcast(mContext, REQUEST_CODE_TIMEOUT,
                    new Intent(ACTION)
                            .setPackage(PackageManagerService.PLATFORM_PACKAGE_NAME)
                            .setData(data)
                            .putExtra(EXTRA_KEY, earliest.second)
                            .addFlags(Intent.FLAG_RECEIVER_FOREGROUND),
                    PendingIntent.FLAG_IMMUTABLE);
            mAlarm = new Alarm(earliest.first, data, pi);
            mAm.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, earliest.first, pi);
        }
    }

    @VisibleForTesting
    final BroadcastReceiver mNotificationTimeoutReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (!ACTION.equals(intent.getAction())) {
                return;
            }

            final ArrayList<Pair<Long, String>> expired = new ArrayList<>();
            synchronized (mLock) {
                if (mAlarm == null || !mAlarm.data.equals(intent.getData())) {
                    return;
                }
                final long now = mElapsedRealtime.getAsLong();
                if (now < mAlarm.deadline) {
                    mAm.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP,
                            mAlarm.deadline, mAlarm.intent);
                    return;
                }

                mAlarm = null;
                while (!mKeys.isEmpty() && mKeys.first().first <= now) {
                    final Pair<Long, String> timeout = mKeys.pollFirst();
                    expired.add(timeout);
                    mDispatchedTimeouts.put(timeout.second, timeout);
                }
                updateAlarm();
            }

            for (Pair<Long, String> timeout : expired) {
                mNm.timeoutNotification(timeout);
            }
        }
    };
}
