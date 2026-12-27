import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Locale;
import java.util.function.Consumer;
import java.util.function.Supplier;

@interface GuardedBy { String value(); }
class Slog {
    static void d(String tag, String message) {}
    static void e(String tag, String message) {}
}
class FastClock {
    long now = 100_000;
    long millis() { return now; }
}
class Flags {
    static boolean batch = true;
    static boolean batchConnectivityJobsPerNetwork() { return batch; }
}
record Network(int id) {}
record NetworkCapabilities(int... transports) {
    static final int TRANSPORT_CELLULAR = 0;
    static final int TRANSPORT_WIFI = 1;
    boolean hasTransport(int type) {
        for (int transport : transports) if (transport == type) return true;
        return false;
    }
    int[] getTransportTypes() { return transports; }
}

final class ArraySet<T> extends ArrayList<T> {
    @Override public boolean add(T value) {
        return !contains(value) && super.add(value);
    }
    T valueAt(int index) { return get(index); }
}

final class JobInfo {
    static final int BIAS_BOUND_FOREGROUND_SERVICE = 20;
    boolean periodic;
    boolean prefetch;
    boolean userInitiated;
    boolean isPeriodic() { return periodic; }
    boolean isPrefetch() { return prefetch; }
    boolean isUserInitiated() { return userInitiated; }
}

final class JobStatus {
    static final int OVERRIDE_NONE = 0;
    static final int CONSTRAINT_DEADLINE = 1;
    final String label;
    final JobInfo info = new JobInfo();
    Network network;
    boolean connectivity;
    boolean ready = true;
    boolean running;
    boolean finished;
    boolean deadlineSatisfied;
    boolean expedited;
    boolean foreground;
    boolean exempt;
    int overrideState;
    int attempts;
    int bucket = 2;
    long deadline = Long.MAX_VALUE;
    long launch = -1;
    long readyAt;
    long duration;
    long completion = Long.MAX_VALUE;

    JobStatus(String label, Network network) {
        this.label = label;
        this.network = network;
        connectivity = network != null;
    }

    JobInfo getJob() { return info; }
    boolean hasConnectivityConstraint() { return connectivity; }
    boolean isRequestedExpeditedJob() { return expedited; }
    boolean shouldTreatAsExpeditedJob() { return expedited; }
    boolean shouldTreatAsUserInitiatedJob() { return info.userInitiated; }
    boolean canRunInDoze() { return exempt; }
    int getNumPreviousAttempts() { return attempts; }
    int getEffectiveStandbyBucket() { return bucket; }
    boolean hasDeadlineConstraint() { return deadline != Long.MAX_VALUE; }
    long getLatestRunTimeElapsed() { return deadline; }
    boolean isConstraintSatisfied(int constraint) { return deadlineSatisfied; }
    String toShortString() { return label; }
}

class TimeFixture {
    final FastClock sElapsedRealtimeClock = new FastClock();
    long mNextJobExpiredElapsedMillis = Long.MAX_VALUE;
    final ArraySet<JobStatus> mTrackedJobs = new ArraySet<>();
}

final class PowerManager {
    boolean interactive = true;
    boolean deepIdle;
    boolean lightIdle;
    boolean isInteractive() { return interactive; }
    boolean isDeviceIdleMode() { return deepIdle; }
    boolean isLightDeviceIdleMode() { return lightIdle; }
}

final class Context {
    final PowerManager power = new PowerManager();
    <T> T getSystemService(Class<T> type) { return type.cast(power); }
}

final class ConnectivityController {
    final Map<Network, NetworkCapabilities> caps = new HashMap<>();
    final Map<Network, Boolean> warm = new HashMap<>();
    int checks;

    NetworkCapabilities getNetworkCapabilities(Network network) {
        return caps.get(network);
    }

    boolean isNetworkInStateForJobRunLocked(JobStatus job) {
        checks++;
        return job.foreground || warm.getOrDefault(job.network, false);
    }
}

final class JobStore extends ArrayList<JobStatus> {
    void forEachJob(Consumer<JobStatus> consumer) { forEach(consumer); }
}

final class Concurrency {
    final ArraySet<JobStatus> running = new ArraySet<>();
    ArraySet<JobStatus> getRunningJobsLocked() { return running; }
}

