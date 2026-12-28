import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

public final class Replay {
    private static final int TYPE_FINGERPRINT = 2;
    private static final int REASON_SENSOR_QUICK_PICKUP = 12;
    private static final int REASON_SENSOR_UDFPS_LONG_PRESS = 10;

    public static void main(String[] args) {
        String label = args[0];
        boolean patched = label.equals("candidate");
        Sensor primary = new Sensor("primary");
        Sensor closed = new Sensor("closed");

        for (int reason : new int[] {REASON_SENSOR_QUICK_PICKUP, REASON_SENSOR_UDFPS_LONG_PRESS}) {
            String name = reason == REASON_SENSOR_QUICK_PICKUP ? "quick-pickup" : "udfps-long-press";
            Replay replay = new Replay();
            TriggerSensor trigger = replay.sensor(new Sensor[] {primary}, reason);
            replay.enroll(true);
            trigger.setListening(true);
            replay.enroll(false);
            check(patched ? null : primary, replay.mSensorManager.active.get(trigger),
                    "Disable active hardware");
            replay.destroy();
            result(label, name + "-disable-destroy", replay, 1, patched ? 1 : 0,
                    0, patched ? 0 : 1);

            replay = new Replay();
            trigger = replay.sensor(new Sensor[] {primary}, reason);
            replay.enroll(true);
            trigger.setListening(true);
            replay.enroll(false);
            replay.mSensorManager.fire(trigger);
            replay.drain();
            result(label, name + "-event-after-disable", replay, 1, patched ? 1 : 0,
                    patched ? 0 : 1, 0);

            replay = new Replay();
            trigger = replay.sensor(new Sensor[] {primary}, reason);
            replay.enroll(true);
            trigger.setListening(true);
            replay.enroll(false);
            replay.enroll(true);
            check(primary, replay.mSensorManager.active.get(trigger), "Reenrollment rearms sensor");
            result(label, name + "-reenroll", replay, patched ? 2 : 1, patched ? 1 : 0, 0, 1);
        }

        Replay replay = new Replay();
        TriggerSensor trigger = replay.sensor(new Sensor[] {primary, closed},
                REASON_SENSOR_QUICK_PICKUP);
        replay.enroll(true);
        trigger.setListening(true);
        trigger.setPosture(1);
        check(closed, replay.mSensorManager.active.get(trigger), "Posture changes wake sensor");
        replay.enroll(false);
        check(patched ? null : closed, replay.mSensorManager.active.get(trigger),
                "Disable current posture sensor");
        replay.enroll(true);
        check(closed, replay.mSensorManager.active.get(trigger), "Restore current posture sensor");
        result(label, "posture-change-disable-reenroll", replay, patched ? 3 : 2,
                patched ? 2 : 1, 0, 1);

        replay = new Replay();
        trigger = replay.sensor(new Sensor[] {primary}, REASON_SENSOR_QUICK_PICKUP);
        replay.enroll(true);
        replay.mSensorManager.failNextArm = true;
        trigger.setListening(true);
        replay.enroll(false);
        check(0, replay.mSensorManager.cancellations, "No cancellation for failed request");
        replay.enroll(true);
        result(label, "failed-arm-recovery", replay, 2, 0, 0, 1);

        replay = new Replay();
        trigger = replay.sensor(new Sensor[] {primary}, REASON_SENSOR_UDFPS_LONG_PRESS);
        replay.enroll(true);
        trigger.setListening(true);
        replay.mSensorManager.fire(trigger);
        replay.enroll(false);
        replay.enroll(true);
        replay.drain();
        check(patched, trigger.mRegistered, "Queued pulse leaves subsequent hardware arm intact");
        replay.destroy();
        result(label, "queued-gesture-reenroll-destroy", replay, patched ? 2 : 1,
                patched ? 2 : 0, 1, 0);

        replay = new Replay();
        trigger = replay.sensor(new Sensor[] {primary}, REASON_SENSOR_QUICK_PICKUP);
        replay.enroll(true);
        trigger.setListening(true);
        replay.mSensorManager.fire(trigger);
        replay.enroll(false);
        replay.drain();
        result(label, "queued-gesture-disabled-at-dispatch", replay, 1, patched ? 1 : 0, 1, 0);

        replay = new Replay();
        trigger = replay.sensor(new Sensor[] {primary}, REASON_SENSOR_QUICK_PICKUP);
        replay.enroll(true);
        trigger.setListening(true);
        replay.mSensorManager.fire(trigger);
        replay.drain();
        result(label, "enabled-quick-pickup-rearms", replay, 2, 0, 1, 1);

        replay = new Replay();
        trigger = replay.sensor(new Sensor[] {primary}, REASON_SENSOR_UDFPS_LONG_PRESS);
        replay.enroll(true);
        trigger.setListening(true);
        replay.mSensorManager.fire(trigger);
        replay.drain();
        result(label, "enabled-long-press-awaits-transition", replay, 1, 0, 1, 0);
    }

    private static void result(String label, String name, Replay replay, int arms, int cancels,
            int pulses, int active) {
        check(arms, replay.mSensorManager.requests, name + " requests");
        check(cancels, replay.mSensorManager.cancellations, name + " cancellations");
        check(pulses, replay.pulses.size(), name + " gesture pulses");
        check(active, replay.mSensorManager.active.size(), name + " active registrations");
        System.out.printf("%s,%s,%d,%d,%d,%d%n", label, name, arms, cancels, pulses, active);
    }

    private static void check(Object expected, Object actual, String detail) {
        if (!Objects.equals(expected, actual)) {
            throw new AssertionError(detail + ": expected " + expected + ", got " + actual);
        }
    }

