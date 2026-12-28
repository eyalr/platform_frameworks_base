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

import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.NANOSECONDS;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

public final class GnssBatchReplay {
    private static final long SECOND = 1_000;

    private static void equal(Object expected, Object actual) {
        if (!expected.equals(actual)) {
            throw new AssertionError("expected " + expected + ", got " + actual);
        }
    }

    private static void request(Fixture fixture, long maxDelaySecs, WorkSource attribution) {
        fixture.onSetRequest(new ProviderRequest(5 * SECOND, maxDelaySecs * SECOND, attribution));
        equal(attribution, fixture.attribution);
    }

    private static void advance(Fixture fixture, long seconds) {
        long until = seconds * SECOND;
        while (true) {
            long next = Math.min(fixture.mGnssNative.nextFixAt, fixture.mAlarmManager.next());
            if (next > until) {
                SystemClock.now = until;
                return;
            }
            SystemClock.now = next;
            if (fixture.mGnssNative.nextFixAt == next) {
                fixture.mGnssNative.fix();
            }
            fixture.mAlarmManager.fire();
        }
    }

    private static Fixture start(Supplier<Fixture> create, long delaySecs) {
        SystemClock.now = 0;
        Fixture fixture = create.get();
        request(fixture, delaySecs, new WorkSource());
        return fixture;
    }

    private static void checkDelivery(Fixture fixture, int fixes) {
        equal(fixes, fixture.deliveries.size());
        for (int i = 0; i < fixes; i++) {
            equal((i + 1) * 5 * SECOND, fixture.deliveries.get(i).fixAt());
        }
    }

    private static void stop(Fixture fixture) {
        fixture.onSetRequest(new ProviderRequest(Long.MAX_VALUE, 0, new WorkSource()));
        equal(1, fixture.mGnssNative.stops);
        equal(Long.MAX_VALUE, fixture.mAlarmManager.next());
    }

    private static void measure(Supplier<Fixture> create, boolean changed, long seconds) {
        Fixture fixture = start(create, 30);
        advance(fixture, 12);
        request(fixture, 300, new WorkSource());
        advance(fixture, 18);
        request(fixture, 330, new WorkSource());

        AlarmManager alarm = fixture.mAlarmManager;
        Native nativeGnss = fixture.mGnssNative;
        advance(fixture, 30);
        int initialWakeups = alarm.wakeups;
        int initialFifoReports = nativeGnss.fifoReports;
        advance(fixture, seconds);
        equal(1, initialWakeups);
        equal(0, initialFifoReports);
        int wakeups = changed ? 1 : (int) (seconds / 30);
        equal(wakeups, alarm.wakeups);
        equal(wakeups, nativeGnss.flushes);
        equal(changed ? (int) ((seconds - 30) / 300) : 0, nativeGnss.fifoReports);
        equal(wakeups + 1, alarm.schedules);
        equal(3, nativeGnss.starts);
        equal(30 * SECOND, fixture.deliveries.get(0).reportAt());
        equal(30 * SECOND, fixture.deliveries.get(1).reportAt());
        for (Delivery delivery : fixture.deliveries) {
            equal(true, delivery.reportAt() - delivery.fixAt() <= 300 * SECOND);
        }
        int fixes = (int) (seconds / 5);
        if (seconds == 3630) {
            checkDelivery(fixture, fixes);
        }
        stop(fixture);
        checkDelivery(fixture, fixes);
        equal(wakeups + 1, nativeGnss.flushes);

        System.out.printf("%s,elapsed_s=%d,programmed=%d,software_wakeups=%d,timer_flushes=%d,"
                        + "fifo_reports=%d,total_signals=%d,starts=%d,stops=%d,"
                        + "fixes_delivered=%d,initial_software_wakeups=%d,initial_fifo_reports=%d%n",
                fixture.getClass().getSimpleName(), seconds, alarm.schedules, wakeups,
                wakeups, nativeGnss.fifoReports, wakeups + nativeGnss.fifoReports,
                nativeGnss.starts, nativeGnss.stops,
                fixture.deliveries.size(), initialWakeups, initialFifoReports);
    }

