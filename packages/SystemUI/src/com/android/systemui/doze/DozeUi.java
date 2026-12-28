/*
 * Copyright (C) 2016 The Android Open Source Project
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

package com.android.systemui.doze;

import static com.android.systemui.doze.DozeMachine.State.DOZE;
import static com.android.systemui.doze.DozeMachine.State.DOZE_AOD_PAUSED;
import static com.android.systemui.doze.DozeMachine.State.DOZE_SUSPEND_TRIGGERS;
import static com.android.systemui.doze.DozeMachine.State.FINISH;

import android.app.AlarmManager;
import android.content.Context;
import android.os.Handler;
import android.os.SystemClock;
import android.text.format.Formatter;
import android.util.Log;

import androidx.annotation.MainThread;
import androidx.annotation.VisibleForTesting;

import com.android.systemui.dagger.qualifiers.Background;
import com.android.systemui.dagger.qualifiers.Main;
import com.android.systemui.doze.dagger.DozeScope;
import com.android.systemui.statusbar.phone.DozeParameters;
import com.android.systemui.util.concurrency.DelayableExecutor;
import com.android.systemui.util.wakelock.WakeLock;

import java.util.Set;

import javax.inject.Inject;

/**
 * The policy controlling doze.
 */
@DozeScope
public class DozeUi implements DozeMachine.Part {
    private static final long TIME_TICK_INTERVAL_MILLIS = 60_000;
    private static final long TIME_TICK_DEADLINE_MILLIS = 90 * 1000; // 1.5min
    private static final long AOD_REFRESH_DELAY_MS = 500;
    private static final String AOD_REFRESH_WAKE_LOCK = "DozeUi#aodRefresh";
    private final Context mContext;
    private final AlarmManager mAlarmManager;
    private final DozeHost mHost;
    private final Handler mHandler;
    private final Handler mBgHandler;
    private final WakeLock mWakeLock;
    private DozeMachine mMachine;
    private DozeMachine.State mState = DozeMachine.State.UNINITIALIZED;
    private final boolean mCanAnimateTransition;
    private final DozeParameters mDozeParameters;
    private final DozeLog mDozeLog;
    private final DelayableExecutor mBgExecutor;
    // The transition and the delayed refresh both run on the main thread.
    private boolean mAodRefreshPending;
    private final Runnable mAodRefresh = this::refreshAod;
    // The main thread owns the active interval. Alarm delivery reads the listener to reject
    // callbacks from an interval that has already ended.
    private volatile TimeTicker mTimeTicker;
    private final Set<DozeMachine.State> invalidTimeTickStates =
            Set.of(DOZE, DOZE_AOD_PAUSED, DOZE_SUSPEND_TRIGGERS, FINISH);

    @Inject
    public DozeUi(Context context, AlarmManager alarmManager,
            WakeLock wakeLock, DozeHost host, @Main Handler handler,
            @Background Handler bgHandler,
            DozeParameters params,
            @Background DelayableExecutor bgExecutor,
            DozeLog dozeLog) {
        mContext = context;
        mAlarmManager = alarmManager;
        mWakeLock = wakeLock;
        mHost = host;
        mHandler = handler;
        mBgHandler = bgHandler;
        mBgExecutor = bgExecutor;
        mCanAnimateTransition = !params.getDisplayNeedsBlanking();
        mDozeParameters = params;
        mDozeLog = dozeLog;
    }

    @Override
    public void setDozeMachine(DozeMachine dozeMachine) {
        mMachine = dozeMachine;
    }

    private void pulseWhileDozing(int reason) {
        mHost.pulseWhileDozing(
                new DozeHost.PulseCallback() {
                    @Override
                    public void onPulseStarted() {
                        try {
                            DozeMachine.State requestState = DozeMachine.State.DOZE_PULSING;
                            if (reason == DozeLog.PULSE_REASON_SENSOR_WAKE_REACH) {
                                requestState = DozeMachine.State.DOZE_PULSING_BRIGHT;
                            } else if (reason == DozeLog.REASON_SENSOR_QUICK_PICKUP) {
                                requestState = DozeMachine.State.DOZE_PULSING_WITHOUT_UI;
                            } else if (reason == DozeLog.REASON_SENSOR_UDFPS_LONG_PRESS
                                    && !mDozeParameters.getAlwaysOn()) {
                                requestState = DozeMachine.State.DOZE_PULSING_WITHOUT_UI;
                            } else if (reason
                                    == DozeLog.PULSE_REASON_FINGERPRINT_PULSE_SHOW_AUTH_UI) {
                                requestState = DozeMachine.State.DOZE_PULSING_AUTH_UI;
                            }

                            mMachine.requestState(requestState);
                        } catch (IllegalStateException e) {
                            // It's possible that the pulse was asynchronously cancelled while
                            // we were waiting for it to start (under stress conditions.)
                            // In those cases we should just ignore it. b/127657926
                        }
                    }

                    @Override
                    public void onPulseFinished() {
                        mMachine.requestState(DozeMachine.State.DOZE_PULSE_DONE);
                    }
                }, reason);
    }

