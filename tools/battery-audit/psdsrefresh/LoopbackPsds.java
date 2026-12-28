import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.util.Arrays;
import java.util.Properties;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.BlockingQueue;

@interface Hide {}

final class TrafficStats {
    private static final ThreadLocal<Integer> TAG = ThreadLocal.withInitial(() -> 0);

    static int getAndSetThreadStatsTag(int tag) {
        int previous = TAG.get();
        setThreadStatsTag(tag);
        return previous;
    }

    static void setThreadStatsTag(int tag) {
        TAG.set(tag);
    }
}

final class TrafficStatsConstants {
    static final int TAG_SYSTEM_GPS = 1;
}

final class LoopbackPsds implements AutoCloseable {
    private record Response(int code, int bytes) {}

    private final BlockingQueue<Integer> planned = new ArrayBlockingQueue<>(1);
    private final BlockingQueue<Response> sent = new ArrayBlockingQueue<>(1);
    private final HttpServer server;
    private final Properties properties = new Properties();

    LoopbackPsds() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/psds", exchange -> {
            try (exchange) {
                Integer size = planned.poll();
                if (size == null || !"GET".equals(exchange.getRequestMethod())) {
                    exchange.sendResponseHeaders(500, -1);
                    return;
                }
                if (size < 0) {
                    sent.add(new Response(503, 0));
                    exchange.sendResponseHeaders(503, -1);
                } else {
                    byte[] data = payload(size);
                    sent.add(new Response(200, data.length));
                    exchange.sendResponseHeaders(200, data.length);
                    exchange.getResponseBody().write(data);
                }
            }
        });
        server.start();
        String url = "http://127.0.0.1:" + server.getAddress().getPort() + "/psds";
        properties.setProperty(GnssConfiguration.CONFIG_LONGTERM_PSDS_SERVER_1, url);
        properties.setProperty(GnssConfiguration.CONFIG_REALTIME_PSDS_SERVER, url);
    }

    byte[] fetch(int type, int size) {
        planned.add(size);
        byte[] received = new PlatformPsdsDownloader(properties).downloadPsdsData(type);
        Response response = sent.remove();
        PsdsHost.require(response.code() == (size < 0 ? 503 : 200), "unexpected HTTP status");
        PsdsHost.require(response.bytes() == Math.max(size, 0), "unexpected HTTP payload size");
        PsdsHost.require(Arrays.equals(received, size < 0 ? null : payload(size)),
                "downloader returned different bytes from the HTTP response");
        return received;
    }

    static byte[] payload(int size) {
        byte[] data = new byte[size];
        for (int i = 0; i < data.length; i++) {
            data[i] = (byte) (i * 31 + size);
        }
        return data;
    }

    @Override
    public void close() {
        server.stop(0);
    }
}