    private static void steadySoftware(Supplier<Fixture> create) {
        Fixture fixture = start(create, 30);
        advance(fixture, 91);
        equal(3, fixture.mAlarmManager.wakeups);
        equal(3, fixture.mGnssNative.flushes);
        equal(0, fixture.mGnssNative.fifoReports);
        checkDelivery(fixture, 18);
    }

    private static void steadyHardware(Supplier<Fixture> create) {
        Fixture fixture = start(create, 300);
        advance(fixture, 50);
        request(fixture, 360, new WorkSource());
        advance(fixture, 600);
        equal(0, fixture.mAlarmManager.schedules);
        equal(0, fixture.mAlarmManager.wakeups);
        equal(0, fixture.mGnssNative.flushes);
        equal(2, fixture.mGnssNative.fifoReports);
        checkDelivery(fixture, 120);
    }

    private static void failedStart(Supplier<Fixture> create) {
        Fixture fixture = start(create, 30);
        advance(fixture, 12);
        fixture.mGnssNative.rejectStart = true;
        request(fixture, 300, new WorkSource());
        advance(fixture, 65);
        equal(2, fixture.mAlarmManager.wakeups);
        equal(2, fixture.mGnssNative.flushes);
        equal(0, fixture.mGnssNative.fifoReports);
        equal(2, fixture.mGnssNative.starts);
        equal(90 * SECOND, fixture.mAlarmManager.next());
        checkDelivery(fixture, 12);
    }

    private static void explicitFlush(Supplier<Fixture> create) {
        Fixture fixture = start(create, 300);
        advance(fixture, 12);
        List<String> callbacks = new ArrayList<>();
        fixture.onFlush(() -> callbacks.add("first"));
        fixture.onFlush(() -> callbacks.add("empty"));
        equal(List.of("first", "empty"), callbacks);
        equal(0, fixture.mAlarmManager.wakeups);
        equal(2, fixture.mGnssNative.flushes);
        checkDelivery(fixture, 2);
    }

    private static void shortening(Supplier<Fixture> create, boolean changed) {
        Fixture fixture = start(create, 60);
        advance(fixture, 12);
        request(fixture, 20, new WorkSource());
        advance(fixture, 32);
        equal(32 * SECOND, fixture.deliveries.get(0).reportAt());
        advance(fixture, 61);
        int count = fixture.deliveries.size();
        equal(changed ? 52 * SECOND : 60 * SECOND, fixture.deliveries.get(count - 1).reportAt());
        equal(changed ? 2 : 3, fixture.mAlarmManager.wakeups);
    }

    private static void lengthening(Supplier<Fixture> create, boolean changed) {
        Fixture fixture = start(create, 30);
        advance(fixture, 12);
        request(fixture, 90, new WorkSource());
        advance(fixture, 30);
        equal(30 * SECOND, fixture.deliveries.get(0).reportAt());
        equal(changed ? 120 * SECOND : 60 * SECOND, fixture.mAlarmManager.next());
        advance(fixture, 121);
        equal(2, fixture.mAlarmManager.wakeups);
        checkDelivery(fixture, changed ? 24 : 12);
    }

    private static void repeatedRequest(Supplier<Fixture> create, boolean changed) {
        Fixture fixture = start(create, 30);
        advance(fixture, 10);
        request(fixture, 30, new WorkSource());
        equal(changed ? 1 : 2, fixture.mAlarmManager.schedules);
        advance(fixture, 60);
        equal(2, fixture.mAlarmManager.wakeups);
        equal(2, fixture.mGnssNative.starts);
        checkDelivery(fixture, 12);
    }

