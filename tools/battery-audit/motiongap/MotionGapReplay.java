package com.android.server;

import android.app.AlarmManager;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Message;
import android.os.PowerManager;
import android.os.SystemClock;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.PriorityQueue;
import java.util.Random;
import java.util.function.IntFunction;
import java.util.stream.Collectors;

public final class MotionGapReplay {
    private static final long RESTART = 7_520;
    private static final long RESULT = 10_040;
    private static final String STATIONARY = "0@10040";
    private static final IntFunction<SensorEvent> LEVEL = sample -> new SensorEvent(0f, 0f, 9.8f);

    private final FakePower mPower = new FakePower();
    private final FakeHandler mHandler = new FakeHandler();
    private final FakeAlarms mAlarms = new FakeAlarms();
    private final FakeSensors mSensors = new FakeSensors();
    private final List<String> mResults = new ArrayList<>();
    private final AnyMotionDetector mDetector;
    private final boolean mAllowSuspend;
    private long mSleepMs;
    private int mResumes;
    private boolean mSuspended;

    private MotionGapReplay(boolean alarmEnabled, boolean allowSuspend) {
        SystemClock.now = 0;
        SystemClock.uptime = 0;
        mAllowSuspend = allowSuspend;
        AnyMotionDetector.DeviceIdleCallback callback =
                result -> mResults.add(result + "@" + SystemClock.now);
        try {
            mDetector = alarmEnabled ? AnyMotionDetector.class.getDeclaredConstructor(PowerManager.class,
                    Handler.class, SensorManager.class, AnyMotionDetector.DeviceIdleCallback.class,
                    float.class, AlarmManager.class)
                    .newInstance(mPower, mHandler, mSensors, callback, 0.5f, mAlarms)
                    : new AnyMotionDetector(mPower, mHandler, mSensors, callback, 0.5f);
        } catch (ReflectiveOperationException exception) {
            throw new AssertionError("Production detector must accept its AlarmManager", exception);
        }
    }

