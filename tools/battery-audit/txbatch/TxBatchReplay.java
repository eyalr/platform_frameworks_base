package com.android.server.alarm;

import static android.app.AlarmManager.FLAG_STANDALONE;

import android.app.AlarmManager;
import android.app.AlarmManager.OnAlarmListener;
import android.content.Context;
import android.os.Handler;
import android.os.Message;
import android.os.Process;
import android.os.SystemClock;

import com.android.internal.util.WakeupMessage;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import java.util.function.Function;
import java.util.function.Supplier;

public final class TxBatchReplay {
    static final long SECOND = 1000;
    static final long HOUR = 60 * 60 * SECOND;
    static final long START = 1000;
    static final long T1 = START + 4 * HOUR;
    static final long T2 = START + 7 * HOUR;
    static final long EXPIRY = START + 8 * HOUR;
    static final long SHARED = T1 - 60 * SECOND;
    static final DhcpPacket LONG_LEASE = new DhcpPacket(8 * HOUR, null, null);
    static final String RENEW = "DhcpClient.test.RENEW";
    static final String REBIND = "DhcpClient.test.REBIND";
    static final String LEASE_EXPIRY = "DhcpClient.test.EXPIRY";

    public static final class Kernel {
        final AlarmStore store;
        final TreeMap<Long, List<Runnable>> events = new TreeMap<>();
        final List<Long> wakes = new ArrayList<>();
        final List<Long> wifiTx = new ArrayList<>();

        Kernel(Supplier<AlarmStore> store) {
            this.store = store.get();
            SystemClock.now = START;
            Process.uid = 1073;
        }

        public void add(String tag, long earliest, long latest, boolean wakeup, boolean standalone,
                OnAlarmListener listener) {
            store.add(new Alarm(tag, earliest, latest, wakeup, standalone ? FLAG_STANDALONE : 0,
                    listener));
        }

        public void cancel(OnAlarmListener listener) {
            store.remove(a -> a.listener == listener);
        }

        void addWifiAlarm(long earliest, long latest, boolean standalone) {
            add("Other.Wifi", earliest, latest, true, standalone, () -> wifiTx.add(SystemClock.now));
        }

        void at(long when, Runnable action) {
            events.computeIfAbsent(when, unused -> new ArrayList<>()).add(action);
        }

        Alarm requireAlarm(String tag) {
            return store.asList().stream().filter(a -> a.times.tag().equals(tag)).findFirst()
                    .orElseThrow(() -> new AssertionError("Missing alarm " + tag));
        }

        void expectAlarm(String tag, long earliest, long latest, boolean standalone) {
            Alarm alarm = requireAlarm(tag);
            same(earliest, alarm.getWhenElapsed(), tag + " earliest");
            same(latest, alarm.getMaxWhenElapsed(), tag + " latest");
            same(standalone, (alarm.flags & FLAG_STANDALONE) != 0, tag + " standalone");
        }

        void run(long until) {
            while (true) {
                long nextWake = store.getNextWakeupDeliveryTime();
                long nextEvent = events.isEmpty() ? Long.MAX_VALUE : events.firstKey();
                if (nextWake == 0) nextWake = Long.MAX_VALUE;
                long next = Math.min(nextWake, nextEvent);
                if (next > until) {
                    SystemClock.now = until;
                    return;
                }
                if (next < SystemClock.now) throw new AssertionError("Time reversal at " + next);
                SystemClock.now = next;
                if (nextEvent == next) {
                    for (Runnable event : events.pollFirstEntry().getValue()) event.run();
                }
                if (nextWake == next && (wakes.isEmpty() || wakes.get(wakes.size() - 1) != next)) {
                    wakes.add(next);
                }
                for (Alarm alarm : store.removePendingAlarms(next)) alarm.listener.onAlarm();
            }
        }

        int radioBursts(long tailMs) {
            long previous = Long.MIN_VALUE / 2;
            int bursts = 0;
            for (long tx : wifiTx.stream().sorted().toList()) {
                if (tx - previous > tailMs) bursts++;
                previous = tx;
            }
            return bursts;
        }
    }

    static void same(Object expected, Object actual, String description) {
        if (!expected.equals(actual)) {
            throw new AssertionError(description + ": expected " + expected + ", actual " + actual);
        }
    }

