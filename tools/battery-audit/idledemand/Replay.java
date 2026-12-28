/*
 * Copyright (C) 2026 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License
 */

package com.android.server.job.controllers;

import static android.app.AlarmManager.ELAPSED_REALTIME_WAKEUP;
import static android.content.Intent.ACTION_DOCK_ACTIVE;
import static android.content.Intent.ACTION_DOCK_IDLE;
import static android.content.Intent.ACTION_DREAMING_STARTED;
import static android.content.Intent.ACTION_DREAMING_STOPPED;
import static android.content.Intent.ACTION_SCREEN_OFF;
import static android.content.Intent.ACTION_SCREEN_ON;

import static com.android.server.job.controllers.JobStatus.CONSTRAINT_CHARGING;
import static com.android.server.job.controllers.JobStatus.CONSTRAINT_CONNECTIVITY;
import static com.android.server.job.controllers.JobStatus.CONSTRAINT_IDLE;

import android.app.AlarmManager;
import android.app.AlarmManager.OnAlarmListener;
import android.app.UiModeManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.res.Resources;
import android.os.PowerManager;

import com.android.server.job.JobSchedulerService;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.concurrent.Executor;

public final class Replay {
    private static final long START = 1_000;
    private static final int THRESHOLD = 600_000;
    private static final int STABLE_THRESHOLD = 300_000;
    private static final int WINDOW = 60_000;
    private static final long DEADLINE = START + THRESHOLD;
    private static final int REPEATS = 100;

    private record Scheduled(int type, long deadline, long window, OnAlarmListener listener) {}

    private static final class TestAlarmManager extends AlarmManager {
        Scheduled alarm;
        int wakeups;
        int deliveries;
        boolean batchAtWindowEnd;

        @Override
        public void setWindow(int type, long deadline, long window, String tag,
                Executor executor, OnAlarmListener listener) {
            check("JS idleness".equals(tag), "Unexpected alarm");
            alarm = new Scheduled(type, deadline, window, listener);
        }

        @Override
        public void cancel(OnAlarmListener listener) {
            if (alarm != null && alarm.listener == listener) {
                alarm = null;
            }
        }

        void until(long time, boolean sleeping) {
            if (alarm == null) {
                clock(time);
                return;
            }
            long delivery = alarm.deadline + (batchAtWindowEnd ? alarm.window : 0);
            if (delivery <= time && (!sleeping || alarm.type == ELAPSED_REALTIME_WAKEUP)) {
                Scheduled due = alarm;
                alarm = null;
                if (sleeping) {
                    wakeups++;
                    clock(delivery);
                } else {
                    clock(time);
                }
                due.listener.onAlarm();
                deliveries++;
            }
            clock(time);
        }
    }

    private static final class TestContext extends Context {
        final TestAlarmManager alarms = new TestAlarmManager();
        final UiModeManager projection = new UiModeManager();
        final PowerManager power = new PowerManager();
        BroadcastReceiver receiver;

        @Override
        public Object getSystemService(String name) {
            return alarms;
        }

        @Override
        public <T> T getSystemService(Class<T> type) {
            return type.cast(type == PowerManager.class ? power : projection);
        }

        @Override
        public Resources getResources() {
            return new Resources() {
                @Override
                public int getInteger(int id) {
                    return switch (id) {
                        case 1 -> THRESHOLD;
                        case 2 -> STABLE_THRESHOLD;
                        case 3 -> WINDOW;
                        default -> throw new IllegalArgumentException("Unknown resource " + id);
                    };
                }
            };
        }

        @Override
        public PackageManager getPackageManager() {
            return new PackageManager();
        }

        @Override
        public void registerReceiver(BroadcastReceiver receiver, IntentFilter filter,
                String permission, Object handler) {
            this.receiver = receiver;
        }
    }

    private static final class Fixture {
        final TestContext context = new TestContext();
        final TestAlarmManager alarms = context.alarms;
        final JobSchedulerService service = new JobSchedulerService(context);
        final Object lock = service.getLock();
        final FlexibilityController flex = new FlexibilityController(lock);
        final IdleController idle = new IdleController(service, flex);

        Fixture(boolean flexEnabled) {
            clock(START);
            synchronized (lock) {
                flex.applyIdle(flexEnabled);
                idle.startTrackingLocked();
            }
        }

        void screen(String action) {
            context.receiver.onReceive(context, new Intent(action));
        }

        void battery(boolean stable) {
            synchronized (lock) {
                service.charging = stable;
                service.notLow = stable;
                flex.setConstraintSatisfied(CONSTRAINT_CHARGING, stable, now());
                idle.onBatteryStateChangedLocked();
            }
        }

