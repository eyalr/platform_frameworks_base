import java.util.ArrayList;
import java.util.List;
import java.util.SplittableRandom;

@interface AutomaticBrightnessMode {}

class Slog {
    static void d(String tag, String text) {}
    static void w(String tag, String text) {}
    static void e(String tag, String text) {}
    static void i(String tag, String text) {}
}

class Trace {
    static final long TRACE_TAG_POWER = 0;
    static void traceCounter(long category, String name, int value) {}
}

class TimeUtils {
    static String formatUptime(long time) { return Long.toString(time); }
}

class PowerManager {
    static final float BRIGHTNESS_INVALID_FLOAT = Float.NaN;
}

class BrightnessSynchronizer {
    static boolean floatEquals(float a, float b) { return Float.compare(a, b) == 0; }
}

interface Clock {
    long getSensorEventScaleTime();
    long uptimeMillis();
}

class FakeClock implements Clock {
    long now = 100_000;
    public long getSensorEventScaleTime() { return now; }
    public long uptimeMillis() { return now; }
}

record Update(long time, float ambient, float brightness) {}

class Thresholds {
    private final float radius;
    Thresholds(float radius) { this.radius = radius; }
    float getBrighteningThreshold(float value) { return value * (1 + radius); }
    float getDarkeningThreshold(float value) { return value * (1 - radius); }
}

class Mapper {
    private final int mode;
    Mapper(int mode) { this.mode = mode; }
    int getMode() { return mode; }
    void setLoggingEnabled(boolean logging) {}
    float getBrightness(float lux, String packageName, int category) {
        return (float) (Math.log1p(lux) / 8);
    }
}

record MapperMap(Mapper active, Mapper idle) {
    int size() { return 2; }
    Mapper valueAt(int index) { return index == 0 ? active : idle; }
    boolean contains(int mode) { return mode >= 0 && mode < size(); }
    Mapper get(int mode) { return valueAt(mode); }
}

class LightSensorManager {
    void registerListener(Object listener, Object sensor, int rate, Fixture.Handler handler) {}
    void unregisterListener(Object listener) {}
}

record Debounce(int brightening, int darkening, int brighteningIdle, int darkeningIdle) {}
record AutoBrightnessConfig(Debounce debounceConfig) {}

abstract class Fixture {
    static final int MSG_UPDATE_AMBIENT_LUX = 1;
    static final int AUTO_BRIGHTNESS_MODE_IDLE = 1;
    static final String TAG = "AmbientLuxHost";
    static final float INVALID_LUX = -1;

    final FakeClock mClock = new FakeClock();
    final Handler mHandler = new Handler();
    final AutoBrightnessConfig mAutoBrightnessConfigData;
    final int mAmbientLightHorizonLong = 10_000;
    final int mAmbientLightHorizonShort = 2_000;
    final int mWeightingIntercept = mAmbientLightHorizonLong;
    final int mLightSensorWarmUpTimeConfig;
    final int mInitialLightSensorRate = 100;
    final int mNormalLightSensorRate = 1_000;
    final boolean mResetAmbientLuxAfterWarmUpConfig = true;
    Mapper mCurrentBrightnessMapper = new Mapper(0);
    final MapperMap mBrightnessMappingStrategyMap = new MapperMap(mCurrentBrightnessMapper, new Mapper(1));
    final LightSensorManager mSensorManager = new LightSensorManager();
    final Object mLightSensor = new Object();
    final Object mLightSensorListener = new Object();
    final Thresholds mAmbientBrightnessThresholds = new Thresholds(.25f);
    final Thresholds mAmbientBrightnessThresholdsIdle = new Thresholds(.35f);
    final Thresholds mScreenBrightnessThresholds = new Thresholds(.01f);
    final Thresholds mScreenBrightnessThresholdsIdle = new Thresholds(.02f);
    final List<Update> changes = new ArrayList<>();
    final List<Float> hbmChanges = new ArrayList<>();
    final HbmController mHbmController = new HbmController();
    final ShortTermModel mShortTermModel = new ShortTermModel();
    final RunnableBrightnessCallback mCallbacks = new RunnableBrightnessCallback();
    boolean mAmbientLuxValid;
    boolean mLightSensorEnabled;
    boolean mLoggingEnabled;
    long mLightSensorEnableTime;
    int mCurrentLightSensorRate;
    int mRecentLightSamples;
    float mLastObservedLux;
    long mLastObservedLuxTime;
    float mAmbientLux;
    float mFastAmbientLux;
    float mSlowAmbientLux;
    float mAmbientBrighteningThreshold;
    float mAmbientDarkeningThreshold;
    float mPreThresholdLux;
    float mScreenAutoBrightness = Float.NaN;
    float mRawScreenAutoBrightness;
    float mPreThresholdBrightness;
    float mScreenBrighteningThreshold;
    float mScreenDarkeningThreshold;
    String mForegroundAppPackageName;
    int mForegroundAppCategory;