    private static void staleCallback(Supplier<Fixture> create, boolean changed) {
        Fixture fixture = start(create, 30);
        AlarmManager.OnAlarmListener stale = fixture.mAlarmManager.onlyListener();
        advance(fixture, 12);
        request(fixture, 60, new WorkSource());
        stale.onAlarm(); // Work already dequeued before a cancel can still reach the handler.
        equal(changed ? 0 : 1, fixture.mGnssNative.flushes);
        advance(fixture, 15);
        fixture.onSetRequest(new ProviderRequest(Long.MAX_VALUE, 0, new WorkSource()));
        int flushes = fixture.mGnssNative.flushes;
        stale.onAlarm();
        equal(flushes, fixture.mGnssNative.flushes);
        equal(changed ? Long.MAX_VALUE : 30 * SECOND, fixture.mAlarmManager.next());
        request(fixture, 30, new WorkSource());
        stale.onAlarm();
        equal(changed ? flushes : flushes + 1, fixture.mGnssNative.flushes);
        equal((changed ? 45 : 30) * SECOND, fixture.mAlarmManager.next());
    }

    private static void run(Supplier<Fixture> create, boolean changed) {
        measure(create, changed, 612);
        measure(create, changed, 3630);
        steadySoftware(create);
        steadyHardware(create);
        failedStart(create);
        explicitFlush(create);
        shortening(create, changed);
        lengthening(create, changed);
        repeatedRequest(create, changed);
        staleCallback(create, changed);
    }

    public static void main(String[] args) {
        run(Upstream::new, false);
        run(Prior::new, false);
        run(Candidate::new, true);
        System.out.println("All batching, deadline, delivery, failure, and stale-callback checks passed.");
    }
}

// These doubles provide the Android/HAL dependencies of the extracted provider methods.
abstract class Fixture {
    static final boolean DEBUG = false;
    static final int ELAPSED_REALTIME_WAKEUP = 2;
    static final String TAG = "GnssLocationProvider";
    static final int GNSS_POSITION_RECURRENCE_PERIODIC = 0;
    static final int NO_FIX_TIMEOUT = 60_000;

    final Object mLock = new Object();
    final Handler mHandler = FgThread.getHandler();
    final Native mGnssNative = new Native(this);
    final AlarmManager mAlarmManager = new AlarmManager();
    final AlarmManager.OnAlarmListener mTimeoutListener = () -> {};
    final List<Runnable> mFlushListeners = new ArrayList<>();
    final List<Delivery> deliveries = new ArrayList<>();

    ProviderRequest mProviderRequest;
    WorkSource attribution;
    int mFixInterval;
    int mPositionMode;
    boolean mBatchingEnabled = true;
    boolean mBatchingStarted;
    boolean mStarted;

    abstract void onSetRequest(ProviderRequest request);
    abstract void onFlush(Runnable listener);
    abstract void onReportLocations(Location[] locations);

    void updateEnabled() {}
    boolean isGpsEnabled() {
        return true;
    }
    void updateClientUids(WorkSource source) {
        attribution = source;
    }
    void stopNavigating() {}
    void startNavigating() {
        throw new AssertionError("unexpected navigation start");
    }
    boolean setPositionMode(int mode, int recurrence, int interval, boolean lowPowerMode) {
        throw new AssertionError("unexpected navigation reconfiguration");
    }
    void reportLocation(LocationResult result) {
        for (Location location : result.locations()) {
            deliveries.add(new Delivery(location.getTime(), SystemClock.now));
        }
    }
}

final class Native {
    private static final int FIFO_CAPACITY = 60;
    private final Fixture provider;
    private final List<Location> fifo = new ArrayList<>();
    long nextFixAt = Long.MAX_VALUE;
    long period;
    int starts;
    int stops;
    int flushes;
    int fifoReports;
    boolean rejectStart;

    Native(Fixture provider) {
        this.provider = provider;
    }

    boolean startBatch(long periodNanos, float distance, boolean wakeOnFifoFull) {
        if (distance != 0 || !wakeOnFifoFull) {
            throw new AssertionError("unexpected HAL batching options");
        }
        starts++;
        if (rejectStart) {
            return false;
        }
        long newPeriod = NANOSECONDS.toMillis(periodNanos);
        if (newPeriod != period || nextFixAt == Long.MAX_VALUE) {
            period = newPeriod;
            nextFixAt = SystemClock.now + period;
        }
        return true;
    }

