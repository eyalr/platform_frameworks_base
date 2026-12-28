package com.android.server.notification;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.util.Slog;
import android.util.Pair;

import java.lang.reflect.Method;
import java.util.function.LongSupplier;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public final class TtlProbe {
    private static boolean sCandidate;
    private record Alarm(long deadline, PendingIntent pendingIntent) {}
    private record Callback(String key, long now) {}

    private static final class StubAlarmManager extends AlarmManager {
        private final Map<Object, Alarm> pending = new HashMap<>();
        private long now = 1000;
        private int sets;
        private int setsAlreadyDue;
        private int cancels;
        private int deliveries;

        @Override
        public void setExactAndAllowWhileIdle(int type, long trigger, PendingIntent pi) {
            check(type == ELAPSED_REALTIME_WAKEUP, "expected wakeup alarm type");
            sets++;
            if (trigger <= now) {
                setsAlreadyDue++;
            }
            pending.put(pi.identity(), new Alarm(trigger, pi));
            check(pending.size() == 1, "helper should arm at most one alarm");
        }

        @Override
        public void cancel(PendingIntent pi) {
            cancels++;
            pending.remove(pi.identity());
        }

        private boolean deliverNext(StubContext context) {
            Alarm next = pending.values().stream().min(Comparator.comparingLong(Alarm::deadline))
                    .orElse(null);
            if (next == null) {
                return false;
            }
            now = Math.max(now, next.deadline());
            pending.remove(next.pendingIntent().identity());
            deliveries++;
            context.receiver.onReceive(context, next.pendingIntent().intent());
            return true;
        }
    }

    private static final class StubContext extends Context {
        private final StubAlarmManager alarms = new StubAlarmManager();
        private BroadcastReceiver receiver;

        @Override
        public <T> T getSystemService(Class<T> type) {
            return type.cast(alarms);
        }

        @Override
        public void registerReceiver(BroadcastReceiver receiver, IntentFilter filter, int flags) {
            this.receiver = receiver;
        }

        @Override
        public void unregisterReceiver(BroadcastReceiver receiver) {
            check(this.receiver == receiver, "receiver mismatch");
            this.receiver = null;
        }
    }

    private static final class Scenario {
        private final StubContext context = new StubContext();
        private final StubAlarmManager alarms = context.alarms;
        private final Map<String, Long> deadlines = new LinkedHashMap<>();
        private final List<Callback> callbacks = new ArrayList<>();
        private final List<Pair<Long, String>> workerQueue = new ArrayList<>();
        private final TimeToLiveHelper helper;

        Scenario() throws ReflectiveOperationException {
            NotificationManagerPrivate listener = new NotificationManagerPrivate() {
                @Override
                public void timeoutNotification(String key) {
                    check(!Thread.holdsLock(helper.mLock), "callback held helper lock");
                    callbacks.add(new Callback(key, alarms.now));
                }

                @Override
                public void timeoutNotification(Pair<Long, String> ticket) {
                    timeoutNotification(ticket.second);
                    workerQueue.add(ticket);
                }
            };
            helper = sCandidate ? TimeToLiveHelper.class.getDeclaredConstructor(
                    NotificationManagerPrivate.class, Context.class, LongSupplier.class)
                    .newInstance(listener, context, (LongSupplier) () -> alarms.now)
                    : new TimeToLiveHelper(listener, context);
        }

        private Intent alarmIntent() {
            return alarms.pending.values().iterator().next().pendingIntent().intent();
        }

        private void cancel(String key) {
            helper.cancelScheduledTimeoutLocked(new NotificationRecord(key, new Notification(0)));
        }

        private void add(String key, long deadline) {
            deadlines.put(key, deadline);
            helper.scheduleTimeoutLocked(
                    new NotificationRecord(key, new Notification(deadline - alarms.now)), alarms.now);
        }

        private void drain() {
            while (!alarms.pending.isEmpty()) {
                check(alarms.deliveries < 32, "alarm delivery did not converge");
                check(alarms.deliverNext(context), "pending alarm was not delivered");
            }
        }

        private void printSummary(String label) {
            long expiredOnce = callbacks.stream().map(Callback::key).distinct().count();
            long distinctCallbackTimes = callbacks.stream().map(Callback::now).distinct().count();
            System.out.printf(
                    "%s keys=%d sets=%d already_due_sets=%d cancels=%d deliveries=%d "
                            + "callbacks=%d distinct_callback_keys=%d distinct_callback_times=%d "
                            + "wtf=%d%n",
                    label, deadlines.size(), alarms.sets, alarms.setsAlreadyDue, alarms.cancels,
                    alarms.deliveries, callbacks.size(), expiredOnce, distinctCallbackTimes,
                    Slog.WTF_MESSAGES.size());
        }
    }

    public static void main(String[] args) throws ReflectiveOperationException {
        sCandidate = args[0].equals("candidate");
        List<String> timelyKeys = distinctDeadlines(false);
        List<String> delayedKeys = distinctDeadlines(true);
        check(timelyKeys.equals(delayedKeys), "distinct delivery scenarios must expire equal keys");
        tiedDeadlines();
        injectedStaleDelivery(false);
        injectedStaleDelivery(true);
        earlyActiveDelivery();
        if (sCandidate) {
            workerRace();
        }
        System.out.println("All checks passed.");
    }

    private static List<String> distinctDeadlines(boolean delayed)
            throws ReflectiveOperationException {
        Slog.WTF_MESSAGES.clear();
        Scenario scenario = new Scenario();
        for (int index = 0; index < 16; index++) {
            scenario.add("notification-%02d".formatted(index), 1100 + index * 10);
        }
        check(scenario.helper.mKeys.size() == 16, "all unique deadlines queued");
        check(scenario.alarms.sets == 1, "posting ascending deadlines should arm one alarm");
        if (delayed) {
            scenario.alarms.now = 1500;
        }
        scenario.drain();
        check(scenario.helper.mKeys.isEmpty(), "timeouts should leave no tracked keys");
        int expectedAlarms = sCandidate && delayed ? 1 : 16;
        check(scenario.alarms.sets == expectedAlarms, "unexpected set count");
        check(scenario.alarms.cancels == (sCandidate ? 0 : 16), "unexpected cancel count");
        check(scenario.alarms.deliveries == expectedAlarms, "unexpected delivery count");
        check(scenario.alarms.setsAlreadyDue == (!sCandidate && delayed ? 15 : 0),
                "unexpected overdue sets");
        check(Slog.WTF_MESSAGES.isEmpty(), "unexpected diagnostics");
        List<String> keys = scenario.callbacks.stream().map(Callback::key).toList();
        check(keys.equals(new ArrayList<>(scenario.deadlines.keySet())),
                "every key must expire exactly once in deadline order");

        scenario.printSummary(delayed ? "delayed" : "timely");
        for (Callback callback : scenario.callbacks) {
            long deadline = scenario.deadlines.get(callback.key());
            check(callback.now() == (delayed ? 1500 : deadline), "unexpected expiration time");

        }
        return keys;
    }

    private static void tiedDeadlines() throws ReflectiveOperationException {
        Slog.WTF_MESSAGES.clear();
        Scenario scenario = new Scenario();
        for (int index = 0; index < 16; index++) {
            scenario.add("tied-%02d".formatted(index), 1100);
        }
        check(scenario.helper.mKeys.size() == (sCandidate ? 16 : 1), "wrong number of tied keys");
        scenario.drain();
        check(scenario.helper.mKeys.isEmpty(), "retained key should be removed");
        check(scenario.alarms.sets == 1 && scenario.alarms.cancels == (sCandidate ? 0 : 1)
                && scenario.alarms.deliveries == 1, "unexpected alarm calls for tied deadlines");
        if (sCandidate) {
            check(scenario.callbacks.stream().map(Callback::key).toList()
                    .equals(new ArrayList<>(scenario.deadlines.keySet())),
                    "every distinct key at the deadline must expire once");
            check(scenario.callbacks.stream().allMatch(callback -> callback.now() == 1100),
                    "each tied key must expire at its deadline");
        } else {
            check(scenario.callbacks.equals(List.of(new Callback("tied-00", 1100))),
                    "the old comparator retains only one tie");
        }
        scenario.printSummary("ties");
    }

    private static void injectedStaleDelivery(boolean sameKey) throws ReflectiveOperationException {
        Slog.WTF_MESSAGES.clear();
        Scenario scenario = new Scenario();
        scenario.add("first", 1100);
        Intent stale = scenario.alarmIntent();
        String current = sameKey ? "first" : "other";
        if (!sameKey) {
            scenario.cancel("first");
        }
        scenario.add(current, 1200);
        scenario.alarms.now = 1100;
        scenario.context.receiver.onReceive(scenario.context, stale);
        check(scenario.callbacks.equals(sCandidate ? List.of()
                : List.of(new Callback(current, 1100))), "wrong callback for stale broadcast");
        scenario.drain();
        List<Callback> expected = sCandidate ? List.of(new Callback(current, 1200))
                : sameKey ? List.of(new Callback(current, 1100))
                : List.of(new Callback(current, 1100), new Callback(current, 1200));
        check(scenario.callbacks.equals(expected), "stale broadcast changed current expiration");
        scenario.printSummary(sameKey ? "stale_same_key" : "stale_canceled");
    }

    private static void earlyActiveDelivery() throws ReflectiveOperationException {
        Slog.WTF_MESSAGES.clear();
        Scenario scenario = new Scenario();
        scenario.add("early", 1200);
        Intent early = scenario.alarmIntent();
        scenario.alarms.pending.clear();
        scenario.alarms.deliveries++;
        scenario.alarms.now = 1100;
        scenario.context.receiver.onReceive(scenario.context, early);
        if (sCandidate) {
            check(scenario.alarms.deliverNext(scenario.context), "active alarm was not restored");
        }
        check(scenario.callbacks.equals(List.of(new Callback("early", sCandidate ? 1200 : 1100))),
                "wrong callback time following early delivery");
        scenario.printSummary("early_active");
    }

    private static void workerRace() throws ReflectiveOperationException {
        Slog.WTF_MESSAGES.clear();
        Scenario scenario = new Scenario();
        scenario.add("cancel", 1100);
        scenario.add("keep", 1100);
        scenario.add("replace", 1100);
        scenario.add("future", 1200);
        check(scenario.alarms.deliverNext(scenario.context), "due alarm missing");
        check(scenario.alarms.pending.values().iterator().next().deadline() == 1200,
                "future alarm must remain pending");
        scenario.cancel("cancel");
        scenario.add("replace", 1300);

        Method claim = TimeToLiveHelper.class.getDeclaredMethod("claimTimeout", Pair.class);
        for (Pair<Long, String> timeout : scenario.workerQueue) {
            check(((Boolean) claim.invoke(scenario.helper, timeout)) == timeout.second.equals("keep"),
                    "wrong in-flight notification expired");
            check(!(Boolean) claim.invoke(scenario.helper, timeout), "duplicate worker claim");
        }
        scenario.workerQueue.clear();
        scenario.drain();
        for (Pair<Long, String> timeout : scenario.workerQueue) {
            check((Boolean) claim.invoke(scenario.helper, timeout), "future expiration was lost");
        }
        check(scenario.workerQueue.stream().map(timeout -> timeout.second).toList()
                .equals(List.of("future", "replace")), "wrong future expirations");
        scenario.printSummary("worker_race");
    }

    private static void check(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }
}
