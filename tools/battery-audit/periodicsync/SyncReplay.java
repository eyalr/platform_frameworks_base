import java.util.*;

public class SyncReplay {
    static final int PERIOD = 900_000;
    static final int FLEX = 300_000;
    static final int CHUNK = 32_768;
    static final int NETWORK_TAIL = 5_000;

    enum Scenario {
        STALE_EXPEDITED, ELIGIBLE_EXPEDITED, SETTINGS_OVERRIDE, LOWER_OR_EQUAL_BIAS,
        NO_OVERLAP, PARALLEL_ACCOUNTS, LOST_ACCOUNT, LOST_ACCESS, CANCEL_RACE, TIMEOUT, IO_FAILURE
    }

    public static void main(String[] args) {
        final boolean candidate = args[0].equals("candidate");
        for (Scenario scenario : Scenario.values()) {
            SystemClock.now = 0;
            final SyncManager manager = new SyncManager();
            ManagerFixture.current = manager;
            for (int app = 0; app < 3; app++) {
                for (int cycle = 0; cycle < 2; cycle++) {
                    replay(manager, scenario, candidate, app, cycle);
                }
            }
            final List<Long> traffic = manager.packets.stream().map(Packet::time).toList();
            final RadioResult idle = modelRadio(traffic, NETWORK_TAIL);
            final List<Long> busy = new ArrayList<>(traffic);
            for (long send : manager.opportunities) {
                for (long time = send - 1_000; time <= send + 40_000; time += 2_000) {
                    busy.add(time);
                }
            }
            final RadioResult longTail = modelRadio(traffic, 15_000);
            final RadioResult overlap = modelRadio(busy, NETWORK_TAIL);
            final double totalEnergy = idle.energy(manager.packets.size() * CHUNK);
            final double overlapSyncEnergy = overlap.energy(busy.size() * CHUNK)
                    - modelRadio(busy.subList(traffic.size(), busy.size()), NETWORK_TAIL)
                      .energy((busy.size() - traffic.size()) * CHUNK);
            System.out.printf(Locale.ROOT,
                    "%-21s starts=%2d cancels=%d completed=%2d digest=%08x bytes=%6d wakeups=%2d "
                            + "promotions=%2d tail_ms=%6d idle_mJ=%6.1f long_promotions=%2d long_mJ=%6.1f shared_mJ=%5.1f%n",
                    scenario, manager.starts.size(), manager.cancelCount, manager.completed.size(),
                    manager.completed.values().stream().sorted().toList().hashCode(), manager.packets.size() * CHUNK,
                    countWakeups(manager.wakeIntervals),
                    idle.promotions(), idle.tailMillis(), totalEnergy, longTail.promotions(),
                    longTail.energy(manager.packets.size() * CHUNK), overlapSyncEnergy);
        }
    }