    @Override
    @MainThread
    public void transitionTo(DozeMachine.State oldState, DozeMachine.State newState) {
        mState = newState;
        if (invalidTimeTickStates.contains(newState)) {
            unscheduleTimeTick();
            cancelAodRefresh();
        }
        switch (newState) {
            case DOZE_AOD:
            case DOZE_AOD_DOCKED:
                if (oldState == DOZE_AOD_PAUSED || oldState == DOZE) {
                    // Whenever turning on the display, it's necessary to push a new frame.
                    // The display buffers will be empty and need to be filled.
                    mHost.dozeTimeTick();
                    // The first frame may arrive when the display isn't ready yet.
                    scheduleAodRefresh();
                }
                scheduleTimeTick();
                break;
            case DOZE_AOD_PAUSING:
                scheduleTimeTick();
                break;
            case DOZE_REQUEST_PULSE:
                scheduleTimeTick();
                pulseWhileDozing(mMachine.getPulseReason());
                break;
            case INITIALIZED:
                mHost.startDozing();
                break;
            case FINISH:
                mHost.stopDozing();
                break;
        }
        updateAnimateWakeup(newState);
    }

    @Override
    @MainThread
    public void destroy() {
        unscheduleTimeTick();
        cancelAodRefresh();
    }

    @MainThread
    private void scheduleAodRefresh() {
        cancelAodRefresh();
        mWakeLock.acquire(AOD_REFRESH_WAKE_LOCK);
        mAodRefreshPending = true;
        if (!mHandler.postDelayed(mAodRefresh, AOD_REFRESH_DELAY_MS)) {
            cancelAodRefresh();
        }
    }

    @MainThread
    private void cancelAodRefresh() {
        if (mAodRefreshPending) {
            mHandler.removeCallbacks(mAodRefresh);
            mAodRefreshPending = false;
            mWakeLock.release(AOD_REFRESH_WAKE_LOCK);
        }
    }

    @MainThread
    private void refreshAod() {
        mAodRefreshPending = false;
        try {
            mHost.dozeTimeTick();
        } finally {
            mWakeLock.release(AOD_REFRESH_WAKE_LOCK);
        }
    }

    private void updateAnimateWakeup(DozeMachine.State state) {
        switch (state) {
            case DOZE_REQUEST_PULSE:
            case DOZE_PULSING:
            case DOZE_PULSING_WITHOUT_UI:
            case DOZE_PULSING_AUTH_UI:
            case DOZE_PULSING_BRIGHT:
            case DOZE_PULSE_DONE:
                mHost.setAnimateWakeup(true);
                break;
            case FINISH:
                // Keep current state.
                break;
            default:
                mHost.setAnimateWakeup(mCanAnimateTransition && mDozeParameters.getAlwaysOn());
                break;
        }
    }

    @VisibleForTesting
    @MainThread
    void scheduleTimeTick() {
        if (mTimeTicker != null) {
            return;
        }
        if (invalidTimeTickStates.contains(mState)) {
            mDozeLog.traceTimeTickIgnored(mState);
            return;
        }

        TimeTicker ticker = new TimeTicker();
        mTimeTicker = ticker;
        ticker.schedule();
    }

    @MainThread
    private void unscheduleTimeTick() {
        TimeTicker ticker = mTimeTicker;
        if (ticker == null) {
            return;
        }
        mTimeTicker = null;
        mDozeLog.tracePendingUnscheduleTimeTick(true, false);
        // Cancellation and any in-flight rearm are serialized on the background looper.
        mBgExecutor.execute(() -> {
            ticker.cancel();
            mDozeLog.tracePendingUnscheduleTimeTick(false, mTimeTicker != null);
        });
    }

    /** Separate listener identities keep old alarm deliveries from consuming a new interval. */
    private final class TimeTicker implements AlarmManager.OnAlarmListener {
        private final Runnable mDeliverTick = this::deliverTick;
        private volatile long mLastTimeTickElapsed;
        private volatile boolean mAlarmScheduled;

        void schedule() {
            long time = System.currentTimeMillis();
            // Use the same wall-clock minute boundary as the system TIME_TICK broadcast.
            long delay = TIME_TICK_INTERVAL_MILLIS - Math.floorMod(time, TIME_TICK_INTERVAL_MILLIS);
            long elapsed = SystemClock.elapsedRealtime();
            mLastTimeTickElapsed = elapsed;
            mAlarmScheduled = true;
            mAlarmManager.setExact(AlarmManager.ELAPSED_REALTIME_WAKEUP, elapsed + delay,
                    "doze_time_tick", this, mBgHandler);
            mDozeLog.traceTimeTickScheduled(time, time + delay);
        }

        @Override
        public void onAlarm() {
            mAlarmScheduled = false;
            if (mTimeTicker != this) {
                return;
            }
            verifyLastTimeTick();

            // Keep the wake lock until the main thread has pushed the frame.
            mWakeLock.acquire(WakeLock.REASON_WRAP);
            if (!mHandler.post(mDeliverTick)) {
                mWakeLock.release(WakeLock.REASON_WRAP);
            }
            if (mTimeTicker == this) {
                schedule();
            }
        }

        void cancel() {
            if (mAlarmScheduled) {
                mAlarmManager.cancel(this);
                mAlarmScheduled = false;
            }
        }

        @MainThread
        private void deliverTick() {
            try {
                if (mTimeTicker == this) {
                    mHost.dozeTimeTick();
                }
            } finally {
                mWakeLock.release(WakeLock.REASON_WRAP);
            }
        }

        private void verifyLastTimeTick() {
            long millisSinceLastTick = SystemClock.elapsedRealtime() - mLastTimeTickElapsed;
            if (millisSinceLastTick > TIME_TICK_DEADLINE_MILLIS) {
                String delay = Formatter.formatShortElapsedTime(mContext, millisSinceLastTick);
                mDozeLog.traceMissedTick(delay);
                Log.e(DozeMachine.TAG, "Missed AOD time tick by " + delay);
            }
        }
    }
}
