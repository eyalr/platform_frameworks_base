package com.android.server.alarm;

import static android.app.AlarmManager.FLAG_STANDALONE;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.ConcurrentModificationException;
import java.util.HashSet;
import java.util.List;
import java.util.Random;
import java.util.Set;
import java.util.function.Predicate;

public final class StoreDeadlineCheck {
    private static final long SLOP = 500;
    private final AlarmStore store = new LazyAlarmStore();
    private final Set<Alarm> active = new HashSet<>();
    private String context;
    private int nextId;
    private int reads;
    private int additions;
    private int batches;
    private int removals;
    private int callbacks;
    private int drains;
    private int deliveries;
    private int updates;
    private int resets;

    private void require(boolean condition, String detail) {
        if (!condition) {
            throw new AssertionError(context + ": " + detail);
        }
    }

    private Alarm alarm(long first, long last, boolean wakeup, int flags, boolean clock) {
        return new Alarm(nextId++, first, last, wakeup, flags, clock);
    }

    private void add(Alarm alarm) {
        active.add(alarm);
        store.add(alarm);
        additions++;
    }

    private void addAll(ArrayList<Alarm> alarms) {
        if (alarms != null) {
            active.addAll(alarms);
        }
        store.addAll(alarms);
        batches++;
    }

    // With first <= last, an alarm with the minimum last endpoint also starts no later
    // than that endpoint. The first overlapping batch therefore closes at this minimum.
    private long deadline(boolean wakeupOnly) {
        long minimum = Long.MAX_VALUE;
        boolean present = false;
        for (Alarm alarm : active) {
            // An exact-zero wakeup has a unique start in fixtures that use this oracle.
            // The production wakeup scan uses zero as the uninitialized deadline.
            if (wakeupOnly && (!alarm.wakeup || alarm.last == 0)) {
                continue;
            }
            present = true;
            minimum = Math.min(minimum, alarm.last);
        }
        return present ? minimum : 0;
    }

    private void checkDeadline(boolean wakeupOnly, long expected) {
        long actual = wakeupOnly ? store.getNextWakeupDeliveryTime() : store.getNextDeliveryTime();
        reads++;
        require(actual == expected,
                (wakeupOnly ? "wakeup" : "general") + " expected " + expected + ", got " + actual);
    }

    private void checkDeadlines(boolean wakeupFirst) {
        long wakeup = deadline(true);
        long general = deadline(false);
        // Read each cached value twice and exercise both call orders.
        for (int repeat = 0; repeat < 2; repeat++) {
            if (wakeupFirst) {
                checkDeadline(true, wakeup);
                checkDeadline(false, general);
            } else {
                checkDeadline(false, general);
                checkDeadline(true, wakeup);
            }
        }
    }

    private void checkState(boolean wakeupFirst) {
        checkDeadlines(wakeupFirst);
        List<Alarm> alarms = store.asList();
        require(store.size() == active.size() && alarms.size() == active.size()
                && active.equals(new HashSet<>(alarms)), "store membership differs");
        long first = 0;
        for (Alarm alarm : alarms) {
            require(alarm.first >= first, "store ordering differs");
            first = alarm.first;
        }
    }

    private void checkResult(List<Alarm> result, Set<Alarm> expected, String operation) {
        require(result.size() == expected.size() && expected.equals(new HashSet<>(result)),
                operation + " membership differs");
    }

    private void remove(Predicate<Alarm> predicate) {
        Set<Alarm> expected = new HashSet<>();
        for (Alarm alarm : active) {
            if (predicate.test(alarm)) {
                expected.add(alarm);
            }
        }
        long expectedCallbacks = expected.stream().filter(a -> a.alarmClock != null).count();
        int before = callbacks;
        store.setAlarmClockRemovalListener(() -> checkDeadlines((callbacks++ & 1) == 0));
        List<Alarm> removed = store.remove(alarm -> {
            if (!predicate.test(alarm)) {
                return false;
            }
            // The removal listener runs synchronously after this individual alarm is removed.
            require(active.remove(alarm), "remove visited an unexpected alarm");
            return true;
        });
        store.setAlarmClockRemovalListener(null);
        checkResult(removed, expected, "remove");
        require(callbacks - before == expectedCallbacks, "wrong removal callback count");
        removals++;
    }

    private void drain(long now) {
        Set<Alarm> due = new HashSet<>();
        for (Alarm alarm : active) {
            if (alarm.first <= now) {
                due.add(alarm);
            }
        }
        boolean sendWakeups = due.stream().anyMatch(a -> a.wakeup && a.last <= now + SLOP);
        boolean standalonesOnly = due.stream().anyMatch(a -> (a.flags & FLAG_STANDALONE) != 0);
        due.removeIf(a -> (a.wakeup && !sendWakeups)
                || (standalonesOnly && (a.flags & FLAG_STANDALONE) == 0));
        checkResult(store.removePendingAlarms(now), due, "drain at " + now);
        active.removeAll(due);
        drains++;
        deliveries += due.size();
    }

