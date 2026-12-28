import java.util.*;

class ManagerFixture {
    static SyncManager current;
    static final String TAG = "SyncManager";
    static final int TEMPORARY_ALLOWLIST_TYPE_FOREGROUND_SERVICE_NOT_ALLOWED = 0;
    static final int REASON_SYNC_MANAGER = 0;

    final SyncJobService jobService = new SyncJobService();
    final JobScheduler scheduler = new JobScheduler();
    final JobScheduler mJobScheduler = scheduler;
    final SyncStorageEngine mSyncStorageEngine = new SyncStorageEngine();
    final Constants mConstants = new Constants();
    final Object mAccountsLock = new Object();
    final Object mContext = new Object();
    final NotificationManager mNotificationMgr = new NotificationManager();
    final SyncLogger mLogger = SyncLogger.getInstance();
    final List<ActiveSyncContext> mActiveSyncContexts = new ArrayList<>();
    final List<SyncOperation> starts = new ArrayList<>();
    final List<Packet> packets = new ArrayList<>();
    final List<WakeInterval> wakeIntervals = new ArrayList<>();
    final List<Long> opportunities = new ArrayList<>();
    final List<History> history = new ArrayList<>();
    final Map<Long, Integer> completed = new HashMap<>();
    final PriorityQueue<AttemptFinish> due = new PriorityQueue<>(
            Comparator.comparingLong(AttemptFinish::time)
                    .thenComparingLong(finish -> finish.context().mHistoryRowId));
    final Queue<ScheduleSyncMessagePayload> posted = new ArrayDeque<>();
    final Set<Account> noAccountAccess = new HashSet<>();
    AccountAndUser[] mRunningAccounts = new AccountAndUser[0];
    private int nextJob = 100;
    int cancelCount;
    Runnable onCancel;

    static boolean readyToSync(int userId) { return true; }
    static Object logSafe(Object logged) { return logged; }
    static StringBuilder formatDurationHMS(StringBuilder out, long time) { return out.append(time); }
    static boolean containsAccountAndUser(AccountAndUser[] accounts, Account account, int user) {
        return Arrays.asList(accounts).contains(new AccountAndUser(account, user));
    }

    void addAccount(Account account) {
        final AccountAndUser uid = new AccountAndUser(account, 0);
        if (!Arrays.asList(mRunningAccounts).contains(uid)) {
            mRunningAccounts = Arrays.copyOf(mRunningAccounts, mRunningAccounts.length + 1);
            mRunningAccounts[mRunningAccounts.length - 1] = uid;
        }
    }

    void removeAccount(Account account) {
        mRunningAccounts = Arrays.stream(mRunningAccounts)
                .filter(entry -> !entry.account().equals(account)).toArray(AccountAndUser[]::new);
    }

    int computeSyncable(Account account, int userId, String authority, boolean checkAccountAccess,
            boolean checkStoppedState) {
        SyncReplay.require(checkAccountAccess && checkStoppedState, "eligibility flags");
        return noAccountAccess.contains(account)
                ? SyncStorageEngine.AuthorityInfo.SYNCABLE_NO_ACCOUNT_ACCESS
                : SyncStorageEngine.AuthorityInfo.SYNCABLE;
    }

    boolean dispatchSyncOperation(SyncOperation op) {
        SyncReplay.require(op.isIgnoreSettings() || mSyncStorageEngine.getSyncAutomatically(
                op.target.account, op.target.userId, op.target.provider), "ineligible dispatch");
        starts.add(op);
        final ActiveSyncContext context = new ActiveSyncContext(op, starts.size());
        mActiveSyncContexts.add(context);
        packets.add(new Packet(SystemClock.now));
        due.add(new AttemptFinish(SystemClock.now + 4_000, context));
        return true;
    }

    void startJob(int id) {
        final JobInfo job = Objects.requireNonNull(scheduler.jobs.get(id), "missing job");
        if (job.isPeriodic()) {
            final long deadline = scheduler.periodicDeadlines.get(id);
            SyncReplay.require(SystemClock.now >= deadline - job.flex && SystemClock.now <= deadline,
                    "periodic outside flex window");
        }
        final JobParameters params = new JobParameters(job, 0);
        wakeIntervals.add(new WakeInterval(SystemClock.now, SystemClock.now + 1));
        SyncReplay.require(jobService.onStartJob(params), "job start");
        runPostedSchedules();
    }

    void stopJob(int id, int reason) {
        final JobInfo job = Objects.requireNonNull(scheduler.jobs.get(id), "missing stop job");
        if (!job.isPeriodic()) {
            scheduler.jobs.remove(id);
        }
        final JobParameters params = new JobParameters(job, reason);
        wakeIntervals.add(new WakeInterval(SystemClock.now, SystemClock.now + 1));
        SyncReplay.require(!jobService.onStopJob(params), "unexpected JobScheduler retry");
        runPostedSchedules();
    }