    record Variant(String name, Function<Kernel, Fixture> client, boolean candidate) {}

    record Result(int deviceWakeTimes, int radioBursts, int requests, List<Long> renewTimes) {
        static Result from(Kernel kernel, Fixture client) {
            return new Result(kernel.wakes.size(), kernel.radioBursts(3 * SECOND),
                    client.requests.size(), List.copyOf(client.requests));
        }
    }

    static Result pairedTraffic(Supplier<AlarmStore> store, Variant variant, boolean standalone,
            boolean disconnect, boolean preAction) {
        Kernel kernel = new Kernel(store);
        Fixture client = variant.client.apply(kernel);
        client.mRegisteredForPreDhcpNotification = preAction;
        kernel.addWifiAlarm(standalone ? SHARED : SHARED - SECOND, SHARED, standalone);
        client.bind(LONG_LEASE);
        kernel.expectAlarm(RENEW, variant.candidate ? T1 - 120 * SECOND : T1,
                T1, !variant.candidate);
        kernel.expectAlarm(REBIND, T2, T2, true);
        kernel.expectAlarm(LEASE_EXPIRY, EXPIRY, EXPIRY, true);
        if (disconnect) kernel.at(T1 - SECOND, client::stop);
        kernel.run(T1 + SECOND);
        if (variant.candidate && !standalone && !disconnect) {
            long ack = SHARED + Fixture.ACK_DELAY + (preAction ? Fixture.PRE_ACTION_DELAY : 0);
            long next = ack + 4 * HOUR;
            kernel.expectAlarm(RENEW, next, next, true);
        }
        return Result.from(kernel, client);
    }

    static void exactAndNoPartnerControls(Supplier<AlarmStore> store, Variant variant) {
        for (long duration : new long[] {0, 30 * SECOND, 2 * HOUR - 1, 2 * HOUR,
                30 * HOUR, 0xfffffffeL * SECOND}) {
            Kernel kernel = new Kernel(store);
            Fixture client = variant.client.apply(kernel);
            client.bind(new DhcpPacket(duration, null, null));
            if (duration == 0) {
                same(0, kernel.store.size(), "infinite lease");
                continue;
            }
            long t1 = START + duration / 2;
            long window = variant.candidate && duration >= 2 * HOUR
                    ? Math.min(120 * SECOND, duration / 64) : 0;
            kernel.expectAlarm(RENEW, t1 - window, t1, window == 0);
            long t2 = START + duration * 7 / 8;
            kernel.expectAlarm(REBIND, t2, t2, true);
            kernel.expectAlarm(LEASE_EXPIRY, START + duration, START + duration, true);
            kernel.run(t1 + SECOND);
            same(List.of(t1), client.requests, "no partner alarm");
        }

        for (DhcpPacket packet : List.of(new DhcpPacket(8 * HOUR, 1000, null),
                new DhcpPacket(8 * HOUR, null, 7000), new DhcpPacket(8 * HOUR, 1000, 7000),
                new DhcpPacket(8 * HOUR, 0, null))) {
            Kernel kernel = new Kernel(store);
            Fixture client = variant.client.apply(kernel);
            client.bind(packet);
            kernel.expectAlarm(RENEW, T1, T1, true);
        }

        Kernel wiredKernel = new Kernel(store);
        Fixture wired = variant.client.apply(wiredKernel);
        wired.mConfiguration.isWifi = false;
        wired.bind(LONG_LEASE);
        wiredKernel.expectAlarm(RENEW, T1, T1, true);

        Kernel nonCoreKernel = new Kernel(store);
        Process.uid = Process.FIRST_APPLICATION_UID;
        Fixture nonCore = variant.client.apply(nonCoreKernel);
        nonCore.bind(LONG_LEASE);
        nonCoreKernel.expectAlarm(RENEW, T1, T1, true);

        Kernel awakeKernel = new Kernel(store);
        Fixture awake = variant.client.apply(awakeKernel);
        awake.bind(LONG_LEASE);
        awakeKernel.add("Nonwakeup", SHARED, SHARED, false, false, () -> {});
        awakeKernel.at(SHARED, () -> {});
        awakeKernel.run(T1 + SECOND);
        same(List.of(T1), awake.requests, "CPU awake without eligible wakeup");
        same(List.of(T1), awakeKernel.wakes, "non-wakeup partner");

        Kernel delayedKernel = new Kernel(store);
        Fixture delayed = variant.client.apply(delayedKernel);
        delayed.mRegisteredForPreDhcpNotification = true;
        delayed.preActionDelay = 6 * SECOND;
        delayedKernel.addWifiAlarm(SHARED - SECOND, SHARED, false);
        delayed.bind(LONG_LEASE);
        delayedKernel.run(T1 + 10 * SECOND);
        same(variant.candidate ? 1 : 2, delayedKernel.wakes.size(), "delayed DHCP wake timestamps");
        same(2, delayedKernel.radioBursts(3 * SECOND), "delayed DHCP is outside the modeled tail");
    }

