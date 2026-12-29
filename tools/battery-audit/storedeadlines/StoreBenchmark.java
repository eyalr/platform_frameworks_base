package com.android.server.alarm;

import java.lang.management.ManagementFactory;
import java.lang.management.ThreadMXBean;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Random;
import java.util.function.Supplier;

public final class StoreBenchmark {
    private static final long BASE = 100_000;
    private static final long SEED = 0x5ad3L;
    private static final String[] VERSIONS = {"upstream", "prior", "candidate"};
    private static final List<Supplier<AlarmStore>> STORES =
            List.of(UpstreamStore::new, PriorStore::new, CandidateStore::new);
    private static final int[][] ORDERS = {
        {0, 1, 2}, {1, 2, 0}, {2, 0, 1},
        {2, 1, 0}, {1, 0, 2}, {0, 2, 1}
    };

    static long alarmVisits;

    private enum Pattern { NONE, SPARSE, MIXED, OVERLAP }
    private enum Action { READ, FAR, CLOSE, CHURN, POLICY, POLICY_FAR, POLICY_MANY, POLICY_NOOP }

    private record Scenario(String name, int size, Pattern pattern, Action action) {
        int operations(int updates) {
            int budget = action == Action.READ ? 1_048_576 : 262_144;
            return Math.min(updates, budget / size);
        }
    }

    private static List<Scenario> scenarios() {
        List<Scenario> scenarios = new ArrayList<>();
        for (int size : new int[]{1, 16, 128, 512, 2048}) {
            scenarios.add(new Scenario("read-none", size, Pattern.NONE, Action.READ));
            scenarios.add(new Scenario("read-sparse", size, Pattern.SPARSE, Action.READ));
            scenarios.add(new Scenario("read-mixed", size, Pattern.MIXED, Action.READ));
            scenarios.add(new Scenario("read-overlap", size, Pattern.OVERLAP, Action.READ));
            scenarios.add(new Scenario("schedule-far", size, Pattern.MIXED, Action.FAR));
            scenarios.add(new Scenario("schedule-close", size, Pattern.MIXED, Action.CLOSE));
            if (size == 128 || size == 2048) {
                scenarios.add(new Scenario("churn", size, Pattern.SPARSE, Action.CHURN));
                scenarios.add(new Scenario("policy-change", size, Pattern.MIXED, Action.POLICY));
                scenarios.add(new Scenario("policy-far", size, Pattern.MIXED, Action.POLICY_FAR));
                scenarios.add(new Scenario("policy-many", size, Pattern.MIXED, Action.POLICY_MANY));
                scenarios.add(new Scenario("policy-noop", size, Pattern.MIXED, Action.POLICY_NOOP));
            }
        }
        return scenarios;
    }

    private static ArrayList<Alarm> initialAlarms(Scenario scenario, Random random) {
        ArrayList<Alarm> alarms = new ArrayList<>();
        for (int i = 0; i < scenario.size; i++) {
            boolean wakeup = switch (scenario.pattern) {
                case NONE -> false;
                case SPARSE -> i % 128 == 127 || i == scenario.size - 1;
                case MIXED -> i % 4 == 0;
                case OVERLAP -> i % 16 == 0;
            };
            long first = BASE + i * (scenario.pattern == Pattern.OVERLAP ? 2 : 200);
            long last = scenario.pattern == Pattern.OVERLAP
                    ? BASE + 8192 + random.nextInt(200) : first + 60 + random.nextInt(40);
            alarms.add(new Alarm(i, first, last, wakeup, 0));
        }
        Collections.shuffle(alarms, random);
        return alarms;
    }

    private static Alarm[] additions(Scenario scenario, int operations, Random random) {
        if (scenario.action != Action.FAR && scenario.action != Action.CLOSE
                && scenario.action != Action.CHURN) {
            return new Alarm[0];
        }
        Alarm[] alarms = new Alarm[operations];
        for (int i = 0; i < operations; i++) {
            long first = scenario.action == Action.FAR
                    ? BASE + 1_000_000 + random.nextInt(1000)
                    : BASE - 100 - random.nextInt(1000);
            boolean wakeup = scenario.action != Action.CHURN && random.nextBoolean();
            alarms[i] = new Alarm(-i - 1, first, first + 50, wakeup, 0);
        }
        return alarms;
    }

    private static long deadlines(AlarmStore store, long checksum) {
        long wakeup = store.getNextWakeupDeliveryTime();
        long first = store.getNextDeliveryTime();
        long nonWakeup = first == wakeup ? 0 : first;
        return (checksum * 31 + wakeup) * 31 + nonWakeup;
    }

