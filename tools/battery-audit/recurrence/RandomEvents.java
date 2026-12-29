import java.util.*;

final class RandomEvents {
    static final int DURATION = 900_000;

    static String run(int seed) {
        RecurrenceReplay r = new RecurrenceReplay();
        Random rng = new Random(seed * 104729L + 81);
        int n = 2 + rng.nextInt(11);
        var ops = new RecurrenceReplay.PendingIntent[n];
        r.interactiveStateChangedLocked(false);
        for (int i = 0; i < n; i++) {
            var op = r.new PendingIntent(i + 1);
            ops[i] = op;
            op.blocked = rng.nextInt(9) == 0;
            long interval = rng.nextInt(5) == 0 ? 0 : 60_000 + 30_000L * rng.nextInt(8);
            int offset = 1000 + 1000 * rng.nextInt(6);
            r.add(op, offset, 6_000 - offset, interval, rng.nextInt(7) == 0);
        }
        StringBuilder events = new StringBuilder();
        long at = 0;
        int wakes = 0, non = 0;
        int time = 0;
        while (at < DURATION) {
            long next = Math.min(DURATION, at + 1 + rng.nextInt(100_000));
            for (;;) {
                if (++time > 500) throw new AssertionError("timer loop seed=" + seed);
                // A timer rearmed for a time already reached cannot trap a fixed test clock.
                long due = Long.MAX_VALUE;
                for (long deadline : r.timers) if (deadline > 0) {
                    due = Math.min(due, Math.max(deadline - RecurrenceReplay.NOW, at + 1));
                }
                if (due > next) break;
                long when = RecurrenceReplay.NOW + due;
                if (r.timers[2] != 0 && r.timers[2] <= when) {
                    wakes++;
                    events.append('W').append(due);
                }
                if (r.timers[3] != 0 && r.timers[3] <= when) {
                    non++;
                    events.append('N').append(due);
                }
                r.due(due);
                at = due;
            }
            at = next;
            r.now = RecurrenceReplay.NOW + at;
            var op = ops[rng.nextInt(n)];
            switch (rng.nextInt(7)) {
                case 0 -> r.interactiveStateChangedLocked(!r.mInteractive);
                case 1 -> op.blocked = true;
                case 2 -> {
                    op.blocked = false;
                    r.sendPendingBackgroundAlarmsLocked(op.uid, op.pkg);
                }
                case 3 -> r.removeLocked(op, null, 1);
                case 4 -> r.add(op, at + 1 + rng.nextInt(90_000), rng.nextInt(3000),
                        60_000 + 30_000L * rng.nextInt(4), rng.nextBoolean());
                default -> { }
            }
            int[] counts = new int[n];
            for (var a : r.mAlarmStore.mAlarms) counts[a.operation.id - 1]++;
            for (var a : r.mPendingNonWakeupAlarms) counts[a.operation.id - 1]++;
            for (var alarms : r.mPendingBackgroundAlarms.values()) {
                for (var a : alarms) counts[a.operation.id - 1]++;
            }
            for (int i = 0; i < n; i++) {
                if (counts[i] != r.alarmCounts[i + 1]) throw new AssertionError("seed=" + seed + " UID " + i);
            }
        }
        r.interactiveStateChangedLocked(true);
        var end = new ArrayList<String>();
        for (var a : r.mAlarmStore.mAlarms)
            end.add("s" + a.operation.id + "@" + a.earliest + "-" + a.latest);
        for (var group : r.mPendingBackgroundAlarms.values())
            for (var a : group) end.add("b" + a.operation.id + "@" + a.earliest);
        return seed + "," + r.reschedules + "," + r.queries + "," + r.wakeupSets + ","
                + r.nonwakeupSets + "," + wakes + "," + non + "," + r.sends + ","
                + String.join(";", r.deliveries) + "," + String.join(";", end) + "," + events
                + "," + r.mAlarmStore.wakeScans + "," + r.mAlarmStore.allScans
                + "," + r.mAlarmStore.wakeVisits + "," + r.mAlarmStore.allVisits;
    }
    public static void main(String[] args) {
        int start = args.length > 1 ? Integer.parseInt(args[1]) : 0;
        for (int i = start; i < start + Integer.parseInt(args[0]); i++) System.out.println(run(i));
    }
}