    static void repeatControl(Supplier<AlarmStore> store, Variant variant, boolean earlyPhase) {
        Kernel repeatKernel = new Kernel(store);
        Fixture repeating = variant.client.apply(repeatKernel);
        repeating.bind(LONG_LEASE);
        for (int i = 0; i < 6; i++) {
            long steadyT1 = T1 + i * (4 * HOUR + Fixture.ACK_DELAY);
            long paired = (earlyPhase || i == 0) ? steadyT1 - 60 * SECOND : steadyT1;
            repeatKernel.addWifiAlarm(paired - SECOND, paired, false);
        }
        repeatKernel.run(T1 + 21 * HOUR);
        same(6, repeating.requests.size(), "equal count on long active trace");
        long advance = variant.candidate ? T1 - SHARED : 0;
        for (int i = 0; i < 6; i++) {
            same(T1 - advance + i * (4 * HOUR + Fixture.ACK_DELAY), repeating.requests.get(i),
                    "one bounded phase advance on successful renewals");
        }
        int expectedBursts = earlyPhase ? (variant.candidate ? 6 : 12)
                : (variant.candidate ? 11 : 7);
        same(expectedBursts, repeatKernel.wakes.size(), "periodic wake timestamps");
        same(expectedBursts, repeatKernel.radioBursts(3 * SECOND), "periodic radio bursts");
        System.out.printf("  %s steady trace (%s phase): %d requests, %d wake times, "
                        + "%d radio bursts%n",
                variant.name, earlyPhase ? "early" : "original", repeating.requests.size(),
                repeatKernel.wakes.size(), repeatKernel.radioBursts(3 * SECOND));
    }

    static void failureControl(Supplier<AlarmStore> store, Variant variant) {
        Kernel failedKernel = new Kernel(store);
        Fixture failed = variant.client.apply(failedKernel);
        failed.respond = false;
        failed.bind(LONG_LEASE);
        failedKernel.addWifiAlarm(SHARED - SECOND, SHARED, false);
        failedKernel.run(EXPIRY);
        long first = variant.candidate ? SHARED : T1;
        same(first, failed.requests.get(0), "initial unanswered renewal");
        same(first + (T2 - first) / 2, failed.requests.get(1), "slow renewal retry");
        same(T2, failed.reboundAt, "unanswered lease rebind deadline");
        same(EXPIRY, failed.expiredAt, "unanswered lease expiry");
        same(16, failed.requests.size(), "unanswered slow-retry request count");
        System.out.printf("  %s unanswered trace: %d requests, %d wake times, %d radio bursts%n",
                variant.name, failed.requests.size(), failedKernel.wakes.size(),
                failedKernel.radioBursts(3 * SECOND));
    }