    Fixture(int bright, int dark, int warmup) {
        mAutoBrightnessConfigData = new AutoBrightnessConfig(new Debounce(bright, dark, bright * 2, dark * 2));
        mLightSensorWarmUpTimeConfig = warmup;
    }

    abstract void timer();
    abstract void sensor(long stamp, float value);
    abstract void enable(boolean enabled);
    abstract void refreshBrightness();
    abstract long newestTime();
    public abstract long[] getLastSensorTimestamps();
    public abstract boolean setLoggingEnabled(boolean logging);
    public abstract void switchMode(int mode, boolean sendUpdate);

    boolean isInIdleMode() { return mCurrentBrightnessMapper.getMode() == AUTO_BRIGHTNESS_MODE_IDLE; }
    void switchModeAndShortTermModels(int mode) { mCurrentBrightnessMapper = mBrightnessMappingStrategyMap.get(mode); }
    String autoBrightnessModeToString(int mode) { return Integer.toString(mode); }
    void resetShortTermModel() {}
    void update() { refreshBrightness(); }
    void registerForegroundAppUpdater() {}
    void unregisterForegroundAppUpdater() {}
    float clampScreenBrightness(float value) { return Math.min(1f, Math.max(0f, value)); }

    final class HbmController {
        void onAmbientLuxChange(float lux) { hbmChanges.add(lux); }
    }

    final class ShortTermModel {
        void maybeReset(float lux) {}
    }

    final class RunnableBrightnessCallback {
        void updateBrightness() {
            changes.add(new Update(mClock.now, mAmbientLux, mScreenAutoBrightness));
        }
    }

    final class Handler {
        long pending = Long.MAX_VALUE;
        long callbacks;

        void removeMessages(int code) { pending = Long.MAX_VALUE; }
        void sendEmptyMessage(int code) { sendEmptyMessageAtTime(code, mClock.now); }

        void sendEmptyMessageAtTime(int code, long time) {
            if (pending != Long.MAX_VALUE) throw new AssertionError("duplicate modeled callback");
            pending = Math.max(time, mClock.now);
        }

        void advance(long time) {
            while (pending <= time) {
                mClock.now = pending;
                pending = Long.MAX_VALUE;
                callbacks++;
                timer();
            }
            mClock.now = time;
        }

        void dispatchLate(long time) {
            mClock.now = time;
            if (pending <= time) {
                pending = Long.MAX_VALUE;
                callbacks++;
                timer();
            }
        }
    }
}

public class AmbientLuxHost {
    static final long START = 100_000;

    record Pair(Fixture stock, Fixture candidate) {
        Pair(int bright, int dark, int warmup) {
            this(new Stock(bright, dark, warmup), new Candidate(bright, dark, warmup));
            stock.enable(true);
            candidate.enable(true);
        }

        void advance(long relative) {
            stock.mHandler.advance(START + relative);
            candidate.mHandler.advance(START + relative);
        }

        void sensor(long delivery, long timestamp, float lux) {
            advance(delivery);
            stock.sensor(START + timestamp, lux);
            candidate.sensor(START + timestamp, lux);
        }

        void sensor(long relative, float lux) { sensor(relative, relative, lux); }