final class Constants {
    final Map<Integer, Integer> CONN_TRANSPORT_BATCH_THRESHOLD = new HashMap<>();
    long CONN_MAX_CONNECTIVITY_JOB_BATCH_DELAY_MS = 31 * 60 * 1_000;
}

final class Handler {
    final ArrayList<Message> messages = new ArrayList<>();
    int removeCalls;
    void removeMessages(int type) {
        removeCalls++;
        messages.removeIf(message -> message.what == type);
    }
}

final class Message {
    final int what;
    final Object obj;
    Message(int what, JobStatus job) { this.what = what; obj = job; }
}

abstract class SchedulerFixture {
    static final int MSG_CHECK_INDIVIDUAL_JOB = 0;
    static final int MSG_CHECK_JOB = 1;
    static final int MSG_CHECK_JOB_GREEDY = 3;
    static final int MSG_CHECK_CHANGED_JOB_LIST = 8;
    static final int MSG_CHECK_JOB_AFTER_DEVICE_IDLE = 12;
    static final int ACTIVE_INDEX = 0;
    static final int RARE_INDEX = 3;
    static final boolean DEBUG = false;
    static final String TAG = "host";
    final ArraySet<JobStatus> mPendingJobQueue = new ArraySet<>();
    final ArraySet<JobStatus> mChangedJobList = new ArraySet<>();
    final Handler mHandler = new Handler();
    final TimeController mTimeController = new TimeController();
    final Constants mConstants = new Constants();
    final ConnectivityController mConnectivityController = new ConnectivityController();
    final Concurrency mConcurrencyManager = new Concurrency();
    final JobStore mJobs = new JobStore();
    final Context context = new Context();
    boolean mReportedActive;
    int readyCalls;
    int maybeCalls;

    abstract void handle(Message message);

    final Tracker mJobPackageTracker = new Tracker();

    static final class Tracker {
        void notePending(JobStatus job) {}
    }

    int evaluateJobBiasLocked(JobStatus job) {
        return job.foreground ? JobInfo.BIAS_BOUND_FOREGROUND_SERVICE : 0;
    }

    Context getContext() { return context; }
    void noteJobsPending(ArraySet<JobStatus> jobs) {}
    void clearPendingJobQueue() { mPendingJobQueue.clear(); }
    void stopNonReadyActiveJobsLocked() {}

    boolean isReadyToBeExecutedLocked(JobStatus job) {
        readyCalls++;
        return job.ready && !job.running && !job.finished && !mPendingJobQueue.contains(job);
    }

    void maybeQueueReadyJobsForExecutionLocked() {
        maybeCalls++;
        // A call to the untouched inactive path is checked here; its policy is outside extraction.
    }
}

public class CellularHost {
    static final long START = 100_000;
    static final Network CELL = new Network(1);
    static final Network WIFI = new Network(2);
    static final int CHECK = SchedulerFixture.MSG_CHECK_JOB;
    static final int TARGET = SchedulerFixture.MSG_CHECK_INDIVIDUAL_JOB;
    static final int GREEDY = SchedulerFixture.MSG_CHECK_JOB_GREEDY;
    static final int IDLE_EXIT = SchedulerFixture.MSG_CHECK_JOB_AFTER_DEVICE_IDLE;
    static volatile int blackhole;

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    record State(SchedulerFixture scheduler, JobStatus job) {
        void dispatch(int event) {
            scheduler.handle(new Message(event, event == TARGET ? job : null));
        }
    }

    static State setup(Supplier<SchedulerFixture> factory, int threshold, long deadline) {
        SchedulerFixture s = factory.get();
        s.mConstants.CONN_TRANSPORT_BATCH_THRESHOLD.put(0, threshold);
        s.mConnectivityController.caps.put(CELL, new NetworkCapabilities(0));
        s.mConnectivityController.caps.put(WIFI, new NetworkCapabilities(1));
        JobStatus cpu = new JobStatus("running-cpu", null);
        cpu.running = true;
        s.mConcurrencyManager.running.add(cpu);
        s.mReportedActive = true;
        s.mJobs.add(cpu);
        JobStatus job = new JobStatus("candidate", CELL);
        job.readyAt = START;
        job.duration = 800;
        if (deadline >= 0) {
            job.deadline = START + deadline;
            s.mTimeController.mTrackedJobs.add(job);
            s.mTimeController.mNextJobExpiredElapsedMillis = job.deadline;
        }
        s.mJobs.add(job);
        return new State(s, job);
    }

