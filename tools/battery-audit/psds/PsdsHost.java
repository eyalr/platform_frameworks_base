import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.BiFunction;
import java.util.function.Supplier;

@interface Nullable {}

class Log {
    static final int DEBUG = 3;
    static boolean isLoggable(String tag, int level) { return false; }
    static void d(String tag, String message) {}
    static void d(String tag, String message, Throwable error) {}
    static void i(String tag, String message) {}
    static void e(String tag, String message) {}
}
class FrameworkStatsLog {
    static final int GNSS_PSDS_DOWNLOAD_REPORTED = 1;
    static void write(int event, int type) { Fixture.current.logged.add(type); }
}
class SparseArray<T> {
    private final Map<Integer, T> map = new TreeMap<>();
    T get(int key) { return map.get(key); }
    void put(int key, T value) { map.put(key, value); }
    void remove(int key) { map.remove(key); }
    int size() { return map.size(); }
    int keyAt(int index) { return new ArrayList<>(map.keySet()).get(index); }
}
class SparseBooleanArray {
    private final Set<Integer> values = new HashSet<>();
    boolean get(int key) { return values.contains(key); }
    void put(int key, boolean value) {
        if (value) {
            values.add(key);
        } else {
            values.remove(key);
        }
    }
    void delete(int key) { values.remove(key); }
}
final class GnssPsdsDownloader {
    static final int LONG_TERM_PSDS_SERVER_INDEX = 1;
    static final long PSDS_INTERVAL = 24 * 60 * 60 * 1000;
    GnssPsdsDownloader(Object properties) {}

    byte[] downloadPsdsData(int type) {
        Fixture fixture = Fixture.current;
        fixture.downloads.add(type);
        ArrayDeque<Integer> plan = fixture.outcomes.get(type);
        int bytes = plan == null || plan.isEmpty() ? 65_536 : plan.removeFirst();
        byte[] data = fixture.fetchPayload.apply(type, bytes);
        fixture.attempts.add(new Fixture.Transfer(fixture.now, fixture.transport,
                data == null ? 0 : data.length));
        Runnable beforeReturning = fixture.beforeReturningDownload;
        fixture.beforeReturningDownload = null;
        if (beforeReturning != null) beforeReturning.run();
        if (data == null) return null;
        fixture.payloadBytes += data.length;
        fixture.transfers.add(new Fixture.Transfer(fixture.now, fixture.transport, data.length));
        return data;
    }
}
class Executors {
    static java.util.concurrent.Executor newSingleThreadExecutor() {
        return Fixture.current.workers::add;
    }
}
class PackageManager {
    boolean watch;
    boolean hasSystemFeature(String name) { return watch; }
}
class Context {
    final PackageManager pm = new PackageManager();
    PackageManager getPackageManager() { return pm; }
}
class GnssConfiguration {
    static final String CONFIG_LONGTERM_PSDS_SERVER_1 = "LONGTERM_PSDS_SERVER_1";
    static final String CONFIG_LONGTERM_PSDS_SERVER_2 = "LONGTERM_PSDS_SERVER_2";
    static final String CONFIG_LONGTERM_PSDS_SERVER_3 = "LONGTERM_PSDS_SERVER_3";
    static final String CONFIG_NORMAL_PSDS_SERVER = "NORMAL_PSDS_SERVER";
    static final String CONFIG_REALTIME_PSDS_SERVER = "REALTIME_PSDS_SERVER";
    boolean periodic;
    Object getProperties() { return this; }
    boolean isPsdsPeriodicDownloadEnabled() { return periodic; }
}
class Connection {
    boolean connected = true;
    Runnable afterConnectivityCheck;
    boolean isDataNetworkConnected() {
        boolean result = connected;
        Runnable afterCheck = afterConnectivityCheck;
        afterConnectivityCheck = null;
        if (afterCheck != null) afterCheck.run();
        return result;
    }
}
class WakeLock {
    final long expectedTimeout;
    int held, acquires, releases;
    WakeLock(long expectedTimeout) {
        this.expectedTimeout = expectedTimeout;
    }
    void acquire(long timeout) {
        if (timeout != expectedTimeout) throw new AssertionError("timeout changed");
        held++;
        acquires++;
    }
    boolean isHeld() { return held > 0; }
    void release() {
        if (held == 0) throw new AssertionError("under-lock");
        held--;
        releases++;
    }
}
class GnssNative {
    void injectPsdsData(byte[] data, int size, int type) {
        if (data.length != size) throw new AssertionError("injection length mismatch");
        Fixture.current.injected.add(type);
        Fixture.current.injectedData.add(data.clone());
    }
}
class NetworkTimeHelper {
    void onNetworkAvailable() {}
}

