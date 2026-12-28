/*
 * Copyright (C) 2015 The Android Open Source Project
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

package com.android.server;

import android.annotation.Nullable;
import android.app.AlarmManager;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Message;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Slog;

import com.android.internal.annotations.GuardedBy;

/**
 * Determines if the device has been set upon a stationary object.
 */
public class AnyMotionDetector {
    interface DeviceIdleCallback {
        public void onAnyMotionResult(int result);
    }

    private static final String TAG = "AnyMotionDetector";

    private static final boolean DEBUG = false;

    /** Stationary status is unknown due to insufficient orientation measurements. */
    public static final int RESULT_UNKNOWN = -1;

    /** Device is stationary, e.g. still on a table. */
    public static final int RESULT_STATIONARY = 0;

    /** Device has been moved. */
    public static final int RESULT_MOVED = 1;

    /** Orientation measurements are being performed or are planned. */
    private static final int STATE_INACTIVE = 0;

    /** No orientation measurements are being performed or are planned. */
    private static final int STATE_ACTIVE = 1;

    /** Current measurement state. */
    @GuardedBy("mLock")
    private int mState;

    /** Threshold energy above which the device is considered moving. */
    private final float THRESHOLD_ENERGY = 5f;

    /** The duration of the accelerometer orientation measurement. */
    private static final long ORIENTATION_MEASUREMENT_DURATION_MILLIS = 2500;

    /** The maximum duration we will collect accelerometer data. */
    private static final long ACCELEROMETER_DATA_TIMEOUT_MILLIS = 3000;

    /** The interval between accelerometer orientation measurements. */
    private static final long ORIENTATION_MEASUREMENT_INTERVAL_MILLIS = 5000;

    /** The elapsed time budget for determining stationary status. */
    private static final long WAKELOCK_TIMEOUT_MILLIS = 30000;

    /**
     * The duration in milliseconds after which an orientation measurement is considered
     * too stale to be used.
     */
    private static final int STALE_MEASUREMENT_TIMEOUT_MILLIS = 2 * 60 * 1000;

    /** The accelerometer sampling interval. */
    private static final int SAMPLING_INTERVAL_MILLIS = 40;

    private final Handler mHandler;
    private final Object mLock = new Object();
    private final Sensor mAccelSensor;
    private final SensorManager mSensorManager;
    private final PowerManager.WakeLock mWakeLock;
    @Nullable
    private final AlarmManager mAlarmManager;

    /** Threshold angle in degrees beyond which the device is considered moving. */
    private final float mThresholdAngle;

    /** The minimum number of samples required to detect AnyMotion. */
    @GuardedBy("mLock")
    private int mNumSufficientSamples;

    /** The current sensor listener and its timeout. */
    @Nullable
    @GuardedBy("mLock")
    private Measurement mMeasurement;

    /** The watchdog for the current check, if one is pending. */
    @Nullable
    @GuardedBy("mLock")
    private WakeLockTimeout mWakeLockTimeout;

    @Nullable
    @GuardedBy("mLock")
    private SensorRestart mSensorRestart;

    @GuardedBy("mLock")
    private long mCheckDeadlineElapsed;

    @GuardedBy("mLock")
    private boolean mSuspendAfterFirstMeasurement;

    /** The most recent gravity vector. */
    @Nullable
    @GuardedBy("mLock")
    private Vector3 mCurrentGravityVector = null;

    /** The second most recent gravity vector. */
    @Nullable
    @GuardedBy("mLock")
    private Vector3 mPreviousGravityVector = null;

    /** Running sum of squared errors. */
    @GuardedBy("mLock")
    private final RunningSignalStats mRunningStats;

    private final DeviceIdleCallback mCallback;

    public AnyMotionDetector(PowerManager pm, Handler handler, SensorManager sm,
            DeviceIdleCallback callback, float thresholdAngle) {
        this(pm, handler, sm, callback, thresholdAngle, null);
    }

