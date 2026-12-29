/*
 * Copyright (C) 2020 The Android Open Source Project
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

package com.android.server.alarm;

import static com.android.server.alarm.AlarmManagerService.dumpAlarmList;

import android.app.AlarmManager;
import android.util.IndentingPrintWriter;
import android.util.proto.ProtoOutputStream;

import com.android.internal.annotations.VisibleForTesting;
import com.android.internal.util.StatLogger;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.function.Consumer;
import java.util.function.Predicate;

/**
 * Lazy implementation of an alarm store.
 * This keeps the alarms in a sorted list, and only batches them at the time of delivery.
 */
public class LazyAlarmStore implements AlarmStore {
    @VisibleForTesting
    static final String TAG = LazyAlarmStore.class.getSimpleName();
    private static final long ALARM_DEADLINE_SLOP = 500;
    private static final long DEADLINE_UNKNOWN = -1;

    private final ArrayList<Alarm> mAlarms = new ArrayList<>();
    private Runnable mOnAlarmClockRemoved;
    private long mNextDeliveryTime = DEADLINE_UNKNOWN;
    private long mNextWakeupDeliveryTime = DEADLINE_UNKNOWN;

    interface Stats {
        int GET_NEXT_DELIVERY_TIME = 0;
        int GET_NEXT_WAKEUP_DELIVERY_TIME = 1;
        int GET_COUNT = 2;
    }

    final StatLogger mStatLogger = new StatLogger(TAG + " stats", new String[]{
            "GET_NEXT_DELIVERY_TIME",
            "GET_NEXT_WAKEUP_DELIVERY_TIME",
            "GET_COUNT",
    });

    // Decreasing time order because it is more efficient to remove from the tail of an array list.
    private static final Comparator<Alarm> sDecreasingTimeOrder = Comparator.comparingLong(
            Alarm::getWhenElapsed).reversed();

    @Override
    public void add(Alarm a) {
        final int size = mAlarms.size();
        final long whenElapsed = a.getWhenElapsed();
        // Skip the search outside the current range, preserving binary-search order for ties.
        int index;
        if (size == 0 || whenElapsed < mAlarms.get(size - 1).getWhenElapsed()) {
            index = size;
        } else if (whenElapsed > mAlarms.get(0).getWhenElapsed()) {
            index = 0;
        } else {
            index = Collections.binarySearch(mAlarms, a, sDecreasingTimeOrder);
            if (index < 0) {
                index = -index - 1;
            }
        }
        mAlarms.add(index, a);
        final long latest = a.getMaxWhenElapsed();
        if (size == 0) {
            mNextDeliveryTime = latest;
            mNextWakeupDeliveryTime = a.wakeup ? latest : 0;
            return;
        }

        // Every alarm's latest time is at least its earliest time, so the general deadline
        // is the minimum latest time. An unknown deadline stays below any valid latest time.
        if (latest < mNextDeliveryTime) {
            mNextDeliveryTime = latest;
        }
        if (a.wakeup && mNextWakeupDeliveryTime != DEADLINE_UNKNOWN) {
            // A zero wakeup deadline can mean there were no wakeups. A wakeup that starts
            // at zero can also change the order in which the scan encounters zero deadlines.
            if (mNextWakeupDeliveryTime == 0 || whenElapsed <= 0) {
                mNextWakeupDeliveryTime = DEADLINE_UNKNOWN;
            } else if (latest < mNextWakeupDeliveryTime) {
                mNextWakeupDeliveryTime = latest;
            }
        }
    }

    @Override
    public void addAll(ArrayList<Alarm> alarms) {
        if (alarms == null || alarms.isEmpty()) {
            return;
        }
        mAlarms.addAll(alarms);
        Collections.sort(mAlarms, sDecreasingTimeOrder);
        mNextDeliveryTime = DEADLINE_UNKNOWN;
        mNextWakeupDeliveryTime = DEADLINE_UNKNOWN;
    }

    private void invalidateDeliveryTimes(Alarm alarm) {
        final long latest = alarm.getMaxWhenElapsed();
        if (latest == mNextDeliveryTime) {
            mNextDeliveryTime = DEADLINE_UNKNOWN;
        }
        // A wakeup at zero can affect the scan even when it does not supply the cached deadline.
        if (alarm.wakeup && (latest == mNextWakeupDeliveryTime || alarm.getWhenElapsed() <= 0)) {
            mNextWakeupDeliveryTime = DEADLINE_UNKNOWN;
        }
    }

    private void invalidateDeliveryTime(long whenElapsed) {
        if (whenElapsed <= mNextDeliveryTime) {
            mNextDeliveryTime = DEADLINE_UNKNOWN;
        }
    }

