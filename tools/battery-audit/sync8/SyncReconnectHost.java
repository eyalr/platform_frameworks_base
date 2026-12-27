import java.lang.management.ManagementFactory;
import java.util.*;

@interface Nullable {}

class Log {
    static final int VERBOSE = 2;
    static void v(String tag, String text) {}
    static boolean isLoggable(String tag, int priority) { return false; }
}
class Slog {
    static void v(String tag, String text) {}
    static void e(String tag, String text, Object... cause) {}
    static void i(String tag, String text) {}
    static int errors;
    static void wtf(String tag, String text) { errors++; }
}
class Context {}
class ComponentName { ComponentName(Context context, Class<?> service) {} }
class SyncJobService {}
class LocalServices {
    static <T> T getService(Class<T> type) { return null; }
}
class DeviceIdleInternal {
    void addPowerSaveTempWhitelistApp(int uid, String pkg, long duration, int type,
            int userId, boolean sync, int reason, String text) {}
}
class UsageStatsManagerInternal {
    void reportSyncScheduled(String pkg, int userId, boolean exempt) {}
}
class UserHandle {
    static int getUserId(int uid) { return 0; }
}
class Process { static final int SYSTEM_UID = 1000; }
class Pair<A, B> {
    final A first;
    final B second;
    Pair(A first, B second) { this.first = first; this.second = second; }
}
class Constants {
    long getKeyExemptionTempWhitelistDurationInSeconds() { return 0; }
}
class Intent {}
class Bundle extends LinkedHashMap<String, Object> {
    Bundle() {}
    Bundle(String label) { put("label", label); }
    Bundle(Bundle other) { super(other); }
    String key() { return (String) get("label"); }
    void putParcelable(String key, Account account) { put(key, account); }
}
class PersistableBundle extends LinkedHashMap<String, Object> {
    boolean getBoolean(String key) { return getBoolean(key, false); }
    boolean getBoolean(String key, boolean fallback) {
        return get(key) instanceof Boolean value ? value : fallback;
    }
    long getLong(String key) { return get(key) instanceof Long value ? value : 0; }
    int getInt(String key) { return getInt(key, 0); }
    int getInt(String key, int fallback) { return get(key) instanceof Integer value ? value : fallback; }
    String getString(String key) { return get(key) instanceof String value ? value : null; }
    PersistableBundle getPersistableBundle(String key) {
        return get(key) instanceof PersistableBundle value ? value : null;
    }
}
abstract class BroadcastReceiver {
    public abstract void onReceive(Context context, Intent intent);
}
class ContentResolver {
    static final int SYNC_OBSERVER_TYPE_SETTINGS = 1;
    static final int SYNC_EXEMPTION_NONE = 0;
    static final int SYNC_EXEMPTION_PROMOTE_BUCKET_WITH_TEMP = 2;
}
class SystemClock {
    static long elapsedRealtime() { return 10_000; }
}
class Account {
    final String name;
    final String type;
    Account(String name, String type) {
        if (name == null || name.isEmpty() || type == null || type.isEmpty()) {
            throw new IllegalArgumentException("invalid account");
        }
        this.name = name;
        this.type = type;
    }
    @Override public String toString() { return "Account{type=" + type + "}"; }
    @Override public boolean equals(Object other) {
        return other instanceof Account account && name.equals(account.name) && type.equals(account.type);
    }
    @Override public int hashCode() { return 31 * name.hashCode() + type.hashCode(); }
}
class AccountAndUser {
    final Account account;
    final int userId;
    AccountAndUser(Account account, int userId) { this.account = account; this.userId = userId; }
    @Override public boolean equals(Object other) {
        return other instanceof AccountAndUser key && userId == key.userId && account.equals(key.account);
    }
    @Override public int hashCode() { return 31 * account.hashCode() + userId; }
}
class EndPoint {
    static final EndPoint USER_ALL_PROVIDER_ALL_ACCOUNTS_ALL = new EndPoint(null, null, -1);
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
                && (spec.account == null || spec.account.equals(account))
                && (spec.provider == null || spec.provider.equals(provider));
    }
}
class ArrayMap<K, V> extends HashMap<K, V> {}
class SparseArray<V> {
    private final Map<Integer, V> map = new HashMap<>();
    V get(int key) { return map.get(key); }
    void put(int key, V value) { map.put(key, value); }
}
class ArraySet<T> extends ArrayList<T> {
    @Override public boolean add(T value) { return !contains(value) && super.add(value); }
    T valueAt(int i) { return get(i); }
}
class AccountInfo {
    final AccountAndUser accountAndUser;
    final Map<String, AuthorityInfo> authorities = new LinkedHashMap<>();
    AccountInfo(AccountAndUser a) { accountAndUser = a; }
}
class AuthorityInfo {
    final EndPoint target;
    long backoffTime, backoffDelay;
    AuthorityInfo(EndPoint t, long time, long delay) {
        target = t;
        backoffTime = time;
        backoffDelay = delay;
    }
}
class StorageFixture {
    static final long NOT_IN_BACKOFF_MODE = -1;
    static final String TAG = "SyncFixture";
    final Object mAuthorities = new Object();
    final Map<AccountAndUser, AccountInfo> mAccounts = new LinkedHashMap<>();
    final List<Integer> reportedUsers = new ArrayList<>();
    final List<Long> serverDelays = new ArrayList<>();
    final List<EndPoint> pending = new ArrayList<>();

