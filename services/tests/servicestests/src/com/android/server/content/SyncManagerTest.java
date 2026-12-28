/*
 * Copyright (C) 2017 The Android Open Source Project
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

package com.android.server.content;

import static android.content.pm.UserProperties.INHERIT_DEVICE_POLICY_FROM_PARENT;
import static android.content.pm.UserProperties.SHOW_IN_LAUNCHER_WITH_PARENT;
import static android.content.pm.UserProperties.SHOW_IN_SETTINGS_WITH_PARENT;

import static com.google.common.truth.Truth.assertThat;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doNothing;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import android.accounts.Account;
import android.accounts.AccountAndUser;
import android.accounts.AccountManagerInternal;
import android.app.NotificationManager;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.ContentResolver;
import android.content.Context;
import android.content.ISyncAdapter;
import android.content.SyncInfo;
import android.content.pm.UserInfo;
import android.content.pm.UserProperties;
import android.net.ConnectivityManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.os.UserManager;
import android.provider.ContactsContract;

import androidx.test.core.app.ApplicationProvider;
import androidx.test.filters.SmallTest;

import com.android.server.LocalServices;
import com.android.server.job.JobSchedulerInternal;

import junit.framework.TestCase;

import org.jetbrains.annotations.NotNull;
import org.junit.After;
import org.junit.Before;
import org.mockito.Mock;
import org.mockito.MockitoAnnotations;

import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Tests for SyncManager.
 *
 * bit FrameworksServicesTests:com.android.server.content.SyncManagerTest
 */
@SmallTest
public class SyncManagerTest extends TestCase {

    final String KEY_1 = "key_1";
    final String KEY_2 = "key_2";

    private SyncManager mSyncManager;
    private Context mContext;

    @Mock
    private UserManager mUserManager;
    @Mock
    private AccountManagerInternal mAccountManagerInternal;
    @Mock
    private JobScheduler mJobScheduler;
    @Mock
    private JobSchedulerInternal mJobSchedulerInternal;

    /**
     * Test subclass of {@link SyncManager} that injects mocked services.
     * <p>
     * Must be {@code public static} so that Mockito/Dexmaker can subclass it when creating a spy.
     * Static mock references are populated in {@link #prepareMocks(Context,
     * AccountManagerInternal, JobScheduler)} before calling {@code super()} because
     * {@link SyncManager}'s constructor calls {@link #getAccountManagerInternal()} during base
     * class initialization.
     */
    public static class SyncManagerWithMockedServices extends SyncManager {
        private static AccountManagerInternal sAccountManagerInternal;
        private static JobScheduler sJobScheduler;

        private static void resetMocks() {
            sAccountManagerInternal = null;
            sJobScheduler = null;
        }

        @Override
        protected AccountManagerInternal getAccountManagerInternal() {
            return sAccountManagerInternal;
        }

        @Override
        JobScheduler getJobScheduler() {
            return sJobScheduler;
        }

        private static Context prepareMocks(Context context,
                AccountManagerInternal accountManagerInternal, JobScheduler jobScheduler) {
            sAccountManagerInternal = accountManagerInternal;
            sJobScheduler = jobScheduler;
            return context;
        }

        public SyncManagerWithMockedServices(Context context, boolean factoryTest,
                AccountManagerInternal accountManagerInternal, JobScheduler jobScheduler) {
            super(prepareMocks(context, accountManagerInternal, jobScheduler), factoryTest);
        }
    }

