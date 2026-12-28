package com.android.server;

import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Message;
import android.os.PowerManager;
import android.os.SystemClock;

import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.PriorityQueue;

public final class Replay {
    private static final SensorEvent STATIONARY = new SensorEvent(0f, 0f, 9.8f);
    private static final SensorEvent ROTATED = new SensorEvent(0f, 9.8f, 0f);

    private final FakeHandler mHandler = new FakeHandler();
    private final FakeSensors mSensors = new FakeSensors();
    private final FakePower mPower = new FakePower();
    private final List<String> mResults = new ArrayList<>();
    private final AnyMotionDetector mDetector;

    private Replay(boolean hasSensor) {
        mSensors.hasSensor = hasSensor;
        mDetector = new AnyMotionDetector(mPower, mHandler, mSensors,
                result -> mResults.add(result + "@" + SystemClock.now), 0.5f);
        mHandler.detectorLock = detectorLock(mDetector);
    }

    public static void main(String[] args) {
        String snapshot = args[0];
        boolean candidate = "candidate".equals(snapshot);
        for (boolean rotated : new boolean[] {false, true}) {
            Replay replay = start(0);
            replay.deliverWindow(STATIONARY);
            replay.mHandler.advanceTo(7_520);
            replay.deliverWindow(rotated ? ROTATED : STATIONARY);
            replay.verifyWatchdogRemovals(1, candidate ? 0 : 1);
            replay.finish(snapshot, rotated ? "rotated" : "stationary", 2, 2, 126, 4, 1,
                    10_040, rotated ? "1@10040" : "0@10040");
        }

        Replay partial = start(0);
        partial.mHandler.advanceTo(1_000);
        partial.mSensors.deliver(STATIONARY);
        partial.mHandler.advanceTo(9_000);
        partial.mSensors.deliver(STATIONARY);
        partial.finish(snapshot, "partial_windows", 2, 2, 2, 4, 3, 11_000, "0@11000");
        partial.verifyWatchdogRemovals(1, candidate ? 0 : 1);

        Replay releasedBeforeResult = start(0);
        releasedBeforeResult.deliverWindow(STATIONARY);
        releasedBeforeResult.mHandler.advanceTo(7_520);
        releasedBeforeResult.mPower.wakeLock.release();
        releasedBeforeResult.deliverWindow(STATIONARY);
        releasedBeforeResult.verifyWatchdogRemovals(candidate ? 1 : 0, candidate ? 0 : 1);
        releasedBeforeResult.finish(snapshot, "wake_lock_released_before_result", 2, 2, 126,
                4, 1, 7_520, "0@10040");

        Replay staleWatchdog = start(0);
        staleWatchdog.mHandler.advanceTo(1_000);
        staleWatchdog.mPower.wakeLock.release();
        Runnable watchdog = staleWatchdog.mHandler.takeWatchdog();
        staleWatchdog.mDetector.stop();
        int removalsAtStop = staleWatchdog.mHandler.callbackRemovals;
        watchdog.run();
        if (staleWatchdog.mHandler.callbackRemovals - removalsAtStop != (candidate ? 0 : 2)) {
            throw new AssertionError("Unexpected watchdog cleanup after stop");
        }
        staleWatchdog.verifyWatchdogRemovals(candidate ? 1 : 0, 0);

        Replay restarted = start(0);
        restarted.mHandler.advanceTo(29_999);
        Runnable oldWatchdog = restarted.mHandler.takeWatchdog();
        restarted.mHandler.advanceTo(30_000);
        restarted.mDetector.stop();
        restarted.mDetector.checkForAnyMotion();
        if ((oldWatchdog != restarted.mHandler.watchdog) != candidate) {
            throw new AssertionError("Unexpected watchdog reuse after restart");
        }
        oldWatchdog.run();
        if (restarted.mPower.wakeLock.held != candidate
                || (restarted.mSensors.listener != null) != candidate) {
            throw new AssertionError("Unexpected effect of a dequeued watchdog after restart");
        }
        restarted.mHandler.advanceTo(59_999);
        if (restarted.mPower.wakeLock.held != candidate) {
            throw new AssertionError("Unexpected watchdog expiration before fresh deadline");
        }
        int restartRegistrations = candidate ? 8 : 5;
        restarted.finish(snapshot, "dequeued_watchdog_after_restart", restartRegistrations,
                restartRegistrations, 0, candidate ? 18 : 11, candidate ? 15 : 7,
                2, candidate ? 60_000 : 30_000, "");

        Replay noData = start(0);
        noData.finish(snapshot, "no_sensor_events", 4, 4, 0, 9, 8, 30_000, "");

        Replay stopped = start(0);
        stopped.deliverWindow(STATIONARY);
        stopped.mHandler.advanceTo(4_000);
        stopped.mDetector.stop();
        stopped.finish(snapshot, "stop_during_window_gap", 1, 1, 63, 3, 0, 4_000, "");

        Replay firstFailure = start(1);
        firstFailure.finish(snapshot, "initial_registration_failure", 1, 0, 0,
                candidate ? 1 : 2, candidate ? 0 : 2, candidate ? 0 : 30_000, "");

        Replay restartFailure = start(2);
        restartFailure.deliverWindow(STATIONARY);
        restartFailure.finish(snapshot, "second_registration_failure", 2, 1, 63,
                candidate ? 3 : 4, candidate ? 1 : 3, candidate ? 7_520 : 30_000, "");

        Replay recovery = start(1);
        recovery.mDetector.checkForAnyMotion();
        if (recovery.mSensors.listener != null) {
            recovery.deliverStationaryCheck();
        }
        recovery.mHandler.advanceTo(40_000);
        if (recovery.mResults.isEmpty()) {
            recovery.mDetector.checkForAnyMotion();
            recovery.deliverStationaryCheck();
        }
        recovery.finish(snapshot, "first_failure_then_new_request", 3, 2, 126,
                candidate ? 5 : 6, candidate ? 1 : 3, 2, candidate ? 10_040 : 40_040,
                candidate ? "0@10040" : "0@50040");

        SystemClock.now = 0;
        Replay missing = new Replay(false);
        missing.mDetector.checkForAnyMotion();
        missing.finish(snapshot, "missing_accelerometer", 0, 0, 0,
                candidate ? 0 : 1, candidate ? 0 : 1, candidate ? 0 : 1,
                candidate ? 0 : 30_000, "");
    }

