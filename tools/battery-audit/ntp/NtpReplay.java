package com.android.server.timedetector;

import android.net.Network;
import android.os.SystemClock;
import android.util.NtpTrustedTime;
import com.android.server.location.gnss.GnssFixture;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.net.InetSocketAddress;
import java.net.URI;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.Queue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

public class NtpReplay {
    private static final Network WIFI = new Network("wifi");
    private static final Network CELL = new Network("cellular");
    private static final long BOOT = 2 * GnssFixture.freshnessLimit();
    private static final int NORMAL = 18 * 60 * 60 * 1000;
    private static final int SHORT = 60 * 1000;
    private static final InetSocketAddress ADDRESS = new InetSocketAddress("127.0.0.1", 123);
    private static final AtomicReference<Throwable> WORKER_ERROR = new AtomicReference<>();

    record Outcome(boolean success, long resultAge) {}
    record Query(Network network, long started, long finished, boolean success) {}

    private static class Time extends NtpTrustedTime {
        volatile Network defaultNetwork;
        final Queue<Outcome> outcomes = new ArrayDeque<>();
        final List<Query> queries = new ArrayList<>();
        final CountDownLatch firstQueryStarted = new CountDownLatch(1);
        final CountDownLatch releaseFirstQuery = new CountDownLatch(1);
        final CountDownLatch gnssRead = new CountDownLatch(1);
        volatile Thread gnssWorker;
        volatile Thread invalidateOnRead;
        boolean holdFirstQuery;

        @Override public Network getDefaultNetwork() { return defaultNetwork; }

        @Override public boolean isNetworkConnected(Network network) { return true; }

        @Override public NtpConfig getNtpConfigInternal() {
            return new NtpConfig(List.of(URI.create("ntp://host.invalid")), Duration.ofSeconds(5));
        }

        @Override public TimeResult getCachedTimeResult() {
            if (Thread.currentThread() == invalidateOnRead) {
                clearCachedTimeResult();
            }
            TimeResult result = super.getCachedTimeResult();
            if (Thread.currentThread().getName().startsWith("Thread-")) {
                gnssWorker = Thread.currentThread();
                gnssRead.countDown();
            }
            return result;
        }

        @Override public NtpQueryResult queryNtpServer(Network network, URI uri, Duration timeout) {
            long started = SystemClock.now;
            if (holdFirstQuery && queries.isEmpty()) {
                firstQueryStarted.countDown();
                await(releaseFirstQuery);
            }
            Outcome outcome = outcomes.remove();
            long elapsed = outcome.success()
                    ? (network == WIFI ? 600 : 150) : timeout.toMillis();
            long finished = started + elapsed;
            SystemClock.now = finished;
            queries.add(new Query(network, started, finished, outcome.success()));
            return outcome.success()
                    ? NtpQueryResult.success(result(finished - outcome.resultAge()))
                    : NtpQueryResult.failure("scripted timeout");
        }
    }

    private static class Callbacks implements NetworkTimeUpdateService.Engine.RefreshCallbacks {
        final List<Long> suggestions = new ArrayList<>();
        long scheduled = -1;

        @Override public void submitSuggestion(NetworkTimeSuggestion suggestion) {
            suggestions.add(suggestion.epoch().elapsedRealtimeMillis());
        }

        @Override public void scheduleNextRefresh(long millis) { scheduled = millis; }
    }

    record Measure(long requests, long cellular, long activations, long tailMillis) {
        Measure plus(Measure other) {
            return new Measure(requests + other.requests, cellular + other.cellular,
                    activations + other.activations, tailMillis + other.tailMillis);
        }
    }
    private static Measure measure(List<Query> queries, int tail) {
        long cellular = 0;
        long activations = 0;
        long tailMillis = 0;
        long activeUntil = Long.MIN_VALUE;
        for (Query query : queries) {
            if (query.network != CELL) {
                continue;
            }
            cellular++;
            long[] stimuli = query.success
                    ? new long[]{query.started, query.finished} : new long[]{query.started};
            for (long packet : stimuli) {
                if (packet > activeUntil) {
                    activations++;
                }
                long newActiveUntil = packet + tail;
                tailMillis += newActiveUntil - Math.max(packet, activeUntil);
                activeUntil = newActiveUntil;
            }
        }
        return new Measure(queries.size(), cellular, activations, tailMillis);
    }

    private static void expect(Object actual, Object expected) {
        if (!expected.equals(actual)) {
            throw new AssertionError("expected " + expected + " but got " + actual);
        }
    }

    private static void await(CountDownLatch latch) {
        try {
            if (!latch.await(5, TimeUnit.SECONDS)) {
                throw new AssertionError("Timed out at a deterministic barrier");
            }
        } catch (InterruptedException e) {
            throw new AssertionError(e);
        }
    }