    private void reset() {
        remove(a -> true);
        checkState(false);
        checkState(true);
        resets++;
    }

    private void boundaries() {
        context = "empty store and null/empty batches";
        checkState(true);
        addAll(null);
        addAll(new ArrayList<>());
        drain(0);
        checkState(false);

        context = "zero wakeup deadline and later wakeup";
        Alarm zero = alarm(0, 0, true, FLAG_STANDALONE, false);
        add(zero);
        checkState(true);
        Alarm later = alarm(10, 20, true, 0, false);
        add(later);
        checkDeadline(false, 0);
        checkDeadline(true, 20);
        checkState(false);
        drain(0);
        checkState(true);
        reset();

        context = "zero wakeup deadline with an equal earliest time";
        Alarm overlapping = alarm(0, 40, true, 0, false);
        // addAll preserves storage order for ties. The scan reads the ties from the tail.
        addAll(new ArrayList<>(List.of(zero, overlapping)));
        checkDeadline(true, 0);
        checkDeadline(false, 0);
        checkDeadline(true, 0);
        reset();
        addAll(new ArrayList<>(List.of(overlapping, zero)));
        checkDeadline(false, 0);
        checkDeadline(true, 40);
        checkDeadline(false, 0);
        reset();

        context = "standalone drain reorders deferred zero-time wakeups";
        Alarm ordinaryZero = alarm(0, 0, true, 0, false);
        addAll(new ArrayList<>(List.of(ordinaryZero, overlapping,
                alarm(1, 1, false, FLAG_STANDALONE, false))));
        checkDeadline(true, 0);
        checkDeadline(false, 0);
        drain(1);
        require(active.equals(Set.of(ordinaryZero, overlapping)), "standalone deferred both wakeups");
        checkDeadline(false, 0);
        checkDeadline(true, 40);
        reset();

        context = "max deadline and empty after removal";
        Alarm max = alarm(Long.MAX_VALUE, Long.MAX_VALUE, true, 0, true);
        add(max);
        checkDeadline(true, Long.MAX_VALUE);
        checkDeadline(false, Long.MAX_VALUE);
        drain(Long.MAX_VALUE - SLOP);
        checkState(false);
        remove(a -> a == max);
        checkState(true);
        add(alarm(Long.MAX_VALUE, Long.MAX_VALUE, false, 0, false));
        checkDeadline(true, 0);
        checkDeadline(false, Long.MAX_VALUE);
        drain(Long.MAX_VALUE);
        checkState(false);

        context = "500ms wakeup slop, 501ms deferral and standalone";
        Alarm ordinary = alarm(700, 2000, false, 0, false);
        Alarm standalone = alarm(800, 800, false, FLAG_STANDALONE, false);
        Alarm slop = alarm(900, 1501, true, 0, false);
        addAll(new ArrayList<>(List.of(ordinary, slop, standalone)));
        checkState(true);
        drain(1000); // Only the standalone is delivered. The wakeup is 501ms away.
        require(active.equals(Set.of(ordinary, slop)), "first drain boundary");
        checkState(false);
        drain(1000); // The ordinary alarm is delivered. The wakeup stays deferred.
        require(active.equals(Set.of(slop)), "501ms wakeup must remain pending");
        checkState(true);
        drain(1001); // The same wakeup is now 500ms away.
        require(active.isEmpty(), "500ms wakeup must be delivered");
        checkState(false);

        context = "remove listener reads partial state, including trailing plain removal";
        addAll(new ArrayList<>(List.of(
                alarm(100, 110, true, 0, true), alarm(200, 210, true, 0, true),
                alarm(300, 310, true, 0, false), alarm(400, 410, false, 0, false))));
        checkState(false);
        remove(a -> a.first <= 300);
        checkDeadline(false, 410);
        checkDeadline(true, 0);
        checkState(true);
        reset();

        context = "update only the latest endpoint and reorder in a subsequent update";
        Alarm changed = alarm(100, 300, true, 0, false);
        addAll(new ArrayList<>(List.of(changed, alarm(200, 400, true, 0, false))));
        checkState(true);
        update(a -> a == changed, 100, 150);
        checkDeadline(true, 150);
        checkDeadline(false, 150);
        checkState(false);
        update(a -> a == changed, 450, 450);
        checkDeadline(false, 400);
        checkDeadline(true, 400);
        checkState(true);
        update(a -> a == changed, 450, 450);
        checkState(false);
        reset();
    }