    static void raceAndRoamControls(Supplier<AlarmStore> store, Variant variant) {
        Kernel stoppedKernel = new Kernel(store);
        Fixture stopped = variant.client.apply(stoppedKernel);
        stopped.bind(LONG_LEASE);
        stoppedKernel.addWifiAlarm(SHARED - SECOND, SHARED, false);
        stoppedKernel.at(SHARED - 2 * SECOND, stopped::stop);
        stoppedKernel.run(EXPIRY);
        same(List.of(), stopped.requests, "stopped before the compatible wake");
        same(0, stoppedKernel.store.size(), "all lease alarms canceled");

        Kernel roamKernel = new Kernel(store);
        Fixture roam = variant.client.apply(roamKernel);
        roam.bind(LONG_LEASE);
        roamKernel.at(SHARED, roam::refresh);
        roamKernel.run(T1 + SECOND);
        same(List.of(SHARED), roam.requests, "roam refresh is immediate and has no stale renewal");
        long next = SHARED + Fixture.ACK_DELAY + 4 * HOUR;
        roamKernel.expectAlarm(RENEW, next, next, true);

        if (!variant.candidate) return;

        // Model a Binder callback already posted to the DHCP Handler at the time of stop.
        // Deliver it after another configuration has created a new listener.
        Kernel raceKernel = new Kernel(store);
        Fixture race = variant.client.apply(raceKernel);
        race.bind(LONG_LEASE);
        SystemClock.now = T1;
        Alarm stale = raceKernel.store.removePendingAlarms(T1).get(0);
        same(RENEW, stale.times.tag(), "captured pending renewal");
        race.stop();
        race.bind(LONG_LEASE);
        stale.listener.onAlarm();
        same(List.of(), race.requests, "stale callback after stop and restart");
        raceKernel.run(T1 + 4 * HOUR + SECOND);
        same(List.of(T1 + 4 * HOUR), race.requests, "restart armed new renewal");
    }

    public static void main(String[] args) {
        List<Variant> variants = List.of(new Variant("upstream", Upstream::new, false),
                new Variant("previous", Previous::new, false),
                new Variant("candidate", Candidate::new, true));
        for (Supplier<AlarmStore> store : List.<Supplier<AlarmStore>>of(
                UpstreamAlarmStore::new, PreviousAlarmStore::new)) {
            System.out.println(store.get().getName());
            for (Variant variant : variants) {
                boolean changed = variant.candidate;
                Result compatible = pairedTraffic(store, variant, false, false, true);
                Result standalone = pairedTraffic(store, variant, true, false, false);
                Result disconnect = pairedTraffic(store, variant, false, true, false);
                same(new Result(changed ? 1 : 2, changed ? 1 : 2, 1,
                                List.of((changed ? SHARED : T1) + Fixture.PRE_ACTION_DELAY)),
                        compatible, variant.name + " compatible Wi-Fi partner");
                same(new Result(2, 2, 1, List.of(T1)), standalone, variant.name + " standalone");
                same(new Result(1, 1, changed ? 1 : 0, changed ? List.of(SHARED) : List.of()),
                        disconnect, variant.name + " disconnect");
                System.out.printf("  %s compatible: %s%n", variant.name, compatible);
                System.out.printf("  %s standalone: %s%n", variant.name, standalone);
                System.out.printf("  %s disconnect: %s%n", variant.name, disconnect);
                exactAndNoPartnerControls(store, variant);
                repeatControl(store, variant, true);
                repeatControl(store, variant, false);
                failureControl(store, variant);
                raceAndRoamControls(store, variant);
            }
        }
        System.out.println("PASS");
    }
}

final class DhcpPacket {
    final long leaseMs;
    final Integer mT1;
    final Integer mT2;

    DhcpPacket(long leaseMs, Integer t1, Integer t2) {
        this.leaseMs = leaseMs;
        mT1 = t1;
        mT2 = t2;
    }

    long getLeaseTimeMillis(int defaultMinimumLease) {
        return leaseMs;
    }
}

final class DhcpResults {}

// Retain the alarm tag derived from the production class name.
final class DhcpClient {}

abstract class Fixture {
    static final long ACK_DELAY = 80;
    static final long PRE_ACTION_DELAY = 30;
    static final int CMD_RENEW_DHCP = 1;
    static final int CMD_REBIND_DHCP = 2;
    static final int CMD_EXPIRE_DHCP = 3;
    static final int CMD_KICK = 4;
    static final int CMD_REFRESH_LINKADDRESS = 5;
    static final int CMD_CLEAR_LINKADDRESS = 6;
    static final boolean HANDLED = true;
    static final boolean NOT_HANDLED = false;
    static final String TAG = "DhcpClient";
    static final String CONFIG_MINIMUM_LEASE = "minimum";
    static final int DEFAULT_MINIMUM_LEASE = 60;