    @Before
    public void setUp() throws Exception {
        super.setUp();
        MockitoAnnotations.initMocks(this);
        LocalServices.removeServiceForTest(JobSchedulerInternal.class);
        LocalServices.addService(JobSchedulerInternal.class, mJobSchedulerInternal);
        when(mJobSchedulerInternal.getSystemScheduledOwnJobs(any()))
                .thenReturn(Collections.emptyList());
        when(mJobSchedulerInternal.getPersistStats())
                .thenReturn(new JobSchedulerInternal.JobStorePersistStats());
        mContext = spy(ApplicationProvider.getApplicationContext());
        // Drive the reconnect fixture explicitly instead of receiving the sticky broadcast.
        doReturn(null).when(mContext).registerReceiver(any(),
                argThat(filter -> filter.hasAction(ConnectivityManager.CONNECTIVITY_ACTION)),
                any(), any(Handler.class));
        when(mContext.getSystemService(Context.USER_SERVICE)).thenReturn(mUserManager);
        doNothing().when(mAccountManagerInternal).addOnAppPermissionChangeListener(any());
        mSyncManager = spy(new SyncManagerWithMockedServices(mContext, true,
                mAccountManagerInternal, mJobScheduler));
    }

    @After
    public void tearDown() throws Exception {
        SyncManagerWithMockedServices.resetMocks();
        LocalServices.removeServiceForTest(JobSchedulerInternal.class);
        super.tearDown();
    }

    public void testSyncExtrasEquals_WithNull() throws Exception {
        Bundle b1 = new Bundle();
        Bundle b2 = new Bundle();

        b1.putString(KEY_1, null);
        b2.putString(KEY_1, null);

        assertTrue("Null extra not properly compared between bundles.",
                SyncManager.syncExtrasEquals(b1, b2, false /* don't care about system extras */));
    }

    public void testSyncExtrasEqualsBigger_WithNull() throws Exception {
        Bundle b1 = new Bundle();
        Bundle b2 = new Bundle();

        b1.putString(KEY_1, null);
        b2.putString(KEY_1, null);

        b1.putString(KEY_2, "bla");
        b2.putString(KEY_2, "bla");

        assertTrue("Extras not properly compared between bundles.",
                SyncManager.syncExtrasEquals(b1, b2, false /* don't care about system extras */));
    }

    public void testSyncExtrasEqualsFails_WithNull() throws Exception {
        Bundle b1 = new Bundle();
        b1.putBoolean(ContentResolver.SYNC_EXTRAS_MANUAL, true);
        b1.putBoolean(ContentResolver.SYNC_EXTRAS_EXPEDITED, true);

        Bundle b2 = new Bundle();
        b2.putBoolean(ContentResolver.SYNC_EXTRAS_MANUAL, true);
        b2.putBoolean(ContentResolver.SYNC_EXTRAS_EXPEDITED, true);
        b2.putString(null, "Hello NPE!");
        b2.putString("a", "b");
        b2.putString("c", "d");
        b2.putString("e", "f");

        assertFalse("Extras not properly compared between bundles.",
                SyncManager.syncExtrasEquals(b1, b2, false /* don't care about system extras */));
    }

    public void testSyncExtrasEqualsFails_differentValues() throws Exception {
        Bundle b1 = new Bundle();
        Bundle b2 = new Bundle();

        b1.putString(KEY_1, null);
        b2.putString(KEY_1, null);

        b1.putString(KEY_2, "bla");
        b2.putString(KEY_2, "ble");  // different key

        assertFalse("Extras considered equal when they are different.",
                SyncManager.syncExtrasEquals(b1, b2, false /* don't care about system extras */));
    }

    public void testSyncExtrasEqualsFails_differentNulls() throws Exception {
        Bundle b1 = new Bundle();
        Bundle b2 = new Bundle();

        b1.putString(KEY_1, null);
        b2.putString(KEY_1, "bla");  // different key

        b1.putString(KEY_2, "ble");
        b2.putString(KEY_2, "ble");

        assertFalse("Extras considered equal when they are different.",
                SyncManager.syncExtrasEquals(b1, b2, false /* don't care about system extras */));
    }