    private static Replay start(int failOnAttempt) {
        SystemClock.now = 0;
        Replay replay = new Replay(true);
        replay.mSensors.failOnAttempt = failOnAttempt;
        replay.mDetector.checkForAnyMotion();
        // An overlapping request while sensing does not acquire another wake lock or listener.
        if (failOnAttempt == 0) {
            replay.mDetector.checkForAnyMotion();
        }
        return replay;
    }

    private static Object detectorLock(AnyMotionDetector detector) {
        try {
            Field field = AnyMotionDetector.class.getDeclaredField("mLock");
            field.setAccessible(true);
            return field.get(detector);
        } catch (ReflectiveOperationException exception) {
            throw new AssertionError(exception);
        }
    }

    private void verifyWatchdogRemovals(int locked, int unlocked) {
        if (mHandler.lockedWatchdogRemovals != locked
                || mHandler.unlockedWatchdogRemovals != unlocked) {
            throw new AssertionError("Watchdog removals with and without detector lock: "
                    + mHandler.lockedWatchdogRemovals + ", " + mHandler.unlockedWatchdogRemovals);
        }
    }

    private void deliverWindow(SensorEvent event) {
        for (int i = 0; i < 63; i++) {
            mHandler.advanceTo(SystemClock.now + 40);
            mSensors.deliver(event);
        }
    }

    private void deliverStationaryCheck() {
        deliverWindow(STATIONARY);
        mHandler.advanceTo(SystemClock.now + 5_000);
        deliverWindow(STATIONARY);
    }

    private void finish(String snapshot, String scenario, int attempts, int registrations,
            int sensorCallbacks, int handlerPosts, int handlerDeliveries, long wakeLockMs,
            String result) {
        finish(snapshot, scenario, attempts, registrations, sensorCallbacks, handlerPosts,
                handlerDeliveries, 1, wakeLockMs, result);
    }

    private void finish(String snapshot, String scenario, int attempts, int registrations,
            int sensorCallbacks, int handlerPosts, int handlerDeliveries, int lockAcquisitions,
            long wakeLockMs, String result) {
        mHandler.advanceTo(60_000);
        FakePower.FakeWakeLock wakeLock = mPower.wakeLock;
        if (mSensors.attempts != attempts || mSensors.registrations != registrations
                || mSensors.unregistrations != registrations || mSensors.listener != null
                || mSensors.deliveries != sensorCallbacks || mHandler.posts != handlerPosts
                || mHandler.deliveries != handlerDeliveries || !mHandler.pending.isEmpty()
                || wakeLock.held || wakeLock.acquisitions != lockAcquisitions
                || wakeLock.totalMs != wakeLockMs
                || !String.join("|", mResults).equals(result)) {
            throw new AssertionError(snapshot + ": " + scenario + " got " + metrics());
        }
        System.out.println(snapshot + "," + scenario + "," + metrics());
    }