    AuthorityInfo add(EndPoint e, long time, long delay) {
        AccountAndUser a = new AccountAndUser(e.account, e.userId);
        var group = mAccounts.computeIfAbsent(a, AccountInfo::new);
        var entry = new AuthorityInfo(e, time, delay);
        group.authorities.put(e.provider, entry);
        return entry;
    }

    void reportChange(int kind, String pkg, int user) { reportedUsers.add(user); }
    void reportChange(int kind, EndPoint target) { reportedUsers.add(target.userId); }
    Pair<Long, Long> getBackoff(EndPoint target) {
        var group = mAccounts.get(new AccountAndUser(target.account, target.userId));
        var authority = group == null ? null : group.authorities.get(target.provider);
        return authority == null ? null : new Pair<>(authority.backoffTime, authority.backoffDelay);
    }
    long getDelayUntilTime(EndPoint target) { return 0; }
    void setDelayUntilTime(EndPoint e, long delay) { serverDelays.add(delay); }
    AuthorityInfo getOrCreateAuthorityLocked(EndPoint e, int id, boolean force) {
        AccountInfo account = mAccounts.get(new AccountAndUser(e.account, e.userId));
        if (account != null && account.authorities.containsKey(e.provider)) {
            return account.authorities.get(e.provider);
        }
        return add(e, NEVER, NEVER);
    }
    private static final long NEVER = NOT_IN_BACKOFF_MODE;
    void markPending(EndPoint target, boolean state) {
        pending.removeIf(existing -> existing.matchesSpec(target));
        if (state) pending.add(target);
    }
    boolean isSyncPending(EndPoint target) { return pending.stream().anyMatch(op -> op.matchesSpec(target)); }
}
class SyncOperation {
    static final int NO_JOB_ID = -1;
    int jobId;
    final EndPoint target;
    final String label;
    final Bundle mImmutableExtras;
    final boolean isPeriodic;
    final String key;
    long expectedRuntime = 10_000;
    int sourcePeriodicId = -1;
    int owningUid = 1000;
    int syncExemptionFlag, syncSource, retries;
    boolean scheduleEjAsRegularJob;
    long periodMillis, flexMillis;
    boolean hasIgnoreBackoff() { return false; }
    int getJobBias() { return 0; }
    boolean isNotAllowedOnMetered() { return false; }
    boolean isAppStandbyExempted() { return false; }
    boolean hasRequireCharging() { return false; }
    boolean isScheduledAsExpeditedJob() { return false; }
    SyncOperation toJobInfoExtras() { return this; }
    String wakeLockName() { return label; }
    String owningPackage = "fixture";
    SyncOperation(int jobId, EndPoint target, String label, boolean isPeriodic) {
        this(0, target, 1000, "fixture", 0, 0, new Bundle(label), false, isPeriodic,
                -1, 0, 0, ContentResolver.SYNC_EXEMPTION_NONE);
        this.jobId = jobId;
    }

    SyncOperation(int formatter, EndPoint target, int uid, String owner, int reason, int source, Bundle extras,
            boolean allowParallel, boolean periodic, int parentId, long period,
            long flex, int exemption) {
        this.target = target;
        this.owningUid = uid;
        this.owningPackage = owner;
        this.syncSource = source;
        this.mImmutableExtras = new Bundle(extras);
        this.label = extras.key();
        this.isPeriodic = periodic;
        this.sourcePeriodicId = parentId;
        this.periodMillis = period;
        this.flexMillis = flex;
        this.syncExemptionFlag = exemption;
        this.key = switch (formatter) {
            case 0 -> stockKey();
            case 1 -> sharedConcatKey();
            case 2 -> chainedKey();
            case 3 -> sizedKey();
            default -> throw new AssertionError("unknown formatter");
        };
    }

    // EXTRACT_KEY

    boolean areExtrasEqual(Bundle extras, boolean includeSettings) { return label.equals(extras.key()); }
}
class JobInfo {
    static final int NETWORK_TYPE_UNMETERED = 2;
    static final int NETWORK_TYPE_ANY = 1;
    static final int FLAG_EXEMPT_FROM_APP_STANDBY = 8;
    final SyncOperation operation;
    final long delayMs;
    final PersistableBundle extras;
    boolean nativePeriodic;
    JobInfo(SyncOperation operation, long delayMs) {
        this.operation = operation;
        this.delayMs = delayMs;
        nativePeriodic = operation.isPeriodic;
        extras = new PersistableBundle();
        extras.put("SyncManagerJob", true);
        extras.put("accountName", operation.target.account.name);
        extras.put("accountType", operation.target.account.type);
        extras.put("provider", operation.target.provider);
        extras.put("userId", operation.target.userId);
        extras.put("isPeriodic", operation.isPeriodic);
        extras.put("jobId", operation.jobId);
        extras.put("expectedRuntime", operation.expectedRuntime);
        extras.put("sourcePeriodicId", operation.sourcePeriodicId);
        extras.put("owningUid", operation.owningUid);
        extras.put("owningPackage", operation.owningPackage);
        extras.put("syncExemptionFlag", operation.syncExemptionFlag);
        extras.put("periodMillis", operation.periodMillis);
        extras.put("flexMillis", operation.flexMillis);
        var bundle = new PersistableBundle();
        bundle.putAll(operation.mImmutableExtras);
        extras.put("syncExtras", bundle);
    }
    PersistableBundle getExtras() { return extras; }
    boolean isPeriodic() { return nativePeriodic; }
    boolean isExpedited() { return false; }
    static class Builder {
        private SyncOperation operation;
        private long delay;
        Builder(int id, ComponentName component) {}
        Builder setExtras(SyncOperation op) { operation = op; return this; }
        Builder setRequiredNetworkType(int value) { return this; }
        Builder setRequiresStorageNotLow(boolean value) { return this; }
        Builder setPersisted(boolean value) { return this; }
        Builder setBias(int value) { return this; }
        Builder setFlags(int value) { return this; }
        Builder setPeriodic(long period, long flex) { return this; }
        Builder setMinimumLatency(long value) { delay = value; return this; }
        Builder setRequiresCharging(boolean value) { return this; }
        Builder setExpedited(boolean value) { return this; }
        JobInfo build() { return new JobInfo(operation, delay); }
    }
}
record JobStatus(String getNamespace, JobInfo getJob) {}
class JobStore {
    final ArraySet<JobStatus> entries = new ArraySet<>();
    ArraySet<JobStatus> getJobsByUid(int uid) { return entries; }
}
class SchedulerFixture {
    final Object mLock = new Object();
    final String namespace = "SyncManager";
    final JobStore mJobs = new JobStore();
}
class ActiveSyncContext {
    final SyncOperation mSyncOperation;
    final Object mSyncAdapter;

