/*
 * Copyright (C) 2018 The Android Open Source Project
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
 * limitations under the License.
 */

package com.android.server.job.controllers;

import static com.android.dx.mockito.inline.extended.ExtendedMockito.doReturn;
import static com.android.dx.mockito.inline.extended.ExtendedMockito.inOrder;
import static com.android.dx.mockito.inline.extended.ExtendedMockito.mock;
import static com.android.dx.mockito.inline.extended.ExtendedMockito.mockitoSession;
import static com.android.dx.mockito.inline.extended.ExtendedMockito.spyOn;
import static com.android.dx.mockito.inline.extended.ExtendedMockito.when;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import android.app.AlarmManager;
import android.app.job.JobInfo;
import android.content.ComponentName;
import android.content.Context;
import android.content.pm.PackageManagerInternal;
import android.os.Looper;
import android.os.SystemClock;

import androidx.test.runner.AndroidJUnit4;

import com.android.server.LocalServices;
import com.android.server.job.JobSchedulerInternal;
import com.android.server.job.JobSchedulerService;
import com.android.server.job.JobSchedulerService.Constants;

import libcore.junit.util.compat.CoreCompatChangeRule;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InOrder;
import org.mockito.Mock;
import org.mockito.MockitoSession;
import org.mockito.quality.Strictness;

import java.time.Clock;
import java.time.Duration;
import java.time.ZoneOffset;

@RunWith(AndroidJUnit4.class)
public class TimeControllerTest {
    private static final long SECOND_IN_MILLIS = 1000L;
    private static final long MINUTE_IN_MILLIS = 60 * SECOND_IN_MILLIS;
    private static final long HOUR_IN_MILLIS = 60 * MINUTE_IN_MILLIS;
    private static final String TAG_DEADLINE = "*job.deadline*";
    private static final String TAG_DELAY = "*job.delay*";
    private static final String SOURCE_PACKAGE = "com.android.frameworks.mockingservicestests";
    private static final int SOURCE_USER_ID = 0;

    private TimeController mTimeController;

    private MockitoSession mMockingSession;
    @Mock
    private AlarmManager mAlarmManager;
    @Mock
    private Context mContext;
    @Mock
    private JobSchedulerService mJobSchedulerService;

    @Before
    public void setUp() {
        mMockingSession = mockitoSession()
                .initMocks(this)
                .strictness(Strictness.LENIENT)
                .mockStatic(LocalServices.class)
                .startMocking();

        // Called in StateController constructor.
        when(mJobSchedulerService.getTestableContext()).thenReturn(mContext);
        when(mJobSchedulerService.getLock()).thenReturn(mJobSchedulerService);
        when(mJobSchedulerService.getConstants()).thenReturn(mock(Constants.class));
        // Called in TimeController constructor.
        when(mContext.getMainLooper()).thenReturn(Looper.getMainLooper());
        when(mContext.getSystemService(Context.ALARM_SERVICE)).thenReturn(mAlarmManager);
        // Used in JobStatus.
        doReturn(mock(PackageManagerInternal.class))
                .when(() -> LocalServices.getService(PackageManagerInternal.class));
        doReturn(mock(JobSchedulerInternal.class))
                .when(() -> LocalServices.getService(JobSchedulerInternal.class));

        // Freeze the clocks at this moment in time
        JobSchedulerService.sSystemClock =
                Clock.fixed(Clock.systemUTC().instant(), ZoneOffset.UTC);
        JobSchedulerService.sUptimeMillisClock =
                Clock.fixed(SystemClock.uptimeClock().instant(), ZoneOffset.UTC);
        JobSchedulerService.sElapsedRealtimeClock =
                Clock.fixed(SystemClock.elapsedRealtimeClock().instant(), ZoneOffset.UTC);

        // Initialize real objects.
        mTimeController = new TimeController(mJobSchedulerService);
        spyOn(mTimeController);
    }

    @After
    public void tearDown() {
        if (mMockingSession != null) {
            mMockingSession.finishMocking();
        }
    }

    private Clock getAdvancedClock(Clock clock, long incrementMs) {
        return Clock.offset(clock, Duration.ofMillis(incrementMs));
    }