    static void unchanged(String name, Consumer<State> modify, int message) {
        State baseline = setup(Branch::new, 3, 4_500);
        State candidate = setup(Candidate::new, 3, 4_500);
        modify.accept(baseline);
        modify.accept(candidate);
        baseline.dispatch(message == IDLE_EXIT ? CHECK : message);
        candidate.dispatch(message);
        require(baseline.scheduler.mPendingJobQueue.stream().map(job -> job.label).toList()
                .equals(candidate.scheduler.mPendingJobQueue.stream().map(job -> job.label).toList()),
                name + ": pending set diverged");
        require(baseline.scheduler.maybeCalls == candidate.scheduler.maybeCalls, name + ": route diverged");
    }

    static void test() {
        Flags.batch = true;
        State original = setup(Stock::new, 0, 4_500);
        State branch = setup(Branch::new, 3, 4_500);
        State candidate = setup(Candidate::new, 3, 4_500);
        candidate.scheduler.mHandler.messages.add(new Message(TARGET, candidate.job));
        candidate.scheduler.mHandler.messages.add(new Message(GREEDY, null));
        candidate.scheduler.mHandler.messages.add(new Message(IDLE_EXIT, null));
        JobStatus readyCpu = new JobStatus("ready-cpu", null);
        candidate.scheduler.mJobs.add(readyCpu);
        original.dispatch(CHECK);
        branch.dispatch(CHECK);
        candidate.dispatch(CHECK);
        require(original.scheduler.mPendingJobQueue.contains(original.job)
                        && branch.scheduler.mPendingJobQueue.contains(branch.job)
                        && !candidate.scheduler.mPendingJobQueue.contains(candidate.job),
                "expected a cold single-job defer on active CPU check");
        require(candidate.scheduler.mPendingJobQueue.contains(readyCpu)
                        && candidate.scheduler.mHandler.messages.size() == 3,
                "CPU work or explicit releases were dropped");
        candidate.dispatch(TARGET);
        require(candidate.scheduler.mPendingJobQueue.contains(candidate.job), "targeted release bypass");

        unchanged("per-network flag off", s -> Flags.batch = false, CHECK);
        Flags.batch = true;
        unchanged("zero cellular threshold", s -> s.scheduler.mConstants.CONN_TRANSPORT_BATCH_THRESHOLD.put(0, 0), CHECK);
        unchanged("one cellular threshold", s -> s.scheduler.mConstants.CONN_TRANSPORT_BATCH_THRESHOLD.put(0, 1), CHECK);
        unchanged("zero configured delay", s -> s.scheduler.mConstants.CONN_MAX_CONNECTIVITY_JOB_BATCH_DELAY_MS = 0, CHECK);
        unchanged("noninteractive maintenance", s -> s.scheduler.context.power.interactive = false, CHECK);
        unchanged("light idle", s -> s.scheduler.context.power.lightIdle = true, CHECK);
        unchanged("deep idle", s -> s.scheduler.context.power.deepIdle = true, CHECK);
        unchanged("explicit idle exit", s -> {}, IDLE_EXIT);
        unchanged("greedy", s -> {}, GREEDY);
        unchanged("individual", s -> {}, TARGET);
        unchanged("no running job", s -> s.scheduler.mConcurrencyManager.running.clear(), CHECK);
        unchanged("already pending", s -> s.scheduler.mPendingJobQueue.add(s.job), CHECK);
        unchanged("already running", s -> s.job.running = true, CHECK);
        unchanged("running networked job", s -> s.scheduler.mConcurrencyManager.running.add(new JobStatus("net", WIFI)), CHECK);
        unchanged("active radio", s -> s.scheduler.mConnectivityController.warm.put(CELL, true), CHECK);
        unchanged("foreground", s -> s.job.foreground = true, CHECK);
        unchanged("expedited", s -> s.job.expedited = true, CHECK);
        unchanged("user initiated", s -> s.job.info.userInitiated = true, CHECK);
        unchanged("override", s -> s.job.overrideState = 2, CHECK);
        unchanged("retry", s -> s.job.attempts = 1, CHECK);
        unchanged("exempt", s -> s.job.exempt = true, CHECK);
        unchanged("prefetch", s -> s.job.info.prefetch = true, CHECK);
        unchanged("periodic", s -> s.job.info.periodic = true, CHECK);
        unchanged("restricted", s -> s.job.bucket = 5, CHECK);
        unchanged("ready same network", s -> s.scheduler.mJobs.add(new JobStatus("other", CELL)), CHECK);
        unchanged("ready different network", s -> s.scheduler.mJobs.add(new JobStatus("other", WIFI)), CHECK);
        unchanged("mixed transport", s -> s.scheduler.mConnectivityController.caps.put(CELL, new NetworkCapabilities(0, 1)), CHECK);
        unchanged("unknown capabilities", s -> s.scheduler.mConnectivityController.caps.remove(CELL), CHECK);
        unchanged("no deadline alarm", s -> s.scheduler.mTimeController.mNextJobExpiredElapsedMillis = Long.MAX_VALUE, CHECK);
        unchanged("wrong earlier alarm", s -> s.scheduler.mTimeController.mNextJobExpiredElapsedMillis -= 1, CHECK);
        unchanged("alarm outside window", s -> s.scheduler.mTimeController.mNextJobExpiredElapsedMillis += 1_000, CHECK);
        unchanged("untracked deadline", s -> s.scheduler.mTimeController.mTrackedJobs.clear(), CHECK);
        unchanged("expired deadline", s -> s.job.deadlineSatisfied = true, CHECK);
        unchanged("zero deadline", s -> {
            s.job.deadline = START;
            s.scheduler.mTimeController.mNextJobExpiredElapsedMillis = START;
        }, CHECK);
        unchanged("inactive route", s -> s.scheduler.mReportedActive = false, CHECK);
        System.out.println("PASS: exact active-check branches and 35 off-path controls");
    }