    private static void replay(SyncManager manager, Scenario scenario, boolean candidate,
            int app, int cycle) {
        final long time = 1_000_000L + app * 2_000_000L + cycle * PERIOD;
        manager.advance(cycle == 0 ? time - (PERIOD - FLEX / 2) : time);
        manager.opportunities.add(time);
        final String provider = "authority-" + app;
        final Account periodicAccount = new Account("daily-" + app, "type");
        final Account requestedAccount = new Account("second-" + app, "type");
        final boolean parallel = scenario == Scenario.PARALLEL_ACCOUNTS;
        final boolean expedite = scenario != Scenario.LOWER_OR_EQUAL_BIAS;
        final Bundle periodicExtras = new Bundle();
        periodicExtras.putString("feed", "daily");
        periodicExtras.putParcelable("linked", new Account("linked", "type"));
        final Bundle requestExtras = new Bundle();
        requestExtras.putString("feed", "second");
        requestExtras.putBoolean(ContentResolver.SYNC_EXTRAS_EXPEDITED, expedite);
        if (scenario == Scenario.SETTINGS_OVERRIDE || scenario == Scenario.LOST_ACCESS
                || scenario == Scenario.LOST_ACCOUNT) {
            requestExtras.putBoolean(ContentResolver.SYNC_EXTRAS_IGNORE_SETTINGS, true);
        }
        final SyncOperation periodic = operation(periodicAccount, provider,
                periodicExtras, true, parallel, 20 + app, app);
        final SyncOperation request = operation(requestedAccount, provider,
                requestExtras, false, parallel, 30 + app, app);

        manager.addAccount(periodicAccount);
        manager.addAccount(requestedAccount);
        manager.noAccountAccess.remove(requestedAccount);
        manager.mSyncStorageEngine.setAutomatic(periodic.target, true);
        manager.mSyncStorageEngine.setAutomatic(request.target, true);
        if (cycle == 0) {
            manager.scheduleSyncOperationH(periodic, 0);
        }
        manager.advance(time);
        final JobInfo originalPeriodicJob = manager.scheduler.jobs.get(periodic.jobId);
        require(originalPeriodicJob.period == PERIOD && originalPeriodicJob.flex == FLEX, "window");
        manager.startJob(periodic.jobId);
        final ActiveSyncContext first = manager.mActiveSyncContexts.getLast();
        require(first.mSyncOperation.isPeriodic, "expected periodic dispatch");
        final int firstStart = manager.starts.size() - 1;
        final int firstHistory = manager.history.size();
        final int initialCancels = manager.cancelCount;

        if (scenario == Scenario.TIMEOUT) {
            manager.advance(time + 1_000);
            manager.stopJob(periodic.jobId, JobParameters.INTERNAL_STOP_REASON_TIMEOUT);
            require(manager.cancelCount == initialCancels + 1, "real stop was missed");
            require(manager.retriesOf(periodic.jobId).getFirst().latency >= 30_000,
                    "timeout retry must honor backoff");
            manager.runRetry(periodic.jobId);
            verifyCompletions(manager, firstHistory, List.of(periodic), List.of("canceled", "success"));
            return;
        }
        if (scenario == Scenario.IO_FAILURE) {
            manager.advance(time + 1_000);
            final SyncResult error = new SyncResult();
            error.stats.numIoExceptions++;
            manager.finish(first, error);
            require(manager.cancelCount == initialCancels, "io error should finish the attempt");
            require(manager.retriesOf(periodic.jobId).getFirst().latency >= 30_000,
                    "IO retry must honor backoff");
            manager.runRetry(periodic.jobId);
            verifyCompletions(manager, firstHistory, List.of(periodic), List.of("error" + ContentResolver.SYNC_ERROR_IO, "success"));
            return;
        }

        manager.scheduleSyncOperationH(request, 0);
        final boolean eligible = scenario == Scenario.ELIGIBLE_EXPEDITED
                || scenario == Scenario.SETTINGS_OVERRIDE
                || scenario == Scenario.LOWER_OR_EQUAL_BIAS || scenario == Scenario.PARALLEL_ACCOUNTS;
        if ((!eligible && scenario != Scenario.CANCEL_RACE)
                || scenario == Scenario.SETTINGS_OVERRIDE) {
            manager.mSyncStorageEngine.setAutomatic(request.target, false);
        }
        if (scenario == Scenario.LOST_ACCOUNT) {
            manager.removeAccount(requestedAccount);
        } else if (scenario == Scenario.LOST_ACCESS) {
            manager.noAccountAccess.add(requestedAccount);
        }
        if (scenario == Scenario.CANCEL_RACE) {
            manager.onCancel = () -> manager.noAccountAccess.add(requestedAccount);
        }
        final long requestTime = time + (scenario == Scenario.NO_OVERLAP ? 7_000 : 1_000);
        manager.advance(requestTime);
        manager.startJob(request.jobId);
        final boolean ordinaryPreemption =
                scenario == Scenario.ELIGIBLE_EXPEDITED || scenario == Scenario.SETTINGS_OVERRIDE;
        final boolean stalePreemptor = scenario == Scenario.STALE_EXPEDITED
                || scenario == Scenario.LOST_ACCOUNT || scenario == Scenario.LOST_ACCESS;
        final boolean preempted = ordinaryPreemption || scenario == Scenario.CANCEL_RACE
                || (stalePreemptor && !candidate);

        require(manager.cancelCount == initialCancels + (preempted ? 1 : 0), "preemption decision");
        if (preempted) {
            final JobInfo retry = manager.retriesOf(periodic.jobId).getFirst();
            require(retry.latency == 10_000, "conflict retry delay changed");
            final SyncOperation child = SyncOperation.maybeCreateFromJobExtras(retry.getExtras());
            require(child.sourcePeriodicId == periodic.jobId && child.periodMillis == PERIOD
                    && child.flexMillis == FLEX && child.owningUid == periodic.owningUid
                    && child.owningPackage.equals(periodic.owningPackage)
                    && child.target.matchesSpec(periodic.target)
                    && child.areExtrasEqual(periodicExtras, true), "periodic retry identity");
            manager.runRetry(periodic.jobId);
        } else if (scenario == Scenario.LOWER_OR_EQUAL_BIAS) {
            final JobInfo deferred = manager.scheduler.jobs.get(request.jobId);
            require(deferred.latency == 10_000, "equal bias retry delay changed");
            manager.advance(requestTime + deferred.latency);
            manager.startJob(request.jobId);
        }
        manager.advance(time + 20_000);
        final List<SyncOperation> expectedCompletions =
                eligible ? (ordinaryPreemption ? List.of(request, periodic) : List.of(periodic, request))
                        : List.of(periodic);
        final List<String> expectedHistory = new ArrayList<>();
        if (preempted) {
            expectedHistory.add("canceled");
        }
        for (int i = 0; i < expectedCompletions.size(); i++) {
            expectedHistory.add("success");
        }
        verifyCompletions(manager, firstHistory, expectedCompletions, expectedHistory);

        require(manager.starts.size() - firstStart == expectedCompletions.size() + (preempted ? 1 : 0),
                "dispatch count");
        if (stalePreemptor) {
            final JobInfo remaining = manager.scheduler.jobs.get(periodic.jobId);
            require(remaining.period == PERIOD && remaining.flex == FLEX, "periodic re-registration");
            require(manager.scheduler.jobs.get(request.jobId) == null, "invalid request retained");
            if (candidate) {
                require(remaining == originalPeriodicJob, "periodic registration was replaced");
            }
        }
    }