    void fix() {
        fifo.add(new Location(nextFixAt));
        nextFixAt += period;
        if (fifo.size() == FIFO_CAPACITY) {
            fifoReports++;
            deliver();
        }
    }

    int getBatchSize() {
        return FIFO_CAPACITY;
    }

    void flushBatch() {
        flushes++;
        deliver();
    }

    void stopBatch() {
        if (!fifo.isEmpty()) {
            throw new AssertionError("stop would lose buffered locations");
        }
        stops++;
        nextFixAt = Long.MAX_VALUE;
    }

    private void deliver() {
        Location[] locations = fifo.toArray(new Location[0]);
        fifo.clear();
        provider.onReportLocations(locations);
    }

    Capabilities getCapabilities() {
        throw new AssertionError("unexpected navigation capability lookup");
    }
}

final class AlarmManager {
    interface OnAlarmListener {
        void onAlarm();
    }

    private final Map<OnAlarmListener, Long> alarms = new LinkedHashMap<>();
    int schedules;
    int wakeups;

    void setExact(int type, long when, String tag, OnAlarmListener listener, Handler handler) {
        if (type != Fixture.ELAPSED_REALTIME_WAKEUP || !tag.equals(Fixture.TAG)
                || handler != FgThread.getHandler()) {
            throw new AssertionError("unexpected platform alarm configuration");
        }
        alarms.put(listener, Math.max(SystemClock.now, when));
        schedules++;
    }

    void set(int type, long when, String tag, OnAlarmListener listener, Handler handler) {
        throw new AssertionError("unexpected navigation alarm");
    }

    void cancel(OnAlarmListener listener) {
        alarms.remove(listener);
    }

    long next() {
        return alarms.values().stream().mapToLong(Long::longValue).min().orElse(Long.MAX_VALUE);
    }

    OnAlarmListener onlyListener() {
        if (alarms.size() != 1) {
            throw new AssertionError("expected one software alarm");
        }
        return alarms.keySet().iterator().next();
    }

    void fire() {
        while (next() == SystemClock.now) {
            OnAlarmListener listener = alarms.entrySet().stream()
                    .filter(entry -> entry.getValue() == SystemClock.now)
                    .findFirst().orElseThrow().getKey();
            alarms.remove(listener);
            wakeups++;
            listener.onAlarm();
        }
    }
}

record ProviderRequest(long getIntervalMillis, long getMaxUpdateDelayMillis,
        WorkSource getWorkSource) {
    boolean isActive() {
        return getIntervalMillis != Long.MAX_VALUE;
    }

    boolean isLowPower() {
        return false;
    }
}

record Delivery(long fixAt, long reportAt) {}
record LocationResult(Location[] locations) {
    static LocationResult wrap(Location[] locations) {
        return new LocationResult(locations);
    }

    LocationResult validate() {
        return this;
    }
}
final class Location {
    private final long time;
    private long elapsedRealtimeNanos;

    Location(long time) {
        this.time = time;
        elapsedRealtimeNanos = MILLISECONDS.toNanos(time);
    }

    long getTime() {
        return time;
    }

    long getElapsedRealtimeMillis() {
        return NANOSECONDS.toMillis(elapsedRealtimeNanos);
    }

    long getElapsedRealtimeNanos() {
        return elapsedRealtimeNanos;
    }

    void setElapsedRealtimeNanos(long nanos) {
        elapsedRealtimeNanos = nanos;
    }
}
final class BadLocationException extends RuntimeException {}
final class WorkSource {}
final class Handler {}
final class FgThread {
    private static final Handler HANDLER = new Handler();

    static Handler getHandler() {
        return HANDLER;
    }
}
final class SystemClock {
    static long now;

    static long elapsedRealtime() {
        return now;
    }
}
final class DateUtils {
    static final long SECOND_IN_MILLIS = 1_000;
    static final long DAY_IN_MILLIS = 86_400_000;
}
final class Capabilities {
    boolean hasScheduling() {
        return false;
    }
}
final class Log {
    static void d(String tag, String message) {}
    static void w(String tag, String message) {}
    static void e(String tag, String message) {}
}