    public static void main(String[] args) {
        String snapshot = args[0];
        boolean candidate = snapshot.equals("candidate");
        boolean oldRegistrationFailure = snapshot.equals("upstream");
        fullWindows(snapshot, candidate, true, "stationary", LEVEL, STATIONARY);
        fullWindows(snapshot, candidate, true, "rotated", angle(90), "1@10040");
        fullWindows(snapshot, candidate, true, "noisy", jitter(0.4f), "1@10040");
        fullWindows(snapshot, candidate, true, "angle_under_threshold", angle(0.499), STATIONARY);
        fullWindows(snapshot, candidate, true, "angle_over_threshold", angle(0.501), "1@10040");
        fullWindows(snapshot, candidate, true, "energy_under_threshold", jitter(0.14f), STATIONARY);
        fullWindows(snapshot, candidate, true, "energy_over_threshold", jitter(0.145f), "1@10040");
        fullWindows(snapshot, candidate, false, "already_awake", LEVEL, STATIONARY);

        MotionGapReplay stopped = start(candidate, true);
        stopped.deliverWindow(LEVEL);
        stopped.advanceTo(4_000);
        stopped.mDetector.stop();
        stopped.finish(snapshot, "stop_during_gap", "",
                candidate ? "0-2520" : "0-4000", "0", 63, 0, 0, candidate ? 1_480 : 0);
        require(stopped.mAlarms.cancellations == (candidate ? 1 : 0), "gap alarm cancellation");

        MotionGapReplay partial = start(candidate, true);
        partial.advanceTo(1_000);
        partial.mSensors.deliver(LEVEL.apply(0));
        partial.advanceTo(9_000);
        partial.mSensors.deliver(LEVEL.apply(0));
        partial.finish(snapshot, "partial_windows", "0@11000", "0-11000", "0|8000", 2, 0, 0, 0);
        require(partial.mAlarms.armAttempts == 0, "partial first window armed alarm");

        MotionGapReplay noData = start(candidate, true);
        noData.finish(snapshot, "no_data", "", "0-30000", "0|8000|16000|24000", 0, 0, 0, 0);
        require(noData.mAlarms.armAttempts == 0, "empty first window armed alarm");

        MotionGapReplay noSecondWindow = start(candidate, true);
        noSecondWindow.deliverWindow(LEVEL);
        noSecondWindow.finish(snapshot, "full_then_no_data", "",
                candidate ? "0-2520|7520-30000" : "0-30000",
                "0|7520|15520|23520", 63, candidate ? 1 : 0, candidate ? 1 : 0,
                candidate ? 5_000 : 0);

        MotionGapReplay invalidVector = start(candidate, true);
        invalidVector.deliverWindow(sample -> new SensorEvent(0f, 0f, 0f));
        invalidVector.advanceTo(RESTART);
        invalidVector.deliverWindow(LEVEL);
        invalidVector.finish(snapshot, "zero_first_vector", "1@10040", "0-10040", "0|7520",
                126, 0, 0, 0);
        require(invalidVector.mAlarms.armAttempts == 0, "zero first vector armed alarm");

        MotionGapReplay firstFailure = new MotionGapReplay(candidate, true);
        firstFailure.mSensors.failOnAttempt = 1;
        firstFailure.mDetector.checkForAnyMotion();
        firstFailure.finish(snapshot, "initial_registration_failure", "",
                oldRegistrationFailure ? "0-30000" : "0-0", "0", 0, 0, 0, 0);
        require(firstFailure.mAlarms.armAttempts == 0, "failed registration armed alarm");

        MotionGapReplay secondFailure = start(candidate, true);
        secondFailure.mSensors.failOnAttempt = 2;
        secondFailure.deliverWindow(LEVEL);
        secondFailure.finish(snapshot, "second_registration_failure", "",
                oldRegistrationFailure ? "0-30000" : candidate ? "0-2520|7520-7520" : "0-7520",
                "0|7520", 63, candidate ? 1 : 0, candidate ? 1 : 0, candidate ? 5_000 : 0);

        if (candidate) {
            alarmFailures(snapshot);
            staleAlarm(snapshot, false);
            staleAlarm(snapshot, true);
            staleSensorCallback(snapshot);
            MotionGapReplay ineligible = new MotionGapReplay(true, true);
            ineligible.checkEligibility(false);
            ineligible.deliverWindow(LEVEL);
            ineligible.advanceTo(RESTART);
            ineligible.deliverWindow(LEVEL);
            ineligible.finish(snapshot, "suspend_disallowed", STATIONARY,
                    "0-10040", "0|7520", 126, 0, 0, 0);
            require(ineligible.mAlarms.armAttempts == 0, "ineligible check armed an alarm");
        }
        sweep(candidate);
    }

    private void checkEligibility(boolean eligible) {
        try {
            AnyMotionDetector.class.getDeclaredMethod("checkForAnyMotion", boolean.class)
                    .invoke(mDetector, eligible);
        } catch (ReflectiveOperationException exception) {
            throw new AssertionError("Production detector must accept suspend eligibility", exception);
        }
    }