    private void update(Predicate<Alarm> selected, long first, long last) {
        boolean expected = active.stream().anyMatch(a ->
                selected.test(a) && (a.first != first || a.last != last));
        Set<Alarm> visited = new HashSet<>();
        boolean actual = store.updateAlarmDeliveries(alarm -> {
            require(visited.add(alarm), "update visited an alarm twice");
            if (!selected.test(alarm) || (alarm.first == first && alarm.last == last)) {
                return false;
            }
            alarm.first = first;
            alarm.last = last;
            return true;
        });
        require(actual == expected && visited.equals(active), "update result differs");
        updates++;
    }

    private Alarm randomAlarm(Random random) {
        long first = 1 + random.nextInt(1600);
        boolean standalone = random.nextInt(5) == 0;
        long last = standalone ? first : first + random.nextInt(1201);
        return alarm(first, last, random.nextBoolean(), standalone ? FLAG_STANDALONE : 0,
                random.nextInt(5) == 0);
    }

    private void policyOrder(long seed) {
        Random random = new Random(seed);
        // Compare every move to a full stable sort, including equal times, repeated instances
        // and long moves in both directions. The public view reverses internal storage order.
        ArrayList<Alarm> expected = new ArrayList<>();
        for (int i = 0; i < 128; i++) {
            long start = 1 + random.nextInt(32);
            expected.add(alarm(start, start, false, 0, false));
        }
        expected.add(expected.get(0));
        Comparator<Alarm> order = Comparator.comparingLong(Alarm::getWhenElapsed).reversed();
        store.addAll(expected);
        expected.sort(order);
        for (int step = 0; step < 4096; step++) {
            context = "stable policy order at step " + step;
            Alarm target = expected.get(random.nextInt(expected.size()));
            long when = 1 + random.nextInt(32);
            boolean changed = target.first != when;
            require(store.updateAlarmDeliveries(a -> {
                if (a != target || a.first == when) {
                    return false;
                }
                a.first = a.last = when;
                return true;
            }) == changed, "wrong change result");
            expected.sort(order);
            ArrayList<Alarm> actual = store.asList();
            Collections.reverse(actual);
            require(actual.equals(expected), "policy order differs");
            require(store.getNextDeliveryTime() == expected.get(expected.size() - 1).last,
                    "wrong deadline after policy update");
        }
        require(store.removePendingAlarms(32).equals(expected), "burst delivery order differs");
        checkState(true);
    }

    private void policyMutation() {
        context = "structural change inside policy callback";
        store.add(alarm(20, 20, false, 0, false));
        store.add(alarm(10, 10, false, 0, false));
        try {
            store.updateAlarmDeliveries(a -> {
                if (store.size() == 2) {
                    store.add(alarm(30, 30, false, 0, false));
                }
                return false;
            });
            throw new AssertionError("policy traversal silently skipped an entry");
        } catch (ConcurrentModificationException expected) {
            store.remove(a -> true);
        }
        checkState(false);
    }

    private void randomSequence(long seed, int steps) {
        Random random = new Random(seed);
        for (int step = 0; step < steps; step++) {
            context = "seed " + seed + ", step " + step;
            switch (random.nextInt(8)) {
                case 0:
                    add(randomAlarm(random));
                    break;
                case 1:
                    ArrayList<Alarm> batch = new ArrayList<>();
                    for (int count = random.nextInt(8); count > 0; count--) {
                        batch.add(randomAlarm(random));
                    }
                    addAll(batch);
                    break;
                case 2:
                    int residue = random.nextInt(4);
                    remove(a -> a.id % 4 == residue);
                    break;
                case 3:
                    drain(random.nextInt(2200));
                    break;
                case 4:
                    int matched = random.nextInt(4);
                    long start = 1 + random.nextInt(1600);
                    update(a -> a.id % 4 == matched && (a.flags & FLAG_STANDALONE) == 0,
                            start, start + random.nextInt(1201));
                    break;
                case 5:
                    if (step % 17 == 0) {
                        reset();
                    }
                    break;
                default:
                    checkDeadlines(random.nextBoolean());
            }
            checkState(random.nextBoolean());
        }
        reset();
    }

    public static void main(String[] args) {
        long seed = Long.parseLong(args[0]);
        int steps = Integer.parseInt(args[1]);
        StoreDeadlineCheck check = new StoreDeadlineCheck();
        check.boundaries();
        check.policyOrder(seed);
        check.policyMutation();
        check.randomSequence(seed, steps);
        System.out.printf(
                "seed=%d steps=%d reads=%d add=%d addAll=%d remove=%d callbacks=%d "
                + "drains=%d deliveries=%d updates=%d resets=%d%n",
                seed, steps, check.reads, check.additions, check.batches, check.removals,
                check.callbacks, check.drains, check.deliveries, check.updates, check.resets);
    }
}
