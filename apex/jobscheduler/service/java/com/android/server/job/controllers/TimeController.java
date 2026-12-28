/*
 * Copyright (C) 2014 The Android Open Source Project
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

import static com.android.server.job.JobSchedulerService.sElapsedRealtimeClock;

import android.app.AlarmManager;
import android.app.AlarmManager.OnAlarmListener;
import android.content.Context;
import android.os.UserHandle;
import android.os.WorkSource;
import android.util.ArraySet;
import android.util.IndentingPrintWriter;
import android.util.Log;
import android.util.Slog;
import android.util.TimeUtils;
import android.util.proto.ProtoOutputStream;

import com.android.internal.annotations.GuardedBy;
import com.android.internal.annotations.VisibleForTesting;
import com.android.modules.expresslog.Counter;
import com.android.server.AppSchedulingModuleThread;
import com.android.server.alarm.AlarmDeliveryWindow;

import com.android.server.job.JobSchedulerService;
import com.android.server.job.StateControllerProto;

import java.util.Arrays;
import java.util.Comparator;
import java.util.Iterator;
import java.util.PriorityQueue;
import java.util.function.Predicate;

/**
 * This class sets an alarm for the next expiring job, and determines whether a job's minimum
 * delay has been satisfied.
 */
public final class TimeController extends StateController {
    private static final String TAG = "JobScheduler.Time";
    private static final boolean DEBUG = JobSchedulerService.DEBUG
            || Log.isLoggable(TAG, Log.DEBUG);

    @VisibleForTesting
    static final long DELAY_COALESCE_TIME_MS = 30_000L;

    private static final int INITIAL_DEADLINE_PREFIX_SIZE = 8;
    private static final int MAX_HEAP_DEADLINE_PREFIX_SIZE = 32;
    private static final long NO_PROJECTED_DEADLINE_DELIVERY = Long.MIN_VALUE;
    private static final Comparator<JobStatus> DEADLINE_ORDER =
            Comparator.comparingLong(JobStatus::getLatestRunTimeElapsed);

    /** Deadline alarm tag for logging purposes */
    private final String DEADLINE_TAG = "*job.deadline*";
    /** Delay alarm tag for logging purposes */
    private final String DELAY_TAG = "*job.delay*";

    private long mNextJobExpiredElapsedMillis;
    private JobStatus mNextDeadlineJob;
    private long mDeadlineAlarmWindowEnd = Long.MAX_VALUE;
    private long mDeadlineAlarmStandardWindowEnd = Long.MAX_VALUE;
    private long mProjectedSkippedDeadlineDelivery = NO_PROJECTED_DEADLINE_DELIVERY;
    private long mNextDelayExpiredElapsedMillis;
    private volatile long mLastFiredDelayExpiredElapsedMillis;

    private AlarmManager mAlarmService = null;

    /** List of tracked jobs, ordered by deadline (lowest i.e. earliest first) */
    private final PriorityQueue<JobStatus> mTrackedJobs = new PriorityQueue<>(DEADLINE_ORDER);

    // Earliest jobs in deadline order. Readiness is checked anew on every scan.
    private JobStatus[] mEarliestDeadlineJobs = new JobStatus[INITIAL_DEADLINE_PREFIX_SIZE];
    private int mNumCachedDeadlineJobs;

    public TimeController(JobSchedulerService service) {
        super(service);

        mNextJobExpiredElapsedMillis = Long.MAX_VALUE;
        mNextDelayExpiredElapsedMillis = Long.MAX_VALUE;
    }

