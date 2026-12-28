package com.android.systemui.util.sensors;

import com.android.systemui.util.concurrency.DelayableExecutor;

import java.util.ArrayList;
import java.util.List;

public class Replay {
    private static final int CHECKS = 120;
    private static final int DISAGREEMENTS = 60;
    private static final long PING_MS = 5000;

    public static void main(String[] args) {
        String label = args[0];
        boolean candidate = label.equals("candidate");
        fastChecks(label, candidate, Long.parseLong(args[1]));
        clearedDisagreements(label, candidate);
        persistentDisagreement(label);
        verifyTimeoutsAndCanceledTasks(candidate);
        verifySecondarySafeSwitch(candidate);
    }

    private static void fastChecks(String label, boolean candidate, long timeoutMs) {
        Fixture f = new Fixture(false);
        ProximityCheck check = new ProximityCheck(f.sensor, f.executor);
        List<Boolean> events = new ArrayList<>();
        for (int i = 0; i < CHECKS; i++) {
            check.check(timeoutMs, events::add);
            long responseMs = timeoutMs / 10;
            f.executor.advance(responseMs);
            f.primary.emit(i % 2 == 0);
            f.executor.advance(timeoutMs - responseMs);
            require(!f.sensor.isRegistered(), "completed one-shot left sensor active");
            require(events.size() == i + 1 && events.get(i) == (i % 2 == 0),
                    "wrong near/far check result");
        }
        require(f.executor.callbacks == (candidate ? 0 : CHECKS), "completed-check timer count");
        f.report(label, "prompt_check_results", events.size());
    }

    private static void clearedDisagreements(String label, boolean candidate) {
        Fixture f = new Fixture(true);
        List<Boolean> events = new ArrayList<>();
        f.sensor.register(event -> events.add(event.getBelow()));
        for (int i = 0; i < DISAGREEMENTS; i++) {
            f.primary.emit(true);
            f.secondary.emit(false);
            f.primary.emit(false);
            f.executor.advance(PING_MS);
            // The baseline's unnecessary secondary registration can deliver its initial sample.
            f.secondary.emit(false);
            require(f.primary.active && !f.secondary.active, "far should stay on primary");
        }
        require(events.equals(List.of(false)), "extra near/far callbacks on stable far result");
        require(f.executor.callbacks == (candidate ? 0 : DISAGREEMENTS), "obsolete ping count");
        require(f.secondary.arms == (candidate ? DISAGREEMENTS : 2 * DISAGREEMENTS),
                "secondary registration count");
        f.report(label, "primary_clears_disagreement", events.size());
    }

    private static void persistentDisagreement(String label) {
        Fixture f = new Fixture(true);
        List<Boolean> events = new ArrayList<>();
        f.sensor.register(event -> events.add(event.getBelow()));
        f.primary.emit(true);
        f.secondary.emit(false);
        f.executor.advance(PING_MS - 1);
        require(!f.secondary.active, "retry ran before five seconds");
        f.executor.advance(1);
        require(f.secondary.active, "persistent disagreement lost its retry");
        f.secondary.emit(false);
        f.executor.advance(PING_MS);
        require(f.secondary.active, "persistent disagreement lost its second retry");
        f.secondary.emit(true);
        f.secondary.emit(false);
        require(events.equals(List.of(false, true, false)), "lost confirmed near or far");
        f.sensor.pause();
        int arms = f.secondary.arms;
        f.executor.advance(PING_MS);
        require(f.secondary.arms == arms, "pause did not cancel retry");
        f.report(label, "persistent_disagreement", events.size());
    }

    private static void verifyTimeoutsAndCanceledTasks(boolean candidate) {
        Fixture f = new Fixture(false);
        ProximityCheck check = new ProximityCheck(f.sensor, f.executor);
        List<Boolean> events = new ArrayList<>();
        check.check(100, result -> {
            events.add(result);
            check.check(200, events::add);
        });
        Task oldTimeout = f.executor.tasks.get(0);
        f.primary.emit(true);
        if (candidate) {
            require(oldTimeout.canceled, "response left a pending timeout");
            oldTimeout.command.run(); // Deliver the canceled token after a reentrant check.
            require(f.sensor.isRegistered() && events.equals(List.of(true)),
                    "obsolete timeout completed the new batch");
            Task newTimeout = f.executor.tasks.get(0);
            check.check(200, events::add);
            f.executor.advance(199);
            require(events.size() == 1, "new batch timed out early");
            f.executor.advance(1);
            require(events.size() == 3 && events.get(1) == null && events.get(2) == null,
                    "missing timeout callbacks");
            require(!newTimeout.canceled, "dispatched timeout tried to cancel itself");
        } else {
            f.executor.advance(100);
            require(events.size() == 2 && events.get(1) == null,
                    "baseline no longer reproduces the premature timeout");
        }
        require(!f.sensor.isRegistered(), "check left a listener registered");

        f = new Fixture(true);
        f.sensor.register(event -> {});
        f.primary.emit(true);
        f.secondary.emit(false);
        Task oldPing = f.executor.tasks.get(0);
        f.primary.emit(false);
        f.primary.emit(true);
        f.secondary.emit(false);
        if (candidate) {
            require(oldPing.canceled, "far left a pending ping");
            oldPing.command.run(); // A queued obsolete ping must not consume the new retry.
            require(f.primary.active && !f.secondary.active, "obsolete ping switched sensors");
            f.executor.advance(PING_MS);
            require(f.secondary.active, "new disagreement lost its retry");
        }
    }