    private static long run(AlarmStore store, Scenario scenario, int operations, Alarm[] additions,
            long policyLast) {
        long checksum = 0;
        switch (scenario.action) {
            case READ:
                for (int i = 0; i < operations; i++) {
                    checksum = deadlines(store, checksum);
                }
                break;
            case FAR:
            case CLOSE:
                for (Alarm alarm : additions) {
                    store.add(alarm);
                    checksum = deadlines(store, checksum);
                    checksum = checksum * 31 + store.remove(a -> a == alarm).size();
                    checksum = deadlines(store, checksum);
                }
                break;
            case CHURN:
                for (Alarm alarm : additions) {
                    store.add(alarm);
                    checksum = deadlines(store, checksum);
                    checksum = checksum * 31 + store.removePendingAlarms(alarm.first).size();
                    checksum = deadlines(store, checksum);
                }
                break;
            case POLICY_MANY:
                // Apply and release a common delay to a group of alarms, creating ties.
                for (int i = 0; i < operations; i++) {
                    long until = (i & 1) == 0 ? BASE + scenario.size * 200L : BASE;
                    boolean changed = store.updateAlarmDeliveries(alarm -> {
                        if (alarm.id % 8 != 0) {
                            return false;
                        }
                        long start = Math.max(until, BASE + 200L * alarm.id);
                        if (alarm.first == start) {
                            return false;
                        }
                        alarm.first = start;
                        alarm.last = start + 100;
                        return true;
                    });
                    checksum = deadlines(store, checksum * 31 + (changed ? 1 : 0));
                }
                break;
            case POLICY:
            case POLICY_FAR:
            case POLICY_NOOP:
                int target = scenario.action == Action.POLICY_FAR ? scenario.size - 1 : 0;
                for (int i = 0; i < operations; i++) {
                    // Include a max-only change and an effective earliest-time change.
                    long first = scenario.action == Action.POLICY && i % 3 == 2
                            ? BASE + 350 : BASE;
                    long last = scenario.action == Action.POLICY && i % 3 != 0
                            ? first + 120 : policyLast;
                    // The far-end entry changes places on every update, forcing a late re-sort.
                    long start = scenario.action == Action.POLICY_FAR
                            ? BASE + 200L * target - 350 * (i & 1) : first;
                    long end = scenario.action == Action.POLICY_FAR ? start + 120 : last;
                    boolean changed = store.updateAlarmDeliveries(alarm -> {
                        if (alarm.id != target || (alarm.first == start && alarm.last == end)) {
                            return false;
                        }
                        alarm.first = start;
                        alarm.last = end;
                        return true;
                    });
                    checksum = deadlines(store, checksum * 31 + (changed ? 1 : 0));
                }
                break;
        }
        return checksum;
    }

    private record Sample(long checksum, long cpu, long visits, long when, long max) {}

    private static Sample sample(int version, Scenario scenario, long seed, int operations,
            ThreadMXBean clock) {
        Random random = new Random(seed);
        ArrayList<Alarm> initial = initialAlarms(scenario, random);
        long policyLast = initial.stream().filter(a -> a.id == 0).findFirst().orElseThrow().last;
        Alarm[] additions = additions(scenario, operations, random);
        AlarmStore store = STORES.get(version).get();
        store.addAll(initial);

        alarmVisits = Alarm.whenReads = Alarm.maxReads = 0;
        long start = clock == null ? 0 : clock.getCurrentThreadCpuTime();
        long checksum = run(store, scenario, operations, additions, policyLast);
        long cpu = clock == null ? 0 : clock.getCurrentThreadCpuTime() - start;
        if (store.size() != scenario.size) {
            throw new AssertionError("Queue size changed during " + scenario);
        }
        return new Sample(checksum, cpu, alarmVisits, Alarm.whenReads, Alarm.maxReads);
    }

    private static void trial(Scenario scenario, int index, int trial, int operations,
            ThreadMXBean clock, boolean report) {
        long seed = SEED + 31L * index + 101L * trial;
        int[] order = ORDERS[Math.floorMod(index + trial, ORDERS.length)];
        Sample[] samples = new Sample[order.length];
        for (int i = 0; i < order.length; i++) {
            samples[i] = sample(order[i], scenario, seed, operations, clock);
            if (i > 0 && samples[i].checksum != samples[0].checksum) {
                throw new AssertionError("Deadline or mutation mismatch during " + scenario
                        + " trial " + trial + ": " + VERSIONS[order[0]] + "=" + samples[0].checksum
                        + ", " + VERSIONS[order[i]] + "=" + samples[i].checksum);
            }
        }
        if (report) {
            for (int i = 0; i < order.length; i++) {
                Sample s = samples[i];
                String metrics = clock == null ? "," + s.visits + "," + s.when + "," + s.max
                        : s.cpu + ",,,";
                System.out.println((clock == null ? "counts" : "cpu") + "," + scenario.name + ","
                        + scenario.size + "," + trial + "," + (i + 1) + "," + VERSIONS[order[i]]
                        + "," + operations + "," + metrics + "," + s.checksum);
            }
        }
    }

    public static void main(String[] args) {
        int updates = Integer.parseInt(args[0]);
        int trials = Integer.parseInt(args[1]);
        boolean count = Boolean.parseBoolean(args[2]);
        List<Scenario> scenarios = scenarios();
        if (count) {
            for (int i = 0; i < scenarios.size(); i++) {
                Scenario scenario = scenarios.get(i);
                trial(scenario, i, 0, Math.min(scenario.operations(updates), 128), null, true);
            }
            return;
        }

        ThreadMXBean clock = ManagementFactory.getThreadMXBean();
        if (!clock.isCurrentThreadCpuTimeSupported()) {
            throw new UnsupportedOperationException("Current thread CPU time is unavailable");
        }
        clock.setThreadCpuTimeEnabled(true);
        List<Integer> indices = new ArrayList<>();
        for (int i = 0; i < scenarios.size(); i++) {
            indices.add(i);
        }
        // Use the same JVM for warmup and measurement, with shuffled scenarios and balanced
        // version positions over every six consecutive trials.
        for (int trial = -3; trial < trials; trial++) {
            Collections.shuffle(indices, new Random(SEED + trial));
            for (int index : indices) {
                Scenario scenario = scenarios.get(index);
                trial(scenario, index, trial, scenario.operations(updates), clock, trial >= 0);
            }
        }
    }
}