    /**
     * Check if the job has a timing constraint, and if so determine where to insert it in our
     * list.
     */
    @Override
    public void maybeStartTrackingJobLocked(JobStatus job, JobStatus lastJob) {
        if (job.hasTimingDelayConstraint() || job.hasDeadlineConstraint()) {
            maybeStopTrackingJobLocked(job, null);

            // First: check the constraints now, because if they are already satisfied
            // then there is no need to track it.  This gives us a fast path for a common
            // pattern of having a job with a 0 deadline constraint ("run immediately").
            // Unlike most controllers, once one of our constraints has been satisfied, it
            // will never be unsatisfied (our time base can not go backwards).
            final long nowElapsedMillis = sElapsedRealtimeClock.millis();
            if (job.hasDeadlineConstraint() && evaluateDeadlineConstraint(job, nowElapsedMillis)) {
                // We're intentionally excluding jobs whose deadlines have passed
                // from the job_scheduler.value_job_scheduler_job_deadline_expired_counter count
                // (mostly like deadlines of 0) when the job was scheduled.
                return;
            } else if (job.hasTimingDelayConstraint() && evaluateTimingDelayConstraint(job,
                    nowElapsedMillis)) {
                if (!job.hasDeadlineConstraint()) {
                    // If it doesn't have a deadline, we'll never have to touch it again.
                    return;
                }
            }

            mTrackedJobs.add(job);
            invalidateEarliestDeadlineJobsLocked();

            job.setTrackingController(JobStatus.TRACKING_TIME);

            // Only update alarms if the job would be ready with the relevant timing constraint
            // satisfied.
            if (job.hasTimingDelayConstraint()
                    && wouldBeReadyWithConstraintLocked(job, JobStatus.CONSTRAINT_TIMING_DELAY)) {
                maybeUpdateDelayAlarmLocked(job.getEarliestRunTime(),
                        mService.deriveWorkSource(job.getSourceUid()));
            }
            if (job.hasDeadlineConstraint()
                    && job.getLatestRunTimeElapsed() < mNextJobExpiredElapsedMillis) {
                if (wouldBeReadyWithDeadlineLocked(job)) {
                    setDeadlineExpiredAlarmLocked(job);
                } else if (job.getJob().isPeriodic()) {
                    maybeUpdateDeadlineAlarmForSkippedPeriodicJobLocked(job, nowElapsedMillis);
                }
            }
        }
    }

    /**
     * When we stop tracking a job, we only need to update our alarms if the job we're no longer
     * tracking was the one our alarms were based off of.
     */
    @Override
    public void maybeStopTrackingJobLocked(JobStatus job, JobStatus incomingJob) {
        if (job.clearTrackingController(JobStatus.TRACKING_TIME)) {
            if (removeTrackedJobLocked(job)) {
                checkExpiredDelaysAndResetAlarm();
                checkExpiredDeadlinesAndResetAlarm();
            }
        }
    }

    private boolean removeTrackedJobLocked(JobStatus job) {
        if (mTrackedJobs.remove(job)) {
            invalidateEarliestDeadlineJobsLocked();
            return true;
        }
        return false;
    }

    private void invalidateEarliestDeadlineJobsLocked() {
        while (mNumCachedDeadlineJobs > 0) {
            mEarliestDeadlineJobs[--mNumCachedDeadlineJobs] = null;
        }
    }

    /**
     * Check if the delay alarm has been delayed past the next scheduled time.
     * This can happen since we use a in-exact alarm for the delay.
     * Checking here avoids unnecessary delays in starting the job.
     */
    private boolean isDelayAlarmDelayed() {
        return sElapsedRealtimeClock.millis() >= mNextDelayExpiredElapsedMillis;
    }

    /**
     * Check if the deadline alarm has been delayed past the next scheduled time.
     * This can happen since we use a in-exact alarm for the deadline.
     * Checking here avoids unnecessary delays in starting the job.
     */
    private boolean isDeadlineAlarmDelayed() {
        return sElapsedRealtimeClock.millis() >= mNextJobExpiredElapsedMillis;
    }