    record Trace(String name, long deadline, long warmAt, long urgentAt,
                 long invalidateAt, long alarmLag, int threshold) {}
    record Result(int cold, int warm, int completed, int pastDeadline, int deadlineCallbacks,
                  long delay, long completion, int readyCalls, int networkChecks) {}

    static Result replay(Supplier<SchedulerFixture> policy, Trace scenario, long tail) {
        State state = setup(policy, scenario.threshold, scenario.deadline);
        SchedulerFixture s = state.scheduler;
        JobStatus candidate = state.job;
        JobStatus urgent = new JobStatus("urgent", CELL);
        urgent.duration = 400;
        urgent.expedited = true;
        int cold = 0, warm = 0, completions = 0, late = 0, callbacks = 0;
        long radioUntil = START - 1;
        state.dispatch(CHECK);
        for (long ms = 0; ms <= 15_000; ms++) {
            long now = START + ms;
            s.mTimeController.sElapsedRealtimeClock.now = now;
            for (JobStatus job : s.mJobs) {
                if (job.running && job.completion == now) {
                    job.running = false;
                    job.finished = true;
                    s.mConcurrencyManager.running.remove(job);
                    s.mTimeController.mTrackedJobs.remove(job);
                    if (job == candidate) {
                        s.mTimeController.mNextJobExpiredElapsedMillis = Long.MAX_VALUE;
                    }
                    completions++;
                }
            }
            if (ms == scenario.warmAt) {
                radioUntil = Math.max(radioUntil, now + tail);
                s.mConnectivityController.warm.put(CELL, true);
                state.dispatch(TARGET);
            }
            if (ms == scenario.urgentAt) {
                s.mJobs.add(urgent);
                s.handle(new Message(TARGET, urgent));
                // Model no delivered active-network notification for the delayed job.
            }
            if (ms == scenario.invalidateAt) candidate.ready = false;
            if (candidate.hasDeadlineConstraint() && ms == scenario.deadline + scenario.alarmLag
                    && s.mTimeController.mTrackedJobs.remove(candidate)) {
                callbacks++;
                s.mTimeController.mNextJobExpiredElapsedMillis = Long.MAX_VALUE;
                candidate.deadlineSatisfied = true;
                if (candidate.ready) state.dispatch(TARGET);
            }

            for (JobStatus job : s.mPendingJobQueue) {
                require(job.launch < 0, "duplicate launch");
                if (job.network != null) {
                    if (now >= radioUntil) cold++;
                    else warm++;
                    radioUntil = Math.max(radioUntil, now + tail);
                }
                job.launch = now;
                job.completion = now + job.duration;
                job.running = true;
                s.mConcurrencyManager.running.add(job);
                if (now > job.deadline) late++;
            }
            s.mPendingJobQueue.clear();
        }
        long delay = candidate.launch < 0 ? -1 : candidate.launch - candidate.readyAt;
        long completion = !candidate.finished ? -1 : candidate.completion - candidate.readyAt;
        return new Result(cold, warm, completions, late, callbacks, delay, completion, s.readyCalls,
                s.mConnectivityController.checks);
    }