    ActiveSyncContext(SyncOperation operation, boolean bound) {
        mSyncOperation = operation;
        mSyncAdapter = bound ? new Object() : null;
    }
}
record Posted(SyncOperation syncOperation, long minDelayMillis) {}
class ManagerFixture {
    static final String TAG = "SyncFixture";
    static final int MESSAGE_SCHEDULE_SYNC = 12;
    static final int TEMPORARY_ALLOWLIST_TYPE_FOREGROUND_SERVICE_NOT_ALLOWED = 0;
    static final int REASON_SYNC_MANAGER = 0;
    final Context mContext = new Context();
    final Constants mConstants = new Constants();
    final Scheduler scheduler = new Scheduler();
    final ArrayDeque<Posted> posts = new ArrayDeque<>();
    final List<String> stopQueue = new ArrayList<>();
    final List<Integer> canceled = new ArrayList<>();
    final List<ActiveSyncContext> mActiveSyncContexts = new ArrayList<>();
    final Set<String> runningAdapters = new HashSet<>();
    final SyncHandler mSyncHandler = new SyncHandler();
    final JobScheduler mJobScheduler = new JobScheduler();
    final Logger mLogger = new Logger();

    boolean mDataConnectionIsConnected;
    boolean network;
    int enumerations;
    int scheduleCalls;
    List<Integer> scheduledIds;
    static Object logSafe(Object entry) { return entry; }
    int getUnusedJobIdH() { throw new AssertionError("job id unexpectedly missing"); }
    void scheduleSyncOperationH(SyncOperation op, long minDelay) {
        throw new UnsupportedOperationException();
    }
    int startingTransfers;
    int stoppingTransfers;
    int duplicateDrops;
    long modelBytes;

    static class Logger {
        void log(Object... unused) {}
    }

    record ScheduleSyncMessagePayload(SyncOperation syncOperation, long minDelayMillis) {}

    final class SyncHandler {
        static final int MESSAGE_SCHEDULE_SYNC = ManagerFixture.MESSAGE_SCHEDULE_SYNC;
        ActiveSyncContext findActiveSyncContextH(int jobId) {
            return ManagerFixture.this.findActiveSyncContextH(jobId);
        }

        Message obtainMessage(int what, ScheduleSyncMessagePayload payload) {
            if (what != MESSAGE_SCHEDULE_SYNC) throw new AssertionError("wrong handler event");
            return new Message(payload);
        }
    }

    final class Message {
        final ScheduleSyncMessagePayload payload;
        Message(ScheduleSyncMessagePayload payload) { this.payload = payload; }
        void sendToTarget() { posts.add(new Posted(payload.syncOperation, payload.minDelayMillis)); }
    }

    final class JobScheduler {
        static final int RESULT_FAILURE = 0;
        int scheduleAsPackage(JobInfo job, String pkg, int userId, String wakeLock) {
            scheduleCalls++;
            if (scheduledIds != null) scheduledIds.add(job.operation.jobId);
            scheduler.mJobs.entries.add(new JobStatus(scheduler.namespace, job));
            return 1;
        }
        List<JobInfo> getAllPendingJobs() { enumerations++; return scheduler.all(); }
        void cancel(int id) {
            canceled.add(id);
            scheduler.mJobs.entries.removeIf(job -> {
                SyncOperation op = job.getJob().operation;
                if (op.jobId != id || !scheduler.namespace.equals(job.getNamespace())) return false;
                if (runningAdapters.contains(op.label)) stopQueue.add(op.label);
                return true;
            });
        }
    }

    ActiveSyncContext findActiveSyncContextH(int jobId) { throw new UnsupportedOperationException(); }
    void ordinarySweep() { throw new UnsupportedOperationException(); }
    StorageFixture storage() { throw new UnsupportedOperationException(); }
    void requestDelay(EndPoint target, long seconds) { throw new UnsupportedOperationException(); }
    public void clearScheduledSyncOperations(EndPoint target) { throw new UnsupportedOperationException(); }
    public void cancelScheduledSyncOperation(EndPoint target, Bundle extras) { throw new UnsupportedOperationException(); }
    void broadcast() { throw new UnsupportedOperationException(); }
    boolean readDataConnectionState() { return network; }
    JobScheduler getJobScheduler() { return mJobScheduler; }
    StorageFixture getSyncStorageEngine() { return storage(); }
    void verifyJobScheduler() {}
    void notifyNetwork(boolean connected) { network = connected; broadcast(); }
    void addJob(SyncOperation operation, long delayMs) {
        scheduler.mJobs.entries.removeIf(job -> scheduler.namespace.equals(job.getNamespace())
                && job.getJob().operation.jobId == operation.jobId);
        scheduler.mJobs.entries.add(new JobStatus(scheduler.namespace, new JobInfo(operation, delayMs)));
    }