    @Override
    public ArrayList<Alarm> remove(Predicate<Alarm> whichAlarms) {
        final ArrayList<Alarm> removedAlarms = new ArrayList<>();
        for (int i = mAlarms.size() - 1; i >= 0; i--) {
            if (whichAlarms.test(mAlarms.get(i))) {
                final Alarm removed = mAlarms.remove(i);
                invalidateDeliveryTimes(removed);
                if (removed.alarmClock != null && mOnAlarmClockRemoved != null) {
                    mOnAlarmClockRemoved.run();
                }
                removedAlarms.add(removed);
            }
        }
        return removedAlarms;
    }

    @Override
    public void setAlarmClockRemovalListener(Runnable listener) {
        mOnAlarmClockRemoved = listener;
    }

    @Override
    public Alarm getNextWakeFromIdleAlarm() {
        for (int i = mAlarms.size() - 1; i >= 0; i--) {
            final Alarm alarm = mAlarms.get(i);
            if ((alarm.flags & AlarmManager.FLAG_WAKE_FROM_IDLE) != 0) {
                return alarm;
            }
        }
        return null;
    }

    @Override
    public int size() {
        return mAlarms.size();
    }

    @Override
    public boolean hasAlarmDueBy(long elapsedDeadline) {
        return !mAlarms.isEmpty()
                && mAlarms.get(mAlarms.size() - 1).getWhenElapsed() <= elapsedDeadline;
    }

    @Override
    public long getNextWakeupDeliveryTime() {
        if (mNextWakeupDeliveryTime != DEADLINE_UNKNOWN) {
            return mNextWakeupDeliveryTime;
        }
        final long start = mStatLogger.getTime();
        long nextWakeup = 0;
        for (int i = mAlarms.size() - 1; i >= 0; i--) {
            final Alarm a = mAlarms.get(i);
            if (!a.wakeup) {
                continue;
            }
            if (nextWakeup == 0) {
                nextWakeup = a.getMaxWhenElapsed();
            } else {
                if (a.getWhenElapsed() > nextWakeup) {
                    break;
                }
                nextWakeup = Math.min(nextWakeup, a.getMaxWhenElapsed());
            }
        }
        mStatLogger.logDurationStat(Stats.GET_NEXT_WAKEUP_DELIVERY_TIME, start);
        mNextWakeupDeliveryTime = nextWakeup;
        return nextWakeup;
    }

    @Override
    public long getNextDeliveryTime() {
        if (mNextDeliveryTime != DEADLINE_UNKNOWN) {
            return mNextDeliveryTime;
        }
        final long start = mStatLogger.getTime();
        final int n = mAlarms.size();
        if (n == 0) {
            return 0;
        }
        long nextDelivery = mAlarms.get(n - 1).getMaxWhenElapsed();
        for (int i = n - 2; i >= 0; i--) {
            final Alarm a = mAlarms.get(i);
            if (a.getWhenElapsed() > nextDelivery) {
                break;
            }
            nextDelivery = Math.min(nextDelivery, a.getMaxWhenElapsed());
        }
        mStatLogger.logDurationStat(Stats.GET_NEXT_DELIVERY_TIME, start);
        mNextDeliveryTime = nextDelivery;
        return nextDelivery;
    }

