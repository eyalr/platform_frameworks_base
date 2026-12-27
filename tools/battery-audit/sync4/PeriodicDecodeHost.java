import java.lang.management.ManagementFactory;
import java.util.*;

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

class Bundle extends LinkedHashMap<String, Object> {
    Bundle() {}
    Bundle(Bundle other) { super(other); }
    void putParcelable(String key, Account account) { put(key, account); }
}

class Account {
    final String name, type;
    Account(String name, String type) {
        if (name == null || name.isEmpty() || type == null || type.isEmpty()) {
            throw new IllegalArgumentException("invalid account");
        }
        this.name = name;
        this.type = type;
    }
    @Override public String toString() {
        return "Account{type=" + type + "}";
    }
}

class ContentResolver { static final int SYNC_EXEMPTION_NONE = 0; }

class SyncStorageEngine {
    static class EndPoint {
        final Account account;
        final String provider;
        final int userId;
        EndPoint(Account account, String provider, int userId) {
            this.account = account;
            this.provider = provider;
            this.userId = userId;
        }
    }
}

class SyncOperation {
    final SyncStorageEngine.EndPoint target;
    final Bundle mImmutableExtras;
    final boolean isPeriodic;
    final String key;
    final long periodMillis, flexMillis;
    int jobId, retries;
    long expectedRuntime;
    boolean scheduleEjAsRegularJob;

    SyncOperation(SyncStorageEngine.EndPoint target, int uid, String owner, int reason,
            int source, Bundle extras, boolean allowParallel, boolean periodic, int parentId,
            long period, long flex, int exemption) {
        this.target = target;
        this.mImmutableExtras = new Bundle(extras);
        this.isPeriodic = periodic;
        this.periodMillis = period;
        this.flexMillis = flex;
        this.key = toKey();
    }

    // EXTRACT_KEY
}

class Decoder { static final int NO_JOB_ID = -1; }

public class PeriodicDecodeHost {
    record Job(boolean periodic, PersistableBundle extras) {}
    record Sample(double cpu, double bytes) {}
    static volatile int sink;
    static boolean foreignPeriodic;

    static Job job(int id, boolean periodic, boolean serializedPeriodic) {
        var record = new PersistableBundle();
        record.put("SyncManagerJob", true);
        record.put("isPeriodic", serializedPeriodic);
        record.put("accountName", "sample-account");
        record.put("accountType", "sample.account.type");
        record.put("provider", "sample.authority." + id);
        record.put("jobId", id);
        record.put("periodMillis", 86_400_000L);
        record.put("flexMillis", 3_600_000L);
        record.put("expectedRuntime", 45_000L);
        var extras = new PersistableBundle();
        extras.put("upload", true);
        extras.put("query", "example");
        record.put("syncExtras", extras);
        var account = new PersistableBundle();
        account.put("accountName", "nested");
        account.put("accountType", "sample.nested.type");
        record.put("ACCOUNT:destination", account);
        return new Job(periodic, record);
    }

    static SyncOperation parse(Job job, boolean filtered) {
        if (!filtered) return Stock.maybeCreateFromJobExtras(job.extras);
        SyncOperation result = job.periodic
                ? Filtered.maybeCreateFromJobExtras(job.extras, true)
                : Filtered.maybeCreateFromJobExtras(job.extras);
        if (result == null && job.periodic) {
            foreignPeriodic = !Filtered.isPeriodicSyncJob(job.extras);
        }
        return result;
    }

    static void require(boolean condition) {
        if (!condition) throw new AssertionError("periodic decode mismatch");
    }

    static Class<?> failure(Job job, boolean filtered) {
        try {
            parse(job, filtered);
            return null;
        } catch (RuntimeException failure) {
            return failure.getClass();
        }
    }

    static void verify() {
        for (boolean periodic : List.of(false, true)) {
            for (boolean marker : List.of(false, true)) {
                for (boolean serialized : List.of(false, true)) {
                    Job job = job(1, periodic, serialized);
                    job.extras.put("SyncManagerJob", marker);
                    SyncOperation stock = parse(job, false);
                    SyncOperation filtered = parse(job, true);
                    if (!marker) {
                        require(!periodic || foreignPeriodic);
                        require(stock == null && filtered == null
                                && !Filtered.isPeriodicSyncJob(job.extras));
                    } else if (periodic && serialized) {
                        require(stock.isPeriodic && filtered == null);
                    } else {
                        require(stock.key.equals(filtered.key) && stock.jobId == filtered.jobId
                                && stock.expectedRuntime == filtered.expectedRuntime);
                    }
                }
            }
        }
        Job badTop = job(2, true, true);
        badTop.extras.remove("accountName");
        Job badNested = job(3, true, true);
        badNested.extras.getPersistableBundle("ACCOUNT:destination").remove("accountType");
        Job badNestedType = job(4, true, true);
        badNestedType.extras.put("ACCOUNT:destination", "not a bundle");
        for (Job job : List.of(badTop, badNested, badNestedType)) {
            Class<?> expected = failure(job, false);
            require(expected != null && failure(job, true) == expected);
        }
        require(parse(new Job(true, null), true) == null);
    }

    static Sample sample(List<Job> jobs, int variant) {
        var bean = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long cpu = bean.getCurrentThreadCpuTime();
        long bytes = bean.getCurrentThreadAllocatedBytes();
        int repeats = 500;
        for (int i = 0; i < repeats; i++) {
            int sum = 0;
            for (Job job : jobs) {
                SyncOperation op = variant == 1 ? StockRepeat.maybeCreateFromJobExtras(job.extras)
                        : parse(job, variant == 2);
                if (op != null && !op.isPeriodic) sum += op.key.length();
            }
            sink = sum;
        }
        return new Sample((bean.getCurrentThreadCpuTime() - cpu) / (double) repeats,
                (bean.getCurrentThreadAllocatedBytes() - bytes) / (double) repeats);
    }

    public static void main(String[] args) {
        int fork = Integer.parseInt(args[0]);
        verify();
        if (fork == 0) System.out.println("fork,oneshot,periodic,version,cpu_ns_median,bytes_median");
        for (int periodic : new int[] {0, 16, 64}) {
            List<Job> jobs = new ArrayList<>();
            for (int id = 0; id < 16 + periodic; id++) jobs.add(job(id, id >= 16, id >= 16));
            double[][] cpu = new double[3][7];
            double[][] bytes = new double[3][7];
            for (int round = -8; round < 7; round++) {
                for (int step = 0; step < 3; step++) {
                    int variant = Math.floorMod(fork + round + step, 3);
                    Sample sample = sample(jobs, variant);
                    if (round >= 0) {
                        cpu[variant][round] = sample.cpu;
                        bytes[variant][round] = sample.bytes;
                    }
                }
            }
            String[] names = {"Stock-A", "Stock-B", "Elide"};
            for (int variant = 0; variant < 3; variant++) {
                Arrays.sort(cpu[variant]);
                Arrays.sort(bytes[variant]);
                System.out.printf(Locale.ROOT, "%d,16,%d,%s,%.1f,%.0f%n", fork, periodic,
                        names[variant], cpu[variant][3], bytes[variant][3]);
            }
        }
    }
}