    void activate(SyncOperation op, boolean bound) {
        mActiveSyncContexts.add(new ActiveSyncContext(op, bound));
        if (bound) runningAdapters.add(op.label);
    }

    void processNetworkLoss(SyncOperation op) {
        // A legitimate scheduler STOP removes the old attempt and synchronously
        // defers it through scheduleSyncOperationH. The scheduler may run it later.
        scheduler.mJobs.entries.removeIf(job -> scheduler.namespace.equals(job.getNamespace())
                && job.getJob().operation.jobId == op.jobId);
        if (mActiveSyncContexts.removeIf(asc -> asc.mSyncOperation.jobId == op.jobId)) {
            if (runningAdapters.remove(op.label)) stoppingTransfers++;
            addJob(op, 0);
        }
    }

    void processStops() {
        for (String label : stopQueue) {
            mActiveSyncContexts.removeIf(asc -> asc.mSyncOperation.label.equals(label));
            if (runningAdapters.remove(label)) stoppingTransfers++;
        }
        stopQueue.clear();
    }

    void processReposts() {
        while (!posts.isEmpty()) {
            Posted post = posts.removeFirst();
            SyncOperation op = post.syncOperation();
            // Model SyncManager's duplicate-active check, which rejects an exact key
            // before the pending job scheduler receives the replay.
            if (runningAdapters.contains(op.label)) {
                duplicateDrops++;
            } else {
                addJob(op, post.minDelayMillis());
                if (post.minDelayMillis() == 0 && op.label.startsWith("transfer")) {
                    activate(op, true);
                    startingTransfers++;
                    modelBytes += 65_536;
                }
            }
        }
    }
}

public class SyncReconnectHost {
    static final Account MAIL = new Account("fixture", "mail");
    static final Account OTHER_TYPE = new Account("fixture", "other");
    static final EndPoint U0 = new EndPoint(MAIL, "contacts", 0);
    static final EndPoint U10 = new EndPoint(MAIL, "contacts", 10);
    static final EndPoint U20 = new EndPoint(MAIL, "contacts", 20);
    static final EndPoint U30 = new EndPoint(MAIL, "contacts", 30);
    static final EndPoint CAL = new EndPoint(MAIL, "calendar", 0);
    static final EndPoint OTHER = new EndPoint(OTHER_TYPE, "contacts", 0);
    static final long NEVER = -1;
    static volatile int sink;

    static void require(boolean condition, String label) {
        if (!condition) throw new AssertionError(label);
    }

    static void initialReconcile() {
        for (ManagerFixture f : List.of(new BaseA(), new Candidate())) {
            f.storage().add(U0, NEVER, NEVER);
            f.addJob(new SyncOperation(3, U0, "restored-retry", false), 90_000);
            f.addJob(new SyncOperation(5, U0, "already-due-periodic", true), 0);
            f.notifyNetwork(true);
            require(f.canceled.equals(List.of(3)), "first connection must reconcile restored job");
            require(f.posts.size() == 1 && f.posts.getFirst().minDelayMillis() == 0,
                    "first connection must resume restored job through original scheduling");
        }
        ManagerFixture f = new Candidate();
        f.storage().add(U0, NEVER, NEVER);
        f.addJob(new SyncOperation(3, U0, "restored-retry", false), 90_000);
        f.mDataConnectionIsConnected = true; // mSyncHandler sampled connected before first broadcast.
        f.notifyNetwork(true);
        require(f.canceled.isEmpty(), "patch added a reconnect without a stock connectivity edge");
        f.notifyNetwork(false);
        f.notifyNetwork(true);
        require(f.canceled.equals(List.of(3)), "first observed stock reconnect did not reconcile restored jobs");
        int enumerations = f.enumerations;
        f.notifyNetwork(true);
        require(f.enumerations == enumerations && f.posts.size() == 1, "duplicate connected broadcast");
    }