    static void replaySuite() {
        List<Trace> traces = List.of(
                new Trace("near_deadline_no_activity", 4_500, -1, -1, -1, 0, 3),
                new Trace("activity_before_release", 4_500, 2_500, -1, -1, 0, 3),
                new Trace("no_deadline_sparse_adverse", -1, -1, -1, -1, 0, 3),
                new Trace("alarm_delivered_late", 4_500, -1, -1, -1, 2_000, 3),
                new Trace("loses_readiness_before_deadline", 4_500, -1, -1, 2_000, 0, 3),
                new Trace("urgent_without_active_callback", 4_800, -1, 2_000, -1, 0, 3),
                new Trace("stock_threshold_disabled", 4_500, 2_500, -1, -1, 0, 0));
        List<Supplier<SchedulerFixture>> policies = List.of(Stock::new, Branch::new, Candidate::new);
        String[] names = {"stock", "branch", "prototype"};
        System.out.println("trace,tail_ms,version,cold_starts,warm_starts,completions,late_launches,"
                + "deadline_callbacks,delay_ms,completion_ms,readiness_checks,network_state_checks");
        for (Trace trace : traces) {
            long[] tails = trace.urgentAt >= 0 ? new long[]{0, 2_500, 5_000, 12_000} : new long[]{2_500};
            for (long tail : tails) {
                for (int i = 0; i < policies.size(); i++) {
                    Result row = replay(policies.get(i), trace, tail);
                    System.out.printf(Locale.ROOT, "%s,%d,%s,%d,%d,%d,%d,%d,%d,%d,%d,%d%n",
                            trace.name, tail, names[i], row.cold, row.warm, row.completed,
                            row.pastDeadline, row.deadlineCallbacks, row.delay, row.completion,
                            row.readyCalls, row.networkChecks);
                }
            }
        }
    }

    static double time(State state, int repetitions) {
        var clock = java.lang.management.ManagementFactory.getThreadMXBean();
        long start = clock.getCurrentThreadCpuTime();
        for (int i = 0; i < repetitions; i++) {
            state.dispatch(CHECK);
            state.scheduler.mPendingJobQueue.clear();
        }
        long elapsed = clock.getCurrentThreadCpuTime() - start;
        blackhole = state.scheduler.readyCalls;
        return (double) elapsed / repetitions;
    }

    static void timing() {
        State branch = setup(Branch::new, 3, 45_000);
        State candidate = setup(Candidate::new, 3, 45_000);
        for (int i = 0; i < 8; i++) {
            time(branch, 100_000);
            time(candidate, 100_000);
        }
        double[] a = new double[9];
        double[] b = new double[9];
        for (int i = 0; i < a.length; i++) {
            if ((i % 2) == 0) {
                a[i] = time(branch, 200_000);
                b[i] = time(candidate, 200_000);
            } else {
                b[i] = time(candidate, 200_000);
                a[i] = time(branch, 200_000);
            }
        }
        java.util.Arrays.sort(a);
        java.util.Arrays.sort(b);
        System.out.printf(Locale.ROOT, "normal_path_host_thread_cpu_ns,median,min,max%n"
                + "branch,%.2f,%.2f,%.2f%nprototype,%.2f,%.2f,%.2f%n",
                a[4], a[0], a[8], b[4], b[0], b[8]);
    }

    public static void main(String[] args) {
        test();
        replaySuite();
        timing();
    }
}