    private String metrics() {
        return mSensors.attempts + "," + mSensors.registrations + "," + mSensors.deliveries
                + "," + mHandler.posts + "," + mHandler.deliveries + "," + mPower.wakeLock.totalMs
                + "," + String.join("|", mResults);
    }

    private static final class FakeHandler extends Handler {
        private record Task(long when, int sequence, Runnable callback) {}

        final PriorityQueue<Task> pending = new PriorityQueue<>(
                Comparator.comparingLong(Task::when).thenComparingInt(Task::sequence));
        Object detectorLock;
        Runnable watchdog;
        int posts;
        int deliveries;
        int callbackRemovals;
        int lockedWatchdogRemovals;
        int unlockedWatchdogRemovals;

        @Override
        public boolean sendMessageDelayed(Message message, long delay) {
            if (delay == 30_000) {
                watchdog = message.callback;
            }
            pending.add(new Task(SystemClock.now + delay, posts++, message.callback));
            return true;
        }

        @Override
        public void removeCallbacks(Runnable callback) {
            callbackRemovals++;
            if (callback == watchdog) {
                if (Thread.holdsLock(detectorLock)) {
                    lockedWatchdogRemovals++;
                } else {
                    unlockedWatchdogRemovals++;
                }
            }
            pending.removeIf(task -> task.callback() == callback);
        }

        Runnable takeWatchdog() {
            if (!pending.removeIf(task -> task.callback() == watchdog)) {
                throw new AssertionError("No pending watchdog to dispatch");
            }
            return watchdog;
        }

        void advanceTo(long when) {
            if (when < SystemClock.now) {
                throw new AssertionError("Clock moved backwards");
            }
            while (!pending.isEmpty() && pending.element().when() <= when) {
                Task task = pending.remove();
                SystemClock.now = task.when();
                deliveries++;
                task.callback().run();
            }
            SystemClock.now = when;
        }
    }

    private static final class FakeSensors extends SensorManager {
        final Sensor sensor = new Sensor();
        boolean hasSensor;
        SensorEventListener listener;
        int failOnAttempt;
        int attempts;
        int registrations;
        int unregistrations;
        int deliveries;

        @Override
        public Sensor getDefaultSensor(int type) {
            if (type != Sensor.TYPE_ACCELEROMETER) {
                throw new AssertionError("Unexpected sensor type " + type);
            }
            return hasSensor ? sensor : null;
        }

        @Override
        public boolean registerListener(SensorEventListener listener, Sensor sensor, int period) {
            if (this.listener != null || sensor != this.sensor || period != 40_000) {
                throw new AssertionError("Unexpected sensor registration");
            }
            if (++attempts == failOnAttempt) {
                return false;
            }
            this.listener = listener;
            registrations++;
            return true;
        }

        @Override
        public void unregisterListener(SensorEventListener listener) {
            if (this.listener != listener) {
                throw new AssertionError("Listener is not registered");
            }
            this.listener = null;
            unregistrations++;
        }

        void deliver(SensorEvent event) {
            if (listener == null) {
                throw new AssertionError("No listener for sensor event");
            }
            deliveries++;
            listener.onSensorChanged(event);
        }
    }

    private static final class FakePower extends PowerManager {
        final FakeWakeLock wakeLock = new FakeWakeLock();

        @Override
        public WakeLock newWakeLock(int type, String tag) {
            if (type != PARTIAL_WAKE_LOCK || !"AnyMotionDetector".equals(tag)) {
                throw new AssertionError("Unexpected wake lock " + tag);
            }
            return wakeLock;
        }

        private static final class FakeWakeLock extends WakeLock {
            boolean held;
            int acquisitions;
            long acquiredAt;
            long totalMs;

            @Override
            public void setReferenceCounted(boolean referenceCounted) {
                if (referenceCounted) {
                    throw new AssertionError("Unexpected reference counting");
                }
            }

            @Override
            public void acquire() {
                if (held) {
                    throw new AssertionError("Wake lock acquired again");
                }
                held = true;
                acquisitions++;
                acquiredAt = SystemClock.now;
            }

            @Override
            public void release() {
                if (!held) {
                    throw new AssertionError("Wake lock is not held");
                }
                held = false;
                totalMs += SystemClock.now - acquiredAt;
            }

            @Override
            public boolean isHeld() {
                return held;
            }
        }
    }
}