        boolean outputsMatch() {
            return stock.changes.equals(candidate.changes)
                    && stock.hbmChanges.equals(candidate.hbmChanges)
                    && Float.compare(stock.mScreenAutoBrightness, candidate.mScreenAutoBrightness) == 0
                    && Float.compare(stock.mAmbientLux, candidate.mAmbientLux) == 0;
        }

        void check(String name) {
            require(outputsMatch(), name + ": brightness/callback mismatch");
            System.out.printf("%s,%d,%d,%d,%d%n", name, stock.mHandler.callbacks,
                    candidate.mHandler.callbacks, stock.changes.size(), candidate.changes.size());
        }
    }

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static void stable() {
        Pair pair = new Pair(4_000, 8_000, 700);
        pair.sensor(0, 150);
        pair.advance(500);
        require(!pair.stock.mAmbientLuxValid && !pair.candidate.mAmbientLuxValid, "warmup bypassed");
        pair.advance(1_800_000);
        pair.check("stable_30m_warmup_700ms");
        require(pair.candidate.mHandler.pending == Long.MAX_VALUE, "stable timer still armed");
        long candidateStored = pair.candidate.newestTime();
        long reported = pair.candidate.getLastSensorTimestamps()[0];
        require(reported == pair.stock.getLastSensorTimestamps()[0], "lazy tracker projection");
        require(pair.candidate.newestTime() == candidateStored && reported > candidateStored,
                "timestamp projection mutated filter history");
        System.out.printf("tracker_timestamp_ms,stock=%d,candidate_copy=%d,candidate_internal=%d%n",
                pair.stock.getLastSensorTimestamps()[0], reported, candidateStored);

        pair.stock.switchMode(1, false);
        pair.candidate.switchMode(1, false);
        pair.sensor(1_801_000, 500);
        pair.advance(1_835_000);
        pair.sensor(1_836_000, 15);
        pair.advance(1_865_000);
        pair.check("stable_then_idle_brighten_and_darken");

        pair.stock.enable(false);
        pair.candidate.enable(false);
        require(pair.candidate.getLastSensorTimestamps().length == 0, "stale tracker sample after disable");
        pair.advance(1_870_000);
        pair.stock.enable(true);
        pair.candidate.enable(true);
        pair.sensor(1_871_000, 100);
        pair.advance(1_911_000);
        pair.check("disable_and_reenable");

        pair.stock.setLoggingEnabled(true);
        pair.candidate.setLoggingEnabled(true);
        pair.advance(1_930_000);
        require(pair.candidate.mHandler.pending != Long.MAX_VALUE, "logging did not restore timer");
        pair.check("diagnostic_logging_rearms_timer");
    }

    static void thresholdEdges() {
        Pair zeroLux = new Pair(4_000, 8_000, 0);
        zeroLux.sensor(0, 0);
        zeroLux.advance(40_000);
        require(zeroLux.candidate.mHandler.callbacks > 5, "equal threshold was suppressed");
        zeroLux.check("zero_lux_at_threshold");
        Pair zeroDebounce = new Pair(0, 0, 0);
        zeroDebounce.sensor(0, 100);
        zeroDebounce.advance(40_000);
        zeroDebounce.sensor(41_000, 370);
        zeroDebounce.advance(60_000);
        require(zeroDebounce.stock.mHandler.callbacks == zeroDebounce.candidate.mHandler.callbacks,
                "zero debounce changed stock timer scheduling");
        zeroDebounce.check("zero_debounce_then_brighten");
    }

    static void noisy() {
        Pair pair = new Pair(4_000, 8_000, 0);
        SplittableRandom random = new SplittableRandom(77);
        long time = 0;
        for (int i = 0; i < 2_000; i++) {
            pair.sensor(time, 12 + random.nextInt(1_000));
            time += random.nextInt(70, 15_001);
        }
        pair.advance(time);
        pair.check("noisy_2000_events");
    }