        void configFlex(boolean enabled) {
            synchronized (lock) {
                flex.applyIdle(enabled);
                idle.onConstantsUpdatedLocked();
            }
        }

        JobStatus addJob(boolean restricted) {
            JobStatus job = new JobStatus();
            synchronized (lock) {
                if (restricted) {
                    idle.startTrackingRestrictedJobLocked(job);
                } else {
                    idle.maybeStartTrackingJobLocked(job, null);
                }
            }
            return job;
        }

        void removeRestriction(JobStatus job) {
            synchronized (lock) {
                job.idleRequired = false;
                idle.stopTrackingRestrictedJobLocked(job);
            }
        }

        void assertAlarm(long deadline, boolean wakeup) {
            check(alarms.alarm != null, "Missing alarm");
            check(alarms.alarm.deadline == deadline, "Unexpected inactivity deadline");
            check(alarms.alarm.window == WINDOW, "Unexpected alarm window");
            check((alarms.alarm.type == ELAPSED_REALTIME_WAKEUP) == wakeup,
                    "Unexpected wakeup type");
        }
    }

    private static void clock(long ms) {
        JobSchedulerService.sElapsedRealtimeClock =
                Clock.fixed(Instant.ofEpochMilli(ms), ZoneOffset.UTC);
    }

    private static long now() {
        return JobSchedulerService.sElapsedRealtimeClock.millis();
    }

    private static void check(boolean passed, String message) {
        if (!passed) {
            throw new AssertionError(message + " at " + now());
        }
    }

    private static int noDemand(boolean candidate) {
        int wakeups = 0;
        for (int sample = 0; sample < REPEATS; sample++) {
            Fixture f = new Fixture(false);
            f.screen(ACTION_SCREEN_OFF);
            f.assertAlarm(DEADLINE, !candidate);
            f.alarms.batchAtWindowEnd = true;
            f.alarms.until(DEADLINE + WINDOW + 1, true);
            check(f.alarms.deliveries == (candidate ? 0 : 1), "Unexpected sleeping delivery");
            f.screen(ACTION_SCREEN_ON);
            check(f.flex.lastSeen(0) == DEADLINE + WINDOW, "Lost logical idle timestamp");
            check(f.flex.lastSeen(CONSTRAINT_IDLE) == now(), "Lost exit timestamp");
            check(f.service.jobCallbacks == 0, "Unexpected job callback");
            wakeups += f.alarms.wakeups;
        }
        return wakeups;
    }

    private static int explicitDemand() {
        int wakeups = 0;
        for (int sample = 0; sample < REPEATS; sample++) {
            Fixture f = new Fixture(false);
            JobStatus job = f.addJob(false);
            f.screen(ACTION_SCREEN_OFF);
            f.assertAlarm(DEADLINE, true);
            f.alarms.until(DEADLINE - 1, true);
            check(!job.idle, "Job went idle early");
            f.alarms.until(DEADLINE, true);
            check(job.idle && job.updatedElapsed == DEADLINE, "Lost demanded entry");
            f.screen(ACTION_SCREEN_ON);
            check(!job.idle && f.service.jobCallbacks == 2, "Missing idle job callbacks");
            wakeups += f.alarms.wakeups;
        }
        return wakeups;
    }

    private static int flexDemand() {
        int wakeups = 0;
        for (int sample = 0; sample < REPEATS; sample++) {
            Fixture f = new Fixture(true);
            f.screen(ACTION_SCREEN_OFF);
            f.assertAlarm(DEADLINE, true);
            f.alarms.until(DEADLINE, true);
            check(f.flex.satisfied() == CONSTRAINT_IDLE && f.flex.messages() == 1,
                    "Flex-only consumer missed its idle update");
            wakeups += f.alarms.wakeups;
        }
        return wakeups;
    }

    private static void demandChanges(boolean candidate) {
        Fixture f = new Fixture(false);
        f.screen(ACTION_SCREEN_OFF);
        clock(START + THRESHOLD / 2);
        JobStatus restricted = f.addJob(true);
        f.assertAlarm(DEADLINE, true);
        f.removeRestriction(restricted);
        f.assertAlarm(DEADLINE, !candidate);
        f.configFlex(true);
        f.assertAlarm(DEADLINE, true);
        f.configFlex(false);
        f.assertAlarm(DEADLINE, !candidate);
        f.alarms.batchAtWindowEnd = true;
        f.alarms.until(DEADLINE + WINDOW + 1, true);
        JobStatus late = f.addJob(false);
        check(late.idle && late.updatedElapsed == now(), "Late job did not get current state");
        check(f.flex.lastSeen(0) == DEADLINE + WINDOW, "Late job lost logical history");
        check(f.alarms.alarm == null, "Redundant alarm after deadline");
    }