    void finish(ActiveSyncContext context, SyncResult result) {
        final Message msg = Message.obtain();
        msg.what = HandlerFixture.MESSAGE_SYNC_FINISHED;
        msg.obj = new SyncFinishedOrCancelledMessagePayload(context, result);
        SyncManager.sendMessage(msg);
        runPostedSchedules();
    }

    void runPostedSchedules() {
        while (!posted.isEmpty()) {
            final ScheduleSyncMessagePayload payload = posted.remove();
            current.scheduleSyncOperationH(payload.syncOperation, payload.minDelayMillis);
        }
    }

    void advance(long time) {
        SyncReplay.require(time >= SystemClock.now, "clock moved backward");
        while (!due.isEmpty() && due.peek().time() <= time) {
            final AttemptFinish next = due.remove();
            final ActiveSyncContext active = next.context();
            SystemClock.now = next.time();
            if (mActiveSyncContexts.contains(active)) {
                packets.add(new Packet(SystemClock.now));
                System.arraycopy(active.remote, SyncReplay.CHUNK, active.received, SyncReplay.CHUNK,
                        SyncReplay.CHUNK);
                completed.put(active.mHistoryRowId, Arrays.hashCode(active.received));
            }
            finish(active, new SyncResult());
        }
        SystemClock.now = time;
    }

    static byte[] contentFor(SyncOperation op) {
        final byte[] content = new byte[2 * SyncReplay.CHUNK];
        new Random(Objects.hash(op.target.account.name, op.target.provider, op.getExtrasAsString()))
                .nextBytes(content);
        return content;
    }

    List<JobInfo> retriesOf(int id) {
        return scheduler.jobs.values().stream()
                .filter(job -> job.getExtras().getInt("sourcePeriodicId", -1) == id)
                .toList();
    }

    void runRetry(int id) {
        final List<JobInfo> retries = retriesOf(id);
        SyncReplay.require(retries.size() == 1, "expected one derived retry, saw " + retries.size());
        final JobInfo retry = retries.getFirst();
        advance(retry.getExtras().getLong("expectedRuntime"));
        startJob(retry.id);
        advance(SystemClock.now + 4_000);
        SyncReplay.require(retriesOf(id).isEmpty(), "stale retry");
    }

    boolean isSyncStillActiveH(ActiveSyncContext context) {
        return mActiveSyncContexts.contains(context);
    }
    void stopSyncEvent(long row, SyncOperation op, String status, int upstream, int downstream,
            long elapsed) {
        history.add(new History(row, op, status));
    }
    void installHandleTooManyDeletesNotification(Account account, String provider, long count,
            int userId) {
        throw new AssertionError("unexpected too-many-deletions");
    }

    void verifyJobScheduler() {}
    JobScheduler getJobScheduler() { return scheduler; }
    SyncStorageEngine getSyncStorageEngine() { return mSyncStorageEngine; }
    int getUnusedJobIdH() { return nextJob++; }

    class HandlerFixture {
        static final int MESSAGE_SYNC_FINISHED = 1;
        static final int MESSAGE_MONITOR_SYNC = 8;
        static final int MESSAGE_START_SYNC = 10;
        static final int MESSAGE_STOP_SYNC = 11;
        static final int MESSAGE_SCHEDULE_SYNC = 12;

        Message obtainMessage(int what, ScheduleSyncMessagePayload data) {
            return new Message() {
                @Override void sendToTarget() {
                    posted.add(data);
                }
            };
        }
        void removeMessages(int what, Object data) {}
    }

    static class SyncFinishedOrCancelledMessagePayload {
        final ActiveSyncContext activeSyncContext;
        final SyncResult syncResult;
        SyncFinishedOrCancelledMessagePayload(ActiveSyncContext context, SyncResult result) {
            activeSyncContext = context;
            syncResult = result;
        }
    }
    record ScheduleSyncMessagePayload(SyncOperation syncOperation, long minDelayMillis) {}
    record AttemptFinish(long time, ActiveSyncContext context) {}
}

class ActiveSyncContext {
    final SyncOperation mSyncOperation;
    final long mHistoryRowId;
    final long mStartTime = SystemClock.now;
    final Adapter mSyncAdapter = new Adapter();
    volatile boolean mAdapterConnectionReceived;
    boolean mIsLinkedToDeath = true;
    final Object mSyncInfo = new Object();
    final byte[] remote;
    final byte[] received = new byte[2 * SyncReplay.CHUNK];

    ActiveSyncContext(SyncOperation op, long row) {
        mSyncOperation = op;
        mHistoryRowId = row;
        remote = ManagerFixture.contentFor(op);
        System.arraycopy(remote, 0, received, 0, SyncReplay.CHUNK);
    }
    void close() {
        ManagerFixture.current.wakeIntervals.add(new WakeInterval(mStartTime, SystemClock.now));
    }
}

