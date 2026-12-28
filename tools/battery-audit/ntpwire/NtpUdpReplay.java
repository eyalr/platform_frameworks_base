package com.android.server.timedetector;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.EventLogTags;
import android.net.Network;
import android.os.SystemClock;
import android.util.NtpTrustedTime;

import com.android.server.location.gnss.GnssFixture;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Exercises GNSS injection and the timedetector engine through the real SNTP client. */
public final class NtpUdpReplay {
    private static final int PACKET_SIZE = 48;
    private static final int REQUEST_TIMESTAMP = 40;
    private static final int TIMEOUT_MILLIS = 5_000;
    private static final Network GNSS_NETWORK = new Network("gnss");
    private static final Network TIME_NETWORK = new Network("timedetector");

    private enum Scenario { SUCCESS, REJECTED_REPLY, NO_REPLY }

    private static final class LoopbackServer implements AutoCloseable {
        private final DatagramSocket socket;
        int requests;
        int replies;

        LoopbackServer() throws Exception {
            InetAddress loopback = InetAddress.getByAddress(new byte[]{127, 0, 0, 1});
            socket = new DatagramSocket(new InetSocketAddress(loopback, 0));
            socket.setSoTimeout(TIMEOUT_MILLIS);
        }

        URI serverUri() {
            return URI.create("ntp://127.0.0.1:" + socket.getLocalPort());
        }

        DatagramPacket receive() throws Exception {
            byte[] input = new byte[PACKET_SIZE + 1];
            DatagramPacket packet = new DatagramPacket(input, input.length);
            socket.receive(packet);
            require(packet.getLength() == PACKET_SIZE && packet.getAddress().isLoopbackAddress(),
                    "expected a 48-byte localhost request");
            require((input[0] & 7) == 3, "expected an SNTP client request");
            requests++;
            return packet;
        }

        void reply(DatagramPacket request, boolean synchronizedClock) throws Exception {
            byte[] response = new byte[PACKET_SIZE];
            int leapIndicator = synchronizedClock ? 0 : 3;
            response[0] = (byte) (leapIndicator << 6 | 3 << 3 | 4);
            response[1] = 1;
            // Echo the request timestamp as the origin, with a zero-duration server exchange.
            for (int offset : new int[]{16, 24, 32, 40}) {
                System.arraycopy(request.getData(), REQUEST_TIMESTAMP, response, offset, 8);
            }
            socket.send(new DatagramPacket(response, response.length, request.getSocketAddress()));
            replies++;
        }

        void expectNoFurtherRequests() throws Exception {
            socket.setSoTimeout(25);
            try {
                receive();
                throw new AssertionError("unexpected extra SNTP request");
            } catch (SocketTimeoutException expected) {
                // Both callers finished before this check.
            }
        }

        @Override
        public void close() {
            socket.close();
        }
    }

    private static final class Suggestions implements NetworkTimeUpdateService.Engine.RefreshCallbacks {
        final List<NetworkTimeSuggestion> values = new ArrayList<>();
        final List<Long> nextPolls = new ArrayList<>();

        @Override
        public void submitSuggestion(NetworkTimeSuggestion suggestion) {
            values.add(suggestion);
        }

        @Override
        public void scheduleNextRefresh(long when) {
            nextPolls.add(when);
        }
    }

    public static void main(String[] args) throws Exception {
        String variant = args[0];
        int rounds = Integer.parseInt(args[1]);
        for (Scenario scenario : Scenario.values()) {
            int[] totals = new int[4];
            for (int round = 0; round < rounds; round++) {
                int[] counts = replay(variant.equals("candidate"), scenario);
                for (int i = 0; i < totals.length; i++) {
                    totals[i] += counts[i];
                }
            }
            System.out.printf("%s,%s,%d,%d,%d,%d,%d%n", variant, scenario, rounds,
                    totals[0], totals[1], totals[2], totals[3]);
        }
    }