    public void testFormatDurationHMS() {
        checkFormatDurationHMS("0s", 0, 0, 0, 0);
        checkFormatDurationHMS("1s", 0, 0, 0, 1);
        checkFormatDurationHMS("9s", 0, 0, 0, 9);
        checkFormatDurationHMS("10s", 0, 0, 0, 10);
        checkFormatDurationHMS("59s", 0, 0, 0, 59);
        checkFormatDurationHMS("1m00s", 0, 0, 1, 0);
        checkFormatDurationHMS("1m01s", 0, 0, 1, 1);
        checkFormatDurationHMS("1m09s", 0, 0, 1, 9);
        checkFormatDurationHMS("1m10s", 0, 0, 1, 10);
        checkFormatDurationHMS("1m59s", 0, 0, 1, 59);
        checkFormatDurationHMS("1h00m00s", 0, 1, 0, 0);
        checkFormatDurationHMS("1h00m01s", 0, 1, 0, 1);
        checkFormatDurationHMS("1h01m01s", 0, 1, 1, 1);
        checkFormatDurationHMS("1h09m10s", 0, 1, 9, 10);
        checkFormatDurationHMS("1h10m59s", 0, 1, 10, 59);
        checkFormatDurationHMS("1h59m00s", 0, 1, 59, 0);

        checkFormatDurationHMS("1d00h00m00s", 1, 0, 0, 0);
        checkFormatDurationHMS("1d00h00m00s", 1, 0, 0, 0);
        checkFormatDurationHMS("1d01h00m00s", 1, 1, 0, 0);
        checkFormatDurationHMS("1d09h00m00s", 1, 9, 0, 0);
        checkFormatDurationHMS("1d10h00m00s", 1, 10, 0, 0);
        checkFormatDurationHMS("1d23h00m00s", 1, 23, 0, 0);
        checkFormatDurationHMS("123d01h00m00s", 123, 1, 0, 0);

        final StringBuilder sb = new StringBuilder();
        assertEquals("-1m01s", SyncManager.formatDurationHMS(sb, -61000L).toString());
    }

    private void checkFormatDurationHMS(String expected,
            int d, int h, int m, int s) {
        final long time = (d * 24 * 3600) + (h * 3600) + (m * 60) + s;

        final StringBuilder sb = new StringBuilder();
        assertEquals(expected, SyncManager.formatDurationHMS(sb, time * 1000).toString());
    }

    private UserInfo createUserInfo(String name, int id, int groupId, int flags) {
        final UserInfo ui = new UserInfo(id, name, flags | UserInfo.FLAG_INITIALIZED);
        ui.profileGroupId = groupId;
        return ui;
    }

    @NotNull
    private UserProperties getCloneUserProperties() {
        return new UserProperties.Builder()
                .setStartWithParent(true)
                .setShowInLauncher(SHOW_IN_LAUNCHER_WITH_PARENT)
                .setShowInSettings(SHOW_IN_SETTINGS_WITH_PARENT)
                .setUseParentsContacts(true)
                .setInheritDevicePolicy(INHERIT_DEVICE_POLICY_FROM_PARENT)
                .build();
    }

    private void mockUserProperties(UserInfo primaryUserInfo, UserInfo cloneUserInfo) {
        UserProperties cloneUserProperties = getCloneUserProperties();
        when(mUserManager.getUserProperties(cloneUserInfo.getUserHandle()))
                .thenReturn(cloneUserProperties);
        // Set default user properties for primary user
        when(mUserManager.getUserProperties(primaryUserInfo.getUserHandle()))
                .thenReturn(new UserProperties.Builder().build());
    }

    public void testShouldDisableSync() {
        doReturn(true).when(mSyncManager).isContactSharingAllowedForCloneProfile();
        UserInfo primaryUserInfo = createUserInfo("primary", 0 /* id */, 0 /* groupId */,
                UserInfo.FLAG_PRIMARY | UserInfo.FLAG_ADMIN);
        UserInfo cloneUserInfo = createUserInfo("clone", 10 /* id */, 0 /* groupId */,
                UserInfo.FLAG_PROFILE);

        mockUserProperties(primaryUserInfo, cloneUserInfo);

        // Clone user accounts must have contact syncs disabled
        assertThat(mSyncManager.shouldDisableSyncForUser(cloneUserInfo,
                ContactsContract.AUTHORITY)).isTrue();
        assertThat(mSyncManager.shouldDisableSyncForUser(primaryUserInfo,
                ContactsContract.AUTHORITY)).isFalse();
    }