    private static void history(boolean candidate) {
        Fixture f = new Fixture(false);
        f.screen(ACTION_SCREEN_OFF);
        f.alarms.batchAtWindowEnd = true;
        f.alarms.until(DEADLINE + WINDOW + 1, true);
        synchronized (f.lock) {
            f.flex.setConstraintSatisfied(CONSTRAINT_CONNECTIVITY, true, now());
        }
        check(f.flex.lastSeen(0) == DEADLINE + WINDOW, "History missed idle entry deadline");
        check(f.flex.lastSeen(CONSTRAINT_IDLE) == now(), "History lost prior idle configuration");
        f.configFlex(true);
        check(f.flex.satisfied() == (CONSTRAINT_IDLE | CONSTRAINT_CONNECTIVITY),
                "Flex enablement lost current state");
        check(f.flex.messages() == 0, "Deferred entry unexpectedly rechecked jobs");

        f = new Fixture(false);
        f.screen(ACTION_SCREEN_OFF);
        f.alarms.batchAtWindowEnd = true;
        f.alarms.until(DEADLINE + WINDOW + 1, true);
        f.configFlex(true);
        check(f.flex.satisfied() == CONSTRAINT_IDLE && f.flex.lastSeen(0) == DEADLINE + WINDOW,
                "Flex enablement did not catch up prior idle history");
        check(f.alarms.deliveries == (candidate ? 0 : 1), "Unexpected wake on enable path");
    }

    private static void environmentChanges(boolean candidate) {
        Fixture f = new Fixture(false);
        f.screen(ACTION_SCREEN_OFF);
        clock(START + 10_000);
        f.battery(true);
        f.assertAlarm(START + STABLE_THRESHOLD, !candidate);
        f.context.projection.project(true);
        check(f.alarms.alarm == null, "Projection needs to suppress idle");
        clock(START + 30_000);
        f.context.projection.project(false);
        f.assertAlarm(now() + STABLE_THRESHOLD, !candidate);
        f.screen(ACTION_SCREEN_ON);
        f.screen(ACTION_DOCK_IDLE);
        f.assertAlarm(now() + STABLE_THRESHOLD, !candidate);
        f.screen(ACTION_DOCK_ACTIVE);
        check(f.alarms.alarm == null, "Dock activation needs to reset idle");
        f.screen(ACTION_DREAMING_STARTED);
        f.assertAlarm(now() + STABLE_THRESHOLD, !candidate);
        f.screen(ACTION_DREAMING_STOPPED);
        check(f.alarms.alarm == null, "Interactive dream exit needs to reset idle");
    }

    private static void coalescedWindow(boolean candidate) {
        Fixture f = new Fixture(false);
        f.alarms.batchAtWindowEnd = true;
        f.battery(true);
        f.screen(ACTION_SCREEN_OFF);
        f.alarms.until(START + STABLE_THRESHOLD + WINDOW / 2, true);
        f.battery(false);
        f.assertAlarm(DEADLINE, !candidate);
        JobStatus job = f.addJob(false);
        check(!job.idle, "Unplugging did not move the pending short threshold");
        f.alarms.until(DEADLINE + WINDOW, true);
        check(job.idle, "Job missed the new inactivity window");

        f = new Fixture(false);
        f.alarms.batchAtWindowEnd = true;
        f.screen(ACTION_SCREEN_OFF);
        f.alarms.until(DEADLINE + WINDOW / 2, true);
        job = f.addJob(false);
        check(!job.idle, "Adding a job consumed the pending part of an alarm window");
        check(f.alarms.alarm.deadline == (candidate ? now() : DEADLINE),
                "Unexpected promoted deadline");
        check(f.alarms.alarm.deadline + f.alarms.alarm.window == DEADLINE + WINDOW,
                "Promotion extended the alarm window");
        f.alarms.until(DEADLINE + WINDOW, true);
        check(job.idle && job.updatedElapsed == DEADLINE + WINDOW,
                "Job missed the original alarm window");
    }

    public static void main(String[] args) {
        String version = args[0];
        boolean candidate = "candidate".equals(version);
        int withoutDemand = noDemand(candidate);
        int explicit = explicitDemand();
        int flex = flexDemand();
        demandChanges(candidate);
        history(candidate);
        environmentChanges(candidate);
        coalescedWindow(candidate);
        System.out.printf("%s,no-demand,%d,%d%n", version, REPEATS, withoutDemand);
        System.out.printf("%s,explicit-demand,%d,%d%n", version, REPEATS, explicit);
        System.out.printf("%s,flex-demand,%d,%d%n", version, REPEATS, flex);
    }
}
