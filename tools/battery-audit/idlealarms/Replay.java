import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;

public final class Replay {
    private static final String TIMEOUT = "DeviceIdleController.motion";
    private static final String REGISTRATION = "DeviceIdleController.motion_registration";

    public static void main(String[] args) {
        boolean candidate = args[0].equals("candidate");
        for (boolean window : new boolean[] {true, false}) {
            runScenarios(args[0], candidate, window);
        }
    }

    private static void runScenarios(String label, boolean candidate, boolean window) {
        DeviceIdleController c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.unregisterStationaryListener(c.listeners.get("a"));
        check(true, c.mMotionListener.active, "Doze keeps monitoring motion");
        c.advance(200);
        result(label, "last-removed-deep", c, 1, candidate ? 0 : 1, "a:false@0");

        c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.registerStationaryListener(c.listener("a"));
        c.registerStationaryListener(c.listener("b"));
        c.advance(20);
        c.unregisterStationaryListener(c.listeners.get("a"));
        c.advance(200);
        result(label, "one-of-two-removed", c, 1, 1, "a:false@0", "b:false@0",
                "b:true@" + c.mAlarmManager.deliveryTime(100));

        c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.unregisterStationaryListener(c.listeners.get("a"));
        c.advance(40);
        c.registerStationaryListener(c.listener("b"));
        c.advance(200);
        result(label, "resubscribe-before-timeout", c, 2, 1, "a:false@0", "b:false@40",
                "b:true@" + c.mAlarmManager.deliveryTime(140));

        c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.mMotionListener.onTrigger(null);
        // Model normal idle progression starting the motion sensor again before the observer alarm.
        c.advance(30);
        c.enterDeepIdle();
        c.unregisterStationaryListener(c.listeners.get("a"));
        c.advance(200);
        check(true, c.mMotionListener.active, "Doze keeps monitoring after removal");
        result(label, "last-removed-registration", c, 2, candidate ? 0 : 1,
                "a:false@0", "a:false@20");

        c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.mMotionListener.onTrigger(null);
        c.advance(250);
        long rearmTime = c.mAlarmManager.deliveryTime(70);
        result(label, "listener-remains-after-motion", c, 3, 2, "a:false@0", "a:false@20",
                "a:true@" + c.mAlarmManager.deliveryTime(rearmTime + 100));

        c = new DeviceIdleController(window, true);
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.unregisterStationaryListener(c.listeners.get("a"));
        c.advance(200);
        check(false, c.mMotionListener.active, "No sensor polling with no active-state listeners");
        result(label, "last-removed-active", c, 1, 0, "a:false@0");

        c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.mQuickDozeActivated = true;
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.unregisterStationaryListener(c.listeners.get("a"));
        c.advance(200);
        check(false, c.mMotionListener.active, "Quick Doze can stop the sensor");
        result(label, "last-removed-quick-doze", c, 1, 0, "a:false@0");

        c = new DeviceIdleController(window, false);
        c.registerStationaryListener(c.listener("a"));
        c.advance(200);
        c.handleMotionDetectedLocked(100, "any-motion");
        c.advance(400);
        result(label, "without-motion-sensor", c, candidate ? 0 : 3, candidate ? 0 : 3,
                "a:false@0", "a:false@200");

        c = new DeviceIdleController(window, true);
        c.mSensorManager.registrationSucceeds = false;
        c.registerStationaryListener(c.listener("a"));
        c.advance(20);
        c.unregisterStationaryListener(c.listeners.get("a"));
        c.advance(200);
        result(label, "last-removed-after-registration-failure", c, 1, candidate ? 0 : 1,
                "a:false@0");

        c = new DeviceIdleController(window, true);
        c.enterDeepIdle();
        c.registerStationaryListener(c.listener("a"));
        c.now = c.mAlarmManager.deliveryTime(100);
        AlarmManager.OnAlarmListener dispatched = c.mAlarmManager.take(TIMEOUT);
        c.unregisterStationaryListener(c.listeners.get("a"));
        dispatched.onAlarm();
        check(candidate ? 0 : 1, c.statusBroadcasts,
                "A dispatched timeout with no remaining listener need not post a status");
        result(label, "already-dispatched-timeout", c, 1, 1, "a:false@0");
    }

    private static void result(String label, String scenario, DeviceIdleController c,
            int sets, int deliveries, String... statuses) {
        check(sets, c.mAlarmManager.sets, scenario + " alarm registrations");
        check(deliveries, c.mAlarmManager.deliveries, scenario + " alarm deliveries");
        check(List.of(statuses), c.statuses, scenario + " listener callbacks");
        System.out.printf("%s,%s,%s,%d,%d,%s%n", label,
                c.mConstants.USE_WINDOW_ALARMS ? "window" : "legacy",
                scenario, sets, deliveries, String.join(" ", c.statuses));
    }

    private static void check(Object expected, Object actual, String what) {
        if (!Objects.equals(expected, actual)) {
            throw new AssertionError(what + ": expected " + expected + ", got " + actual);
        }
    }

    public static final class DeviceIdleController {
        private static final int STATE_ACTIVE = 0;
        private static final int STATE_INACTIVE = 1;
        private static final int STATE_IDLE = 2;
        private static final int LIGHT_STATE_OVERRIDE = 3;
        private static final boolean DEBUG = false;
        private static final String TAG = "DeviceIdleController";