    private static void alarmFailures(String snapshot) {
        MotionGapReplay failed = start(true, true);
        // Best-effort cancellation covers an alarm that enqueued before reporting an error.
        failed.mAlarms.failAfterArm = true;
        failed.deliverWindow(LEVEL);
        failed.advanceTo(RESTART);
        failed.deliverWindow(LEVEL);
        failed.finish(snapshot, "alarm_arm_failure", STATIONARY, "0-10040", "0|7520", 126, 0, 0, 0);
        require(failed.mAlarms.armAttempts == 1 && failed.mAlarms.cancellations == 1,
                "failed alarm arm did not cancel enqueued listener");

        MotionGapReplay delayed = start(true, true);
        delayed.deliverWindow(LEVEL);
        delayed.mAlarms.delayTo(7_600);
        delayed.advanceTo(7_600);
        delayed.deliverWindow(LEVEL);
        delayed.finish(snapshot, "alarm_delayed_80ms", "0@10120", "0-2520|7600-10120",
                "0|7600", 126, 1, 1, 5_080);
        require(join(delayed.mSensors.intervals).equals("0-2520|7600-10120"),
                "short alarm delay changed window duration");

        MotionGapReplay late = start(true, true);
        late.deliverWindow(LEVEL);
        late.mAlarms.delayTo(28_000);
        late.finish(snapshot, "late_alarm", "", "0-2520|28000-30000", "0|28000", 63, 1, 1, 25_480);

        MotionGapReplay expired = start(true, true);
        expired.deliverWindow(LEVEL);
        expired.mAlarms.delayTo(31_000);
        expired.finish(snapshot, "expired_alarm", "", "0-2520", "0", 63, 1, 1, 28_480);

        MotionGapReplay missed = start(true, false);
        missed.deliverWindow(LEVEL);
        // No alarm callback arrives while the device is awake for other work.
        missed.mAlarms.delayTo(45_000);
        missed.finish(snapshot, "missed_alarm_while_awake", "", "0-2520", "0", 63, 0, 0, 0);
        require(missed.mAlarms.cancellations == 1, "watchdog did not cancel undelivered alarm");
    }

    private static void staleAlarm(String snapshot, boolean dequeued) {
        MotionGapReplay replay = start(true, false);
        replay.deliverWindow(LEVEL);
        AlarmManager.OnAlarmListener oldAlarm = replay.mAlarms.onlyAlarm().listener();
        if (dequeued) {
            replay.mAlarms.holdCallback = true;
            replay.advanceTo(RESTART);
            require(replay.mAlarms.deferred == oldAlarm, "expected dequeued callback");
        } else {
            replay.advanceTo(4_000);
        }
        replay.mDetector.stop();
        long newStart = SystemClock.now;
        replay.mDetector.checkForAnyMotion();
        replay.deliverWindow(LEVEL);
        // Deliver the old callback while the new alarm is pending.
        oldAlarm.onAlarm();
        require(!replay.mPower.wakeLock.held && replay.mSensors.listener == null,
                "stale alarm started a measurement");
        replay.advanceTo(newStart + RESTART);
        replay.deliverWindow(LEVEL);
        String held = "0-2520|" + newStart + "-" + (newStart + 2_520) + "|"
                + (newStart + RESTART) + "-" + (newStart + RESULT);
        String scenario = dequeued ? "dequeued_alarm_after_restart" : "canceled_alarm_after_restart";
        replay.finish(snapshot, scenario,
                "0@" + (newStart + RESULT), held, "0|" + newStart + "|" + (newStart + RESTART),
                189, dequeued ? 2 : 1, 0, 0);
    }

    private static void staleSensorCallback(String snapshot) {
        MotionGapReplay replay = start(true, true);
        replay.advanceTo(40);
        replay.mSensors.deliver(LEVEL.apply(0));
        SensorEventListener oldListener = replay.mSensors.listener;
        replay.mDetector.stop();
        replay.mDetector.checkForAnyMotion();
        require(oldListener != replay.mSensors.listener, "new check reused the sensor listener");
        for (int i = 0; i < 63; i++) {
            oldListener.onSensorChanged(angle(90).apply(i));
        }
        require(replay.mSensors.listener != null && replay.mAlarms.pending.isEmpty(),
                "stale sensor event affected the new measurement");
        replay.deliverWindow(LEVEL);
        replay.advanceTo(40 + RESTART);
        replay.deliverWindow(LEVEL);
        replay.finish(snapshot, "stale_sensor_after_restart", "0@10080",
                "0-40|40-2560|7560-10080", "0|40|7560", 127, 1, 1, 5_000);
    }

