import java.util.Arrays;
import java.util.List;
import java.util.Locale;

public final class TimerProgramming {
    private static final int PERIOD = 64;
    private static final long FUTURITY = 600_000;
    private static final List<Object> DEFERRED = List.of(new Object());

    private static native long bootMillis();
    private static native long cpuTime(int clock);

    static abstract class AlarmCase {
        static final int ELAPSED_REALTIME_WAKEUP = 2;
        static final int ELAPSED_REALTIME = 3;
        static final String TAG = "AlarmManager";
        final AlarmStore mAlarmStore = new AlarmStore();
        final Handler mHandler = new Handler();
        boolean mStartUserBeforeScheduledAlarms = true;
        UserWakeupStore mUserWakeupStore;
        List<Object> mPendingNonWakeupAlarms = List.of();
        long mNextWakeup, mNextNonWakeup, mNextWakeUpSetAt, mNextNonWakeUpSetAt;
        long mNextNonWakeupDeliveryTime;
        boolean mNextNonWakeupForDeferredAlarms;
        long base, start;

        abstract void reconcile();
        abstract void reconcileAfterDrain();
        abstract long open(boolean control);
        abstract void close(long handle);
        abstract long calls(long handle, int index);
        abstract void setHandle(long handle);

        long nowElapsed() {
            return base + (System.nanoTime() - start) / 1_000_000;
        }

        void reset() {
            mNextWakeup = mNextNonWakeup = mNextWakeUpSetAt = mNextNonWakeUpSetAt = 0;
            mNextNonWakeupDeliveryTime = 0;
            mNextNonWakeupForDeferredAlarms = false;
            base = bootMillis();
            start = System.nanoTime();
        }

        void update(Update update) {
            mAlarmStore.size = update.size;
            mAlarmStore.wakeup = absoluteDeadline(update.wakeup);
            mAlarmStore.delivery = absoluteDeadline(update.delivery);
            mPendingNonWakeupAlarms = update.deferred == 0 ? List.of() : DEFERRED;
            if (update.deferred != 0) {
                mNextNonWakeupDeliveryTime = absoluteDeadline(update.deferred);
            }
        }

        private long absoluteDeadline(int offset) {
            return offset == 0 ? 0 : base + FUTURITY + offset;
        }

        static final class AlarmStore {
            int size;
            long wakeup, delivery;
            int size() { return size; }
            long getNextWakeupDeliveryTime() { return wakeup; }
            long getNextDeliveryTime() { return delivery; }
            boolean hasAlarmDueBy(long when) { return delivery > 0 && delivery <= when; }
        }

        static final class UserWakeupStore {
            long getNextWakeupTime() { return -1; }
        }

        // Android logging and the no-driver handler are outside this Linux benchmark.
        static final class Message {
            int what;
            static Message obtain() { throw new AssertionError("Unexpected handler fallback"); }
        }
        static final class Handler {
            void removeMessages(int what) { throw new AssertionError("Unexpected handler fallback"); }
            boolean sendMessageAtTime(Message message, long when) {
                throw new AssertionError("Unexpected handler fallback");
            }
        }
        static final class AlarmHandler { static final int ALARM_EVENT = 1; }
        static final class Slog {
            static void wtf(String tag, String message) { throw new AssertionError(message); }
        }
        static final class Os {
            static String strerror(int result) { return Integer.toString(result); }
        }
        static final class SystemClock {
            static long elapsedRealtime() { return bootMillis(); }
        }
    }

    record Update(int size, int wakeup, int delivery, int deferred, boolean drain) {
        Update(int size, int wakeup, int delivery, int deferred) {
            this(size, wakeup, delivery, deferred, false);
        }
    }

    private enum Scenario {
        EMPTY,
        STEADY_FRONT,
        MIXED_REPLACEMENTS,
        DEFERRED_BURST,
        DEFERRED_DRAIN,
        CANCEL_LAST,
        CANCEL_REARM_MOVING,
        PERIODIC,
        MOVING_FRONT;

        final Update[] updates = new Update[PERIOD];

        Scenario() {
            for (int i = 0; i < updates.length; i++) {
                updates[i] = update(i);
            }
        }