    public void testScheduleSyncOperationH_HandlesJobSchedulerIllegalStateException()
            throws Exception {
        when(mJobScheduler.scheduleAsPackage(any(), anyString(), anyInt(), anyString()))
                .thenThrow(new IllegalStateException("Schedule limit exceeded"));

        Account account = new Account("test", "test_type");
        SyncStorageEngine.EndPoint ep =
                new SyncStorageEngine.EndPoint(account, "provider", /* userId= */ 0);
        SyncOperation op = new SyncOperation(ep, /* owningUid= */ 1000, "pkg",
                /* reason= */ 0, /* source= */ 0, new Bundle(),
                /* allowParallelSyncs= */ false, /* isPeriodic= */ false,
                SyncOperation.NO_JOB_ID, /* periodMillis= */ 0L, /* flexMillis= */ 0L,
                ContentResolver.SYNC_EXEMPTION_NONE);

        // Verify that scheduleSyncOperationH catches IllegalStateException thrown by JobScheduler
        // without propagating it out to the caller.
        mSyncManager.scheduleSyncOperationH(op, /* minDelay= */ 0L);

        verify(mJobScheduler).scheduleAsPackage(any(), anyString(), anyInt(), anyString());
    }

    public void testReconnectRetainsConnectedSyncsAndRepostsOtherJobs() {
        final SyncOperation bound = makeReconnectOperation(101, "bound", false);
        // The host prefilter comparison also exercises these colliding IDs.
        final SyncOperation queued = makeReconnectOperation(165, "queued", false);
        final SyncOperation unbound = makeReconnectOperation(229, "unbound", false);
        final SyncOperation connecting = makeReconnectOperation(293, "connecting", false);
        final SyncOperation old = makeReconnectOperation(102, "replacement", false);
        final SyncOperation replacement = makeReconnectOperation(102, "replacement", false);
        replacement.expectedRuntime = old.expectedRuntime + 1;
        final SyncOperation periodic = makeReconnectOperation(103, "periodic", true);

        final JobScheduler defaultScheduler = mock(JobScheduler.class);
        doReturn(defaultScheduler).when(mContext).getSystemService(Context.JOB_SCHEDULER_SERVICE);
        when(defaultScheduler.forNamespace("SyncManager")).thenReturn(mJobScheduler);
        when(defaultScheduler.getAllPendingJobs()).thenReturn(Collections.emptyList());
        when(mJobScheduler.getAllPendingJobs()).thenReturn(List.of(
                makeReconnectJob(bound), makeReconnectJob(queued), makeReconnectJob(unbound),
                makeReconnectJob(replacement), makeReconnectJob(periodic),
                makeReconnectJob(connecting)));
        doNothing().when(mSyncManager).postScheduleSyncMessage(any(), anyLong());

        final List<SyncManager.ActiveSyncContext> contexts = new ArrayList<>();
        try {
            for (SyncOperation op : List.of(bound, unbound, connecting, old)) {
                final SyncManager.ActiveSyncContext context =
                        mSyncManager.new ActiveSyncContext(op, 0, op.owningUid);
                contexts.add(context);
                if (op == bound || op == old) {
                    context.mSyncAdapter = mock(ISyncAdapter.class);
                }
                if (op == connecting) {
                    // The service has connected and its handler message is queued.
                    context.mAdapterConnectionReceived = true;
                }
                mSyncManager.mActiveSyncContexts.add(context);
            }
            mSyncManager.clearAllBackoffs("network reconnect");
            verify(mJobScheduler, never()).cancel(bound.jobId);
            verify(mJobScheduler, never()).cancel(connecting.jobId);
            verify(mJobScheduler, never()).cancel(periodic.jobId);
            verify(mSyncManager, never()).postScheduleSyncMessage(
                    argThat(op -> op.jobId == bound.jobId || op.jobId == connecting.jobId
                            || op.jobId == periodic.jobId), anyLong());
            for (SyncOperation op : List.of(queued, unbound, replacement)) {
                verify(mJobScheduler).cancel(op.jobId);
                verify(mSyncManager).postScheduleSyncMessage(
                        argThat(repost -> repost.jobId == op.jobId
                                && repost.expectedRuntime == op.expectedRuntime), eq(0L));
            }
        } finally {
            for (SyncManager.ActiveSyncContext context : contexts) {
                mSyncManager.mActiveSyncContexts.remove(context);
                context.close();
            }
        }
    }

