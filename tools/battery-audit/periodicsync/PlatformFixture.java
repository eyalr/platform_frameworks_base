import java.util.*;

@interface VisibleForTesting {}
@interface Hide {}
@interface Nullable {}
@interface GuardedBy { String value(); }

class Log {
    static final int DEBUG = 3, VERBOSE = 2;
    static boolean isLoggable(String tag, int level) { return false; }
    static void d(String tag, String message) {}
    static void v(String tag, String message) {}
    static String getStackTraceString(Throwable cause) { return cause.toString(); }
    static void e(String tag, String message) {}
    static void w(String tag, String message) {}
}

class Slog {
    static void v(String tag, String message) {}
    static void w(String tag, String message) {}
    static void i(String tag, String message) {}
    static void e(String tag, String message, Throwable... cause) {}
    static void wtf(String tag, String message) {
        if (!message.startsWith("SYNC_OP_STATE_INVALID")) throw new AssertionError(message);
    }
    static void wtf(String tag, String message, Throwable cause) { throw new AssertionError(message, cause); }
}

class SyncLogger {
    static SyncLogger getInstance() { return new SyncLogger(); }
    void log(Object... args) {}
    void purgeOldLogs() {}
    String jobParametersToString(JobParameters params) { return ""; }
}

class SystemClock {
    static long now;
    static long elapsedRealtime() { return now; }
    static long uptimeMillis() { return now; }
}

class Message {
    int what, arg1, arg2;
    Object obj;
    static Message obtain() { return new Message(); }
    void sendToTarget() { throw new AssertionError("unused"); }
}

class SparseArray<T> {
    final Map<Integer, T> items = new HashMap<>();
    void put(int key, T value) { items.put(key, value); }
    T get(int key) { return items.get(key); }
    void remove(int key) { items.remove(key); }
}

class SparseBooleanArray extends SparseArray<Boolean> {
    boolean getBoolean(int key) { return Boolean.TRUE.equals(get(key)); }
    void delete(int key) { remove(key); }
}

class SparseLongArray {
    final SparseArray<Long> values = new SparseArray<>();
    void put(int key, long value) { values.put(key, value); }
    void delete(int key) { values.remove(key); }
    long get(int key) {
        final Long value = values.get(key);
        return value == null ? 0 : value;
    }
}

class JobParameters {
    static final int INTERNAL_STOP_REASON_CANCELED = 1, INTERNAL_STOP_REASON_TIMEOUT = 2;
    final JobInfo job;
    final int reason;
    JobParameters(JobInfo job, int reason) { this.job = job; this.reason = reason; }
    int getJobId() { return job.id; }
    PersistableBundle getExtras() { return job.extras; }
    int getInternalStopReasonCode() { return reason; }
    String getDebugStopReason() { return Integer.toString(reason); }
}

abstract class JobService {
    public abstract boolean onStartJob(JobParameters params);
    public abstract boolean onStopJob(JobParameters params);
    void jobFinished(JobParameters params, boolean needsReschedule) {
        SyncReplay.require(!needsReschedule, "unexpected jobFinished retry");
        final JobScheduler scheduler = ManagerFixture.current.scheduler;
        if (params.job.isPeriodic()) {
            scheduler.periodicDeadlines.computeIfPresent(params.getJobId(),
                    (id, deadline) -> deadline + params.job.period);
        } else {
            scheduler.jobs.remove(params.getJobId(), params.job);
        }
    }
}

class JobInfo {
    static final int BIAS_DEFAULT = 0, BIAS_SYNC_EXPEDITED = 10, BIAS_SYNC_INITIALIZATION = 20;
    static final int NETWORK_TYPE_UNMETERED = 2, NETWORK_TYPE_ANY = 1;
    static final int FLAG_EXEMPT_FROM_APP_STANDBY = 8;
    final int id;
    final long period, flex, latency;
    final PersistableBundle extras;
    final boolean expedited;
    JobInfo(Builder builder) {
        id = builder.id;
        period = builder.period;
        flex = builder.flex;
        latency = builder.latency;
        extras = builder.extras;
        expedited = builder.expedited;
    }
    boolean isPeriodic() { return period > 0; }
    boolean isExpedited() { return expedited; }
    PersistableBundle getExtras() { return extras; }

    static class Builder {
        final int id;
        long period, flex, latency;
        PersistableBundle extras;
        boolean expedited;
        Builder(int id, ComponentName service) { this.id = id; }
        Builder setPeriodic(long period, long flex) { this.period = period; this.flex = flex; return this; }
        Builder setMinimumLatency(long latency) { this.latency = latency; return this; }
        Builder setExtras(PersistableBundle extras) { this.extras = extras; return this; }
        Builder setExpedited(boolean expedited) { this.expedited = expedited; return this; }
        Builder setRequiredNetworkType(int network) { return this; }
        Builder setRequiresStorageNotLow(boolean value) { return this; }
        Builder setPersisted(boolean value) { return this; }
        Builder setRequiresCharging(boolean value) { return this; }
        Builder setBias(int bias) { return this; }
        Builder setFlags(int flags) { return this; }
        JobInfo build() { return new JobInfo(this); }
    }
}