        private Update update(int i) {
            // Inputs are synthetic summaries of the queue after one logical update.
            return switch (name()) {
                case "EMPTY" -> new Update(0, 0, 0, 0);
                case "STEADY_FRONT" -> new Update(10 + (i % 3), 2000, 1000, 0);
                case "MIXED_REPLACEMENTS" ->
                        new Update(10 + (i % 3), 2000 + (i / 16), 1000 + (i / 4), 0);
                case "DEFERRED_BURST" ->
                        new Update(10 + (i % 3), 3000, 2000 + (i / 16), i < 48 ? 1000 : 0);
                case "DEFERRED_DRAIN" -> i % 16 < 8
                        ? new Update(0, 0, 0, 1000)
                        : new Update(0, 0, 0, 0, i % 16 == 8);
                case "CANCEL_LAST" ->
                        i % 2 == 0 ? new Update(2, 2000, 1000, 0) : new Update(0, 0, 0, 0);
                case "CANCEL_REARM_MOVING" ->
                        i % 2 == 0 ? new Update(2, 2000, 1000 + i, 0) : new Update(0, 0, 0, 0);
                case "PERIODIC" ->
                        new Update(3 + (i % 2), 3000 + (i / 32) * 100, 2000 + (i / 8) * 100, 0);
                case "MOVING_FRONT" -> new Update(2, 2000 + i, 1000 + i, 0);
                default -> throw new AssertionError(name());
            };
        }
    }

    private static void runUpdates(AlarmCase state, Scenario scenario, int updates) {
        for (int i = 0; i < updates; i++) {
            Update update = scenario.updates[i % PERIOD];
            state.update(update);
            if (update.drain) {
                state.reconcileAfterDrain();
            } else {
                state.reconcile();
            }
        }
    }

    private static long[] measure(AlarmCase state, Scenario scenario, int updates, boolean control) {
        long handle = state.open(control);
        try {
            state.reset();
            state.setHandle(handle);
            long userBefore = cpuTime(1);
            long systemBefore = cpuTime(2);
            long before = cpuTime(0);
            runUpdates(state, scenario, updates);
            long cpu = cpuTime(0) - before;
            long system = cpuTime(2) - systemBefore;
            long user = cpuTime(1) - userBefore;
            long[] record = {state.calls(handle, 0), state.calls(handle, 1),
                    state.calls(handle, 2), state.calls(handle, 3), cpu, user, system};
            return record;
        } finally {
            state.close(handle);
        }
    }

    public static void main(String[] args) {
        System.loadLibrary("timerprogram");
        final int updates = Integer.parseInt(args[0]);
        final int trials = Integer.parseInt(args[1]);
        final AlarmCase[] versions = {new Upstream(), new Prior(), new Candidate()};
        final Scenario[] scenarios = Scenario.values();
        for (int warmup = 0; warmup < 4; warmup++) {
            for (Scenario scenario : scenarios) {
                for (AlarmCase version : versions) {
                    measure(version, scenario, 32768, (warmup % 2) != 0);
                }
            }
        }
        final StringBuilder csv = new StringBuilder(
                "trial,version,scenario,backend,updates,wakeup_sets,nonwakeup_sets,"
                        + "wakeup_disarms,nonwakeup_disarms,cpu_ns,user_ns,system_ns\n");
        final long[][][] reference = new long[versions.length][scenarios.length][];
        for (int trial = 0; trial < trials; trial++) {
            for (int s = 0; s < scenarios.length; s++) {
                Scenario scenario = scenarios[(s + trial) % scenarios.length];
                // Alternate all versions and both backends in each paired trial.
                for (int slot = 0; slot < versions.length * 2; slot++) {
                    int index = (slot + trial) % (versions.length * 2);
                    int v = index % versions.length;
                    boolean control = index >= versions.length;
                    long[] record = measure(versions[v], scenario, updates, control);
                    long[] counts = Arrays.copyOf(record, 4);
                    long[] expected = reference[v][scenario.ordinal()];
                    if (expected != null && !Arrays.equals(expected, counts)) {
                        throw new AssertionError("Timer programming counts changed between trials");
                    }
                    reference[v][scenario.ordinal()] = counts;
                    csv.append(trial).append(',')
                            .append(versions[v].getClass().getSimpleName().toLowerCase(Locale.ROOT))
                            .append(',').append(scenario.name().toLowerCase(Locale.ROOT))
                            .append(',').append(control ? "jni-noop" : "timerfd").append(',')
                            .append(updates);
                    for (long value : record) csv.append(',').append(value);
                    csv.append('\n');
                }
            }
        }
        System.out.print(csv);
    }
}