    private static void fullWindows(String snapshot, boolean alarmEnabled, boolean allowSuspend,
            String scenario, IntFunction<SensorEvent> secondWindow, String result) {
        MotionGapReplay replay = start(alarmEnabled, allowSuspend);
        replay.deliverWindow(LEVEL);
        replay.mDetector.checkForAnyMotion();  // An overlapping request cannot end the gap.
        replay.advanceTo(RESTART - 1);
        require(replay.mSensors.listener == null, scenario + ": early restart");
        replay.advanceTo(RESTART);
        replay.deliverWindow(secondWindow);
        String held = alarmEnabled ? "0-2520|7520-10040" : "0-10040";
        int resumes = alarmEnabled && allowSuspend ? 1 : 0;
        replay.finish(snapshot, scenario, result, held, "0|7520", 126, alarmEnabled ? 1 : 0,
                resumes, resumes * 5_000);
        require(join(replay.mSensors.intervals).equals("0-2520|7520-10040"),
                scenario + ": changed sensing windows");
        require(join(replay.mAlarms.deliveryTimes).equals(alarmEnabled ? "7520" : ""),
                scenario + ": changed elapsed alarm delivery");
        require(SystemClock.uptime == 60_000 - resumes * 5_000, scenario + ": uptime mismatch");
    }

    private static void sweep(boolean candidate) {
        System.out.println("input,registration_attempt_ms,registered_intervals,sample_elapsed_ms,result");
        Random random = new Random(0x4d4f54494f4eL);
        for (int i = 0; i < 256; i++) {
            MotionGapReplay replay = start(candidate, i % 2 == 0);
            // Sample both sides of the angle and energy boundaries, plus larger motion.
            double tilt = i % 3 == 0 ? random.nextDouble() * 150 : random.nextDouble() * 0.7;
            float amplitude = random.nextFloat() * 0.22f;
            float[] noise = new float[63];
            for (int sample = 0; sample < noise.length; sample++) {
                noise[sample] = (random.nextFloat() * 2 - 1) * amplitude;
            }
            replay.deliverWindow(LEVEL);
            replay.advanceTo(RESTART);
            SensorEvent tilted = angle(tilt).apply(0);
            replay.deliverWindow(sample ->
                    new SensorEvent(tilted.values[0] + noise[sample], 0f, tilted.values[2]));
            replay.advanceTo(60_000);
            replay.requireQuiet("sweep " + i);
            require(replay.mResults.size() == 1, "sweep result " + i);
            System.out.println(String.join(",", Integer.toString(i), join(replay.mSensors.attempts),
                    join(replay.mSensors.intervals), join(replay.mSensors.samples),
                    join(replay.mResults)));
        }
    }

    private static MotionGapReplay start(boolean alarmEnabled, boolean allowSuspend) {
        MotionGapReplay replay = new MotionGapReplay(alarmEnabled, allowSuspend);
        if (alarmEnabled) {
            replay.checkEligibility(true);
        } else {
            replay.mDetector.checkForAnyMotion();
        }
        return replay;
    }

    private static IntFunction<SensorEvent> angle(double degrees) {
        float x = (float) (Math.sin(Math.toRadians(degrees)) * 9.8);
        float z = (float) (Math.cos(Math.toRadians(degrees)) * 9.8);
        return sample -> new SensorEvent(x, 0f, z);
    }

    private static IntFunction<SensorEvent> jitter(float amplitude) {
        return sample -> new SensorEvent(sample % 2 == 0 ? amplitude : -amplitude, 0f, 9.8f);
    }

    private void deliverWindow(IntFunction<SensorEvent> sensorInput) {
        for (int sample = 0; sample < 63; sample++) {
            advanceTo(SystemClock.now + 40);
            mSensors.deliver(sensorInput.apply(sample));
        }
    }