    private static void verifySecondarySafeSwitch(boolean candidate) {
        Fixture f = new Fixture(true);
        List<Boolean> events = new ArrayList<>();
        f.sensor.register(event -> events.add(event.getBelow()));
        f.primary.emit(true);
        f.secondary.emit(false);
        Task oldPing = f.executor.tasks.get(0);

        f.sensor.setSecondarySafe(true);
        require(!f.primary.active && f.secondary.active, "secondary-safe did not switch sensors");
        f.secondary.emit(true);
        f.secondary.emit(false);
        require(events.equals(List.of(false, true, false)), "lost events in secondary-safe mode");
        f.sensor.setSecondarySafe(false);
        require(f.primary.active && !f.secondary.active, "return did not resume primary");

        f.primary.emit(true);
        if (candidate) {
            require(oldPing.canceled, "secondary-safe switch left obsolete retry queued");
            require(f.secondary.active, "prior primary sample suppressed a new near reading");
            oldPing.command.run();
            require(f.primary.active, "obsolete retry paused the resumed primary");
            f.secondary.emit(true);
            f.primary.emit(false);
            require(events.equals(List.of(false, true, false, true, false)),
                    "lost new near/far after returning to primary");
        } else {
            require(!f.secondary.active, "baseline no longer suppresses fresh primary sample");
        }
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    private static final class Fixture {
        final ClockExecutor executor = new ClockExecutor();
        final Sensor primary = new Sensor(true);
        final Sensor secondary;
        final ProximitySensor sensor;

        Fixture(boolean dual) {
            secondary = new Sensor(dual);
            sensor = new ProximitySensorImpl(primary, secondary, executor, () -> {});
        }

        void report(String label, String scenario, int callbacks) {
            System.out.printf("%s,%s,%d,%d,%d,%d%n", label, scenario, executor.callbacks,
                    primary.arms, secondary.arms, callbacks);
        }
    }

    private static final class Sensor implements ThresholdSensor {
        final boolean loaded;
        Listener listener;
        boolean active;
        int arms;

        Sensor(boolean loaded) {
            this.loaded = loaded;
        }

        @Override public void setTag(String tag) {}
        @Override public void setDelay(int delay) {}
        @Override public boolean isLoaded() { return loaded; }
        @Override public String getName() { return "fixture"; }
        @Override public String getType() { return "fixture"; }
        @Override public void register(Listener next) { listener = next; }
        @Override public void unregister(Listener previous) { listener = null; }
        @Override public void pause() { active = false; }

        @Override
        public void resume() {
            if (loaded && !active) {
                ++arms;
                active = true;
            }
        }

        void emit(boolean near) {
            if (active) {
                listener.onThresholdCrossed(new ThresholdSensorEvent(near, 0));
            }
        }
    }

    private static final class Task {
        final Runnable command;
        final long deadline;
        boolean canceled;

        Task(Runnable command, long deadline) {
            this.command = command;
            this.deadline = deadline;
        }
    }

    private static final class ClockExecutor implements DelayableExecutor {
        final List<Task> tasks = new ArrayList<>();
        long now;
        int callbacks;

        @Override
        public Runnable executeDelayed(Runnable command, long millis) {
            Task task = new Task(command, now + millis);
            tasks.add(task);
            return () -> {
                task.canceled = true;
                tasks.remove(task);
            };
        }

        void advance(long elapsed) {
            long end = now + elapsed;
            while (true) {
                Task next = null;
                for (Task task : tasks) {
                    if (task.deadline <= end && (next == null || task.deadline < next.deadline)) {
                        next = task;
                    }
                }
                if (next == null) {
                    break;
                }
                now = next.deadline;
                tasks.remove(next);
                callbacks++;
                next.command.run();
            }
            now = end;
        }
    }
}