    AnyMotionDetector(PowerManager pm, Handler handler, SensorManager sm,
            DeviceIdleCallback callback, float thresholdAngle, @Nullable AlarmManager alarmManager) {
        if (DEBUG) Slog.d(TAG, "AnyMotionDetector instantiated.");
        synchronized (mLock) {
            mWakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, TAG);
            mWakeLock.setReferenceCounted(false);
            mHandler = handler;
            mSensorManager = sm;
            mAccelSensor = mSensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
            mAlarmManager = alarmManager;
            mState = STATE_INACTIVE;
            mCallback = callback;
            mThresholdAngle = thresholdAngle;
            mRunningStats = new RunningSignalStats();
            mNumSufficientSamples = (int) Math.ceil(
                    ((double)ORIENTATION_MEASUREMENT_DURATION_MILLIS / SAMPLING_INTERVAL_MILLIS));
            if (DEBUG) Slog.d(TAG, "mNumSufficientSamples = " + mNumSufficientSamples);
        }
    }

    /**
     * If we do not have an accelerometer, we are not going to collect much data.
     */
    public boolean hasSensor() {
        return mAccelSensor != null;
    }

    /*
     * Acquire accel data until we determine AnyMotion status.
     */
    public void checkForAnyMotion() {
        checkForAnyMotion(true);
    }

    void checkForAnyMotion(boolean allowSuspend) {
        synchronized (mLock) {
            if (DEBUG) {
                Slog.d(TAG, "checkForAnyMotion(). mState = " + mState);
            }
            if (mState != STATE_ACTIVE && mAccelSensor != null) {
                mState = STATE_ACTIVE;
                if (DEBUG) {
                    Slog.d(TAG, "Moved from STATE_INACTIVE to STATE_ACTIVE.");
                }
                mCurrentGravityVector = null;
                mPreviousGravityVector = null;
                mSuspendAfterFirstMeasurement = allowSuspend && mAlarmManager != null;
                mWakeLock.acquire();
                mCheckDeadlineElapsed = SystemClock.elapsedRealtime() + WAKELOCK_TIMEOUT_MILLIS;
                scheduleWakeLockTimeoutLocked(WAKELOCK_TIMEOUT_MILLIS);
                startOrientationMeasurementLocked();
            }
        }
    }

    public void stop() {
        synchronized (mLock) {
            if (mState == STATE_ACTIVE) {
                mState = STATE_INACTIVE;
                if (DEBUG) Slog.d(TAG, "Moved from STATE_ACTIVE to STATE_INACTIVE.");
            }
            cancelMeasurementLocked();
            if (mSensorRestart != null) {
                final SensorRestart restart = mSensorRestart;
                mSensorRestart = null;
                if (restart.mUsesAlarm) {
                    cancelRestartAlarmLocked(restart);
                } else {
                    mHandler.removeCallbacks(restart);
                }
            }
            mCurrentGravityVector = null;
            mPreviousGravityVector = null;
            releaseWakeLockLocked();
        }
    }

    @GuardedBy("mLock")
    private void scheduleWakeLockTimeoutLocked(long delayMillis) {
        cancelWakeLockTimeoutLocked();
        mWakeLockTimeout = new WakeLockTimeout();
        mHandler.sendMessageDelayed(Message.obtain(mHandler, mWakeLockTimeout), delayMillis);
    }

    @GuardedBy("mLock")
    private void cancelWakeLockTimeoutLocked() {
        if (mWakeLockTimeout != null) {
            mHandler.removeCallbacks(mWakeLockTimeout);
            mWakeLockTimeout = null;
        }
    }

    @GuardedBy("mLock")
    private void releaseWakeLockLocked() {
        cancelWakeLockTimeoutLocked();
        if (mWakeLock.isHeld()) {
            mWakeLock.release();
        }
    }

    @GuardedBy("mLock")
    private void cancelMeasurementLocked() {
        if (mMeasurement != null) {
            final Measurement measurement = mMeasurement;
            mMeasurement = null;
            mHandler.removeCallbacks(measurement);
            mSensorManager.unregisterListener(measurement);
        }
    }

    @GuardedBy("mLock")
    private void startOrientationMeasurementLocked() {
        if (DEBUG) {
            Slog.d(TAG, "startOrientationMeasurementLocked: active=" + (mMeasurement != null));
        }
        if (mMeasurement == null) {
            final Measurement measurement = new Measurement();
            if (!mSensorManager.registerListener(measurement, mAccelSensor,
                    SAMPLING_INTERVAL_MILLIS * 1000)) {
                // A failed registration leaves no measurement to time out or retry.
                stop();
                return;
            }
            mRunningStats.reset();
            mMeasurement = measurement;
            final Message measurementTimeoutMsg = Message.obtain(mHandler, measurement);
            mHandler.sendMessageDelayed(measurementTimeoutMsg, ACCELEROMETER_DATA_TIMEOUT_MILLIS);
        }
    }

    @GuardedBy("mLock")
    private int stopOrientationMeasurementLocked() {
        if (DEBUG) {
            Slog.d(TAG, "stopOrientationMeasurementLocked: active=" + (mMeasurement != null));
        }
        int status = RESULT_UNKNOWN;
        if (mMeasurement != null) {
            cancelMeasurementLocked();
            mPreviousGravityVector = mCurrentGravityVector;
            mCurrentGravityVector = mRunningStats.getRunningAverage();
            if (mRunningStats.getSampleCount() == 0) {
                Slog.w(TAG, "No accelerometer data acquired for orientation measurement.");
            }
            if (DEBUG) {
                Slog.d(TAG, "mRunningStats = " + mRunningStats.toString());
                String currentGravityVectorString = (mCurrentGravityVector == null) ?
                        "null" : mCurrentGravityVector.toString();
                String previousGravityVectorString = (mPreviousGravityVector == null) ?
                        "null" : mPreviousGravityVector.toString();
                Slog.d(TAG, "mCurrentGravityVector = " + currentGravityVectorString);
                Slog.d(TAG, "mPreviousGravityVector = " + previousGravityVectorString);
            }
            status = getStationaryStatusLocked();
            final boolean canSuspend = mSuspendAfterFirstMeasurement
                    && mRunningStats.getSampleCount() >= mNumSufficientSamples
                    && hasValidGravityVectorLocked();
            mSuspendAfterFirstMeasurement = false;
            mRunningStats.reset();
            if (DEBUG) Slog.d(TAG, "getStationaryStatus() returned " + status);
            if (status != RESULT_UNKNOWN) {
                releaseWakeLockLocked();
                if (DEBUG) {
                    Slog.d(TAG, "Moved from STATE_ACTIVE to STATE_INACTIVE. status = " + status);
                }
                mState = STATE_INACTIVE;
            } else if (!canSuspend || !scheduleRestartAlarmLocked()) {
                /*
                 * Unknown due to insufficient measurements. Schedule another orientation
                 * measurement.
                 */
                if (DEBUG) Slog.d(TAG, "stopOrientationMeasurementLocked(): another measurement" +
                        " scheduled in " + ORIENTATION_MEASUREMENT_INTERVAL_MILLIS +
                        " milliseconds.");
                mSensorRestart = new SensorRestart(false);
                final Message msg = Message.obtain(mHandler, mSensorRestart);
                mHandler.sendMessageDelayed(msg, ORIENTATION_MEASUREMENT_INTERVAL_MILLIS);
            }
        }
        return status;
    }

    @GuardedBy("mLock")
    private boolean hasValidGravityVectorLocked() {
        final float magnitude = mCurrentGravityVector == null ? 0f : mCurrentGravityVector.norm();
        return magnitude > 0f && Float.isFinite(magnitude);
    }

    @GuardedBy("mLock")
    private boolean scheduleRestartAlarmLocked() {
        final long triggerElapsed = SystemClock.elapsedRealtime()
                + ORIENTATION_MEASUREMENT_INTERVAL_MILLIS;
        if (mAlarmManager == null
                || mCheckDeadlineElapsed - triggerElapsed < ACCELEROMETER_DATA_TIMEOUT_MILLIS) {
            return false;
        }
        final SensorRestart restart = new SensorRestart(true);
        try {
            mAlarmManager.setExact(AlarmManager.ELAPSED_REALTIME_WAKEUP, triggerElapsed, TAG,
                    restart, mHandler);
        } catch (RuntimeException e) {
            Slog.w(TAG, "Unable to schedule accelerometer restart: " + e);
            cancelRestartAlarmLocked(restart);
            return false;
        }
        mSensorRestart = restart;
        // Keep the watchdog queued for cleanup if the alarm never dispatches.
        mWakeLock.release();
        return true;
    }

    @GuardedBy("mLock")
    private void cancelRestartAlarmLocked(SensorRestart restart) {
        if (mAlarmManager != null) {
            try {
                mAlarmManager.cancel(restart);
            } catch (RuntimeException e) {
                Slog.w(TAG, "Unable to cancel accelerometer restart: " + e);
            }
        }
    }

    /*
     * Returns the current AnyMotion status.
     */
    @GuardedBy("mLock")
    private int getStationaryStatusLocked() {
        if ((mPreviousGravityVector == null) || (mCurrentGravityVector == null)) {
            return RESULT_UNKNOWN;
        }
        Vector3 previousGravityVectorNormalized = mPreviousGravityVector.normalized();
        Vector3 currentGravityVectorNormalized = mCurrentGravityVector.normalized();
        float angle = previousGravityVectorNormalized.angleBetween(currentGravityVectorNormalized);
        if (DEBUG) Slog.d(TAG, "getStationaryStatus: angle = " + angle
                + " energy = " + mRunningStats.getEnergy());
        if ((angle < mThresholdAngle) && (mRunningStats.getEnergy() < THRESHOLD_ENERGY)) {
            return RESULT_STATIONARY;
        } else if (Float.isNaN(angle)) {
          /**
           * Floating point rounding errors have caused the angle calcuation's dot product to 
           * exceed 1.0. In such case, we report RESULT_MOVED to prevent devices from rapidly
           * retrying this measurement.
           */
            return RESULT_MOVED;
        }
        long diffTime = mCurrentGravityVector.timeMillisSinceBoot -
                mPreviousGravityVector.timeMillisSinceBoot;
        if (diffTime > STALE_MEASUREMENT_TIMEOUT_MILLIS) {
            if (DEBUG) Slog.d(TAG, "getStationaryStatus: mPreviousGravityVector is too stale at " +
                    diffTime + " ms ago. Returning RESULT_UNKNOWN.");
            return RESULT_UNKNOWN;
        }
        return RESULT_MOVED;
    }

    private final class Measurement implements SensorEventListener, Runnable {
        @Override
        public void onSensorChanged(SensorEvent event) {
            int status = RESULT_UNKNOWN;
            synchronized (mLock) {
                if (mMeasurement != this) {
                    return;
                }
                Vector3 accelDatum = new Vector3(SystemClock.elapsedRealtime(), event.values[0],
                        event.values[1], event.values[2]);
                mRunningStats.accumulate(accelDatum);

                // If we have enough samples, stop accelerometer data acquisition.
                if (mRunningStats.getSampleCount() >= mNumSufficientSamples) {
                    status = stopOrientationMeasurementLocked();
                }
            }
            if (status != RESULT_UNKNOWN) {
                mCallback.onAnyMotionResult(status);
            }
        }

        @Override
        public void onAccuracyChanged(Sensor sensor, int accuracy) {
        }

        @Override
        public void run() {
            int status = RESULT_UNKNOWN;
            synchronized (mLock) {
                if (mMeasurement == this) {
                    if (DEBUG) Slog.i(TAG, "Measurement ran out of time after "
                            + ACCELEROMETER_DATA_TIMEOUT_MILLIS + " ms.");
                    status = stopOrientationMeasurementLocked();
                }
            }
            if (status != RESULT_UNKNOWN) {
                mCallback.onAnyMotionResult(status);
            }
        }
    }

    private final class SensorRestart implements Runnable, AlarmManager.OnAlarmListener {
        final boolean mUsesAlarm;

        SensorRestart(boolean usesAlarm) {
            mUsesAlarm = usesAlarm;
        }

        @Override
        public void onAlarm() {
            run();
        }

        @Override
        public void run() {
            synchronized (mLock) {
                if (mSensorRestart != this) {
                    return;
                }
                mSensorRestart = null;
                if (mUsesAlarm) {
                    final long remaining = mCheckDeadlineElapsed - SystemClock.elapsedRealtime();
                    if (remaining <= 0) {
                        stop();
                        return;
                    }
                    mWakeLock.acquire();
                    // Handler delays use uptime, which excludes time spent suspended.
                    scheduleWakeLockTimeoutLocked(remaining);
                }
                startOrientationMeasurementLocked();
            }
        }
    }

    private final class WakeLockTimeout implements Runnable {
        @Override
        public void run() {
            synchronized (mLock) {
                if (mWakeLockTimeout != this) {
                    return;
                }
                mWakeLockTimeout = null;
                stop();
            }
        }
    }

    /**
     * A timestamped three dimensional vector and some vector operations.
     */
    public static final class Vector3 {
        public long timeMillisSinceBoot;
        public float x;
        public float y;
        public float z;

        public Vector3(long timeMillisSinceBoot, float x, float y, float z) {
            this.timeMillisSinceBoot = timeMillisSinceBoot;
            this.x = x;
            this.y = y;
            this.z = z;
        }

        public float norm() {
            return (float) Math.sqrt(dotProduct(this));
        }

        public Vector3 normalized() {
            float mag = norm();
            return new Vector3(timeMillisSinceBoot, x / mag, y / mag, z / mag);
        }

        /**
         * Returns the angle between this 3D vector and another given 3D vector.
         * Assumes both have already been normalized.
         *
         * @param other The other Vector3 vector.
         * @return angle between this vector and the other given one.
         */
        public float angleBetween(Vector3 other) {
            Vector3 crossVector = cross(other);
            float degrees = Math.abs((float)Math.toDegrees(
                    Math.atan2(crossVector.norm(), dotProduct(other))));
            Slog.d(TAG, "angleBetween: this = " + this.toString() +
                ", other = " + other.toString() + ", degrees = " + degrees);
            return degrees;
        }

        public Vector3 cross(Vector3 v) {
            return new Vector3(
                v.timeMillisSinceBoot,
                y * v.z - z * v.y,
                z * v.x - x * v.z,
                x * v.y - y * v.x);
        }

        @Override
        public String toString() {
            String msg = "";
            msg += "timeMillisSinceBoot=" + timeMillisSinceBoot;
            msg += " | x=" + x;
            msg += ", y=" + y;
            msg += ", z=" + z;
            return msg;
        }

        public float dotProduct(Vector3 v) {
            return x * v.x + y * v.y + z * v.z;
        }

        public Vector3 times(float val) {
            return new Vector3(timeMillisSinceBoot, x * val, y * val, z * val);
        }

        public Vector3 plus(Vector3 v) {
            return new Vector3(v.timeMillisSinceBoot, x + v.x, y + v.y, z + v.z);
        }

        public Vector3 minus(Vector3 v) {
            return new Vector3(v.timeMillisSinceBoot, x - v.x, y - v.y, z - v.z);
        }
    }

    /**
     * Maintains running statistics on the signal revelant to AnyMotion detection, including:
     * <ul>
     *   <li>running average.
     *   <li>running sum-of-squared-errors as the energy of the signal derivative.
     * <ul>
     */
    private static class RunningSignalStats {
        Vector3 previousVector;
        Vector3 currentVector;
        Vector3 runningSum;
        float energy;
        int sampleCount;

        public RunningSignalStats() {
            reset();
        }

        public void reset() {
            previousVector = null;
            currentVector = null;
            runningSum = new Vector3(0, 0, 0, 0);
            energy = 0;
            sampleCount = 0;
        }

        /**
         * Apply a 3D vector v as the next element in the running SSE.
         */
        public void accumulate(Vector3 v) {
            if (v == null) {
                if (DEBUG) Slog.i(TAG, "Cannot accumulate a null vector.");
                return;
            }
            sampleCount++;
            runningSum = runningSum.plus(v);
            previousVector = currentVector;
            currentVector = v;
            if (previousVector != null) {
                Vector3 dv = currentVector.minus(previousVector);
                float incrementalEnergy = dv.x * dv.x + dv.y * dv.y + dv.z * dv.z;
                energy += incrementalEnergy;
                if (DEBUG) Slog.i(TAG, "Accumulated vector " + currentVector.toString() +
                        ", runningSum = " + runningSum.toString() +
                        ", incrementalEnergy = " + incrementalEnergy +
                        ", energy = " + energy);
            }
        }

        @Nullable
        public Vector3 getRunningAverage() {
            if (sampleCount > 0) {
                return runningSum.times(1.0f / sampleCount);
            }
            return null;
        }

        public float getEnergy() {
            return energy;
        }

        public int getSampleCount() {
            return sampleCount;
        }

        @Override
        public String toString() {
            String msg = "";
            String currentVectorString = (currentVector == null) ?
                "null" : currentVector.toString();
            String previousVectorString = (previousVector == null) ?
                "null" : previousVector.toString();
            msg += "previousVector = " + previousVectorString;
            msg += ", currentVector = " + currentVectorString;
            msg += ", sampleCount = " + sampleCount;
            msg += ", energy = " + energy;
            return msg;
        }
    }
}
