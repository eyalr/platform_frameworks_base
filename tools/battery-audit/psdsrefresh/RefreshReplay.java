import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

public final class RefreshReplay {
    private static final int LONG_TERM = GnssPsdsDownloader.LONG_TERM_PSDS_SERVER_INDEX;
    private static final int REALTIME = 3;
    private static final int PAYLOAD = 65_536;
    private static final long RETRY = PsdsHost.FIRST_RETRY;
    private static final long PERIOD = GnssPsdsDownloader.PSDS_INTERVAL;
    private static final long RECONNECT = RETRY + 12_000;
    private static final long SHARED_EXCHANGE = RECONNECT - 50;

    private enum LaterDemand { NONE, BEFORE_RETRY, AFTER_RETRY }

    private static void check(boolean value, String message) {
        PsdsHost.require(value, message);
    }

    private static void emit(String scenario, String arm, Fixture fixture, long start,
            boolean warmReconnect) {
        int requests = 0;
        long payloadBytes = 0;
        List<Fixture.Transfer> events = new ArrayList<>(fixture.attempts);
        if (warmReconnect) {
            events.add(new Fixture.Transfer(SHARED_EXCHANGE, fixture.transport, 128));
            events.sort(Comparator.comparingLong(Fixture.Transfer::elapsed));
        }
        for (Fixture.Transfer transfer : events) {
            if (transfer.elapsed() < start) continue;
            long time = transfer.elapsed() - start;
            check(time < 590_000, "bounded elapsed time");
            // Synthetic transfer durations are model inputs, independent of payload bytes.
            boolean sharedExchange = warmReconnect && transfer.elapsed() == SHARED_EXCHANGE;
            long duration = sharedExchange ? 1 : transfer.bytes() == 0 ? 100 : 200;
            System.out.printf("%s,%s,%d,%d,%d,network%n",
                    scenario, arm, time, duration, transfer.bytes());
            if (!sharedExchange) {
                payloadBytes += transfer.bytes();
                requests++;
            }
        }
        System.err.printf("%s %s: %d requests, %d application payload bytes%n",
                scenario, arm, requests, payloadBytes);
    }

    private static void offlineRetry(Fixture fixture, String arm, LaterDemand demand,
            boolean newerSuccess) {
        boolean candidate = arm.equals("candidate");
        fixture.plan(REALTIME, -1, newerSuccess ? PAYLOAD : -1,
                demand == LaterDemand.NONE ? PAYLOAD : PAYLOAD + 7);
        fixture.begin(REALTIME);
        fixture.worker();
        check(fixture.mHandler.deadlines().equals(List.of(RETRY)), "initial retry moved");

        fixture.now = RETRY - 200;
        fixture.begin(REALTIME);
        fixture.beforeReturningDownload = () -> {
            // The newer worker has obtained the bytes while online. Finish processing them
            // after the old retry independently sees that the connection has gone down.
            fixture.now = RETRY;
            fixture.connected(false);
            if (demand == LaterDemand.BEFORE_RETRY) fixture.begin(REALTIME);
            fixture.mHandler.take(RETRY).callback().run();
            if (demand == LaterDemand.AFTER_RETRY) fixture.begin(REALTIME);
            check(fixture.isPendingDownload(REALTIME), "live retry went missing while offline");
        };
        fixture.worker();
        fixture.advance(RETRY);
        boolean reconnectNeeded = !candidate || demand != LaterDemand.NONE || !newerSuccess;
        check(fixture.isPendingDownload(REALTIME) == reconnectNeeded,
                "success retired the wrong pending request");
        fixture.now = RECONNECT;
        fixture.connected(true);
        fixture.advance(fixture.now);
        check(fixture.downloads.size() == (reconnectNeeded ? 3 : 2), "reconnect request count");
        check(fixture.injected.size() == (newerSuccess && reconnectNeeded ? 2 : 1),
                "injection count");
        check(Arrays.equals(fixture.injectedData.getFirst(), LoopbackPsds.payload(PAYLOAD)),
                "lost first successful payload");
        if (newerSuccess && reconnectNeeded) {
            int bytes = demand == LaterDemand.NONE ? PAYLOAD : PAYLOAD + 7;
            check(Arrays.equals(fixture.injectedData.getLast(), LoopbackPsds.payload(bytes)),
                    "lost or replaced reconnect payload");
        }
        PsdsHost.lockAccounting(fixture);
        String scenario;
        if (demand != LaterDemand.NONE) {
            scenario = "psds_late_explicit_" + demand.name().toLowerCase(Locale.ROOT);
        } else {
            scenario = newerSuccess ? "psds_offline_retry_redundant" : "psds_offline_retry_required";
        }
        emit(scenario, arm, fixture, 0, false);
        if (scenario.equals("psds_offline_retry_redundant")) {
            emit("psds_offline_retry_warm_reconnect", arm, fixture, 0, true);
        }
    }