    static void exactMixedTargets(ManagerFixture f, boolean patch) {
        f.notifyNetwork(true); // Consume first reconciliation, with an empty job store.
        f.notifyNetwork(false);
        AuthorityInfo activeBackoff = f.storage().add(U0, 50_000, 30_000);
        AuthorityInfo expiredBackoff = f.storage().add(U20, 1_000, 30_000);
        AuthorityInfo delayOnlyBackoff = f.storage().add(U30, NEVER, 30_000);
        f.storage().add(U10, NEVER, NEVER);
        f.storage().add(CAL, NEVER, NEVER);
        f.storage().add(OTHER, NEVER, NEVER);
        // All targets passed with reconstructed values to exercise exact equality across DTOs.
        f.addJob(new SyncOperation(1, new EndPoint(new Account("fixture", "mail"), "contacts", 0),
                "future-backoff", false), 40_000);
        f.addJob(new SyncOperation(2, U20, "expired-backoff", false), 0);
        f.addJob(new SyncOperation(3, U30, "backoff-history", false), 10_000);
        f.addJob(new SyncOperation(4, U10, "other-user", false), 30_000);
        f.addJob(new SyncOperation(5, CAL, "different-authority", false), 30_000);
        f.addJob(new SyncOperation(6, OTHER, "different-account-type", false), 30_000);
        f.addJob(new SyncOperation(7, new EndPoint(MAIL, "unknown", 0), "unknown-authority", false), 15_000);
        f.addJob(new SyncOperation(8, U0, "due-periodic", true), 0);
        f.notifyNetwork(true);
        require(f.canceled.equals(patch ? List.of(3, 2, 1) : List.of(7, 6, 5, 4, 3, 2, 1)),
                "incorrect targets: " + f.canceled);
        require(f.posts.stream().map(post -> post.syncOperation().jobId).toList().equals(f.canceled),
                "repost ordering changed");
        require(f.posts.stream().allMatch(post -> post.minDelayMillis() == 0), "changed targets got new delay");
        require(activeBackoff.backoffTime == NEVER && activeBackoff.backoffDelay == NEVER
                && expiredBackoff.backoffTime == NEVER && expiredBackoff.backoffDelay == NEVER
                && delayOnlyBackoff.backoffDelay == NEVER, "backoffs not cleared");
        require(f.storage().reportedUsers.equals(List.of(30, 20)), "legacy observer loop changed");
        System.out.printf("changed_backoff_targets,%s,%d,%d,%d,%d,%d,%d,,%n", f.getClass().getSimpleName(),
                f.enumerations - 1, f.canceled.size(), f.posts.size(), f.stoppingTransfers,
                f.startingTransfers, f.modelBytes);
    }

    static void unaffectedLiveTransfers(ManagerFixture f, boolean stopFirst) {
        boolean avoidsWholePass = false;
        boolean stock = false;
        f.notifyNetwork(true);
        f.notifyNetwork(false);
        f.storage().add(U0, NEVER, NEVER);
        var transfer = new SyncOperation(1, U0, "transfer-running", false);
        f.addJob(transfer, 0);
        f.activate(transfer, true);
        var local = new SyncOperation(2, U0, "local-delay", false);
        local.expectedRuntime = 40_000;
        f.addJob(local, 30_000);
        f.addJob(new SyncOperation(3, U0, "periodic-due", true), 0);
        f.posts.addLast(new Posted(new SyncOperation(4, CAL, "earlier-queued-reschedule", false), 1_000));
        f.notifyNetwork(true);
        require(f.enumerations == (avoidsWholePass ? 1 : 2), "unexpected job enumeration on reconnect");
        var expectedCanceled = stock ? List.of(2, 1) : avoidsWholePass ? List.of() : List.of(2);
        require(f.canceled.equals(expectedCanceled), "reconnect canceled unexpected jobs");
        require(f.posts.getFirst().syncOperation().jobId == 4, "earlier queued work reordered");
        int newPosts = f.posts.size() - 1;
        if (stopFirst) f.processStops();
        f.processReposts();
        if (!stopFirst) f.processStops();
        JobInfo localJob = f.scheduler.mJobs.entries.stream().map(JobStatus::getJob)
                .filter(job -> job.operation.jobId == 2).findFirst().orElseThrow();
        long localLaunchDelay = avoidsWholePass ? 30_000 : 0;
        require(localJob.delayMs == localLaunchDelay, "local sync release changed unexpectedly");
        // Isolate this job's launch opportunity using a synthetic connectivity window.
        boolean localLaunchCold = localJob.delayMs >= 5_000;
        require(localLaunchCold == avoidsWholePass, "radio-window counterexample changed");
        require(f.stoppingTransfers == (stock ? 1 : 0), "unexpected transfer cancellation");
        require(f.startingTransfers == (stock && stopFirst ? 1 : 0), "unexpected transfer replay");
        require(f.duplicateDrops == (stock && !stopFirst ? 1 : 0), "unexpected duplicate outcome");
        System.out.printf("unaffected_%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                stopFirst ? "stop_first" : "repost_first", f.getClass().getSimpleName(),
                f.enumerations - 1, f.canceled.size(), newPosts,
                f.stoppingTransfers, f.startingTransfers, f.modelBytes, localJob.delayMs,
                localLaunchCold ? 1 : 0);
    }

    static void boundAdapterGuards(java.util.function.Supplier<ManagerFixture> create) {
        ManagerFixture f = create.get();
        AuthorityInfo backoff = f.storage().add(U0, 55_000, 45_000);
        var same = new SyncOperation(11, U0, "transfer-bound", false);
        same.owningPackage = null;
        f.addJob(same, 0);
        f.activate(same, true);
        var unbound = new SyncOperation(12, U0, "unbound", false);
        f.addJob(unbound, 30_000);
        f.activate(unbound, false);
        var old = new SyncOperation(13, U0, "old-job", false);
        f.activate(old, true);
        f.addJob(new SyncOperation(13, U0, "replacement", false), 30_000);
        var oldRuntime = new SyncOperation(14, U0, "runtime-replacement", false);
        f.activate(oldRuntime, true);
        var replacement = new SyncOperation(14, U0, "runtime-replacement", false);
        replacement.expectedRuntime++;
        f.addJob(replacement, 30_000);
        f.addJob(new SyncOperation(75, U0, "bucket-collision", false), 30_000);
        f.notifyNetwork(true);
        require(f.canceled.equals(List.of(75, 14, 13, 12)), "new job or unbound context skipped");
        require(f.runningAdapters.contains(same.label), "bound operation with null package was stopped");
        require(backoff.backoffTime == NEVER, "live adapter's backoff was not cleared");
        f.requestDelay(U0, 0);
        require(f.canceled.equals(List.of(75, 14, 13, 12, 11)),
                "ordinary delay reconciliation reused reconnect behavior");

        f = create.get();
        var explicitlyCanceled = new SyncOperation(15, U0, "transfer-explicit-cancel", false);
        f.addJob(explicitlyCanceled, 0);
        f.activate(explicitlyCanceled, true);
        f.cancelScheduledSyncOperation(U0, new Bundle(explicitlyCanceled.label));
        f.processStops();
        require(f.canceled.equals(List.of(15)) && f.stoppingTransfers == 1 && f.posts.isEmpty(),
                "a normal explicit cancellation no longer stops without retry");
    }

