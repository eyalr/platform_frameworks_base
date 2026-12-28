import java.util.List;
import java.util.concurrent.FutureTask;
import java.util.function.Supplier;

public final class MobileDataReplay {
    private static final int LONG_TERM = 1;
    private static final int NORMAL = 2;
    private static final int PAYLOAD = 65_536;
    private static final long CELLULAR_EVENT_MS = 60_000;
    private static final long CELLULAR_TRANSFER_MS = 200;
    private static final long TAIL_MS = 4_000;
    private static final long PREVIOUS_PACKET_MS = CELLULAR_EVENT_MS - 250;

    private static void require(boolean check, String message) {
        if (!check) {
            throw new AssertionError(message);
        }
    }

    private static void cellular(Fixture fixture) {
        fixture.now = CELLULAR_EVENT_MS;
        fixture.transport = "cellular";
        fixture.connected(true);
    }

    private static void finish(Fixture fixture, int downloads, int injections) {
        fixture.advance(fixture.now);
        require(fixture.downloads.size() == downloads, "unexpected download count");
        require(fixture.injected.size() == injections, "unexpected injection count");
        PsdsHost.lockAccounting(fixture);
    }

    private static void bootDemand(Fixture fixture, String version, boolean patched) {
        fixture.seedBootDownload();
        fixture.mSupportsPsds = false;
        fixture.connected(true);
        fixture.advance(0);
        require(fixture.isPendingDownload(LONG_TERM), "early callback drained unsupported work");
        fixture.mSupportsPsds = true;
        fixture.now = 1_000;
        fixture.begin(LONG_TERM);
        fixture.worker();
        fixture.advance(1_000);
        require(fixture.injected.equals(List.of(LONG_TERM)), "HAL demand did not complete on Wi-Fi");

        cellular(fixture);
        finish(fixture, patched ? 1 : 2, patched ? 1 : 2);
        printTraffic("boot_demand_already_fulfilled", version, fixture);
    }

    private static void dequeuedReconnect(Fixture fixture, String version, boolean patched)
            throws Exception {
        fixture.seedBootDownload();
        fixture.begin(LONG_TERM);
        fixture.now = CELLULAR_EVENT_MS;
        fixture.connected(true);
        fixture.connected(true);
        require(fixture.mHandler.deadlines().equals(List.of(CELLULAR_EVENT_MS)),
                "repeated network callbacks queued duplicate work");
        Fixture.Entry reconnect = fixture.mHandler.take(CELLULAR_EVENT_MS);

        // The callback has left the queue but has not checked the provider's state yet.
        // Finish the previous Wi-Fi transfer on a separate worker before dispatch resumes.
        FutureTask<Void> task = new FutureTask<>(() -> {
            fixture.worker();
            return null;
        });
        new Thread(task, "PSDS download worker").start();
        task.get();
        fixture.transport = "cellular";
        reconnect.callback().run();
        if (!fixture.workers.isEmpty()) {
            fixture.worker();
        }
        finish(fixture, patched ? 1 : 2, patched ? 1 : 2);
        printTraffic("reconnect_dequeued_before_success", version, fixture);
    }

    private static void explicitAfterSuccess(Fixture fixture, boolean patched) {
        fixture.seedBootDownload();
        fixture.begin(LONG_TERM);
        fixture.worker();
        fixture.advance(0);
        fixture.now = 10_000;
        fixture.begin(LONG_TERM);
        fixture.worker();
        finish(fixture, 2, 2);
        require(fixture.injected.equals(List.of(LONG_TERM, LONG_TERM)),
                "later explicit HAL demand lost");
        require(fixture.isPendingDownload(LONG_TERM) != patched, "unexpected boot demand state");
    }

    private static void independentType(Fixture fixture, boolean patched) {
        fixture.seedBootDownload();
        fixture.connected(false);
        fixture.begin(NORMAL);
        fixture.mNetworkConnectivityHandler.connected = true;
        fixture.begin(LONG_TERM);
        fixture.worker();
        fixture.advance(0);
        require(fixture.isPendingDownload(NORMAL), "cleared another PSDS type");
        cellular(fixture);
        finish(fixture, patched ? 2 : 3, patched ? 2 : 3);
        require(fixture.injected.contains(NORMAL), "lost pending normal type request");
    }

    private static void freshOfflineDemand(Fixture fixture) {
        fixture.seedBootDownload();
        fixture.begin(LONG_TERM);
        fixture.connected(false);
        fixture.begin(LONG_TERM);
        fixture.worker(); // The older Wi-Fi attempt obtained data despite the transient outage.
        fixture.advance(0);
        require(fixture.isPendingDownload(LONG_TERM), "older success swallowed fresh demand");
        cellular(fixture);
        finish(fixture, 2, 2);
        require(fixture.transfers.getLast().transport().equals("cellular"),
                "fresh demand lost its reconnect");
    }

    private static void reconnectTakesRenewedDemand(Fixture fixture, boolean patched) {
        fixture.seedBootDownload();
        fixture.connected(true);
        fixture.connected(false);
        fixture.begin(LONG_TERM);
        // The active network becomes usable before the already-posted reconnect runs.
        fixture.mNetworkConnectivityHandler.connected = true;
        finish(fixture, 1, 1);
        require(fixture.isPendingDownload(LONG_TERM) != patched,
                "the reconnect left fulfilled demand pending");
    }