abstract class Fixture {
    record Entry(long due, Runnable callback, Object token) {}
    record Transfer(long elapsed, String transport, int bytes) {}
    static Fixture current;
    static final String TAG = "PsdsHost";
    static final String FEATURE_WATCH = "watch";
    static final boolean DEBUG = false;
    final Object mLock = new Object();
    final Set<Integer> mPendingDownloadPsdsTypes = new HashSet<>();
    final Set<Integer> mDownloadInProgressPsdsTypes = new HashSet<>();
    final WakeLock mDownloadPsdsWakeLock = new WakeLock(60_000);
    final WakeLock mWakeLock = new WakeLock(30_000);
    final GnssNative mGnssNative = new GnssNative();
    final Context mContext = new Context();
    final GnssConfiguration mGnssConfiguration = new GnssConfiguration();
    final Connection mNetworkConnectivityHandler = new Connection();
    final NetworkTimeHelper mNetworkTimeHelper = new NetworkTimeHelper();
    final Handler mHandler = new Handler();
    final List<Integer> downloads = new ArrayList<>();
    final List<Transfer> transfers = new ArrayList<>();
    final List<Transfer> attempts = new ArrayList<>();
    final List<Integer> injected = new ArrayList<>();
    final List<byte[]> injectedData = new ArrayList<>();
    final List<Integer> logged = new ArrayList<>();
    final Map<Integer, ArrayDeque<Integer>> outcomes = new HashMap<>();
    final ArrayDeque<Runnable> workers = new ArrayDeque<>();
    long now, payloadBytes;
    String transport = "wifi";
    boolean mSupportsPsds = true;
    Runnable beforeReturningDownload;
    BiFunction<Integer, Integer, byte[]> fetchPayload = (type, bytes) ->
            bytes < 0 ? null : new byte[bytes];

    abstract void reconnect();
    abstract void onRequestPsdsDownload(int type);
    abstract boolean isPendingDownload(int type);
    abstract boolean retiresDeferredRetry();
    abstract void seedBootDownload();

    void plan(int type, int... choices) {
        ArrayDeque<Integer> plan = new ArrayDeque<>();
        for (int choice : choices) plan.add(choice);
        outcomes.put(type, plan);
    }

    void begin(int type) {
        current = this;
        onRequestPsdsDownload(type);
        mHandler.runLastReadyImmediate();
    }

    void worker() {
        current = this;
        workers.removeFirst().run();
    }

    void connected(boolean connected) {
        current = this;
        mNetworkConnectivityHandler.connected = connected;
        if (connected) reconnect();
    }

    void advance(long time) {
        current = this;
        while (true) {
            Entry next = mHandler.earliest();
            if (next == null || next.due > time) break;
            now = Math.max(now, next.due);
            mHandler.queue.remove(next);
            next.callback.run();
            while (!workers.isEmpty()) worker();
        }
        now = time;
    }

    final class Handler {
        final List<Entry> queue = new ArrayList<>();
        int removals;
        boolean rejectNextPost;
        boolean post(Runnable action) {
            if (rejectNextPost) {
                rejectNextPost = false;
                return false;
            }
            postDelayed(action, null, 0);
            return true;
        }
        void postDelayed(Runnable action, long delay) { postDelayed(action, null, delay); }
        void postDelayed(Runnable action, Object token, long delay) {
            queue.add(new Entry(now + delay, action, token));
        }
        void removeCallbacksAndMessages(Object token) {
            if (token == null) throw new AssertionError("attempted global cancellation");
            removals++;
            queue.removeIf(entry -> entry.token == token);
        }
        Entry earliest() {
            Entry earliest = null;
            for (Entry entry : queue) {
                if (earliest == null || entry.due < earliest.due) earliest = entry;
            }
            return earliest;
        }
        void runLastReadyImmediate() {
            Entry entry = queue.removeLast();
            if (entry.due != now) throw new AssertionError("expected fresh immediate request");
            entry.callback.run();
        }
        void runNextReadyImmediate() {
            Entry entry = earliest();
            if (entry == null || entry.due > now) throw new AssertionError("expected ready request");
            queue.remove(entry);
            entry.callback.run();
        }
        Entry take(long due) {
            for (int i = 0; i < queue.size(); i++) {
                if (queue.get(i).due == due) return queue.remove(i);
            }
            throw new AssertionError("missing callback at " + due);
        }
        List<Long> deadlines() {
            return queue.stream().map(Entry::due).sorted().toList();
        }
    }
}

public class PsdsHost {
    static final int LONG_TERM = 1;
    static final int NORMAL = 2;
    static final int REALTIME = 3;
    static final long FIRST_RETRY = 300_000;
    static final int PAYLOAD = 65_536;

    static void require(boolean result, String message) {
        if (!result) throw new AssertionError(message);
    }