    static void duplicateActiveId(java.util.function.Supplier<ManagerFixture> create) {
        ManagerFixture f = create.get();
        var first = new SyncOperation(9, U0, "first-unbound", false);
        var second = new SyncOperation(9, U0, "second-bound", false);
        f.activate(first, false);
        f.activate(second, true);
        f.addJob(second, 0);
        f.notifyNetwork(true);
        require(f.canceled.equals(List.of(9)), "job ID summary changed first-match semantics");
    }

    static void trueNetworkLoss(java.util.function.Supplier<ManagerFixture> create,
            boolean stopBeforeReconnect) {
        ManagerFixture f = create.get();
        var transfer = new SyncOperation(1, U0, "transfer-network-loss", false);
        f.addJob(transfer, 0);
        f.activate(transfer, true);
        if (stopBeforeReconnect) f.processNetworkLoss(transfer);
        f.notifyNetwork(true);
        if (!stopBeforeReconnect) f.processNetworkLoss(transfer);
        require(f.canceled.equals(stopBeforeReconnect ? List.of(1) : List.of()),
                "reconnect did not distinguish a pending retry and a live attempt");
        f.processStops();
        f.processReposts();
        var failures = f.scheduler.mJobs.entries.stream()
                .filter(job -> job.getJob().operation.jobId == transfer.jobId).toList();
        require(f.stoppingTransfers == 1 && failures.size() == 1
                && failures.getFirst().getJob().delayMs == 0,
                "true non-cancel STOP did not stop once and leave a runnable retry");
        require(f.duplicateDrops == 0, "true STOP retry was lost as duplicate");
    }

    static void ordinaryTiming(ManagerFixture f) {
        f.storage().add(U0, NEVER, NEVER);
        f.addJob(new SyncOperation(1, U0, "ordinary-delayed", false), 30_000);
        f.addJob(new SyncOperation(2, U10, "different-user", false), 30_000);
        f.addJob(new SyncOperation(3, U0, "periodic", true), 0);
        f.requestDelay(U0, 0);
        require(f.canceled.equals(List.of(1)), "ordinary exact timing reschedule was changed");
        require(f.posts.getFirst().minDelayMillis() == 0, "ordinary delay contract changed");
        require(f.storage().serverDelays.equals(List.of(0L)), "adapter delay no longer stored");
    }

    static void duplicateReplay(java.util.function.Supplier<ManagerFixture> create) {
        // Zero duplicates, earlier winner, ties, promotion, an exempt losing
        // duplicate, and multiple matches. Actual pending iteration is reverse insertion.
        for (int scenario = 0; scenario < 6; scenario++) {
            ManagerFixture f = create.get();
            var request = new SyncOperation(41, U0, "same", false);
            f.storage().add(U0, NEVER, NEVER);
            var matching = new SyncOperation(42, U0, "same", false);
            matching.expectedRuntime = scenario == 1 || scenario == 3 || scenario == 5 ? 1 : 10_000;
            if (scenario == 3) request.syncExemptionFlag = 1;
            if (scenario == 4) matching.syncExemptionFlag = 1;
            if (scenario > 0) f.addJob(matching, 0);
            var other = new SyncOperation(43, U0, "same", false);
            other.expectedRuntime = 1;
            if (scenario == 5) f.addJob(other, 0);
            var periodic = new SyncOperation(44, U0, "same", true);
            f.addJob(periodic, 0);

            int oldWarnings = Slog.errors;
            f.scheduleSyncOperationH(request, 0);
            require(Slog.errors - oldWarnings == (scenario == 5 ? 1 : 0), "duplicate diagnostic");
            List<Integer> cancellations = switch (scenario) {
                case 2, 3, 4, 5 -> List.of(42);
                default -> List.of();
            };
            require(f.canceled.equals(cancellations), "duplicate winner/cancel order");
            require(f.scheduleCalls == (scenario == 1 || scenario == 5 ? 0 : 1), "duplicate schedule");
            require(request.syncExemptionFlag == (scenario == 3 || scenario == 4 ? 1 : 0),
                    "exemption transfer");
        }
    }