    private static SyncOperation makeReconnectOperation(int id, String authority, boolean periodic) {
        final SyncStorageEngine.EndPoint target = new SyncStorageEngine.EndPoint(
                new Account("test", "test_type"), authority, 0);
        final SyncOperation op = new SyncOperation(target, 1000, "pkg", 0, 0, new Bundle(),
                false /* allowParallelSyncs */, periodic, SyncOperation.NO_JOB_ID,
                86_400_000L /* periodMillis */, 3_600_000L /* flexMillis */,
                ContentResolver.SYNC_EXEMPTION_NONE);
        op.jobId = id;
        op.expectedRuntime = 30_000;
        return op;
    }

    private JobInfo makeReconnectJob(SyncOperation op) {
        final JobInfo.Builder builder = new JobInfo.Builder(op.jobId,
                new ComponentName(mContext, SyncJobService.class)).setExtras(op.toJobInfoExtras());
        if (op.isPeriodic) {
            builder.setPeriodic(op.periodMillis, op.flexMillis);
        } else {
            builder.setMinimumLatency(30_000L);
        }
        return builder.build();
    }

    public void testIneligibleExpeditedSyncDoesNotPreemptRunningPeriodicSync() throws Exception {
        final SyncOperation periodic = makeReconnectOperation(401, "mail", true);
        final Account otherAccount = new Account("disabled", periodic.target.account.type);
        final SyncStorageEngine.EndPoint otherTarget =
                new SyncStorageEngine.EndPoint(otherAccount, periodic.target.provider, 0);
        final Bundle extras = new Bundle();
        extras.putBoolean(ContentResolver.SYNC_EXTRAS_EXPEDITED, true);
        final SyncOperation expedited = new SyncOperation(otherTarget, periodic.owningUid,
                periodic.owningPackage, 0, SyncStorageEngine.SOURCE_OTHER, extras,
                false /* allowParallelSyncs */, false /* isPeriodic */, SyncOperation.NO_JOB_ID,
                0L /* periodMillis */, 0L /* flexMillis */, ContentResolver.SYNC_EXEMPTION_NONE);
        expedited.jobId = 402;

        assertFalse(mSyncManager.getSyncStorageEngine()
                .getSyncAutomatically(otherAccount, 0, periodic.target.provider));
        assertTrue(periodic.isConflict(expedited));
        assertTrue(expedited.getJobBias() > periodic.getJobBias());
        doReturn(SyncStorageEngine.AuthorityInfo.SYNCABLE).when(mSyncManager)
                .computeSyncable(otherAccount, 0, periodic.target.provider, true, true);
        mockPendingSyncJob(makeReconnectJob(periodic));

        final Field accounts = SyncManager.class.getDeclaredField("mRunningAccounts");
        accounts.setAccessible(true);
        final Object oldAccounts = accounts.get(mSyncManager);
        final Field notificationManager = SyncManager.class.getDeclaredField("mNotificationMgr");
        notificationManager.setAccessible(true);
        final Object oldNotificationManager = notificationManager.get(mSyncManager);
        final SyncManager.ActiveSyncContext running =
                mSyncManager.new ActiveSyncContext(periodic, -1, periodic.owningUid);
        final ISyncAdapter adapter = mock(ISyncAdapter.class);
        running.mSyncAdapter = adapter;
        running.mSyncInfo = new SyncInfo(0, periodic.target.account, periodic.target.provider,
                running.mStartTime);
        try {
            // Factory-test mode omits the notification service. Supply it so the regression
            // fails on an unexpected cancellation and retry if preemption runs.
            notificationManager.set(mSyncManager, mock(NotificationManager.class));
            accounts.set(mSyncManager, new AccountAndUser[]{
                    new AccountAndUser(periodic.target.account, 0),
                    new AccountAndUser(otherAccount, 0)
            });
            mSyncManager.mActiveSyncContexts.add(running);

            final SyncManager.SyncHandler handler =
                    mSyncManager.new SyncHandler(Looper.getMainLooper());
            handler.startSyncH(expedited);

            verify(adapter, never()).cancelSync(running);
            verify(mJobScheduler, never()).scheduleAsPackage(any(), anyString(), anyInt(),
                    anyString());
            assertThat(mSyncManager.mActiveSyncContexts).containsExactly(running);
        } finally {
            if (mSyncManager.mActiveSyncContexts.remove(running)) {
                running.close();
            }
            accounts.set(mSyncManager, oldAccounts);
            notificationManager.set(mSyncManager, oldNotificationManager);
        }
    }