    static void lockAccounting(Fixture psds) {
        require(psds.mDownloadPsdsWakeLock.acquires == psds.downloads.size(), "wake acquisition accounting");
        require(psds.mDownloadPsdsWakeLock.releases == psds.mDownloadPsdsWakeLock.acquires,
                "wake release accounting");
        require(psds.mDownloadPsdsWakeLock.held == 0 && psds.mDownloadInProgressPsdsTypes.isEmpty(),
                "in-flight state leak");
        require(psds.mWakeLock.held == 0 && psds.mWakeLock.acquires == psds.mWakeLock.releases,
                "message wake lock leaked");
        require(psds.logged.equals(psds.injected), "injection/stats logging changed");
    }

    static void recovery(Fixture psds, boolean patched) {
        psds.plan(LONG_TERM, -1, PAYLOAD, PAYLOAD);
        psds.begin(LONG_TERM);
        psds.worker();
        require(psds.mHandler.deadlines().equals(List.of(FIRST_RETRY)), "initial retry changed");
        psds.now = 100;
        psds.begin(LONG_TERM);
        psds.worker();
        psds.advance(FIRST_RETRY);
        require(psds.downloads.size() == (patched ? 2 : 3), "obsolete retry count");
        require(psds.injected.size() == (patched ? 1 : 2), "success injection count");
        lockAccounting(psds);
        System.out.printf("superseded_retry,%s,%d,%d,%d,%d%n", patched ? "patch" : "stock",
                psds.downloads.size(), psds.payloadBytes, psds.mDownloadPsdsWakeLock.acquires,
                psds.injected.size());
    }

    static void delayedInjection(Fixture psds, boolean patched) {
        psds.plan(LONG_TERM, -1, PAYLOAD, -1, PAYLOAD, PAYLOAD);
        psds.begin(LONG_TERM);
        psds.worker();
        psds.now = 100;
        psds.begin(LONG_TERM);
        // The HAL request was posted before the worker posted the old result for injection.
        psds.onRequestPsdsDownload(LONG_TERM);
        psds.worker(); // Injection remains queued.
        psds.now = 200;
        psds.mHandler.runNextReadyImmediate();
        psds.worker();
        long newerDue = 600_200;
        require(psds.mHandler.deadlines().contains(newerDue), "new generation delay changed");
        require(psds.mHandler.deadlines().contains(FIRST_RETRY) != patched, "old generation retention");
        psds.advance(200);
        require(psds.mHandler.deadlines().contains(newerDue), "old injection canceled a legitimate retry");
        psds.advance(newerDue);
        require(psds.downloads.size() == (patched ? 4 : 5), "a later failure lost its retry");
        lockAccounting(psds);
        printCounts("injection_delayed_after_new_failure", psds, patched);
    }

    static void repeatedFailures(Fixture psds) {
        psds.plan(NORMAL, -1, -1, -1, -1);
        psds.begin(NORMAL);
        psds.worker();
        psds.now = 10;
        psds.begin(NORMAL);
        psds.worker();
        require(psds.mHandler.deadlines().equals(List.of(300_000L, 600_010L)), "stacked retry timings");
        psds.advance(300_000);
        require(psds.mHandler.deadlines().equals(List.of(600_010L, 1_500_000L)), "third failure delay");
        psds.advance(600_010);
        require(psds.mHandler.deadlines().equals(List.of(1_500_000L, 3_000_010L)), "fourth failure delay");
        require(psds.injected.isEmpty(), "injected a failure");
        lockAccounting(psds);
    }

    static void alreadyDequeuedOffline(Fixture psds, boolean patched) {
        psds.plan(LONG_TERM, -1, PAYLOAD, PAYLOAD);
        psds.begin(LONG_TERM);
        psds.worker();
        Fixture.Entry old = psds.mHandler.take(FIRST_RETRY);
        psds.now = 110;
        psds.begin(LONG_TERM);
        psds.worker();
        psds.advance(110);
        psds.now = FIRST_RETRY;
        psds.connected(false);
        old.callback().run();
        require(psds.isPendingDownload(LONG_TERM) != patched, "offline stale callback");
        psds.connected(true);
        psds.advance(FIRST_RETRY);
        require(psds.downloads.size() == (patched ? 2 : 3), "wrong reconnect invocation count");
        lockAccounting(psds);
        printCounts("dequeued_retry_observes_offline", psds, patched);
    }