    static void malformedReplay(java.util.function.Supplier<ManagerFixture> create) {
        for (boolean nativePeriodic : List.of(false, true)) {
            for (boolean serializedPeriodic : List.of(false, true)) {
                ManagerFixture f = create.get();
                var existing = new SyncOperation(46, U0, "mixed", serializedPeriodic);
                existing.expectedRuntime = 1;
                var job = new JobInfo(existing, 0);
                job.nativePeriodic = nativePeriodic;
                f.scheduler.mJobs.entries.add(new JobStatus(f.scheduler.namespace, job));
                var request = new SyncOperation(47, U0, "mixed", false);
                f.scheduleSyncOperationH(request, 0);
                require(f.scheduleCalls == (serializedPeriodic ? 1 : 0), "mixed periodic flags");

                int oldWarnings = Slog.errors;
                job.extras.put("SyncManagerJob", false);
                f.scheduleSyncOperationH(new SyncOperation(48, U0, "foreign-check", false), 0);
                require(Slog.errors == oldWarnings + 1, "foreign record diagnostic");
            }
        }
        for (int shape = 0; shape < 3; shape++) {
            ManagerFixture f = create.get();
            var existing = new SyncOperation(49, U0, "periodic-malformed", true);
            var job = new JobInfo(existing, 0);
            if (shape == 0) job.extras.remove("accountName");
            if (shape == 1) job.extras.put("ACCOUNT:fixture", new PersistableBundle());
            if (shape == 2) job.extras.put("ACCOUNT:fixture", "invalid bundle");
            f.scheduler.mJobs.entries.add(new JobStatus(f.scheduler.namespace, job));
            try {
                f.scheduleSyncOperationH(new SyncOperation(50, U0, "malformed-check", false), 0);
                throw new AssertionError("malformed record silently skipped");
            } catch (IllegalArgumentException | NullPointerException expected) {
                // A scheduler periodic record still goes through parser validation.
            }
        }
    }

    record BenchFixture(ManagerFixture manager, List<JobStatus> original, int queued, int bound,
            SyncOperation newRequest) {}
    record Sample(double cpu, double allocated) {}

    static BenchFixture benchFixture(ManagerFixture f, int queued, int bound, int periodic,
            String layout) {
        f.notifyNetwork(true);
        for (int i = 0; i < queued + bound + periodic; i++) {
            EndPoint target = new EndPoint(new Account(layout.equals("distinct") ? "a" + i : "fixture", "mail"),
                    "contacts", layout.equals("cross-profile") ? i % 4 : 0);
            f.storage().add(target, NEVER, NEVER);
            var job = new SyncOperation(i, target, "job-" + i, i >= queued + bound);
            f.addJob(job, i < bound ? 0 : 30_000);
            if (i < bound) f.activate(job, true);
        }
        EndPoint requestTarget = new EndPoint(MAIL, "contacts", 0);
        f.storage().add(requestTarget, NEVER, NEVER);
        return new BenchFixture(f, List.copyOf(f.scheduler.mJobs.entries), queued, bound,
                new SyncOperation(10_000, requestTarget, "new-request", false));
    }

    static Sample sample(BenchFixture fixtures, int operations, boolean reconnect) {
        ManagerFixture f = fixtures.manager;
        var bean = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long start = bean.getCurrentThreadCpuTime();
        long startBytes = bean.getCurrentThreadAllocatedBytes();
        for (int i = 0; i < operations; i++) {
            f.scheduleCalls = 0;
            if (reconnect) {
                f.notifyNetwork(false);
                f.notifyNetwork(true);
                int expectedPosts = fixtures.queued + (f instanceof Aosp ? fixtures.bound : 0);
                require(f.posts.size() == expectedPosts, "unexpected reconnect repost count");
                while (!f.posts.isEmpty()) {
                    Posted posted = f.posts.removeFirst();
                    f.scheduleSyncOperationH(posted.syncOperation(), posted.minDelayMillis());
                }
            } else {
                f.scheduleSyncOperationH(fixtures.newRequest, 0);
            }
            require(f.scheduleCalls == (reconnect ? fixtures.queued : 1),
                    "not equal completed scheduling work");
            sink = f.canceled.size();
            f.canceled.clear();
            f.stopQueue.clear();
            f.storage().pending.clear();
            f.scheduler.mJobs.entries.clear();
            f.scheduler.mJobs.entries.addAll(fixtures.original);
        }
        return new Sample((double) (bean.getCurrentThreadCpuTime() - start) / operations,
                (double) (bean.getCurrentThreadAllocatedBytes() - startBytes) / operations);
    }

    static void benchmark(int trial, boolean focus) {
        if (trial == 0) {
            System.out.println("fork,mode,account_layout,queued,bound,periodic,version,cpu_ns_median,cpu_ns_min,cpu_ns_max,"
                    + "allocated_bytes_median");
        }
        for (boolean reconnect : new boolean[] {false, true}) {
            for (String layout : List.of("same-profile", "cross-profile", "distinct")) {
                for (int bound : new int[] {0, 1, 4}) {
                    for (int periodic : focus ? new int[] {0} : new int[] {0, 4}) {
                        benchmarkCase(trial, reconnect, layout, 16, bound, periodic, focus);
                    }
                }
            }
        }
    }