        private final Constants mConstants;
        private final Sensor mMotionSensor;
        private final SensorManager mSensorManager = new SensorManager();
        private final Injector mInjector = new Injector();
        private final MotionListener mMotionListener = new MotionListener();
        private final LinkedHashSet<DeviceIdleInternal.StationaryListener> mStationaryListeners =
                new LinkedHashSet<>();
        private final Map<String, DeviceIdleInternal.StationaryListener> listeners =
                new LinkedHashMap<>();
        private final List<String> statuses = new ArrayList<>();
        private final AlarmManager mAlarmManager;
        private final Object mHandler = new Object();

        private long now;
        private long mLastMotionEventElapsed;
        private int mState = STATE_ACTIVE;
        private int mLightState;
        private boolean mQuickDozeActivated;
        private boolean mQuickDozeActivatedWhileIdling;
        private int statusBroadcasts;

        DeviceIdleController(boolean window, boolean hasSensor) {
            mConstants = new Constants(window);
            mMotionSensor = hasSensor ? new Sensor() : null;
            mAlarmManager = new AlarmManager(window);
        }

        private DeviceIdleInternal.StationaryListener listener(String name) {
            DeviceIdleInternal.StationaryListener listener =
                    stationary -> statuses.add(name + ":" + stationary + "@" + now);
            listeners.put(name, listener);
            return listener;
        }

        private void postStationaryStatus(DeviceIdleInternal.StationaryListener listener) {
            listener.onDeviceStationaryChanged(isStationaryLocked());
        }

        private void postStationaryStatusUpdated() {
            statusBroadcasts++;
            for (DeviceIdleInternal.StationaryListener listener : mStationaryListeners) {
                postStationaryStatus(listener);
            }
        }

        private void becomeActiveLocked(String cause, int uid, long timeout, boolean light) {
            mState = STATE_ACTIVE;
        }

        private void becomeInactiveIfAppropriateLocked() {
            mState = STATE_INACTIVE;
        }

        private void enterDeepIdle() {
            startMonitoringMotionLocked();
            mState = STATE_IDLE;
        }

        private void advance(long elapsed) {
            while (true) {
                AlarmManager.Alarm alarm = mAlarmManager.alarms.values().stream()
                        .min(Comparator.comparingLong(AlarmManager.Alarm::when))
                        .orElse(null);
                if (alarm == null || alarm.when() > elapsed) {
                    now = elapsed;
                    return;
                }
                now = alarm.when();
                mAlarmManager.take(alarm.tag()).onAlarm();
            }
        }

        private final class Injector {
            long getElapsedRealtime() {
                return now;
            }
        }

    // INSERT_PRODUCTION
    }

    private interface DeviceIdleInternal {
        interface StationaryListener {
            void onDeviceStationaryChanged(boolean stationary);
        }
    }

    private static final class AlarmManager {
        static final int ELAPSED_REALTIME_WAKEUP = 2;
        final Map<OnAlarmListener, Alarm> alarms = new LinkedHashMap<>();
        final boolean window;
        int sets;
        int deliveries;

        AlarmManager(boolean window) {
            this.window = window;
        }

        interface OnAlarmListener {
            void onAlarm();
        }

        record Alarm(long when, String tag, OnAlarmListener listener) {}

        long deliveryTime(long earliest) {
            return earliest + (window ? 10 : 0);
        }

        void setWindow(int type, long earliest, long flex, String tag, OnAlarmListener listener,
                Object handler) {
            check(10L, flex, "Alarm flex");
            set(type, earliest, tag, listener, handler);
        }

        void set(int type, long earliest, String tag, OnAlarmListener listener, Object handler) {
            check(ELAPSED_REALTIME_WAKEUP, type, "Alarm type");
            sets++;
            alarms.put(listener, new Alarm(deliveryTime(earliest), tag, listener));
        }

        void cancel(OnAlarmListener listener) {
            alarms.remove(listener);
        }

        OnAlarmListener take(String tag) {
            OnAlarmListener listener = alarms.values().stream().filter(a -> a.tag().equals(tag))
                    .findFirst().orElseThrow().listener();
            alarms.remove(listener);
            deliveries++;
            return listener;
        }
    }

    private static final class Constants {
        final long MOTION_INACTIVE_TIMEOUT = 100;
        final long MOTION_INACTIVE_TIMEOUT_FLEX = 10;
        final boolean USE_WINDOW_ALARMS;

        Constants(boolean window) {
            USE_WINDOW_ALARMS = window;
        }
    }

    private static final class Process {
        static int myUid() { return 1000; }
    }

    private static final class Slog {
        static void d(String tag, String message) {}
        static void w(String tag, String message) {}
        static void e(String tag, String message) {}
    }

    private @interface GuardedBy {
        String value();
    }

    private @interface VisibleForTesting {}

    private static final class Sensor {
        static final int REPORTING_MODE_ONE_SHOT = 2;
        int getReportingMode() { return REPORTING_MODE_ONE_SHOT; }
    }

    private static final class SensorManager {
        static final int SENSOR_DELAY_NORMAL = 3;
        boolean registrationSucceeds = true;
        boolean requestTriggerSensor(TriggerEventListener listener, Sensor sensor) {
            return registrationSucceeds;
        }
        boolean registerListener(SensorEventListener listener, Sensor sensor, int delay) {
            return registrationSucceeds;
        }
        void cancelTriggerSensor(TriggerEventListener listener, Sensor sensor) {}
        void unregisterListener(SensorEventListener listener, Sensor sensor) {}
        void unregisterListener(SensorEventListener listener) {}
    }

    private abstract static class TriggerEventListener {
        public abstract void onTrigger(TriggerEvent event);
    }

    private interface SensorEventListener {
        void onSensorChanged(SensorEvent event);
        void onAccuracyChanged(Sensor sensor, int accuracy);
    }

    private static final class TriggerEvent {}
    private static final class SensorEvent {}
}