class Adapter {
    Adapter asBinder() { return this; }
    void unlinkToDeath(ActiveSyncContext context, int flags) {}
    void cancelSync(ActiveSyncContext context) throws RemoteException {
        final ManagerFixture manager = ManagerFixture.current;
        manager.cancelCount++;
        if (manager.onCancel != null) {
            manager.onCancel.run();
            manager.onCancel = null;
        }
    }
}

class SyncStorageEngine {
    static final long NOT_IN_BACKOFF_MODE = -1;
    static final int SOURCE_OTHER = 0, SOURCE_PERIODIC = 4;
    static final String[] SOURCES = {"OTHER", "", "", "", "PERIODIC"};
    static final String MESG_SUCCESS = "success", MESG_CANCELED = "canceled";
    record Target(Account account, int user, String provider) {}
    final Map<Target, Pair<Long, Long>> backoffs = new HashMap<>();
    final Map<Target, Long> delays = new HashMap<>();
    final Map<Target, Boolean> automatic = new HashMap<>();

    static class AuthorityInfo {
        static final int NOT_SYNCABLE = 0, SYNCABLE = 1, SYNCABLE_NO_ACCOUNT_ACCESS = 3;
    }

    static Target key(EndPoint op) { return new Target(op.account, op.userId, op.provider); }
    void setClockValid() {}
    void setAutomatic(EndPoint op, boolean state) { automatic.put(key(op), state); }
    boolean getMasterSyncAutomatically(int user) { return true; }
    boolean getSyncAutomatically(Account account, int user, String provider) {
        return automatic.getOrDefault(new Target(account, user, provider), false);
    }
    Pair<Long, Long> getBackoff(EndPoint op) {
        return backoffs.getOrDefault(key(op), new Pair<>(NOT_IN_BACKOFF_MODE, NOT_IN_BACKOFF_MODE));
    }
    void setBackoff(EndPoint op, long time, long delay) {
        backoffs.put(key(op), new Pair<>(time, delay));
    }
    long getDelayUntilTime(EndPoint op) { return delays.getOrDefault(key(op), 0L); }
    void setDelayUntilTime(EndPoint op, long time) { delays.put(key(op), time); }
    void markPending(EndPoint op, boolean state) {}
    void removeActiveSync(Object active, int user) {}
}

class EndPoint {
    final Account account;
    final String provider;
    final int userId;
    EndPoint(Account account, String provider, int userId) {
        this.account = account;
        this.provider = provider;
        this.userId = userId;
    }
    boolean matchesSpec(EndPoint spec) {
        return (userId == spec.userId || userId == -1 || spec.userId == -1)
                && (spec.account == null || account.equals(spec.account))
                && (spec.provider == null || provider.equals(spec.provider));
    }
}

class Account {
    final String name, type;
    Account(String name, String type) { this.name = name; this.type = type; }
    @Override public boolean equals(Object other) {
        return other instanceof Account account && name.equals(account.name) && type.equals(account.type);
    }
    @Override public int hashCode() { return Objects.hash(name, type); }
    @Override public String toString() { return name + "/" + type; }
}

record AccountAndUser(Account account, int userId) {}

class Pair<A, B> {
    final A first;
    final B second;
    Pair(A first, B second) { this.first = first; this.second = second; }
}

class Constants {
    long getKeyExemptionTempWhitelistDurationInSeconds() { return 0; }
    int getMaxRetriesWithAppStandbyExemption() { return 5; }
    int getInitialSyncRetryTimeInSeconds() { return 30; }
    int getMaxSyncRetryTimeInSeconds() { return 3_600; }
    double getRetryTimeIncreaseFactor() { return 2; }
}

class SyncResult {
    final Stats stats = new Stats();
    class Stats {
        int numAuthExceptions, numIoExceptions, numParseExceptions, numConflictDetectedExceptions;
        long numDeletes;
    }
    boolean syncAlreadyInProgress, tooManyRetries, tooManyDeletions, databaseError;
    boolean fullSyncRequested;
    long delayUntil;
    boolean hasError() { return hasSoftError(); }
    boolean hasSoftError() { return stats.numIoExceptions > 0; }
    boolean madeSomeProgress() { return false; }
}

class NotificationManager {
    void cancelAsUser(String tag, int id, UserHandle user) {}
}

class Flags {
    static boolean syncoperationEnforceBundleSanitization() { return true; }
}

class android {
    static class content {
        static class flags {
            static class Flags {
                static boolean syncoperationEnforceBundleSanitization() { return true; }
            }
        }
    }
}

class SystemMessage {
    static final int NOTE_SYNC_ERROR = 1;
}

class RemoteException extends Exception {}

interface SyncAdapterStateFetcher {
    int getStandbyBucket(int userId, String pkg);
    boolean isAppActive(int uid);
}
