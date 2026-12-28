public class Eligibility {
    // INSERT MINIMUM
    // INSERT HISTORY_FIELD

    private static class Injector {
        long elapsed;
        long uptime;
        long awakeDelayAfterNextClockRead;

        long getElapsedRealtime() {
            return readClock(elapsed);
        }

        long getUptimeMillis() {
            return readClock(uptime);
        }

        void advanceAwake(long duration) {
            elapsed += duration;
            uptime += duration;
        }

        private long readClock(long value) {
            // The read captured its value before the thread was descheduled.
            advanceAwake(awakeDelayAfterNextClockRead);
            awakeDelayAfterNextClockRead = 0;
            return value;
        }
    }

    private static class Listener {
        boolean active;
    }

    private static class Constants {
        boolean USE_NON_WAKE_UP_DEEP_ALARMS;
    }

    private final Injector mInjector = new Injector();
    private final Listener mMotionListener = new Listener();
    private final Constants mConstants = new Constants();
    private boolean mScreenOn;
    private boolean mCharging;

    // INSERT CONTROLLER_METHODS

    private void enterIdlePending(long delay) {
        // INSERT SNAPSHOT
    }

    private boolean enterSensing() {
        // INSERT CHECK_AND_CLEAR
        return allowSuspend;
    }

    private void reset() {
        // INSERT RESET
    }

    public static void main(String[] args) {
        for (int flags = 0; flags < 16; flags++) {
            for (long delay : new long[] {0, 15_000}) {
                for (long sleep : new long[] {0, 1_000, 5_000, 5_999, 6_000, 6_001}) {
                    new Eligibility().run(flags, delay, sleep);
                }
            }
        }
        new Eligibility().runWithClockReadPause(true);
        new Eligibility().runWithClockReadPause(false);
    }

    private void run(int flags, long delay, long sleep) {
        mScreenOn = (flags & 1) != 0;
        mCharging = (flags & 2) != 0;
        mMotionListener.active = (flags & 4) != 0;
        mConstants.USE_NON_WAKE_UP_DEEP_ALARMS = (flags & 8) != 0;
        // Time spent asleep before entering idle pending must not count.
        mInjector.elapsed = 10_000;
        mInjector.uptime = 3_000;
        require(!enterSensing(), "eligible without an idle-pending snapshot");
        enterIdlePending(delay);
        long elapsed = Math.max(delay, sleep);
        mInjector.elapsed += elapsed;
        mInjector.uptime += elapsed - sleep;
        boolean expected = flags == 4 && delay > 0 && sleep >= 6_000;
        require(enterSensing() == expected, "unexpected eligibility: flags=" + flags
                + " delay=" + delay + " sleep=" + sleep);
        require(!enterSensing(), "eligible after consuming an idle-pending snapshot");

        enterIdlePending(15_000);
        mInjector.elapsed += 15_000;
        mInjector.uptime += 5_000;
        reset();
        require(!enterSensing(), "eligible after controller reset");
    }

    private void runWithClockReadPause(boolean pauseAtEntry) {
        mMotionListener.active = true;
        mInjector.elapsed = 10_000;
        mInjector.uptime = 3_000;
        if (pauseAtEntry) {
            mInjector.awakeDelayAfterNextClockRead = 6_200;
        }
        enterIdlePending(15_000);
        mInjector.advanceAwake(15_000);
        if (!pauseAtEntry) {
            mInjector.awakeDelayAfterNextClockRead = 6_200;
        }
        String position = pauseAtEntry ? "idle-pending entry" : "sensing entry";
        require(!enterSensing(), "awake pause at " + position + " counted as suspend");
        require(mInjector.awakeDelayAfterNextClockRead == 0, "pause was not injected at " + position);
    }

    private static void require(boolean valid, String message) {
        if (!valid) {
            throw new AssertionError(message);
        }
    }
}