    public void testDuplicateScanUsesSerializedFlagWhenJobInfoDisagrees() {
        final SyncOperation requested = makeReconnectOperation(301, "same-authority", false);
        final SyncOperation earlier = makeReconnectOperation(302, "same-authority", false);
        earlier.expectedRuntime = 0;
        final JobInfo misleadingPeriodic = new JobInfo.Builder(earlier.jobId,
                new ComponentName(mContext, SyncJobService.class))
                .setExtras(earlier.toJobInfoExtras())
                .setPeriodic(86_400_000L, 3_600_000L)
                .build();
        mockPendingSyncJob(misleadingPeriodic);

        mSyncManager.scheduleSyncOperationH(requested, 1);
        verify(mJobScheduler, never()).scheduleAsPackage(any(), anyString(), anyInt(), anyString());
        verify(mJobScheduler, never()).cancel(earlier.jobId);
    }

    public void testDuplicateScanRetainsExemptionFromReplacedOneShot() {
        final SyncOperation requested = makeReconnectOperation(303, "same-authority", false);
        final SyncOperation later = makeReconnectOperation(304, "same-authority", false);
        later.expectedRuntime = SystemClock.elapsedRealtime() + 60_000L;
        later.syncExemptionFlag = ContentResolver.SYNC_EXEMPTION_PROMOTE_BUCKET;
        mockPendingSyncJob(makeReconnectJob(later));
        when(mJobScheduler.scheduleAsPackage(any(), anyString(), anyInt(), anyString()))
                .thenReturn(JobScheduler.RESULT_SUCCESS);

        mSyncManager.scheduleSyncOperationH(requested, 0);
        verify(mJobScheduler).cancel(later.jobId);
        verify(mJobScheduler).scheduleAsPackage(any(), anyString(), anyInt(), anyString());
        assertEquals(ContentResolver.SYNC_EXEMPTION_PROMOTE_BUCKET, requested.syncExemptionFlag);
    }

    private void mockPendingSyncJob(JobInfo job) {
        final JobScheduler defaultScheduler = mock(JobScheduler.class);
        doReturn(defaultScheduler).when(mContext).getSystemService(Context.JOB_SCHEDULER_SERVICE);
        when(defaultScheduler.forNamespace("SyncManager")).thenReturn(mJobScheduler);
        when(defaultScheduler.getAllPendingJobs()).thenReturn(Collections.emptyList());
        when(mJobScheduler.getAllPendingJobs()).thenReturn(List.of(job));
    }

}