    @Override
    public void evaluateStateLocked(JobStatus job) {
        final long nowElapsedMillis = sElapsedRealtimeClock.millis();

        // Check deadline constraint first because if it's satisfied, we avoid a little bit of
        // unnecessary processing of the timing delay.
        if (job.hasDeadlineConstraint()
                && !job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE)
                && (job.getLatestRunTimeElapsed() <= mNextJobExpiredElapsedMillis
                        || isDeadlineAlarmDelayed())) {
            if (evaluateDeadlineConstraint(job, nowElapsedMillis)) {
                if (job.isReady() && (!job.getJob().isPeriodic()
                        || mNextJobExpiredElapsedMillis <= nowElapsedMillis)) {
                    // A periodic job that missed its window while blocked goes through batching.
                    mStateChangedListener.onRunJobNow(job);
                }
                removeTrackedJobLocked(job);
                Counter.logIncrement(
                        "job_scheduler.value_job_scheduler_job_deadline_expired_counter");
                if (job == mNextDeadlineJob) {
                    checkExpiredDeadlinesAndResetAlarm();
                }
            } else if (wouldBeReadyWithDeadlineLocked(job)) {
                if (job.getLatestRunTimeElapsed() < mNextJobExpiredElapsedMillis) {
                    setDeadlineExpiredAlarmLocked(job);
                }
            } else if (job == mNextDeadlineJob && job.getJob().isPeriodic()) {
                // This periodic deadline won't make its job runnable anymore.
                checkExpiredDeadlinesAndResetAlarm();
            }
        }
        if (job.hasTimingDelayConstraint()
                && !job.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY)
                && (job.getEarliestRunTime() <= mNextDelayExpiredElapsedMillis
                        || isDelayAlarmDelayed())) {
            // Since this is just the delay, we don't need to rush the Scheduler to run the job
            // immediately if the constraint is satisfied here.
            if (evaluateTimingDelayConstraint(job, nowElapsedMillis)) {
                if (canStopTrackingJobLocked(job)) {
                    removeTrackedJobLocked(job);
                }
            } else if (wouldBeReadyWithConstraintLocked(job, JobStatus.CONSTRAINT_TIMING_DELAY)) {
                // This job's delay is earlier than the current set alarm. Update the alarm.
                setDelayExpiredAlarmLocked(job.getEarliestRunTime(),
                        mService.deriveWorkSource(job.getSourceUid()));
            }
        }
    }

    @Override
    public void reevaluateStateLocked(int uid) {
        checkExpiredDeadlinesAndResetAlarm();
        checkExpiredDelaysAndResetAlarm();
    }

    /**
     * Keeps the deadline alarm for a ready periodic job that the scheduler is batching. Ready jobs
     * can reach the batching policy without going through evaluateStateLocked().
     */
    public void evaluateReadyPeriodicJobDeadlineLocked(JobStatus job) {
        if (!job.getJob().isPeriodic() || !job.hasDeadlineConstraint()
                || job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE)
                || job == mNextDeadlineJob) {
            return;
        }
        final long nowElapsedMillis = sElapsedRealtimeClock.millis();
        if (job.getLatestRunTimeElapsed() <= nowElapsedMillis
                && mNextJobExpiredElapsedMillis <= nowElapsedMillis) {
            // An inexact deadline alarm is already due and can pick up this job on delivery.
            return;
        }
        if (evaluateDeadlineConstraint(job, nowElapsedMillis)) {
            // The job may have been blocked when its deadline passed. Record expiry without
            // bypassing batching for a missed alarm.
            removeTrackedJobLocked(job);
            Counter.logIncrement(
                    "job_scheduler.value_job_scheduler_job_deadline_expired_counter");
        } else if (job.getLatestRunTimeElapsed() < mNextJobExpiredElapsedMillis) {
            setDeadlineExpiredAlarmLocked(job);
        }
    }

    /**
     * Determines whether this controller can stop tracking the given job.
     * The controller is no longer interested in a job once its time constraint is satisfied, and
     * the job's deadline is fulfilled - unlike other controllers a time constraint can't toggle
     * back and forth.
     */
    private boolean canStopTrackingJobLocked(JobStatus job) {
        return (!job.hasTimingDelayConstraint()
                        || job.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY))
                && (!job.hasDeadlineConstraint()
                        || job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
    }

    private void ensureAlarmServiceLocked() {
        if (mAlarmService == null) {
            mAlarmService = (AlarmManager) mContext.getSystemService(Context.ALARM_SERVICE);
        }
    }

    /**
     * Checks list of jobs for ones that have an expired deadline, sending them to the JobScheduler
     * if so, removing them from this list, and updating the alarm for the next expiry time.
     */
    @VisibleForTesting
    void checkExpiredDeadlinesAndResetAlarm() {
        checkExpiredDeadlinesAndResetAlarm(/* alarmFired= */ false);
    }

    private void checkExpiredDeadlinesAndResetAlarm(boolean alarmFired) {
        synchronized (mLock) {
            final long nowElapsedMillis = sElapsedRealtimeClock.millis();
            final boolean shouldRushPeriodic =
                    alarmFired || mNextJobExpiredElapsedMillis <= nowElapsedMillis;
            ArraySet<JobStatus> newlyReady = null;
            JobStatus earliest = mTrackedJobs.peek();
            while (earliest != null && earliest.hasDeadlineConstraint()
                    && evaluateDeadlineConstraint(earliest, nowElapsedMillis)) {
                mTrackedJobs.poll();
                invalidateEarliestDeadlineJobsLocked();
                if (earliest.isReady()) {
                    if (shouldRushPeriodic || !earliest.getJob().isPeriodic()) {
                        mStateChangedListener.onRunJobNow(earliest);
                    } else {
                        if (newlyReady == null) {
                            newlyReady = new ArraySet<>();
                        }
                        newlyReady.add(earliest);
                    }
                }
                Counter.logIncrement(
                        "job_scheduler.value_job_scheduler_job_deadline_expired_counter");
                earliest = mTrackedJobs.peek();
            }

            if (earliest == null || !earliest.hasDeadlineConstraint()) {
                setDeadlineExpiredAlarmLocked(null);
            } else if (wouldBeReadyWithDeadlineLocked(earliest)) {
                setDeadlineExpiredAlarmLocked(earliest);
            } else {
                setDeadlineExpiredAlarmLocked(findNextEligibleDeadlineJobLocked(earliest));
            }
            if (newlyReady != null) {
                mStateChangedListener.onControllerStateChanged(newlyReady);
            }
        }
    }

    private JobStatus findNextEligibleDeadlineJobLocked(JobStatus blockedHead) {
        final int size = mTrackedJobs.size();
        if (size == 1) {
            return null;
        }
        for (int i = 0; i < size; i++) {
            if (i == mNumCachedDeadlineJobs) {
                i = extendDeadlinePrefixLocked(size);
            }
            final JobStatus job = mEarliestDeadlineJobs[i];
            if (!job.hasDeadlineConstraint()) {
                break;
            }
            if (job != blockedHead && wouldBeReadyWithDeadlineLocked(job)) {
                return job;
            }
        }
        return null;
    }

    private int extendDeadlinePrefixLocked(int size) {
        final int cached = mNumCachedDeadlineJobs;
        final boolean useSortedFallback = cached >= MAX_HEAP_DEADLINE_PREFIX_SIZE;
        final int growth = cached == 0 ? INITIAL_DEADLINE_PREFIX_SIZE : cached;
        final int nextSize = useSortedFallback ? size : cached + Math.min(growth, size - cached);
        if (nextSize > mEarliestDeadlineJobs.length) {
            mEarliestDeadlineJobs = Arrays.copyOf(mEarliestDeadlineJobs, nextSize);
        }
        if (useSortedFallback) {
            mTrackedJobs.toArray(mEarliestDeadlineJobs);
            Arrays.sort(mEarliestDeadlineJobs, 0, nextSize, DEADLINE_ORDER);
        } else {
            for (int i = 0; i < nextSize; i++) {
                mEarliestDeadlineJobs[i] = mTrackedJobs.poll();
            }
            // Restore the heap before asking the scheduler whether a job could run.
            for (int i = 0; i < nextSize; i++) {
                mTrackedJobs.add(mEarliestDeadlineJobs[i]);
            }
        }
        mNumCachedDeadlineJobs = nextSize;
        // Heap polls may change the order of equal deadlines between extensions. Recheck a
        // tie group crossing the old boundary so no newly exposed member is skipped.
        int resume = cached;
        final long deadline = mEarliestDeadlineJobs[cached].getLatestRunTimeElapsed();
        while (resume > 0 && mEarliestDeadlineJobs[resume - 1].getLatestRunTimeElapsed()
                == deadline) {
            resume--;
        }
        return resume;
    }

    private boolean wouldBeReadyWithDeadlineLocked(JobStatus job) {
        // A periodic deadline can satisfy the timing delay, but does not override the job's
        // other constraints.
        return wouldBeReadyWithConstraintLocked(job, job.getJob().isPeriodic()
                ? JobStatus.CONSTRAINT_TIMING_DELAY : JobStatus.CONSTRAINT_DEADLINE);
    }

    /** @return true if the job's deadline constraint is satisfied */
    private boolean evaluateDeadlineConstraint(JobStatus job, long nowElapsedMillis) {
        final long jobDeadline = job.getLatestRunTimeElapsed();

        if (jobDeadline <= nowElapsedMillis) {
            if (job.hasTimingDelayConstraint()) {
                job.setTimingDelayConstraintSatisfied(nowElapsedMillis, true);
            }
            job.setDeadlineConstraintSatisfied(nowElapsedMillis, true);
            return true;
        }
        return false;
    }

    /**
     * Handles alarm that notifies us that a job's delay has expired. Iterates through the list of
     * tracked jobs and marks them as ready as appropriate.
     */
    @VisibleForTesting
    void checkExpiredDelaysAndResetAlarm() {
        synchronized (mLock) {
            long nextDelayTime = Long.MAX_VALUE;
            int nextDelayUid = 0;
            String nextDelayPackageName = null;
            final ArraySet<JobStatus> changedJobs = new ArraySet<>();
            Iterator<JobStatus> it = mTrackedJobs.iterator();
            final long nowElapsedMillis = sElapsedRealtimeClock.millis();
            while (it.hasNext()) {
                final JobStatus job = it.next();
                if (!job.hasTimingDelayConstraint()) {
                    continue;
                }
                if (evaluateTimingDelayConstraint(job, nowElapsedMillis)) {
                    if (canStopTrackingJobLocked(job)) {
                        it.remove();
                        invalidateEarliestDeadlineJobsLocked();
                    }
                    changedJobs.add(job);
                } else {
                    if (!wouldBeReadyWithConstraintLocked(job, JobStatus.CONSTRAINT_TIMING_DELAY)) {
                        if (DEBUG) {
                            Slog.i(TAG, "Skipping " + job + " because delay won't make it ready.");
                        }
                        continue;
                    }
                    // If this job still doesn't have its delay constraint satisfied,
                    // then see if it is the next upcoming delay time for the alarm.
                    final long jobDelayTime = job.getEarliestRunTime();
                    if (nextDelayTime > jobDelayTime) {
                        nextDelayTime = jobDelayTime;
                        nextDelayUid = job.getSourceUid();
                        nextDelayPackageName = job.getSourcePackageName();
                    }
                }
            }
            if (changedJobs.size() > 0) {
                mStateChangedListener.onControllerStateChanged(changedJobs);
            }
            setDelayExpiredAlarmLocked(nextDelayTime,
                    mService.deriveWorkSource(nextDelayUid));
        }
    }

    /** @return true if the job's delay constraint is satisfied */
    private boolean evaluateTimingDelayConstraint(JobStatus job, long nowElapsedMillis) {
        final long jobDelayTime = job.getEarliestRunTime();
        if (jobDelayTime <= nowElapsedMillis) {
            job.setTimingDelayConstraintSatisfied(nowElapsedMillis, true);
            return true;
        }
        return false;
    }

    private void maybeUpdateDelayAlarmLocked(long delayExpiredElapsed, WorkSource ws) {
        if (delayExpiredElapsed < mNextDelayExpiredElapsedMillis) {
            setDelayExpiredAlarmLocked(delayExpiredElapsed, ws);
        }
    }

    /**
     * Set an alarm with the {@link android.app.AlarmManager} for the next time at which a job's
     * delay will expire.
     * This alarm <b>will not</b> wake up the phone.
     */
    private void setDelayExpiredAlarmLocked(long alarmTimeElapsedMillis, WorkSource ws) {
        // To avoid spamming AlarmManager in the case where many delay times are a few milliseconds
        // apart, make sure the alarm is set no earlier than DELAY_COALESCE_TIME_MS since the last
        // time a delay alarm went off and that the alarm is not scheduled for the past.
        alarmTimeElapsedMillis = maybeAdjustAlarmTime(Math.max(alarmTimeElapsedMillis,
                mLastFiredDelayExpiredElapsedMillis + DELAY_COALESCE_TIME_MS));
        if (mNextDelayExpiredElapsedMillis == alarmTimeElapsedMillis) {
            return;
        }
        mNextDelayExpiredElapsedMillis = alarmTimeElapsedMillis;
        updateAlarmWithListenerLocked(DELAY_TAG, AlarmManager.ELAPSED_REALTIME,
                mNextDelayExpiredListener, mNextDelayExpiredElapsedMillis,
                AlarmManager.WINDOW_HEURISTIC, ws);
    }

    /**
     * Set an alarm with the {@link android.app.AlarmManager} for the next time at which a job's
     * deadline will expire.
     * This alarm <b>will</b> wake up the phone.
     */
    private void setDeadlineExpiredAlarmLocked(JobStatus job) {
        final long nowElapsedMillis = sElapsedRealtimeClock.millis();
        final long alarmTimeElapsedMillis = job == null ? Long.MAX_VALUE
                : Math.max(job.getLatestRunTimeElapsed(), nowElapsedMillis);
        final JobStatus previous = mNextDeadlineJob;
        mNextDeadlineJob = job;
        final boolean sameTime = mNextJobExpiredElapsedMillis == alarmTimeElapsedMillis;
        if (sameTime
                && (job == previous || (job != null && previous != null
                        && job.getSourceUid() == previous.getSourceUid()))) {
            return;
        }
        final long previousWindowEnd = mDeadlineAlarmWindowEnd;
        mNextJobExpiredElapsedMillis = alarmTimeElapsedMillis;
        mDeadlineAlarmStandardWindowEnd = job == null ? Long.MAX_VALUE
                : AlarmDeliveryWindow.maxTriggerTime(nowElapsedMillis, alarmTimeElapsedMillis, 0);
        mProjectedSkippedDeadlineDelivery = getProjectedSkippedDeadlineDeliveryLocked(
                nowElapsedMillis, alarmTimeElapsedMillis);
        final long windowEnd = getDeadlineAlarmWindowEndLocked(mProjectedSkippedDeadlineDelivery);
        mDeadlineAlarmWindowEnd = sameTime ? Math.min(previousWindowEnd, windowEnd) : windowEnd;
        updateDeadlineAlarmLocked();
    }

    private void updateDeadlineAlarmLocked() {
        final WorkSource ws = mNextDeadlineJob == null ? null
                : mService.deriveWorkSource(mNextDeadlineJob.getSourceUid());
        final long window = mDeadlineAlarmWindowEnd == Long.MAX_VALUE ? AlarmManager.WINDOW_HEURISTIC
                : mDeadlineAlarmWindowEnd - mNextJobExpiredElapsedMillis;
        updateAlarmWithListenerLocked(DEADLINE_TAG, AlarmManager.ELAPSED_REALTIME_WAKEUP,
                mDeadlineExpiredListener, mNextJobExpiredElapsedMillis, window, ws);
    }

    private void maybeUpdateDeadlineAlarmForSkippedPeriodicJobLocked(JobStatus job,
            long nowElapsedMillis) {
        if (mNextDeadlineJob == null || nowElapsedMillis >= mNextJobExpiredElapsedMillis) {
            return;
        }
        final long deadline = job.getLatestRunTimeElapsed();
        final long previousDelivery = mProjectedSkippedDeadlineDelivery;
        if (previousDelivery == NO_PROJECTED_DEADLINE_DELIVERY
                && !wouldBeReadyWithConstraintLocked(job, JobStatus.CONSTRAINT_DEADLINE)) {
            return;
        }
        final long windowEnd;
        if (deadline > previousDelivery) {
            mProjectedSkippedDeadlineDelivery = AlarmDeliveryWindow.maxTriggerTime(
                    Math.max(nowElapsedMillis, previousDelivery), deadline, /* interval= */ 0);
            windowEnd = getDeadlineAlarmWindowEndLocked(mProjectedSkippedDeadlineDelivery);
        } else {
            // An earlier insertion cannot extend the forecast. It can still contribute a
            // positive overlap with the alarm that is already armed.
            final long overlapEnd = AlarmDeliveryWindow.maxTriggerTime(nowElapsedMillis, deadline,
                    /* interval= */ 0);
            windowEnd = overlapEnd > mNextJobExpiredElapsedMillis ? overlapEnd : Long.MAX_VALUE;
        }
        if (windowEnd < Math.min(mDeadlineAlarmStandardWindowEnd, mDeadlineAlarmWindowEnd)) {
            mDeadlineAlarmWindowEnd = windowEnd;
            updateDeadlineAlarmLocked();
        }
    }

    private long getDeadlineAlarmWindowEndLocked(long projectedDelivery) {
        if (projectedDelivery == NO_PROJECTED_DEADLINE_DELIVERY) {
            return Long.MAX_VALUE;
        }
        final long alarmTime = mNextJobExpiredElapsedMillis;
        final long windowEnd = projectedDelivery >= alarmTime ? projectedDelivery
                : AlarmDeliveryWindow.maxTriggerTime(projectedDelivery, alarmTime, 0);
        return windowEnd > alarmTime && windowEnd < mDeadlineAlarmStandardWindowEnd
                ? windowEnd : Long.MAX_VALUE;
    }

    private long getProjectedSkippedDeadlineDeliveryLocked(long nowElapsedMillis,
            long alarmTime) {
        final JobStatus head = mTrackedJobs.peek();
        if (alarmTime == Long.MAX_VALUE || head == null || !head.getJob().isPeriodic()) {
            return NO_PROJECTED_DEADLINE_DELIVERY;
        }
        final long earlierDeadline = head.getLatestRunTimeElapsed();
        if (earlierDeadline <= nowElapsedMillis || earlierDeadline >= alarmTime
                || wouldBeReadyWithDeadlineLocked(head)
                || !wouldBeReadyWithConstraintLocked(head, JobStatus.CONSTRAINT_DEADLINE)) {
            return NO_PROJECTED_DEADLINE_DELIVERY;
        }
        final long firstDelivery = AlarmDeliveryWindow.maxTriggerTime(nowElapsedMillis,
                earlierDeadline, /* interval= */ 0);
        if (firstDelivery >= alarmTime) {
            return firstDelivery;
        }
        int count = 0;
        long latestDeadline = Long.MIN_VALUE;
        for (JobStatus job : mTrackedJobs) {
            final long deadline = job.getLatestRunTimeElapsed();
            if (deadline > firstDelivery && deadline < alarmTime && job.getJob().isPeriodic()) {
                count++;
                latestDeadline = Math.max(latestDeadline, deadline);
            }
        }

        // Skip sorting if even the latest possible skipped delivery leaves the same window.
        final long latestDelivery = count == 0 ? firstDelivery
                : AlarmDeliveryWindow.maxTriggerTime(nowElapsedMillis, latestDeadline,
                        /* interval= */ 0);
        if (latestDelivery < alarmTime && AlarmDeliveryWindow.maxTriggerTime(latestDelivery,
                alarmTime, /* interval= */ 0) == mDeadlineAlarmStandardWindowEnd) {
            return latestDelivery;
        }

        long projectedDelivery = firstDelivery;
        if (count != 0) {
            final long[] skippedDeadlines = new long[count];
            int index = 0;
            for (JobStatus job : mTrackedJobs) {
                final long deadline = job.getLatestRunTimeElapsed();
                if (deadline > firstDelivery && deadline < alarmTime && job.getJob().isPeriodic()) {
                    skippedDeadlines[index++] = deadline;
                }
            }
            Arrays.sort(skippedDeadlines);
            // Estimate the rearm time if the skipped alarms had delivered at their window ends.
            // This only uses timestamps and does not query eligibility for each earlier job.
            for (long deadline : skippedDeadlines) {
                if (projectedDelivery >= alarmTime) {
                    break;
                }
                if (deadline > projectedDelivery) {
                    projectedDelivery = AlarmDeliveryWindow.maxTriggerTime(projectedDelivery,
                            deadline, /* interval= */ 0);
                }
            }
        }
        return projectedDelivery;
    }

    private long maybeAdjustAlarmTime(long proposedAlarmTimeElapsedMillis) {
        return Math.max(proposedAlarmTimeElapsedMillis, sElapsedRealtimeClock.millis());
    }

    private void updateAlarmWithListenerLocked(String tag, @AlarmManager.AlarmType int alarmType,
            OnAlarmListener listener, long alarmTimeElapsed, long window, WorkSource ws) {
        ensureAlarmServiceLocked();
        if (alarmTimeElapsed == Long.MAX_VALUE) {
            mAlarmService.cancel(listener);
        } else {
            if (DEBUG) {
                Slog.d(TAG, "Setting " + tag + " for: " + alarmTimeElapsed);
            }
            mAlarmService.set(alarmType, alarmTimeElapsed, window, 0, tag, listener,
                    AppSchedulingModuleThread.getHandler(), ws);
        }
    }

    // Job/delay expiration alarm handling

    private final OnAlarmListener mDeadlineExpiredListener = new OnAlarmListener() {
        @Override
        public void onAlarm() {
            if (DEBUG) {
                Slog.d(TAG, "Deadline-expired alarm fired");
            }

            synchronized (mLock) {
                mNextJobExpiredElapsedMillis = Long.MAX_VALUE;
                mNextDeadlineJob = null;
                checkExpiredDeadlinesAndResetAlarm(/* alarmFired= */ true);
            }
        }
    };

    private final OnAlarmListener mNextDelayExpiredListener = new OnAlarmListener() {
        @Override
        public void onAlarm() {
            if (DEBUG) {
                Slog.d(TAG, "Delay-expired alarm fired");
            }

            synchronized (mLock) {
                mLastFiredDelayExpiredElapsedMillis = sElapsedRealtimeClock.millis();
                mNextDelayExpiredElapsedMillis = Long.MAX_VALUE;
                checkExpiredDelaysAndResetAlarm();
            }
        }
    };

    @Override
    public void dumpControllerStateLocked(IndentingPrintWriter pw,
            Predicate<JobStatus> predicate) {
        final long nowElapsed = sElapsedRealtimeClock.millis();
        pw.println("Elapsed clock: " + nowElapsed);

        pw.print("Next delay alarm in ");
        TimeUtils.formatDuration(mNextDelayExpiredElapsedMillis, nowElapsed, pw);
        pw.println();
        pw.print("Last delay alarm fired @ ");
        TimeUtils.formatDuration(nowElapsed, mLastFiredDelayExpiredElapsedMillis, pw);
        pw.println();
        pw.print("Next deadline alarm in ");
        TimeUtils.formatDuration(mNextJobExpiredElapsedMillis, nowElapsed, pw);
        pw.println();
        pw.println();

        for (JobStatus ts : mTrackedJobs) {
            if (!predicate.test(ts)) {
                continue;
            }
            pw.print("#");
            ts.printUniqueId(pw);
            pw.print(" from ");
            UserHandle.formatUid(pw, ts.getSourceUid());
            pw.print(": Delay=");
            if (ts.hasTimingDelayConstraint()) {
                TimeUtils.formatDuration(ts.getEarliestRunTime(), nowElapsed, pw);
            } else {
                pw.print("N/A");
            }
            pw.print(", Deadline=");
            if (ts.hasDeadlineConstraint()) {
                TimeUtils.formatDuration(ts.getLatestRunTimeElapsed(), nowElapsed, pw);
            } else {
                pw.print("N/A");
            }
            pw.println();
        }
    }

    @Override
    public void dumpControllerStateLocked(ProtoOutputStream proto, long fieldId,
            Predicate<JobStatus> predicate) {
        final long token = proto.start(fieldId);
        final long mToken = proto.start(StateControllerProto.TIME);

        final long nowElapsed = sElapsedRealtimeClock.millis();
        proto.write(StateControllerProto.TimeController.NOW_ELAPSED_REALTIME, nowElapsed);
        proto.write(StateControllerProto.TimeController.TIME_UNTIL_NEXT_DELAY_ALARM_MS,
                mNextDelayExpiredElapsedMillis - nowElapsed);
        proto.write(StateControllerProto.TimeController.TIME_UNTIL_NEXT_DEADLINE_ALARM_MS,
                mNextJobExpiredElapsedMillis - nowElapsed);

        for (JobStatus ts : mTrackedJobs) {
            if (!predicate.test(ts)) {
                continue;
            }
            final long tsToken = proto.start(StateControllerProto.TimeController.TRACKED_JOBS);
            ts.writeToShortProto(proto, StateControllerProto.TimeController.TrackedJob.INFO);

            proto.write(StateControllerProto.TimeController.TrackedJob.HAS_TIMING_DELAY_CONSTRAINT,
                    ts.hasTimingDelayConstraint());
            proto.write(StateControllerProto.TimeController.TrackedJob.DELAY_TIME_REMAINING_MS,
                    ts.getEarliestRunTime() - nowElapsed);

            proto.write(StateControllerProto.TimeController.TrackedJob.HAS_DEADLINE_CONSTRAINT,
                    ts.hasDeadlineConstraint());
            proto.write(StateControllerProto.TimeController.TrackedJob.TIME_REMAINING_UNTIL_DEADLINE_MS,
                    ts.getLatestRunTimeElapsed() - nowElapsed);

            proto.end(tsToken);
        }

        proto.end(mToken);
        proto.end(token);
    }

    /** Returns whether this job owns a currently pending deadline alarm. */
    @GuardedBy("mLock")
    public boolean hasPendingDeadlineAlarmLocked(JobStatus job, long nowElapsed) {
        return job == mNextDeadlineJob
                && mNextJobExpiredElapsedMillis == job.getLatestRunTimeElapsed()
                && mNextJobExpiredElapsedMillis > nowElapsed
                && !job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE)
                && mTrackedJobs.contains(job);
    }
}