    private void advanceElapsedClock(long incrementMs) {
        JobSchedulerService.sElapsedRealtimeClock = getAdvancedClock(
                JobSchedulerService.sElapsedRealtimeClock, incrementMs);
    }

    private static JobInfo.Builder createJob() {
        return new JobInfo.Builder(101, new ComponentName("foo", "bar"));
    }

    private JobStatus createJobStatus(String testTag, JobInfo.Builder job) {
        JobInfo jobInfo = job.build();
        return JobStatus.createFromJobInfo(
                jobInfo, 1000, SOURCE_PACKAGE, SOURCE_USER_ID, "TCTest", testTag);
    }

    private void makeOtherwiseReady(JobStatus job, long now) {
        job.serviceProcessName = "foo";
        job.setQuotaConstraintSatisfied(now, true);
        job.setDeviceNotDozingConstraintSatisfied(now, true, false);
        job.setBackgroundNotRestrictedConstraintSatisfied(now, true, false);
        job.setFlexibilityConstraintSatisfied(now, true);
        when(mJobSchedulerService.areComponentsInPlaceLocked(job)).thenReturn(true);
    }

    @Test
    public void testPeriodicDeadlineArmedWhenChargingStarts() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus job = createJobStatus("periodic", createJob().setPeriodic(HOUR_IN_MILLIS,
                5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
        makeOtherwiseReady(job, now);

        mTimeController.maybeStartTrackingJobLocked(job, null);
        verify(mAlarmManager, never()).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());

        advanceElapsedClock(55 * MINUTE_IN_MILLIS);
        mTimeController.checkExpiredDelaysAndResetAlarm();
        assertTrue(job.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        job.setChargingConstraintSatisfied(now + 55 * MINUTE_IN_MILLIS, true);
        mTimeController.evaluateReadyPeriodicJobDeadlineLocked(job);
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(job.getLatestRunTimeElapsed()), anyLong(), anyLong(),
                eq(TAG_DEADLINE), any(), any(), any());

        advanceElapsedClock(5 * MINUTE_IN_MILLIS);
        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        verify(mJobSchedulerService).onRunJobNow(job);
    }