    private void finish(String snapshot, String scenario, String result, String held, String attempts,
            int samples, int alarmDeliveries, int resumes, long sleepMs) {
        advanceTo(60_000);
        requireQuiet(scenario);
        String metrics = String.join(",", snapshot, scenario, join(mSensors.attempts),
                join(mSensors.intervals), Integer.toString(mSensors.samples.size()),
                Integer.toString(mHandler.posts), Integer.toString(mHandler.deliveries),
                Integer.toString(mAlarms.armAttempts), Integer.toString(mAlarms.arms),
                Integer.toString(mAlarms.cancellations), Integer.toString(mAlarms.deliveryTimes.size()),
                join(mAlarms.deliveryTimes), Integer.toString(mResumes), Long.toString(mSleepMs),
                Long.toString(mPower.wakeLock.totalMs), join(mPower.wakeLock.intervals),
                join(mResults));
        require(join(mResults).equals(result) && join(mPower.wakeLock.intervals).equals(held)
                && join(mSensors.attempts).equals(attempts) && mSensors.samples.size() == samples
                && mAlarms.deliveryTimes.size() == alarmDeliveries && mResumes == resumes
                && mSleepMs == sleepMs, metrics);
        System.out.println(metrics);
    }

    private void requireQuiet(String scenario) {
        require(!mPower.wakeLock.held && mSensors.listener == null && mAlarms.pending.isEmpty()
                && mHandler.pending.isEmpty(), scenario + ": resources pending after completion");
    }

    private void advanceTo(long target) {
        require(target >= SystemClock.now, "elapsed time cannot go backwards");
        while (true) {
            long alarmAt = mAlarms.pending.isEmpty() ? Long.MAX_VALUE : mAlarms.pending.peek().when();
            boolean canSleep = mAllowSuspend && !mPower.wakeLock.held && alarmAt < Long.MAX_VALUE;
            long handlerAt = Long.MAX_VALUE;
            if (!canSleep && !mHandler.pending.isEmpty()) {
                handlerAt = SystemClock.now + Math.max(0,
                        mHandler.pending.peek().when() - SystemClock.uptime);
            }
            long when = Math.min(target, Math.min(alarmAt, handlerAt));
            long elapsed = when - SystemClock.now;
            SystemClock.now = when;
            if (canSleep) {
                mSleepMs += elapsed;
                mSuspended |= elapsed > 0;
            } else {
                SystemClock.uptime += elapsed;
                mSuspended = false;
            }
            if (when == alarmAt) {
                if (mSuspended) {
                    mResumes++;
                    mSuspended = false;
                }
                mAlarms.deliver();
            } else if (when == handlerAt) {
                mHandler.deliveries++;
                mHandler.pending.remove().callback().run();
            } else {
                // A stop during a gap represents other work resuming the CPU.
                return;
            }
        }
    }

    private static String join(List<?> values) {
        return values.stream().map(Object::toString).collect(Collectors.joining("|"));
    }

    private static void require(boolean valid, String message) {
        if (!valid) {
            throw new AssertionError(message);
        }
    }

    private static final class FakeHandler extends Handler {
        private record Task(long when, int sequence, Runnable callback) {}

        final PriorityQueue<Task> pending = new PriorityQueue<>(
                Comparator.comparingLong(Task::when).thenComparingInt(Task::sequence));
        int posts;
        int deliveries;

        @Override
        public boolean sendMessageDelayed(Message message, long delay) {
            pending.add(new Task(SystemClock.uptime + delay, posts++, message.callback));
            return true;
        }

        @Override
        public void removeCallbacks(Runnable callback) {
            pending.removeIf(task -> task.callback() == callback);
        }
    }

    private final class FakeAlarms extends AlarmManager {
        private record Alarm(long when, OnAlarmListener listener) {}

        final PriorityQueue<Alarm> pending = new PriorityQueue<>(Comparator.comparingLong(Alarm::when));
        final List<Long> deliveryTimes = new ArrayList<>();
        int armAttempts;
        int arms;
        int cancellations;
        boolean failAfterArm;
        boolean holdCallback;
        OnAlarmListener deferred;