    private static int[] replay(boolean candidate, Scenario scenario) throws Exception {
        EventLogTags.successes.set(0);
        EventLogTags.failures.clear();
        try (LoopbackServer server = new LoopbackServer()) {
            NtpTrustedTime time = getTrustedTime();
            time.clearCachedTimeResult();
            time.setServerConfigForTests(new NtpTrustedTime.NtpConfig(List.of(server.serverUri()),
                    Duration.ofMillis(scenario == Scenario.NO_REPLY ? 1_500 : TIMEOUT_MILLIS)));
            GnssFixture gnss = new GnssFixture(time, () -> GNSS_NETWORK, false);
            NetworkTimeUpdateService.Engine engine = new NetworkTimeUpdateService.EngineImpl(
                    SystemClock::elapsedRealtime, 60_000, 5_000, 3, time);
            Suggestions suggestions = new Suggestions();

            gnss.demand();
            DatagramPacket first = server.receive();
            require(time.getCachedTimeResult() == null, "cache filled before first reply");
            AtomicReference<Throwable> failure = new AtomicReference<>();
            Thread polling = new Thread(() -> engine.refreshAndRescheduleIfRequired(
                    TIME_NETWORK, "loopback overlap", suggestions), "timedetector-loopback");
            polling.setDaemon(true);
            polling.setUncaughtExceptionHandler((thread, error) -> failure.set(error));
            polling.start();
            awaitBlockedRefresh(polling);

            if (scenario != Scenario.NO_REPLY) {
                server.reply(first, scenario == Scenario.SUCCESS);
            }
            boolean useSecondRequest = !candidate || scenario != Scenario.SUCCESS;
            if (useSecondRequest) {
                DatagramPacket second = server.receive();
                // Keep the second response out of the GNSS caller's post-refresh cache check.
                gnss.finish();
                server.reply(second, true);
            } else {
                gnss.finish();
            }
            polling.join(TIMEOUT_MILLIS);
            require(!polling.isAlive(), "timedetector did not complete");
            require(failure.get() == null, "timedetector failed: " + failure.get());
            server.expectNoFurtherRequests();

            int expectedRequests = useSecondRequest ? 2 : 1;
            int rejected = scenario == Scenario.SUCCESS ? 0 : 1;
            int accepted = EventLogTags.successes.get();
            require(server.requests == expectedRequests, "unexpected request count");
            require(server.replies == expectedRequests - (scenario == Scenario.NO_REPLY ? 1 : 0),
                    "unexpected reply count");
            require(accepted == expectedRequests - rejected && EventLogTags.failures.size() == rejected,
                    "client did not accept/reject the intended datagrams: " + EventLogTags.failures);
            if (scenario == Scenario.REJECTED_REPLY) {
                require(EventLogTags.failures.getFirst().contains("unsynchronized server"),
                        "client did not recognize the invalid leap indicator");
            }
            if (scenario == Scenario.NO_REPLY) {
                require(EventLogTags.failures.getFirst().contains("SocketTimeoutException"),
                        "client did not time out on the unanswered first request");
            }
            require(suggestions.values.size() == 1 && suggestions.nextPolls.size() == 1,
                    "timedetector did not suggest fresh time and schedule a poll");
            long cachedReference = time.getCachedTimeResult().getElapsedRealtimeMillis();
            require(suggestions.values.getFirst().epoch().elapsedRealtimeMillis() == cachedReference,
                    "timedetector did not suggest the loopback result");
            if (scenario == Scenario.SUCCESS) {
                require(gnss.injections.size() == 1 && gnss.delays().isEmpty(),
                        "GNSS did not inject once on success");
                if (candidate) {
                    require(gnss.injections.getFirst() == cachedReference,
                            "GNSS and timedetector did not consume the same result");
                }
            } else {
                require(gnss.injections.isEmpty() && gnss.delays().equals(List.of(GnssFixture.firstRetry())),
                        "GNSS did not retain its ordinary failure backoff");
            }
            return new int[]{server.requests, server.replies, accepted, rejected};
        }
    }

    private static void awaitBlockedRefresh(Thread polling) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(1);
        while (System.nanoTime() < deadline) {
            if (polling.getState() == Thread.State.BLOCKED) {
                for (StackTraceElement frame : polling.getStackTrace()) {
                    if (frame.getClassName().equals(NtpTrustedTime.class.getName())
                            && (frame.getMethodName().equals("forceRefresh")
                                    || frame.getMethodName().equals("refreshIfStaleInternal"))) {
                        return;
                    }
                }
            }
            Thread.sleep(1);
        }
        throw new AssertionError("timedetector did not observe the empty cache and block on refresh");
    }

    private static NtpTrustedTime getTrustedTime() {
        ConnectivityManager connectivity = new ConnectivityManager() {
            @Override
            public Network getActiveNetwork() { return GNSS_NETWORK; }
        };
        return NtpTrustedTime.getInstance(new Context() {
            @Override
            public <T> T getSystemService(Class<T> type) { return type.cast(connectivity); }
        });
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }
}