    static void liveAndConvertedOffline(Fixture psds, boolean explicitOfflineRequest) {
        psds.plan(REALTIME, -1, PAYLOAD, PAYLOAD);
        psds.begin(REALTIME);
        psds.worker();
        psds.now = 110;
        psds.begin(REALTIME);
        // A newer worker is still performing the download when the live retry sees no network.
        psds.now = FIRST_RETRY;
        psds.connected(false);
        psds.mHandler.take(FIRST_RETRY).callback().run();
        if (explicitOfflineRequest) psds.begin(REALTIME);
        require(psds.isPendingDownload(REALTIME), "lost live offline pending work");
        psds.worker();
        boolean reconnectNeeded = explicitOfflineRequest || !psds.retiresDeferredRetry();
        require(psds.isPendingDownload(REALTIME) == reconnectNeeded,
                "wrong deferred work after success");
        psds.connected(true);
        psds.advance(FIRST_RETRY);
        require(psds.downloads.size() == (reconnectNeeded ? 3 : 2),
                "converted reconnect handling");
        lockAccounting(psds);
    }

    static void ordinaryOfflineReconnect(Fixture psds) {
        psds.plan(NORMAL, -1, PAYLOAD);
        psds.begin(NORMAL);
        psds.worker();
        psds.connected(false);
        psds.advance(FIRST_RETRY);
        require(psds.isPendingDownload(NORMAL), "lost offline retry");
        require(psds.downloads.equals(List.of(NORMAL)), "tried HTTP while offline");
        psds.connected(true);
        psds.advance(FIRST_RETRY + 1);
        require(psds.downloads.equals(List.of(NORMAL, NORMAL)), "offline retry not recovered");
        lockAccounting(psds);
    }

    static void watchAndIndependentTypes(Fixture psds, boolean patched) {
        psds.mContext.pm.watch = true;
        psds.mGnssConfiguration.periodic = true;
        psds.plan(LONG_TERM, -1, PAYLOAD, PAYLOAD);
        psds.plan(NORMAL, -1, 17);
        psds.begin(LONG_TERM);
        psds.begin(NORMAL); // Different types may both be in progress.
        psds.begin(NORMAL); // A second NORMAL request cannot create a third worker.
        require(psds.workers.size() == 2 && psds.mDownloadPsdsWakeLock.held == 2, "in-flight isolation");
        psds.worker();
        psds.worker();
        require(psds.mHandler.deadlines().equals(List.of(300_000L, 600_000L)), "global stock backoff");
        psds.now = 100;
        psds.begin(LONG_TERM);
        psds.worker();
        long periodic = 100 + GnssPsdsDownloader.PSDS_INTERVAL;
        require(psds.mHandler.deadlines().contains(periodic), "watch periodic token canceled");
        require(psds.mHandler.deadlines().contains(600_000L), "another type's retry canceled");
        psds.advance(600_000);
        require(psds.downloads.size() == (patched ? 4 : 5), "same/different type count");
        if (patched) {
            require(psds.mHandler.deadlines().equals(List.of(periodic)), "watch periodic deadline moved");
        }
        long actualPeriodic = psds.mHandler.earliest().due();
        psds.advance(actualPeriodic);
        require(psds.downloads.getLast() == LONG_TERM, "watch callback failed to request long-term data");
        require(psds.mHandler.deadlines().equals(List.of(actualPeriodic + GnssPsdsDownloader.PSDS_INTERVAL)),
                "watch reschedule changed");
        lockAccounting(psds);
    }

    static void noFailure(Fixture psds) {
        for (int i = 0; i < 8; i++) {
            psds.begin(LONG_TERM);
            psds.worker();
            psds.advance(i * 10);
        }
        require(psds.mHandler.removals == 0 && psds.mHandler.deadlines().isEmpty(), "no-failure queue work");
        lockAccounting(psds);
    }

    static void printCounts(String name, Fixture psds, boolean patched) {
        System.out.printf("%s,%s,%d,%d,%d,%d%n", name, patched ? "patch" : "stock",
                psds.downloads.size(), psds.payloadBytes, psds.mDownloadPsdsWakeLock.acquires,
                psds.injected.size());
    }

    static void suite(Supplier<Fixture> factory, boolean patched) {
        recovery(factory.get(), patched);
        delayedInjection(factory.get(), patched);
        repeatedFailures(factory.get());
        alreadyDequeuedOffline(factory.get(), patched);
        ordinaryOfflineReconnect(factory.get());
        liveAndConvertedOffline(factory.get(), false);
        liveAndConvertedOffline(factory.get(), true);
        watchAndIndependentTypes(factory.get(), patched);
        noFailure(factory.get());
    }

    public static void main(String[] args) {
        System.out.println("scenario,version,downloader_invocations,successful_fixture_payload_bytes,"
                + "download_wake_lock_acquires,native_injections");
        suite(Stock::new, false);
        suite(Candidate::new, true);
        System.out.println("PASS: 9 scenarios each for stock and patch, with wake-lock accounting");
    }
}