    private static void verifyCompletions(SyncManager manager, int historyStart,
            List<SyncOperation> expected, List<String> statuses) {
        final List<History> history = manager.history.subList(historyStart, manager.history.size());
        require(history.stream().map(History::status).toList().equals(statuses), "history order");
        final List<History> successes = history.stream().filter(row -> row.status().equals("success"))
                .toList();
        require(successes.size() == expected.size(), "completion count");
        for (int i = 0; i < expected.size(); i++) {
            final SyncOperation actual = successes.get(i).operation();
            final SyncOperation wanted = expected.get(i);
            require(actual.target.matchesSpec(wanted.target) && actual.owningUid == wanted.owningUid
                    && actual.owningPackage.equals(wanted.owningPackage)
                    && actual.areExtrasEqual(wanted.getClonedExtras(), true), "request content");
            require(manager.completed.get(successes.get(i).row())
                    == Arrays.hashCode(ManagerFixture.contentFor(wanted)), "delivered content");
        }
    }

    private static SyncOperation operation(Account account, String provider, Bundle extras,
            boolean periodic, boolean parallel, int id, int app) {
        final SyncOperation op = new SyncOperation(
                new EndPoint(account, provider, 0), 10_000 + app, "app." + app,
                periodic ? SyncOperation.REASON_PERIODIC : 10_000 + app,
                periodic ? SyncStorageEngine.SOURCE_PERIODIC : SyncStorageEngine.SOURCE_OTHER,
                extras, parallel, periodic, SyncOperation.NO_JOB_ID, periodic ? PERIOD : 0,
                periodic ? FLEX : 0, ContentResolver.SYNC_EXEMPTION_NONE, true);
        op.jobId = id;
        return op;
    }

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static int countWakeups(List<WakeInterval> spans) {
        long coveredUntil = -1;
        int wakeups = 0;
        for (WakeInterval span : spans.stream().sorted(Comparator.comparingLong(WakeInterval::start))
                .toList()) {
            if (span.start() > coveredUntil) {
                wakeups++;
            }
            coveredUntil = Math.max(coveredUntil, span.end());
        }
        return wakeups;
    }

    private static RadioResult modelRadio(List<Long> txTimes, long tailMillis) {
        int promotions = 0;
        long tail = 0;
        long expires = -1;
        for (long time : txTimes.stream().sorted().toList()) {
            if (time > expires) {
                promotions++;
                tail += tailMillis;
                expires = time + tailMillis;
            } else {
                tail += time + tailMillis - expires;
                expires = time + tailMillis;
            }
        }
        return new RadioResult(promotions, tail);
    }
}

record RadioResult(int promotions, long tailMillis) {
    double energy(long bytes) {
        // Illustrative promotion, active-tail power and transfer energy coefficients.
        return 100.0 * promotions + 0.300 * tailMillis + bytes * 0.001;
    }
}

record Packet(long time) {}
record WakeInterval(long start, long end) {}
record History(long row, SyncOperation operation, String status) {}