    static void delayedEvents() {
        // Virtual deadlines reproduce timer-first ordering with an ideal, no-sleep clock.
        Pair pair = new Pair(4_000, 8_000, 0);
        pair.sensor(0, 150);
        pair.sensor(60_123, 49_000, 300);
        require(Float.compare(pair.stock.mFastAmbientLux, pair.candidate.mFastAmbientLux) == 0
                && Float.compare(pair.stock.mSlowAmbientLux, pair.candidate.mSlowAmbientLux) == 0,
                "ideal delayed sample changed filter estimates");
        System.out.printf("delayed_sensor_fast_lux,stock=%.6f,candidate=%.6f%n",
                pair.stock.mFastAmbientLux, pair.candidate.mFastAmbientLux);
        System.out.printf("delayed_sensor_slow_lux,stock=%.6f,candidate=%.6f%n",
                pair.stock.mSlowAmbientLux, pair.candidate.mSlowAmbientLux);
        pair.advance(100_000);
        pair.check("ideal_delayed_sensor");

        Pair outOfOrder = new Pair(4_000, 8_000, 0);
        outOfOrder.sensor(0, 150);
        outOfOrder.sensor(60_000, -1_000, 300);
        outOfOrder.advance(100_000);
        outOfOrder.check("ideal_out_of_order_sensor");

        Pair delayedDispatch = new Pair(4_000, 8_000, 0);
        delayedDispatch.sensor(0, 150);
        delayedDispatch.advance(12_000);
        delayedDispatch.stock.mHandler.dispatchLate(START + 53_777);
        delayedDispatch.candidate.mHandler.dispatchLate(START + 53_777);
        delayedDispatch.sensor(60_123, 49_000, 300);
        System.out.printf("late_dispatch_fast_lux,stock=%.6f,candidate=%.6f%n",
                delayedDispatch.stock.mFastAmbientLux, delayedDispatch.candidate.mFastAmbientLux);
        require(Float.compare(delayedDispatch.stock.mFastAmbientLux,
                delayedDispatch.candidate.mFastAmbientLux) != 0, "expected jitter counterexample missing");
        delayedDispatch.advance(100_000);
        System.out.printf("late_dispatch_brightness_sequence_equal,%b%n", delayedDispatch.outputsMatch());

        Pair zeroDebounce = new Pair(0, 0, 0);
        zeroDebounce.sensor(0, 150);
        zeroDebounce.advance(12_000);
        zeroDebounce.stock.mHandler.dispatchLate(START + 53_777);
        zeroDebounce.candidate.mHandler.dispatchLate(START + 53_777);
        zeroDebounce.sensor(60_123, 49_900, 0);
        zeroDebounce.advance(100_000);
        zeroDebounce.check("zero_debounce_late_dispatch_regression");

        for (int debounce : new int[]{4_000, 1_000, 500, 100, 10}) {
            for (int delay : new int[]{500, 2_500, 5_500, 10_223, 11_123, 18_500}) {
                for (float lux : new float[]{0, 5, 100, 200, 500, 1_000, 3_000, 10_000}) {
                    Pair stress = new Pair(debounce, debounce * 2, 0);
                    stress.sensor(0, 150);
                    stress.advance(12_000);
                    stress.stock.mHandler.dispatchLate(START + 53_777);
                    stress.candidate.mHandler.dispatchLate(START + 53_777);
                    stress.sensor(60_123, 60_123 - delay, lux);
                    stress.advance(100_000);
                    if (!stress.outputsMatch()) {
                        System.out.printf("late_dispatch_counterexample,bright_debounce_ms=%d,"
                                + "delay_ms=%d,sample_lux=%.0f%n", debounce, delay, lux);
                        System.out.println("stock_counterexample_updates," + stress.stock.changes.stream().limit(3).toList());
                        System.out.println("candidate_counterexample_updates," + stress.candidate.changes.stream().limit(3).toList());
                        return;
                    }
                }
            }
        }
        System.out.println("late_dispatch_brightness_counterexample,none_in_grid");
    }

    public static void main(String[] args) {
        System.out.println("scenario,stock_timer_callbacks,candidate_timer_callbacks,stock_display_updates,candidate_display_updates");
        stable();
        thresholdEdges();
        noisy();
        delayedEvents();
        System.out.println("PASS: timer reductions measured; brightness and HBM callback sequences matched on asserted scenarios.");
    }
}