    private static void requireBlocked(Thread worker) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (worker.getState() != Thread.State.BLOCKED) {
            if (!worker.isAlive() || System.nanoTime() > deadline) {
                throw new AssertionError("Second worker never waited for the refresh lock");
            }
            Thread.sleep(1);
        }
    }

    private static NetworkTimeUpdateService.Engine engine(Time time) {
        return new NetworkTimeUpdateService.EngineImpl(SystemClock::elapsedRealtime,
                NORMAL, SHORT, 3, time);
    }

    private static NtpTrustedTime.TimeResult result(long elapsed) {
        return new NtpTrustedTime.TimeResult(1_700_000_000_000L + elapsed, elapsed, 25, ADDRESS);
    }

    enum Mode { FRESH, FIRST_FAILED, TOO_OLD, FORCE_TIME_DETECTOR, FORCE_DEFAULT, CLEARED }

    private static List<Query> overlap(boolean gnssFirst, Network firstNetwork,
            Network secondNetwork, Mode mode, boolean candidate, boolean staleCache) throws Exception {
        SystemClock.now = BOOT;
        Time time = new Time();
        time.holdFirstQuery = true;
        time.defaultNetwork = firstNetwork;
        if (staleCache) {
            time.setCachedTimeResult(result(BOOT - GnssFixture.freshnessLimit()));
        }
        long firstResultAge = mode == Mode.TOO_OLD
                ? (gnssFirst ? NORMAL : GnssFixture.freshnessLimit()) : 0;
        time.outcomes.add(new Outcome(mode != Mode.FIRST_FAILED, firstResultAge));
        time.outcomes.add(new Outcome(true, 0));

        GnssFixture gnss = new GnssFixture(time, () -> time.defaultNetwork, false);
        NetworkTimeUpdateService.Engine engine = engine(time);
        Callbacks callbacks = new Callbacks();
        Network detectorNetwork = gnssFirst ? secondNetwork : firstNetwork;
        Thread detector = new Thread(() -> {
            if (mode == Mode.FORCE_TIME_DETECTOR) {
                expect(engine.forceRefreshForTests(detectorNetwork, callbacks), true);
            } else if (mode == Mode.FORCE_DEFAULT) {
                expect(time.forceRefresh(), true);
            } else {
                engine.refreshAndRescheduleIfRequired(detectorNetwork, "network available", callbacks);
            }
        }, "time-detector");

        if (gnssFirst) {
            gnss.onNetworkAvailable();
        } else {
            detector.start();
        }
        await(time.firstQueryStarted);
        time.defaultNetwork = secondNetwork;

        if (gnssFirst) {
            detector.start();
        } else {
            gnss.demand();
            await(time.gnssRead);
        }
        try {
            Thread waitingWorker = gnssFirst ? detector : time.gnssWorker;
            requireBlocked(waitingWorker);
            if (mode == Mode.CLEARED) {
                time.invalidateOnRead = waitingWorker;
            }
        } finally {
            time.releaseFirstQuery.countDown();
        }
        detector.join(5000);
        expect(detector.isAlive(), false);
        gnss.finish();
        checkWorkers();

        boolean reused = candidate && (mode == Mode.FRESH || mode == Mode.CLEARED);
        expect(time.queries.size(), reused ? 1 : 2);
        expect(time.queries.get(0).network(), firstNetwork);
        if (!reused) {
            expect(time.queries.get(1).network(), secondNetwork);
        }
        if (mode == Mode.CLEARED) {
            if (gnssFirst) {
                expect(callbacks.suggestions, List.of());
                expect(callbacks.scheduled, SystemClock.now + SHORT);
            } else {
                expect(gnss.injections, List.of());
                expect(gnss.delays(), List.of(GnssFixture.firstRetry()));
            }
        } else if (reused) {
            long latest = time.getCachedTimeResult().getElapsedRealtimeMillis();
            expect(gnss.injections, List.of(latest));
            expect(gnss.delays(), List.of());
            expect(callbacks.suggestions, List.of(latest));
            expect(callbacks.scheduled, latest + NORMAL);
        }
        if (mode == Mode.FORCE_DEFAULT || mode == Mode.FORCE_TIME_DETECTOR) {
            expect(callbacks.scheduled, -1L);
            if (mode == Mode.FORCE_TIME_DETECTOR) {
                expect(callbacks.suggestions,
                        List.of(time.getCachedTimeResult().getElapsedRealtimeMillis()));
            }
        }
        return time.queries;
    }

    private static void checkWorkers() {
        Throwable failure = WORKER_ERROR.getAndSet(null);
        if (failure != null) {
            throw new AssertionError("Worker failed", failure);
        }
    }

    private static void offlineAndFresh() throws Exception {
        SystemClock.now = BOOT;
        Time time = new Time();
        long reference = BOOT - 1;
        time.setCachedTimeResult(result(reference));
        GnssFixture gnss = new GnssFixture(time, () -> time.defaultNetwork, true);
        NetworkTimeUpdateService.Engine engine = engine(time);
        Callbacks callbacks = new Callbacks();
        engine.refreshAndRescheduleIfRequired(null, "offline", callbacks);
        expect(callbacks.scheduled, -1L);
        expect(callbacks.suggestions, List.of());
        gnss.demand();
        gnss.drainInjections();
        expect(gnss.injections, List.of(reference));

        time.defaultNetwork = CELL;
        gnss.onNetworkAvailable();
        gnss.finish();
        expect(gnss.injections, List.of(reference, reference));
        expect(gnss.delays(), List.of(GnssFixture.freshnessLimit()));
        engine.refreshAndRescheduleIfRequired(CELL, "network available", callbacks);
        expect(callbacks.suggestions, List.of(reference));
        expect(callbacks.scheduled, reference + NORMAL);
        expect(time.queries.size(), 0);
    }

    private static void separateIntervalsAndBackoff() throws Exception {
        SystemClock.now = BOOT;
        Time time = new Time();
        time.defaultNetwork = CELL;
        time.setCachedTimeResult(result(BOOT - NORMAL));
        GnssFixture gnss = new GnssFixture(time, () -> time.defaultNetwork, false);
        gnss.demand();
        gnss.finish();
        expect(gnss.injections, List.of(BOOT - NORMAL));

        time.outcomes.add(new Outcome(false, 0));
        NetworkTimeUpdateService.Engine engine = engine(time);
        Callbacks callbacks = new Callbacks();
        engine.refreshAndRescheduleIfRequired(CELL, "at age limit", callbacks);
        expect(time.queries.size(), 1);
        expect(callbacks.scheduled, BOOT + SHORT);
        expect(callbacks.suggestions, List.of());
        expect(time.getLastFailureReason().contains("scripted timeout"), true);

        try (StringWriter writer = new StringWriter()) {
            engine.dump(new PrintWriter(writer));
            expect(writer.toString().contains(
                    "refreshFailureReason=ntp://host.invalid: scripted timeout"), true);
        }
        engine.refreshAndRescheduleIfRequired(CELL, "within short interval", callbacks);
        expect(time.queries.size(), 1);
        expect(callbacks.scheduled, BOOT + SHORT);

        SystemClock.now = BOOT + SHORT;
        time.outcomes.add(new Outcome(true, 0));
        engine.refreshAndRescheduleIfRequired(CELL, "retry", callbacks);
        expect(time.queries.size(), 2);
        expect(callbacks.suggestions, List.of(SystemClock.now));
        expect(callbacks.scheduled, SystemClock.now + NORMAL);

        time.clearCachedTimeResult();
        time.outcomes.add(new Outcome(false, 0));
        time.outcomes.add(new Outcome(false, 0));
        time.outcomes.add(new Outcome(true, 0));
        gnss.demand();
        gnss.finish();
        expect(gnss.delays(), List.of(GnssFixture.firstRetry()));
        SystemClock.now += gnss.delays().get(0);
        gnss.runNextDelayed();
        gnss.finish();
        expect(gnss.delays(), List.of(2 * GnssFixture.firstRetry()));
        SystemClock.now += gnss.delays().get(0);
        gnss.runNextDelayed();
        gnss.finish();
        expect(gnss.delays(), List.of());
        expect(gnss.injections, List.of(BOOT - NORMAL, SystemClock.now));
    }

    public static void main(String[] args) throws Exception {
        Thread.setDefaultUncaughtExceptionHandler((thread, failure) -> {
            WORKER_ERROR.set(failure);
            failure.printStackTrace();
        });
        boolean candidate = args[0].equals("new");
        int rounds = Integer.parseInt(args[1]);
        for (int tail : new int[]{1000, 5000, 10000}) {
            for (boolean gnssFirst : List.of(false, true)) {
                for (Network first : List.of(WIFI, CELL)) {
                    for (Network second : List.of(WIFI, CELL)) {
                        Measure total = new Measure(0, 0, 0, 0);
                        for (int iteration = 0; iteration < rounds; iteration++) {
                            total = total.plus(measure(overlap(gnssFirst, first, second, Mode.FRESH,
                                    candidate, iteration % 2 == 0), tail));
                        }
                        System.out.printf("%s,%s,%s,%s,%d,%d,%d,%d,%d,%d%n", args[0],
                                gnssFirst ? "gnss" : "time_detector", first.transport(),
                                second.transport(), tail, rounds, total.requests(), total.cellular(),
                                total.activations(), total.tailMillis());
                    }
                }
            }
        }
        for (boolean gnssFirst : List.of(false, true)) {
            overlap(gnssFirst, WIFI, CELL, Mode.FIRST_FAILED, candidate, true);
            overlap(gnssFirst, WIFI, CELL, Mode.TOO_OLD, candidate, true);
            if (candidate) {
                overlap(gnssFirst, WIFI, CELL, Mode.CLEARED, true, true);
            }
        }
        overlap(true, WIFI, CELL, Mode.FORCE_TIME_DETECTOR, candidate, true);
        overlap(true, WIFI, CELL, Mode.FORCE_DEFAULT, candidate, true);
        offlineAndFresh();
        separateIntervalsAndBackoff();
        System.err.printf("%s: failure, age boundary, force, offline, fresh cache, backoff passed%n",
                args[0]);
        if (candidate) {
            System.err.println("new: both lost-cache retry controls passed");
        }
    }
}