    static void benchmarkCase(int trial, boolean reconnect, String layout, int queued,
            int bound, int periodic, boolean focus) {
        var fixtures = List.of(benchFixture(new Aosp(), queued, bound, periodic, layout),
                benchFixture(new BaseA(), queued, bound, periodic, layout),
                benchFixture(new BaseB(), queued, bound, periodic, layout),
                benchFixture(new Prior(), queued, bound, periodic, layout),
                benchFixture(new Prefix(), queued, bound, periodic, layout),
                benchFixture(new FormatOnly(), queued, bound, periodic, layout),
                benchFixture(new FormatOn5(), queued, bound, periodic, layout),
                benchFixture(new Profile(), queued, bound, periodic, layout),
                benchFixture(new Candidate(), queued, bound, periodic, layout));
        int operations = reconnect ? 95 : 320;
        String[] names = {"AOSP", "Sync4-A", "Sync4-B", "Sync5", "Sync6", "ChainedOnly", "Sync5-Chained", "Sync7", "Capacity142"};
        for (BenchFixture fixture : fixtures) {
            ManagerFixture manager = fixture.manager;
            manager.scheduledIds = new ArrayList<>();
            sample(fixture, 1, reconnect);
            List<Integer> expectedIds = reconnect
                    ? java.util.stream.IntStream.range(bound, bound + queued).boxed().toList()
                    : List.of(fixture.newRequest.jobId);
            require(manager.scheduledIds.stream().sorted().toList().equals(expectedIds),
                    "versions completed different scheduled job IDs");
            manager.scheduledIds = null;
        }
        for (int round = 0; round < (focus ? 8 : 4); round++) {
            for (int offset = 0; offset < fixtures.size(); offset++) {
                int which = Math.floorMod(trial + round + (trial % 2 == 0 ? offset : -offset),
                        fixtures.size());
                sample(fixtures.get(which), operations, reconnect);
            }
        }
        double[][] cpu = new double[fixtures.size()][7];
        double[][] alloc = new double[fixtures.size()][7];
        for (int batch = 0; batch < 7; batch++) {
            for (int offset = 0; offset < fixtures.size(); offset++) {
                int which = Math.floorMod(trial + batch + (trial % 2 == 0 ? offset : -offset),
                        fixtures.size());
                Sample data = sample(fixtures.get(which), operations, reconnect);
                cpu[which][batch] = data.cpu;
                alloc[which][batch] = data.allocated;
            }
        }
        for (int i = 0; i < fixtures.size(); i++) {
            Arrays.sort(cpu[i]);
            Arrays.sort(alloc[i]);
            System.out.printf(Locale.ROOT, "%d,%s,%s,%d,%d,%d,%s,%.1f,%.1f,%.1f,%.0f%n",
                    trial, reconnect ? "reconnect_and_dispatch" : "ordinary_schedule",
                    layout, queued, bound, periodic, names[i], cpu[i][3], cpu[i][0], cpu[i][6], alloc[i][3]);
        }
    }

    static SyncOperation prefixOp(int id, String provider, String account) {
        return new SyncOperation(id, new EndPoint(new Account(account, "mail"), provider, 0),
                "shared-key-extras", false);
    }

    static void keyPrefixReplay() {
        var operations = List.of(
                prefixOp(51, "p", "x account {name=y"),
                prefixOp(52, "p account {name=x", "y"),
                prefixOp(53, "p", "a1"),
                prefixOp(54, "p", "a10"),
                prefixOp(55, null, "weird, user=4"),
                prefixOp(56, "null", "weird, user=4"),
                prefixOp(57, "p ", "account {name=, user=λ"),
                prefixOp(58, "p", "account {name=, user=λ"));
        require(operations.get(0).key.equals(operations.get(1).key), "test needs ambiguous key");
        require(operations.get(4).key.equals(operations.get(5).key), "test needs literal null key");
        for (SyncOperation requested : operations) {
            require(requested.key.equals(requested.sharedConcatKey())
                    && requested.key.equals(requested.chainedKey())
                    && requested.key.equals(requested.sizedKey()), "key formatting changed");
            for (SyncOperation existing : operations) {
                require(existing.key.equals(existing.sharedConcatKey())
                        && existing.key.equals(existing.chainedKey()), "key formatting changed");
                var f = new Candidate();
                existing.expectedRuntime = 0;
                f.addJob(existing, 0);
                // Different job IDs are required even when the request is equivalent.
                var request = prefixOp(90, requested.target.provider, requested.target.account.name);
                f.scheduleSyncOperationH(request, 1);
                require(f.scheduleCalls == (existing.key.equals(request.key) ? 0 : 1),
                        "prefix changed full-key duplicate behavior");
            }
        }
    }

    public static void main(String[] args) {
        initialReconcile();
        ordinaryTiming(new BaseA());
        ordinaryTiming(new Candidate());
        System.out.println("# scenario,version,job_enumerations,job_cancels,repost_messages,"
                + "modeled_adapter_stops,modeled_adapter_restarts,fixture_replay_bytes,"
                + "local_launch_delay_ms,modeled_local_launch_outside_5s_active_window");
        for (var create : List.<java.util.function.Supplier<ManagerFixture>>of(
                BaseA::new, Candidate::new)) {
            exactMixedTargets(create.get(), false);
            unaffectedLiveTransfers(create.get(), true);
            unaffectedLiveTransfers(create.get(), false);
        }
        for (var create : List.<java.util.function.Supplier<ManagerFixture>>of(
                BaseA::new, Candidate::new)) {

            boundAdapterGuards(create);
            duplicateActiveId(create);
            trueNetworkLoss(create, false);
            trueNetworkLoss(create, true);
        }
        for (var create : List.<java.util.function.Supplier<ManagerFixture>>of(
                Aosp::new, BaseA::new, Prior::new, Prefix::new, FormatOnly::new, Candidate::new)) {
            duplicateReplay(create);
            malformedReplay(create);
        }
        keyPrefixReplay();
        System.out.println("# PASS behavioral comparisons");
        benchmark(Integer.parseInt(args[0]), args.length > 1);
    }
}
