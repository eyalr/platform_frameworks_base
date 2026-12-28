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

package com.android.server;

import static com.android.dx.mockito.inline.extended.ExtendedMockito.mock;
import static com.android.dx.mockito.inline.extended.ExtendedMockito.when;

import static org.junit.Assert.assertNotSame;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.clearInvocations;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import android.hardware.Sensor;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Message;
import android.os.PowerManager;

import androidx.test.runner.AndroidJUnit4;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.mockito.ArgumentCaptor;

@RunWith(AndroidJUnit4.class)
public class AnyMotionDetectorTest {
    private static final long DATA_TIMEOUT_MILLIS = 3_000;
    private static final long MEASUREMENT_INTERVAL_MILLIS = 5_000;
    private static final long WAKE_LOCK_TIMEOUT_MILLIS = 30_000;

    private final SensorManager mSensors = mock(SensorManager.class);
    private final Sensor mAccelerometer = mock(Sensor.class);
    private final Handler mHandler = mock(Handler.class);
    private final PowerManager mPower = mock(PowerManager.class);
    private final PowerManager.WakeLock mWakeLock = mock(PowerManager.WakeLock.class);
    private final AnyMotionDetector.DeviceIdleCallback mCallback =
            mock(AnyMotionDetector.DeviceIdleCallback.class);
    private AnyMotionDetector mDetector;

    @Before
    public void setUp() {
        when(mPower.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AnyMotionDetector"))
                .thenReturn(mWakeLock);
        when(mWakeLock.isHeld()).thenReturn(true);
        when(mSensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)).thenReturn(mAccelerometer);
        mDetector = new AnyMotionDetector(mPower, mHandler, mSensors, mCallback, 0.5f);
    }

    @Test
    public void failedFirstRegistrationReleasesWakeLockWithoutMeasurementTimeout() {
        when(mSensors.registerListener(any(), eq(mAccelerometer), anyInt())).thenReturn(false);

        mDetector.checkForAnyMotion();

        verify(mWakeLock).acquire();
        verify(mWakeLock).release();
        verify(mHandler, never()).sendMessageDelayed(any(), eq(DATA_TIMEOUT_MILLIS));
        verify(mCallback, never()).onAnyMotionResult(anyInt());
    }

    @Test
    public void failedSecondRegistrationReleasesWakeLockWithoutMeasurementTimeout() {
        when(mSensors.registerListener(any(), eq(mAccelerometer), anyInt()))
                .thenReturn(true, false);
        mDetector.checkForAnyMotion();
        // The sensor registered successfully but has delivered no events, so retry normally.
        runMessage(DATA_TIMEOUT_MILLIS);
        verify(mWakeLock, never()).release();

        runMessage(MEASUREMENT_INTERVAL_MILLIS);

        verify(mWakeLock).release();
        verify(mSensors, times(2)).registerListener(any(), eq(mAccelerometer), anyInt());
        verify(mHandler).sendMessageDelayed(any(), eq(DATA_TIMEOUT_MILLIS));
        verify(mCallback, never()).onAnyMotionResult(anyInt());
    }

    @Test
    public void canStartNewMeasurementImmediatelyAfterRegistrationFailure() {
        when(mSensors.registerListener(any(), eq(mAccelerometer), anyInt()))
                .thenReturn(false, true);

        mDetector.checkForAnyMotion();
        mDetector.checkForAnyMotion();

        verify(mWakeLock, times(2)).acquire();
        verify(mWakeLock).release();
        verify(mSensors, times(2)).registerListener(any(), eq(mAccelerometer), anyInt());
        verify(mHandler).sendMessageDelayed(any(), eq(DATA_TIMEOUT_MILLIS));
    }

    @Test
    public void missingAccelerometerDoesNotAcquireWakeLock() {
        when(mSensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)).thenReturn(null);
        AnyMotionDetector detector = new AnyMotionDetector(mPower, mHandler, mSensors, mCallback,
                0.5f);

        detector.checkForAnyMotion();

        verify(mWakeLock, never()).acquire();
        verify(mHandler, never()).sendMessageDelayed(any(), anyLong());
        verify(mCallback, never()).onAnyMotionResult(anyInt());
    }

    @Test
    public void stopRetiresWatchdogAfterWakeLockAlreadyReleased() {
        when(mSensors.registerListener(any(), eq(mAccelerometer), anyInt())).thenReturn(true);
        mDetector.checkForAnyMotion();
        final Runnable watchdog = captureMessage(WAKE_LOCK_TIMEOUT_MILLIS).getCallback();
        when(mWakeLock.isHeld()).thenReturn(false);

        mDetector.stop();

        verify(mHandler).removeCallbacks(watchdog);
        verify(mWakeLock, never()).release();

        clearInvocations(mHandler);
        // Model a watchdog already dequeued when stop() canceled it.
        watchdog.run();
        verify(mHandler, never()).removeCallbacks(any());
    }

    @Test
    public void staleWatchdogDoesNotStopCheckStartedAfterStop() {
        when(mSensors.registerListener(any(), eq(mAccelerometer), anyInt())).thenReturn(true);
        mDetector.checkForAnyMotion();
        mDetector.stop();
        mDetector.checkForAnyMotion();
        final ArgumentCaptor<Message> captor = ArgumentCaptor.forClass(Message.class);
        verify(mHandler, times(2)).sendMessageDelayed(captor.capture(),
                eq(WAKE_LOCK_TIMEOUT_MILLIS));
        final Runnable oldWatchdog = captor.getAllValues().get(0).getCallback();
        final Runnable newWatchdog = captor.getAllValues().get(1).getCallback();
        assertNotSame(oldWatchdog, newWatchdog);

        // The old watchdog had already left the handler queue when the first check stopped.
        oldWatchdog.run();
        verify(mSensors).unregisterListener(any(SensorEventListener.class));
        verify(mWakeLock).release();

        newWatchdog.run();
        verify(mSensors, times(2)).unregisterListener(any(SensorEventListener.class));
        verify(mWakeLock, times(2)).release();
    }

    private void runMessage(long delay) {
        captureMessage(delay).getCallback().run();
    }

    private Message captureMessage(long delay) {
        final ArgumentCaptor<Message> captor = ArgumentCaptor.forClass(Message.class);
        verify(mHandler).sendMessageDelayed(captor.capture(), eq(delay));
        return captor.getValue();
    }
}