    @Override
    public ArrayList<Alarm> removePendingAlarms(long nowElapsed) {
        final ArrayList<Alarm> pending = new ArrayList<>();

        // Only send wake-up alarms if this is the absolutely latest time we can evaluate
        // for at least one wakeup alarm. This prevents sending other non-wakeup alarms when the
        // screen is off but the CPU is awake for some reason.
        boolean hasWakeups = false;
        boolean sendWakeups = false;

        // If any alarm with FLAG_STANDALONE is present, we cannot send any alarms without that flag
        // in the present batch.
        boolean standalonesOnly = false;

        for (int i = mAlarms.size() - 1; i >= 0; i--) {
            final Alarm alarm = mAlarms.get(i);
            if (alarm.getWhenElapsed() > nowElapsed) {
                break;
            }
            mAlarms.remove(i);
            pending.add(alarm);
            if (alarm.wakeup) {
                hasWakeups = true;
                if (alarm.getMaxWhenElapsed() <= nowElapsed + ALARM_DEADLINE_SLOP) {
                    // Using some slop as it is better to send the wakeup alarm now, rather than
                    // waking up again a short time later, just to send it.
                    sendWakeups = true;
                }
            }
            if ((alarm.flags & AlarmManager.FLAG_STANDALONE) != 0) {
                standalonesOnly = true;
            }
        }
        if (pending.isEmpty()) {
            return pending;
        }
        if (hasWakeups) {
            // Reinsertion can reorder deferred wakeups with equal trigger times.
            mNextWakeupDeliveryTime = DEADLINE_UNKNOWN;
        }
        if ((!standalonesOnly || pending.size() == 1) && (!hasWakeups || sendWakeups)) {
            // All due alarms can go out together. Match the backwards traversal below without
            // allocating a second list and transferring every alarm into it.
            invalidateDeliveryTime(pending.get(0).getWhenElapsed());
            if (pending.size() > 1) {
                Collections.reverse(pending);
            }
            return pending;
        }
        final ArrayList<Alarm> toSend = new ArrayList<>();
        for (int i = pending.size() - 1; i >= 0; i--) {
            final Alarm pendingAlarm = pending.get(i);
            if (!sendWakeups && pendingAlarm.wakeup) {
                continue;
            }
            if (standalonesOnly && (pendingAlarm.flags & AlarmManager.FLAG_STANDALONE) == 0) {
                continue;
            }
            pending.remove(i);
            toSend.add(pendingAlarm);
        }
        if (!pending.isEmpty()) {
            // Deferred alarms are due, so they follow every alarm left in mAlarms.
            // A stable sort preserves the order of deferred alarms with equal trigger times.
            pending.sort(sDecreasingTimeOrder);
            mAlarms.addAll(pending);
        }
        if (!toSend.isEmpty()) {
            invalidateDeliveryTime(toSend.get(toSend.size() - 1).getWhenElapsed());
        }
        return toSend;
    }

    @Override
    public boolean updateAlarmDeliveries(AlarmDeliveryCalculator deliveryCalculator) {
        class DeliveryUpdate implements Consumer<Alarm> {
            int count;
            Alarm changed;

            @Override
            public void accept(Alarm alarm) {
                if (deliveryCalculator.updateAlarmDelivery(alarm)) {
                    count++;
                    changed = alarm;
                }
            }
        }
        final DeliveryUpdate update = new DeliveryUpdate();
        mAlarms.forEach(update);
        if (update.count == 0) {
            return false;
        }
        // A single callback can change multiple entries if an instance occurs more than once.
        final int index = update.count == 1 ? mAlarms.indexOf(update.changed) : -1;
        if (index < 0 || index != mAlarms.lastIndexOf(update.changed)) {
            Collections.sort(mAlarms, sDecreasingTimeOrder);
        } else {
            repositionAlarm(index);
        }
        mNextDeliveryTime = DEADLINE_UNKNOWN;
        mNextWakeupDeliveryTime = DEADLINE_UNKNOWN;
        return true;
    }

    private void repositionAlarm(int index) {
        final Alarm alarm = mAlarms.get(index);
        final long whenElapsed = alarm.getWhenElapsed();
        int target = index;
        // Move only past alarms with different trigger times to preserve stable ordering.
        while (target > 0) {
            final Alarm previous = mAlarms.get(target - 1);
            if (previous.getWhenElapsed() >= whenElapsed) {
                break;
            }
            mAlarms.set(target, previous);
            target--;
        }
        if (target == index) {
            final int last = mAlarms.size() - 1;
            while (target < last) {
                final Alarm next = mAlarms.get(target + 1);
                if (next.getWhenElapsed() <= whenElapsed) {
                    break;
                }
                mAlarms.set(target, next);
                target++;
            }
        }
        if (target != index) {
            mAlarms.set(target, alarm);
        }
    }

    @Override
    public ArrayList<Alarm> asList() {
        final ArrayList<Alarm> copy = new ArrayList<>(mAlarms);
        Collections.reverse(copy);
        return copy;
    }

    @Override
    public void dump(IndentingPrintWriter ipw, long nowElapsed, SimpleDateFormat sdf) {
        ipw.println(mAlarms.size() + " pending alarms: ");
        ipw.increaseIndent();
        dumpAlarmList(ipw, mAlarms, nowElapsed, sdf);
        ipw.decreaseIndent();
        mStatLogger.dump(ipw);
    }

    @Override
    public void dumpProto(ProtoOutputStream pos, long nowElapsed) {
        for (final Alarm a : mAlarms) {
            a.dumpDebug(pos, AlarmManagerServiceDumpProto.PENDING_ALARMS, nowElapsed);
        }
    }

    @Override
    public String getName() {
        return TAG;
    }

    @Override
    public int getCount(Predicate<Alarm> condition) {
        long start = mStatLogger.getTime();

        int count = 0;
        for (final Alarm a : mAlarms) {
            if (condition.test(a)) {
                count++;
            }
        }
        mStatLogger.logDurationStat(Stats.GET_COUNT, start);
        return count;
    }
}