    private static void await(CountDownLatch latch) {
        try {
            check(latch.await(10, TimeUnit.SECONDS), "timed out waiting for PSDS fixture");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new AssertionError(e);
        }
    }

    private static void dequeuedPeriodic(Fixture fixture, String arm) throws Exception {
        boolean candidate = arm.equals("candidate");
        fixture.mContext.pm.watch = true;
        fixture.mGnssConfiguration.periodic = true;
        fixture.plan(LONG_TERM, PAYLOAD, PAYLOAD + 1, PAYLOAD + 1);
        fixture.begin(LONG_TERM);
        fixture.worker();
        fixture.advance(0);
        check(fixture.mHandler.deadlines().equals(List.of(PERIOD)), "first period moved");

        fixture.now = PERIOD - 200;
        fixture.begin(LONG_TERM);
        CountDownLatch connectivityChecked = new CountDownLatch(1);
        CountDownLatch workerDone = new CountDownLatch(1);
        fixture.mNetworkConnectivityHandler.afterConnectivityCheck = () -> {
            connectivityChecked.countDown();
            await(workerDone);
        };
        FutureTask<Void> periodicDispatch = new FutureTask<>(() -> {
            fixture.mHandler.take(PERIOD).callback().run();
            return null;
        });
        fixture.beforeReturningDownload = () -> {
            fixture.now = PERIOD;
            new Thread(periodicDispatch, "Dequeued PSDS callback").start();
            // The callback has run its connectivity query outside mLock, and will reach
            // the lock after this worker finishes and replaces the 24-hour schedule.
            await(connectivityChecked);
        };
        fixture.worker();
        workerDone.countDown();
        periodicDispatch.get(10, TimeUnit.SECONDS);
        if (!fixture.workers.isEmpty()) fixture.worker();
        fixture.advance(PERIOD);
        check(fixture.injected.size() == (candidate ? 2 : 3), "obsolete periodic ran");
        for (byte[] data : fixture.injectedData.subList(1, fixture.injectedData.size())) {
            check(Arrays.equals(data, LoopbackPsds.payload(PAYLOAD + 1)),
                    "new payload differs at the periodic race");
        }
        check(fixture.mHandler.deadlines().equals(List.of(2 * PERIOD)), "replacement period moved");
        PsdsHost.lockAccounting(fixture);
        emit("psds_watch_periodic_dequeued", arm, fixture, PERIOD - 200, false);

        // A still-current next-day callback must download the newly returned bytes.
        fixture.plan(LONG_TERM, PAYLOAD + 19);
        fixture.advance(2 * PERIOD);
        check(Arrays.equals(fixture.injectedData.getLast(), LoopbackPsds.payload(PAYLOAD + 19)),
                "current callback lost or changed");
        check(fixture.mHandler.deadlines().equals(List.of(3 * PERIOD)), "third period moved");
        PsdsHost.lockAccounting(fixture);
    }

    private static void suite(String arm, Supplier<Fixture> factory) throws Exception {
        offlineRetry(factory.get(), arm, LaterDemand.NONE, true);
        offlineRetry(factory.get(), arm, LaterDemand.NONE, false);
        offlineRetry(factory.get(), arm, LaterDemand.BEFORE_RETRY, true);
        offlineRetry(factory.get(), arm, LaterDemand.AFTER_RETRY, true);
        dequeuedPeriodic(factory.get(), arm);
    }

    private static Fixture withLoopback(Fixture fixture, LoopbackPsds server) {
        fixture.fetchPayload = server::fetch;
        return fixture;
    }

    public static void main(String[] args) throws Exception {
        System.out.println("scenario,arm,time_ms,duration_ms,bytes,kind");
        try (LoopbackPsds server = new LoopbackPsds()) {
            suite("upstream", () -> withLoopback(new Stock(), server));
            suite("fork", () -> withLoopback(new Previous(), server));
            suite("candidate", () -> withLoopback(new Candidate(), server));
        }
    }
}