    @Test
    public void testReadyBatchedPeriodicJobRecordsPastDeadlineWithoutRush() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus job = createJobStatus("periodic", createJob().setPeriodic(HOUR_IN_MILLIS,
                5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
        makeOtherwiseReady(job, now);
        mTimeController.maybeStartTrackingJobLocked(job, null);
        advanceElapsedClock(HOUR_IN_MILLIS);
        mTimeController.checkExpiredDelaysAndResetAlarm();
        job.setChargingConstraintSatisfied(now + HOUR_IN_MILLIS, true);

        mTimeController.evaluateReadyPeriodicJobDeadlineLocked(job);
        assertTrue(job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        verify(mJobSchedulerService, never()).onRunJobNow(job);
    }

    @Test
    public void testEvaluatePastSkippedPeriodicDeadlineWithoutRush() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus job = createJobStatus("periodic", createJob().setPeriodic(HOUR_IN_MILLIS,
                5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
        makeOtherwiseReady(job, now);
        mTimeController.maybeStartTrackingJobLocked(job, null);
        advanceElapsedClock(HOUR_IN_MILLIS);
        job.setChargingConstraintSatisfied(now + HOUR_IN_MILLIS, true);
        assertFalse(job.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));

        mTimeController.evaluateStateLocked(job);
        assertTrue(job.isReady());
        assertTrue(job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        verify(mJobSchedulerService, never()).onRunJobNow(job);
    }

    @Test
    public void testReevaluatePastSkippedPeriodicDeadlineNotifiesBatchingPolicy() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus job = createJobStatus("periodic", createJob().setPeriodic(HOUR_IN_MILLIS,
                5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
        makeOtherwiseReady(job, now);
        mTimeController.maybeStartTrackingJobLocked(job, null);
        advanceElapsedClock(HOUR_IN_MILLIS);
        job.setChargingConstraintSatisfied(now + HOUR_IN_MILLIS, true);

        mTimeController.reevaluateStateLocked(job.getSourceUid());
        assertTrue(job.isReady());
        verify(mJobSchedulerService).onControllerStateChanged(
                argThat(jobs -> jobs != null && jobs.contains(job)));
        verify(mJobSchedulerService, never()).onRunJobNow(job);
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testReadyBatchedPeriodicJobCanUseAlreadyDueAlarm() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus oneOff = createJobStatus("one-off",
                createJob().setOverrideDeadline(55 * MINUTE_IN_MILLIS));
        makeOtherwiseReady(oneOff, now);
        final JobStatus periodic = createJobStatus("periodic",
                createJob().setPeriodic(HOUR_IN_MILLIS, 5 * MINUTE_IN_MILLIS)
                        .setRequiresCharging(true));
        makeOtherwiseReady(periodic, now);
        mTimeController.maybeStartTrackingJobLocked(oneOff, null);
        mTimeController.maybeStartTrackingJobLocked(periodic, null);

        advanceElapsedClock(HOUR_IN_MILLIS);
        mTimeController.checkExpiredDelaysAndResetAlarm();
        periodic.setChargingConstraintSatisfied(now + HOUR_IN_MILLIS, true);
        mTimeController.evaluateReadyPeriodicJobDeadlineLocked(periodic);
        assertFalse(periodic.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(periodic.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        verify(mJobSchedulerService).onRunJobNow(periodic);
        verify(mJobSchedulerService).onRunJobNow(oneOff);
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testDeadlineWindowOverlapWhenBlockedPeriodicJobIsTrackedFirst() {
        verifyDeadlineWindowOverlap(/* periodicFirst= */ true);
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testDeadlineWindowOverlapWhenOneOffJobIsTrackedFirst() {
        verifyDeadlineWindowOverlap(/* periodicFirst= */ false);
    }

    private void verifyDeadlineWindowOverlap(boolean periodicFirst) {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus oneOff = createJobStatus("one-off",
                createJob().setOverrideDeadline(75 * MINUTE_IN_MILLIS));
        makeOtherwiseReady(oneOff, now);
        final JobStatus periodic = createJobStatus("periodic",
                createJob().setPeriodic(HOUR_IN_MILLIS, 5 * MINUTE_IN_MILLIS)
                        .setRequiresCharging(true));
        makeOtherwiseReady(periodic, now);

        mTimeController.maybeStartTrackingJobLocked(periodicFirst ? periodic : oneOff, null);
        mTimeController.maybeStartTrackingJobLocked(periodicFirst ? oneOff : periodic, null);
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(now + 75 * MINUTE_IN_MILLIS), eq(30 * MINUTE_IN_MILLIS), anyLong(),
                eq(TAG_DEADLINE), any(), any(), any());
        verify(mAlarmManager, never()).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DEADLINE),
                any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testDeadlineWindowAfterMultipleSkippedPeriodicDeadlines() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        for (long period : new long[]{HOUR_IN_MILLIS, 2 * HOUR_IN_MILLIS}) {
            final JobStatus periodic = createJobStatus("periodic",
                    createJob().setPeriodic(period, 5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
            makeOtherwiseReady(periodic, now);
            mTimeController.maybeStartTrackingJobLocked(periodic, null);
        }
        final JobStatus oneOff = createJobStatus("one-off",
                createJob().setOverrideDeadline(3 * HOUR_IN_MILLIS));
        makeOtherwiseReady(oneOff, now);
        mTimeController.maybeStartTrackingJobLocked(oneOff, null);

        // The legacy window ends project to 105 and 131.25 minutes. The one-off window
        // from the latter projected delivery is 75% of 48.75 minutes.
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(now + 3 * HOUR_IN_MILLIS), eq(2_193_750L), anyLong(),
                eq(TAG_DEADLINE), any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testDeadlineWindowOnlyTightensWhenEarlierBlockedJobsAreAdded() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus oneOff = createJobStatus("one-off",
                createJob().setOverrideDeadline(4 * HOUR_IN_MILLIS));
        makeOtherwiseReady(oneOff, now);
        mTimeController.maybeStartTrackingJobLocked(oneOff, null);

        // The first forecast does not change the one-hour cap. The later deadline moves
        // the projection to 210 minutes. The out-of-order insertion leaves it intact.
        for (long period : new long[]{HOUR_IN_MILLIS, 165 * MINUTE_IN_MILLIS,
                30 * MINUTE_IN_MILLIS}) {
            final JobStatus periodic = createJobStatus("periodic",
                    createJob().setPeriodic(period, 5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
            makeOtherwiseReady(periodic, now);
            mTimeController.maybeStartTrackingJobLocked(periodic, null);
        }
        verify(mAlarmManager, times(2)).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                anyLong(), anyLong(), anyLong(), eq(TAG_DEADLINE), any(), any(), any());
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(now + 4 * HOUR_IN_MILLIS), eq(1_350_000L), anyLong(),
                eq(TAG_DEADLINE), any(), any(), any());
    }

    @Test
    public void testPeriodicDeadlineAlarmCanceledWhenChargingStops() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus job = createJobStatus("periodic", createJob().setPeriodic(HOUR_IN_MILLIS,
                5 * MINUTE_IN_MILLIS).setRequiresCharging(true));
        makeOtherwiseReady(job, now);
        job.setChargingConstraintSatisfied(now, true);
        mTimeController.maybeStartTrackingJobLocked(job, null);
        final ArgumentCaptor<AlarmManager.OnAlarmListener> listener =
                ArgumentCaptor.forClass(AlarmManager.OnAlarmListener.class);
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(job.getLatestRunTimeElapsed()), anyLong(), anyLong(), eq(TAG_DEADLINE),
                listener.capture(), any(), any());

        job.setChargingConstraintSatisfied(now, false);
        mTimeController.evaluateStateLocked(job);
        verify(mAlarmManager).cancel(listener.getValue());

        // The alarm callback can already have been enqueued when the alarm is canceled.
        advanceElapsedClock(HOUR_IN_MILLIS);
        listener.getValue().onAlarm();
        assertTrue(job.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertFalse(job.isReady());
        verify(mJobSchedulerService, never()).onRunJobNow(job);

        job.setChargingConstraintSatisfied(now + HOUR_IN_MILLIS, true);
        assertTrue(job.isReady());
    }

    @Test
    public void testPeriodicDeadlineSkippedWhileComponentsUnavailable() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus job = createJobStatus("periodic", createJob().setPeriodic(HOUR_IN_MILLIS,
                5 * MINUTE_IN_MILLIS));
        makeOtherwiseReady(job, now);
        when(mJobSchedulerService.areComponentsInPlaceLocked(job)).thenReturn(false);

        mTimeController.maybeStartTrackingJobLocked(job, null);
        verify(mAlarmManager, never()).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP), anyLong(),
                anyLong(), anyLong(), anyString(), any(), any(), any());

        when(mJobSchedulerService.areComponentsInPlaceLocked(job)).thenReturn(true);
        mTimeController.reevaluateStateLocked(job.getSourceUid());
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(job.getLatestRunTimeElapsed()), anyLong(), anyLong(), eq(TAG_DEADLINE),
                any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testDeadlineScanFindsEarliestEligibleJobAfterBlockedHeapHead() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();
        final JobStatus blocked = createJobStatus("blocked",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));
        final JobStatus alsoBlocked = createJobStatus("also blocked",
                createJob().setOverrideDeadline(7 * MINUTE_IN_MILLIS));
        final JobStatus later = createJobStatus("later",
                createJob().setOverrideDeadline(20 * MINUTE_IN_MILLIS));
        final JobStatus earlier = createJobStatus("earlier",
                createJob().setOverrideDeadline(10 * MINUTE_IN_MILLIS));

        doReturn(false).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());
        mTimeController.maybeStartTrackingJobLocked(blocked, null);
        mTimeController.maybeStartTrackingJobLocked(alsoBlocked, null);
        mTimeController.maybeStartTrackingJobLocked(later, null);
        mTimeController.maybeStartTrackingJobLocked(earlier, null);
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(later, JobStatus.CONSTRAINT_DEADLINE);
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(earlier, JobStatus.CONSTRAINT_DEADLINE);

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        verify(mAlarmManager).set(eq(AlarmManager.ELAPSED_REALTIME_WAKEUP),
                eq(now + 10 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DEADLINE),
                any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testMaybeStartTrackingJobLocked_AlreadySatisfied() {
        JobStatus delaySatisfied = createJobStatus(
                "testMaybeStartTrackingJobLocked_AlreadySatisfied",
                createJob().setMinimumLatency(1));
        JobStatus deadlineSatisfied = createJobStatus(
                "testMaybeStartTrackingJobLocked_AlreadySatisfied",
                createJob().setOverrideDeadline(1));

        advanceElapsedClock(5);

        mTimeController.maybeStartTrackingJobLocked(delaySatisfied, null);
        mTimeController.maybeStartTrackingJobLocked(deadlineSatisfied, null);
        verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testMaybeStartTrackingJobLocked_DelayInOrder_AllReady() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        runTestMaybeStartTrackingJobLocked_DelayInOrder();
    }

    private void runTestMaybeStartTrackingJobLocked_DelayInOrder() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testMaybeStartTrackingJobLocked_DelayInOrder",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testMaybeStartTrackingJobLocked_DelayInOrder",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testMaybeStartTrackingJobLocked_DelayInOrder",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testMaybeStartTrackingJobLocked_DelayInOrder_SomeNotReady() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testMaybeStartTrackingJobLocked_DelayInOrder",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testMaybeStartTrackingJobLocked_DelayInOrder",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testMaybeStartTrackingJobLocked_DelayInOrder",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testMaybeStartTrackingJobLocked_DelayReverseOrder_AllReady() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        runTestMaybeStartTrackingJobLocked_DelayReverseOrder();
    }

    private void runTestMaybeStartTrackingJobLocked_DelayReverseOrder() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testMaybeStartTrackingJobLocked_DelayReverseOrder",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testMaybeStartTrackingJobLocked_DelayReverseOrder",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testMaybeStartTrackingJobLocked_DelayReverseOrder",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY), any(),
                        any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 30 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());
    }

    @Test
    public void testMaybeStartTrackingJobLocked_DelayReverseOrder_SomeNotReady() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testMaybeStartTrackingJobLocked_DelayReverseOrder",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testMaybeStartTrackingJobLocked_DelayReverseOrder",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testMaybeStartTrackingJobLocked_DelayReverseOrder",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY), any(),
                        any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        // Middle alarm shouldn't be set since it won't be ready.
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), eq(TAG_DELAY), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());
    }

    @Test
    public void testMaybeStartTrackingJobLocked_DeadlineInOrder_AllReady() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        runTestMaybeStartTrackingJobLocked_DeadlineInOrder();
    }

    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    private void runTestMaybeStartTrackingJobLocked_DeadlineInOrder() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testMaybeStartTrackingJobLocked_DeadlineInOrder",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testMaybeStartTrackingJobLocked_DeadlineInOrder",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testMaybeStartTrackingJobLocked_DeadlineInOrder",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testMaybeStartTrackingJobLocked_DeadlineInOrder_SomeNotReady() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testMaybeStartTrackingJobLocked_DeadlineInOrder",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testMaybeStartTrackingJobLocked_DeadlineInOrder",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testMaybeStartTrackingJobLocked_DeadlineInOrder",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testMaybeStartTrackingJobLocked_DeadlineReverseOrder_AllReady() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        runTestMaybeStartTrackingJobLocked_DeadlineReverseOrder();
    }

    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    private void runTestMaybeStartTrackingJobLocked_DeadlineReverseOrder() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus(
                "testMaybeStartTrackingJobLocked_DeadlineReverseOrder",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus(
                "testMaybeStartTrackingJobLocked_DeadlineReverseOrder",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus(
                "testMaybeStartTrackingJobLocked_DeadlineReverseOrder",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DEADLINE),
                        any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 30 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testMaybeStartTrackingJobLocked_DeadlineReverseOrder_SomeNotReady() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus(
                "testMaybeStartTrackingJobLocked_DeadlineReverseOrder",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus(
                "testMaybeStartTrackingJobLocked_DeadlineReverseOrder",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus(
                "testMaybeStartTrackingJobLocked_DeadlineReverseOrder",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DEADLINE),
                        any(), any(), any());
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        // Middle alarm should be skipped since the job wouldn't be ready.
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), eq(TAG_DEADLINE), any(), any(),
                        any());
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
    }

    @Test
    public void testCheckExpiredDelaysAndResetAlarm_AllReady() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        runTestCheckExpiredDelaysAndResetAlarm();
    }

    private void runTestCheckExpiredDelaysAndResetAlarm() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testCheckExpiredDelaysAndResetAlarm",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testCheckExpiredDelaysAndResetAlarm",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testCheckExpiredDelaysAndResetAlarm",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());

        advanceElapsedClock(10 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDelaysAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertFalse(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertFalse(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 30 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());

        advanceElapsedClock(30 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDelaysAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertTrue(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertFalse(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY), any(),
                        any(), any());

        advanceElapsedClock(30 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDelaysAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertTrue(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertTrue(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testCheckExpiredDelaysAndResetAlarm_SomeNotReady() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testCheckExpiredDelaysAndResetAlarm",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testCheckExpiredDelaysAndResetAlarm",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testCheckExpiredDelaysAndResetAlarm",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());

        advanceElapsedClock(10 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDelaysAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertFalse(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertFalse(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        // Middle job wouldn't be ready, so its alarm should be skipped.
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY), any(),
                        any(), any());

        advanceElapsedClock(55 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDelaysAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertTrue(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        assertTrue(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_TIMING_DELAY));
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testCheckExpiredDeadlinesAndResetAlarm_AllReady() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        runTestCheckExpiredDeadlinesAndResetAlarm();
    }

    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    private void runTestCheckExpiredDeadlinesAndResetAlarm() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testCheckExpiredDeadlinesAndResetAlarm",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testCheckExpiredDeadlinesAndResetAlarm",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testCheckExpiredDeadlinesAndResetAlarm",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());

        advanceElapsedClock(10 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertFalse(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertFalse(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 30 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());

        advanceElapsedClock(30 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertTrue(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertFalse(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DEADLINE),
                        any(), any(), any());

        advanceElapsedClock(30 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertTrue(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertTrue(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testCheckExpiredDeadlinesAndResetAlarm_SomeNotReady() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testCheckExpiredDeadlinesAndResetAlarm",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testCheckExpiredDeadlinesAndResetAlarm",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testCheckExpiredDeadlinesAndResetAlarm",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());

        advanceElapsedClock(10 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertFalse(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertFalse(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        // Middle job wouldn't be ready, so its alarm should be skipped.
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DEADLINE),
                        any(), any(), any());

        advanceElapsedClock(55 * MINUTE_IN_MILLIS);

        mTimeController.checkExpiredDeadlinesAndResetAlarm();
        assertTrue(jobEarliest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertTrue(jobMiddle.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        assertTrue(jobLatest.isConstraintSatisfied(JobStatus.CONSTRAINT_DEADLINE));
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());
    }

    @Test
    public void testDelayAlarmSchedulingCoalescedIntervals() {
        doReturn(true).when(mTimeController).wouldBeReadyWithConstraintLocked(any(), anyInt());

        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testDelayAlarmSchedulingCoalescedIntervals",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testDelayAlarmSchedulingCoalescedIntervals",
                createJob().setMinimumLatency(TimeController.DELAY_COALESCE_TIME_MS / 2));
        JobStatus jobEarliest = createJobStatus("testDelayAlarmSchedulingCoalescedIntervals",
                createJob().setMinimumLatency(TimeController.DELAY_COALESCE_TIME_MS / 10));

        ArgumentCaptor<AlarmManager.OnAlarmListener> listenerCaptor =
                ArgumentCaptor.forClass(AlarmManager.OnAlarmListener.class);
        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + TimeController.DELAY_COALESCE_TIME_MS / 10), anyLong(),
                        anyLong(), eq(TAG_DELAY),
                        listenerCaptor.capture(), any(), any());
        final AlarmManager.OnAlarmListener delayListener = listenerCaptor.getValue();

        advanceElapsedClock(TimeController.DELAY_COALESCE_TIME_MS / 10);
        delayListener.onAlarm();
        // The next delay alarm time should be TimeController.DELAY_COALESCE_TIME_MS after the last
        // time the delay alarm fired.
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + TimeController.DELAY_COALESCE_TIME_MS / 10
                                + TimeController.DELAY_COALESCE_TIME_MS), anyLong(),
                        anyLong(), eq(TAG_DELAY), any(), any(), any());

        advanceElapsedClock(TimeController.DELAY_COALESCE_TIME_MS);
        delayListener.onAlarm();
        // The last job is significantly after the coalesce time, so the 3rd scheduling shouldn't be
        // affected by the first two jobs' alarms.
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + HOUR_IN_MILLIS), anyLong(),
                        anyLong(), eq(TAG_DELAY), any(), any(), any());
    }

    @Test
    public void testEvaluateStateLocked_Delay() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testEvaluateStateLocked_Delay",
                createJob().setMinimumLatency(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testEvaluateStateLocked_Delay",
                createJob().setMinimumLatency(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testEvaluateStateLocked_Delay",
                createJob().setMinimumLatency(5 * MINUTE_IN_MILLIS));

        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 30 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());

        // Test evaluating something after the current deadline.
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        mTimeController.evaluateStateLocked(jobLatest);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());

        // Test evaluating something before the current deadline.
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());
        mTimeController.evaluateStateLocked(jobEarliest);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), eq(TAG_DELAY), any(), any(), any());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());
        mTimeController.evaluateStateLocked(jobEarliest);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(), eq(TAG_DELAY),
                        any(), any(), any());
        // Job goes back to not being ready. Middle is still true, but we don't check and actively
        // defer alarm.
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());
        mTimeController.evaluateStateLocked(jobEarliest);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(),
                        eq(TAG_DELAY), any(), any(), any());
        // Turn middle off. Latest is true, but we don't check and actively defer alarm.
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        mTimeController.evaluateStateLocked(jobMiddle);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(),
                        eq(TAG_DELAY), any(), any(), any());
    }

    @Test
    @CoreCompatChangeRule.DisableCompatChanges({JobInfo.ENFORCE_MINIMUM_TIME_WINDOWS})
    public void testEvaluateStateLocked_Deadline() {
        final long now = JobSchedulerService.sElapsedRealtimeClock.millis();

        JobStatus jobLatest = createJobStatus("testEvaluateStateLocked_Deadline",
                createJob().setOverrideDeadline(HOUR_IN_MILLIS));
        JobStatus jobMiddle = createJobStatus("testEvaluateStateLocked_Deadline",
                createJob().setOverrideDeadline(30 * MINUTE_IN_MILLIS));
        JobStatus jobEarliest = createJobStatus("testEvaluateStateLocked_Deadline",
                createJob().setOverrideDeadline(5 * MINUTE_IN_MILLIS));

        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());

        InOrder inOrder = inOrder(mAlarmManager);

        mTimeController.maybeStartTrackingJobLocked(jobLatest, null);
        mTimeController.maybeStartTrackingJobLocked(jobMiddle, null);
        mTimeController.maybeStartTrackingJobLocked(jobEarliest, null);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 30 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());

        // Test evaluating something after the current deadline.
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobLatest), anyInt());
        mTimeController.evaluateStateLocked(jobLatest);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(), anyString(), any(), any(), any());

        // Test evaluating something before the current deadline.
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());
        mTimeController.evaluateStateLocked(jobEarliest);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
        doReturn(true).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());
        mTimeController.evaluateStateLocked(jobEarliest);
        inOrder.verify(mAlarmManager, times(1))
                .set(anyInt(), eq(now + 5 * MINUTE_IN_MILLIS), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
        // Job goes back to not being ready. Middle is still true, but we don't check and actively
        // defer alarm.
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobEarliest), anyInt());
        mTimeController.evaluateStateLocked(jobEarliest);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
        // Turn middle off. Latest is true, but we don't check and actively defer alarm.
        doReturn(false).when(mTimeController)
                .wouldBeReadyWithConstraintLocked(eq(jobMiddle), anyInt());
        mTimeController.evaluateStateLocked(jobMiddle);
        inOrder.verify(mAlarmManager, never())
                .set(anyInt(), anyLong(), anyLong(), anyLong(),
                        eq(TAG_DEADLINE), any(), any(), any());
    }
}