class JobScheduler {
    static final int RESULT_FAILURE = 0;
    final Map<Integer, JobInfo> jobs = new LinkedHashMap<>();
    final Map<Integer, Long> periodicDeadlines = new HashMap<>();
    List<JobInfo> getAllPendingJobs() { return List.copyOf(jobs.values()); }
    int scheduleAsPackage(JobInfo job, String packageName, int user, String wakelock) {
        jobs.put(job.id, job);
        if (job.isPeriodic()) {
            periodicDeadlines.put(job.id, SystemClock.now + job.period);
        }
        return 1;
    }
    void cancel(int jobId) {
        jobs.remove(jobId);
        periodicDeadlines.remove(jobId);
    }
}

class ComponentName {
    ComponentName(Object context, Class<?> clazz) {}
}

class Bundle {
    final Map<String, Object> values = new LinkedHashMap<>();
    Bundle() {}
    Bundle(Bundle other) { putAll(other); }
    void putAll(Bundle other) { values.putAll(other.values); }
    void putString(String key, String value) { values.put(key, value); }
    void putInt(String key, int value) { values.put(key, value); }
    void putLong(String key, long value) { values.put(key, value); }
    void putFloat(String key, float value) { values.put(key, value); }
    void putDouble(String key, double value) { values.put(key, value); }
    void putBoolean(String key, boolean value) { values.put(key, value); }
    void putParcelable(String key, Account value) { values.put(key, value); }
    void putStringArray(String key, String[] value) { values.put(key, value); }
    void putIntArray(String key, int[] value) { values.put(key, value); }
    void putLongArray(String key, long[] value) { values.put(key, value); }
    void putFloatArray(String key, float[] value) { values.put(key, value); }
    void putDoubleArray(String key, double[] value) { values.put(key, value); }
    void putBooleanArray(String key, boolean[] value) { values.put(key, value); }
    Object get(String key) { return values.get(key); }
    String getString(String key) { return (String) get(key); }
    int getInt(String key) { return getInt(key, 0); }
    int getInt(String key, int def) { return (int) values.getOrDefault(key, def); }
    long getLong(String key) { return (long) values.getOrDefault(key, 0L); }
    boolean getBoolean(String key) { return getBoolean(key, false); }
    boolean getBoolean(String key, boolean def) { return (boolean) values.getOrDefault(key, def); }
    Set<String> keySet() { return values.keySet(); }
    boolean containsKey(String key) { return values.containsKey(key); }
    boolean isEmpty() { return values.isEmpty(); }
    int size() { return values.size(); }
    void remove(String key) { values.remove(key); }
}

class PersistableBundle extends Bundle {
    void putPersistableBundle(String key, PersistableBundle bundle) { values.put(key, bundle); }
    PersistableBundle getPersistableBundle(String key) { return (PersistableBundle) get(key); }
}

class LocalServices {
    static <T> T getService(Class<T> service) { return null; }
}

class DeviceIdleInternal {
    void addPowerSaveTempWhitelistApp(int uid, String pkg, long duration, int type,
            int userId, boolean sync, int reason, String text) {}
}

class UsageStatsManagerInternal {
    void reportSyncScheduled(String pkg, int userId, boolean exempt) {}
}

class Process {
    static final int SYSTEM_UID = 1000;
}

class UserHandle {
    UserHandle(int user) {}
    static int getUserId(int uid) { return 0; }
    static void formatUid(StringBuilder out, int uid) { out.append(uid); }
}

class PackageManager {
    String[] getPackagesForUid(int uid) { return null; }
    String getNameForUid(int uid) { return null; }
}

class TextUtils {
    static String trimToSize(String value, int size) {
        return value == null || value.length() <= size ? value : value.substring(0, size);
    }
}

class ContentResolver {
    @interface SyncExemption {}
    static final int SYNC_EXEMPTION_NONE = 0, SYNC_EXEMPTION_PROMOTE_BUCKET = 1,
            SYNC_EXEMPTION_PROMOTE_BUCKET_WITH_TEMP = 2;
    static final int SYNC_ERROR_SYNC_ALREADY_IN_PROGRESS = 1, SYNC_ERROR_AUTHENTICATION = 2,
            SYNC_ERROR_IO = 3, SYNC_ERROR_PARSE = 4, SYNC_ERROR_CONFLICT = 5,
            SYNC_ERROR_TOO_MANY_DELETIONS = 6, SYNC_ERROR_TOO_MANY_RETRIES = 7,
            SYNC_ERROR_INTERNAL = 8;
    static final String SYNC_EXTRAS_EXPEDITED = "expedited",
            SYNC_EXTRAS_SCHEDULE_AS_EXPEDITED_JOB = "ej",
            SYNC_EXTRAS_IGNORE_SETTINGS = "ignore_settings",
            SYNC_EXTRAS_IGNORE_BACKOFF = "ignore_backoff",
            SYNC_EXTRAS_DO_NOT_RETRY = "do_not_retry",
            SYNC_EXTRAS_MANUAL = "force",
            SYNC_EXTRAS_UPLOAD = "upload",
            SYNC_EXTRAS_OVERRIDE_TOO_MANY_DELETIONS = "deletions_override",
            SYNC_EXTRAS_DISCARD_LOCAL_DELETIONS = "discard_deletions",
            SYNC_EXTRAS_EXPECTED_UPLOAD = "expected_upload",
            SYNC_EXTRAS_EXPECTED_DOWNLOAD = "expected_download",
            SYNC_EXTRAS_PRIORITY = "priority",
            SYNC_EXTRAS_DISALLOW_METERED = "allow_metered",
            SYNC_EXTRAS_INITIALIZE = "initialize",
            SYNC_EXTRAS_REQUIRE_CHARGING = "require_charging";
    static String syncErrorToString(int error) { return "error" + error; }
}