    private static void reconnectDuringTransfer(Fixture fixture) {
        fixture.seedBootDownload();
        fixture.begin(LONG_TERM);
        fixture.connected(false);
        fixture.begin(LONG_TERM);
        fixture.connected(true);
        fixture.mHandler.runNextReadyImmediate();
        require(fixture.workers.size() == 1, "concurrent reconnect did not coalesce");
        fixture.worker();
        finish(fixture, 1, 1);
        require(!fixture.isPendingDownload(LONG_TERM), "coalesced demand stayed pending");
    }

    private static void losesPsdsSupport(Fixture fixture) {
        fixture.seedBootDownload();
        fixture.connected(true);
        fixture.mSupportsPsds = false;
        finish(fixture, 0, 0);
        fixture.mSupportsPsds = true;
        fixture.connected(true);
        finish(fixture, 0, 0);
        fixture.begin(LONG_TERM);
        fixture.worker();
        finish(fixture, 1, 1);
    }

    private static void rejectedPost(Fixture fixture, boolean patched) {
        fixture.seedBootDownload();
        fixture.mHandler.rejectNextPost = true;
        fixture.connected(true);
        finish(fixture, 0, 0);
        require(fixture.isPendingDownload(LONG_TERM) == patched,
                "failed post retained the wrong reconnect state");
        fixture.connected(true);
        finish(fixture, patched ? 1 : 0, patched ? 1 : 0);
    }

    private static void priorFailure(Fixture fixture) {
        fixture.seedBootDownload();
        fixture.plan(LONG_TERM, -1, PAYLOAD);
        fixture.begin(LONG_TERM);
        fixture.worker();
        require(fixture.isPendingDownload(LONG_TERM), "failed attempt retired pending work");
        require(fixture.mHandler.deadlines().equals(List.of(PsdsHost.FIRST_RETRY)),
                "failure backoff changed");
        cellular(fixture);
        finish(fixture, 2, 1);
        require(fixture.transfers.equals(List.of(new Fixture.Transfer(
                CELLULAR_EVENT_MS, "cellular", PAYLOAD))), "required reconnect did not transfer");
    }

    private static void disconnectBeforeDispatch(Fixture fixture) {
        fixture.connected(false);
        fixture.begin(NORMAL);
        fixture.connected(true);
        fixture.connected(false);
        finish(fixture, 0, 0);
        require(fixture.isPendingDownload(NORMAL), "temporarily offline reconnect lost work");
        cellular(fixture);
        finish(fixture, 1, 1);
    }

    private static void watchPeriod(Fixture fixture) {
        fixture.mContext.pm.watch = true;
        fixture.mGnssConfiguration.periodic = true;
        fixture.seedBootDownload();
        fixture.connected(true);
        fixture.advance(0);
        long interval = GnssPsdsDownloader.PSDS_INTERVAL;
        require(fixture.mHandler.deadlines().equals(List.of(interval)), "first watch period changed");
        fixture.advance(interval);
        finish(fixture, 2, 2);
        require(fixture.mHandler.deadlines().equals(List.of(2 * interval)),
                "watch interval after success changed");
    }

    private static void printTraffic(String scenario, String version, Fixture fixture) {
        List<Fixture.Transfer> cellular = fixture.transfers.stream()
                .filter(transfer -> transfer.transport().equals("cellular")).toList();
        require(cellular.size() <= 1, "radio model expects at most one cellular transfer");
        int bytes = cellular.stream().mapToInt(Fixture.Transfer::bytes).sum();
        long warmExtension = 0;
        long coldOccupied = 0;
        if (!cellular.isEmpty()) {
            long start = cellular.getFirst().elapsed();
            require(start == CELLULAR_EVENT_MS, "fixture changed the cellular dispatch time");
            long occupiedEnd = start + CELLULAR_TRANSFER_MS + TAIL_MS;
            long baselineEnd = PREVIOUS_PACKET_MS + TAIL_MS;
            warmExtension = occupiedEnd - baselineEnd;
            coldOccupied = CELLULAR_TRANSFER_MS + TAIL_MS;
        }
        System.out.printf("%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                scenario, version, fixture.downloads.size(), cellular.size(), bytes,
                fixture.injected.size(), fixture.mDownloadPsdsWakeLock.acquires,
                fixture.mWakeLock.acquires, coldOccupied, warmExtension);
    }

    private static void suite(String version, Supplier<Fixture> factory, boolean patched)
            throws Exception {
        bootDemand(factory.get(), version, patched);
        dequeuedReconnect(factory.get(), version, patched);
        explicitAfterSuccess(factory.get(), patched);
        independentType(factory.get(), patched);
        freshOfflineDemand(factory.get());
        reconnectTakesRenewedDemand(factory.get(), patched);
        reconnectDuringTransfer(factory.get());
        losesPsdsSupport(factory.get());
        rejectedPost(factory.get(), patched);
        priorFailure(factory.get());
        disconnectBeforeDispatch(factory.get());
        watchPeriod(factory.get());
    }

    public static void main(String[] args) throws Exception {
        System.out.println("scenario,version,downloads,cellular_downloads,cellular_payload_bytes,"
                + "native_injections,download_wake_lock_acquires,event_wake_lock_acquires,"
                + "cold_occupied_ms,warm_extension_ms");
        suite("upstream", Stock::new, false);
        suite("previous", Previous::new, false);
        suite("candidate", Candidate::new, true);
        System.out.println("PASS: 12 scenarios per version");
    }
}