        @Override
        public void setExact(int type, long when, String tag, OnAlarmListener listener, Handler handler) {
            require(type == ELAPSED_REALTIME_WAKEUP && when == SystemClock.now + 5_000
                    && !tag.isEmpty() && handler == mHandler && pending.isEmpty()
                    && mPower.wakeLock.held && mSensors.listener == null, "unexpected alarm arm");
            armAttempts++;
            pending.add(new Alarm(when, listener));
            if (failAfterArm) {
                throw new IllegalStateException("Injected AlarmManager failure after enqueue");
            }
            arms++;
        }

        @Override
        public void cancel(OnAlarmListener listener) {
            if (pending.removeIf(alarm -> alarm.listener() == listener)) {
                cancellations++;
            }
        }

        Alarm onlyAlarm() {
            require(pending.size() == 1, "expected one pending alarm");
            return pending.element();
        }

        void delayTo(long when) {
            Alarm alarm = onlyAlarm();
            pending.remove(alarm);
            pending.add(new Alarm(when, alarm.listener()));
        }

        void deliver() {
            Alarm alarm = pending.remove();
            deliveryTimes.add(SystemClock.now);
            if (holdCallback) {
                deferred = alarm.listener();
                holdCallback = false;
            } else {
                alarm.listener().onAlarm();
            }
        }
    }

    private final class FakeSensors extends SensorManager {
        final Sensor sensor = new Sensor();
        final List<Long> attempts = new ArrayList<>();
        final List<String> intervals = new ArrayList<>();
        final List<Long> samples = new ArrayList<>();
        SensorEventListener listener;
        long registeredAt;
        int failOnAttempt;

        @Override
        public Sensor getDefaultSensor(int type) {
            require(type == Sensor.TYPE_ACCELEROMETER, "unexpected sensor type");
            return sensor;
        }

        @Override
        public boolean registerListener(SensorEventListener listener, Sensor sensor, int period) {
            require(this.listener == null && sensor == this.sensor && period == 40_000
                    && mPower.wakeLock.held, "unexpected sensor registration");
            attempts.add(SystemClock.now);
            if (attempts.size() == failOnAttempt) {
                return false;
            }
            this.listener = listener;
            registeredAt = SystemClock.now;
            return true;
        }

        @Override
        public void unregisterListener(SensorEventListener listener) {
            require(this.listener == listener && mPower.wakeLock.held, "unexpected unregistration");
            this.listener = null;
            intervals.add(registeredAt + "-" + SystemClock.now);
        }

        void deliver(SensorEvent sample) {
            require(listener != null && mPower.wakeLock.held, "sample without wake lock or listener");
            samples.add(SystemClock.now);
            listener.onSensorChanged(sample);
        }
    }

    private static final class FakePower extends PowerManager {
        final FakeWakeLock wakeLock = new FakeWakeLock();

        @Override
        public WakeLock newWakeLock(int type, String tag) {
            require(type == PARTIAL_WAKE_LOCK && tag.equals("AnyMotionDetector"), "unexpected lock");
            return wakeLock;
        }

        private static final class FakeWakeLock extends WakeLock {
            final List<String> intervals = new ArrayList<>();
            boolean held;
            long acquiredAt;
            long totalMs;

            @Override
            public void setReferenceCounted(boolean referenceCounted) {
                require(!referenceCounted, "unexpected reference counting");
            }

            @Override
            public void acquire() {
                require(!held, "already held");
                acquiredAt = SystemClock.now;
                held = true;
            }

            @Override
            public void release() {
                require(held, "already released");
                intervals.add(acquiredAt + "-" + SystemClock.now);
                totalMs += SystemClock.now - acquiredAt;
                held = false;
            }

            @Override
            public boolean isHeld() {
                return held;
            }
        }
    }
}