    enum State { BOUND, WAITING, RENEWING, REBINDING, REFRESHING, STOPPED }
    static final State mWaitBeforeRenewalState = State.WAITING;
    static final State mDhcpRenewingState = State.RENEWING;
    static final State mDhcpRebindingState = State.REBINDING;
    static final State mDhcpRefreshingAddressState = State.REFRESHING;

    static final class Configuration { boolean isWifi = true; }
    static final class Dependencies {
        int getIntDeviceConfig(String config, int fallback) { return fallback; }
    }

    final Configuration mConfiguration = new Configuration();
    final Dependencies mDependencies = new Dependencies();
    final String mIfaceName = "test";
    final TxBatchReplay.Kernel kernel;
    final AlarmManager mAlarmManager;
    final Context mContext;
    final Handler handler = new Handler(this::handle);
    final List<Long> requests = new ArrayList<>();
    WakeupMessage mRenewAlarm;
    WakeupMessage mRebindAlarm;
    WakeupMessage mExpiryAlarm;
    WakeupMessage mKickAlarm;
    DhcpResults mDhcpLease;
    DhcpResults mOffer;
    boolean mRegisteredForPreDhcpNotification;
    long preActionDelay = PRE_ACTION_DELAY;
    boolean respond = true;
    long reboundAt;
    long expiredAt;
    State state = State.BOUND;
    private int generation;

    Fixture(TxBatchReplay.Kernel kernel) {
        this.kernel = kernel;
        mAlarmManager = new AlarmManager(kernel);
        mContext = new Context(mAlarmManager);
    }

    abstract void bind(DhcpPacket packet);
    abstract void ack(DhcpPacket packet);
    abstract void exitBound();
    abstract void exitHaveLease();
    abstract boolean processBound(Message message);
    abstract boolean processRenewing(Message message);
    abstract void scheduleKick();
    abstract void scheduleSlowKick(long target);
    abstract long t2();
    abstract long expiry();

    void acceptDhcpResults(DhcpResults results, String reason) { mDhcpLease = results; }
    void sendMessageToController(int what) {}
    boolean processMessage(Message message) { return NOT_HANDLED; }
    boolean isSlowRetransmissionEnabled() { return true; }
    void scheduleFastKick() { throw new AssertionError("Unexpected fast retry"); }
    Handler getHandler() { return handler; }
    Message obtainMessage(int what) { return handler.obtainMessage(what, 0, 0, null); }

    void handle(int what) {
        if (state == State.STOPPED) return;
        if (what == CMD_EXPIRE_DHCP) {
            expiredAt = SystemClock.now;
            stop();
        } else if (what == CMD_KICK) {
            sendRequest();
        } else if (state == State.BOUND) {
            processBound(obtainMessage(what));
        } else if (state == State.RENEWING) {
            processRenewing(obtainMessage(what));
        }
    }

    void transitionTo(State next) {
        switch (state) {
            case BOUND -> exitBound();
            case RENEWING, REBINDING, REFRESHING -> mKickAlarm.cancel();
            default -> {}
        }
        state = next;
        int epoch = ++generation;
        if (next == State.WAITING) {
            kernel.at(SystemClock.now + preActionDelay, () -> {
                if (epoch == generation) transitionTo(State.RENEWING);
            });
        } else {
            if (next == State.REBINDING) reboundAt = SystemClock.now;
            sendRequest();
        }
    }

    void sendRequest() {
        requests.add(SystemClock.now);
        kernel.wifiTx.add(SystemClock.now);
        if (state == State.RENEWING) scheduleKick();
        if (state == State.REBINDING) scheduleSlowKick(expiry());
        if (respond) {
            int epoch = generation;
            kernel.at(SystemClock.now + ACK_DELAY, () -> {
                if (epoch != generation) return;
                mKickAlarm.cancel();
                state = State.BOUND;
                ack(TxBatchReplay.LONG_LEASE);
            });
        }
    }

    void refresh() { handle(CMD_REFRESH_LINKADDRESS); }

    void stop() {
        if (state == State.BOUND) exitBound();
        mKickAlarm.cancel();
        exitHaveLease();
        state = State.STOPPED;
        generation++;
    }
}