    private final SensorManager mSensorManager = new SensorManager();
    private final List<Integer> pulses = new ArrayList<>();
    private final SensorCallback mSensorCallback = (reason, x, y, data) -> pulses.add(reason);
    private final Handler mHandler = new Handler();
    private final DozeLog mDozeLog = new DozeLog();
    private final WakeLock mWakeLock = new WakeLock();
    private final Destroyable mProximitySensor = new Destroyable();
    private final AuthController mAuthController = new AuthController();
    private final DevicePostureController mDevicePostureController = new DevicePostureController();
    private final Object mDevicePostureCallback = new Object();
    private final AmbientDisplayConfiguration mConfig = new AmbientDisplayConfiguration();
    private final SelectedUserInteractor mSelectedUserInteractor = new SelectedUserInteractor();
    private final SecureSettings mSecureSettings = new SecureSettings();
    private final ContentObserver mSettingsObserver = new ContentObserver();
    private TriggerSensor[] mTriggerSensors;
    private int mDevicePosture;
    private boolean mUdfpsEnrolled;
    private boolean mOpticalUdfpsEnrolled;
    private boolean mScreenOffUdfpsEnabled;

    private TriggerSensor sensor(Sensor[] sensors, int reason) {
        boolean quick = reason == REASON_SENSOR_QUICK_PICKUP;
        TriggerSensor trigger = new TriggerSensor(sensors, "", true, false, reason,
                !quick, !quick, false, false, quick, 0, false);
        mTriggerSensors = new TriggerSensor[] {trigger};
        return trigger;
    }

    private void enroll(boolean enrolled) {
        mAuthController.enrolled = enrolled;
        mAuthControllerCallback.onEnrollmentsChanged(TYPE_FINGERPRINT);
    }

    private void drain() {
        while (!mHandler.queue.isEmpty()) {
            mHandler.queue.remove().run();
        }
    }

    // INSERT_PRODUCTION

    private static final class SensorManager {
        final Map<TriggerEventListener, Sensor> active = new IdentityHashMap<>();
        int requests;
        int cancellations;
        boolean failNextArm;

        boolean requestTriggerSensor(TriggerEventListener listener, Sensor sensor) {
            requests++;
            if (failNextArm) {
                failNextArm = false;
                return false;
            }
            active.put(listener, sensor);
            return true;
        }

        boolean cancelTriggerSensor(TriggerEventListener listener, Sensor sensor) {
            cancellations++;
            return active.remove(listener, sensor);
        }

        void fire(TriggerEventListener listener) {
            Sensor sensor = active.remove(listener);
            if (sensor != null) {
                listener.onTrigger(new TriggerEvent(sensor));
            }
        }
    }

    private record Sensor(String name) {
        static final int TYPE_PICK_UP_GESTURE = 25;
        String getName() { return name; }
        int getType() { return TYPE_PICK_UP_GESTURE; }
    }

    private abstract static class TriggerEventListener {
        public abstract void onTrigger(TriggerEvent event);
    }

    private static final class TriggerEvent {
        final long timestamp = 123;
        final float[] values = {1, 2};
        final Sensor sensor;

        TriggerEvent(Sensor sensor) { this.sensor = sensor; }
    }

    private interface SensorCallback {
        void onSensorPulse(int reason, float x, float y, float[] values);
    }

    private static final class AuthController {
        boolean enrolled;
        boolean isUdfpsEnrolled(int user) { return enrolled; }
        boolean isOpticalUdfpsEnrolled(int user) { return enrolled; }
        void removeCallback(Callback callback) {}
        interface Callback {
            void onAllAuthenticatorsRegistered(int modality);
            void onEnrollmentsChanged(int modality);
        }
    }

    private static final class DevicePostureController {
        static final int DEVICE_POSTURE_UNKNOWN = 0;
        static String devicePostureToString(int posture) { return String.valueOf(posture); }
        void removeCallback(Object callback) {}
        @interface DevicePostureInt {}
    }

    private static final class Handler {
        final ArrayDeque<Runnable> queue = new ArrayDeque<>();
        void post(Runnable work) { queue.add(work); }
    }

    private static final class WakeLock {
        Runnable wrap(Runnable work) { return work; }
    }

    private static final class DozeLog {
        void traceSensor(int reason) {}
        void traceSensorUnregisterAttempt(String sensor, boolean success, String... cause) {}
        void traceSensorRegisterAttempt(String sensor, boolean success) {}
        void traceSkipRegisterSensor(String sensor) {}
        void tracePostureChanged(int posture, String change) {}
    }

    private static final class AmbientDisplayConfiguration {
        boolean alwaysOnEnabled(int user) { return true; }
        boolean quickPickupSensorEnabled(int user) { return true; }
        boolean enabled(int user) { return true; }
    }

    private static final class SelectedUserInteractor {
        int getSelectedUserId() { return 0; }
    }

    private static final class SecureSettings {
        int getIntForUser(String setting, int fallback, int user) { return fallback; }
        void registerContentObserverForUserAsync(String setting, ContentObserver obs, int user) {}
    }

    private static final class TextUtils {
        static boolean isEmpty(String text) { return text == null || text.isEmpty(); }
    }

    private static final class UserHandle {
        static final int USER_ALL = -1;
    }

    private static final class BiometricAuthenticator {
        @interface Modality {}
    }

    private static final class DozeSensorsUiEvent {
        static final int ACTION_AMBIENT_GESTURE_PICKUP = 1;
    }

    private static final Logger UI_EVENT_LOGGER = new Logger();

    private static final class Logger {
        void log(int event) {}
    }

    private static final class Destroyable {
        void destroy() {}
    }

    private static final class ContentObserver {}
    private @interface NonNull {}
    private @interface AnyThread {}
}
