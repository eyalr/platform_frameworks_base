package com.android.server.notification;

import android.annotation.Nullable;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.SystemClock;
import android.util.Pair;

import java.lang.reflect.Field;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

// The runner replaces markers with production declarations, then compiles this test shell.
public final class NmsCheck {
    private static final int FLAG_FOREGROUND_SERVICE = 1;
    private static final int FLAG_USER_INITIATED_JOB = 1 << 1;
    private static final int FLAG_LIFETIME_EXTENDED_BY_DIRECT_REPLY = 1 << 2;
    private static final int FLAG_COMPUTER_CONTROL = 1 << 3;
    private static final int FLAG_BUBBLE = 1 << 4;
    private static final int FLAG_SUPPRESS_NOTIFICATION = 1 << 5;
    private static final int REASON_TIMEOUT = 19;
    private static final int REASON_CLICK = 1;
    private static final int REASON_CANCEL = 2;
    private static final int REASON_CANCEL_ALL = 3;
    private static final int REASON_APP_CANCEL = 8;
    private static final int REASON_LISTENER_CANCEL = 10;
    private static final int REASON_SNOOZED = 18;
    private static final int REASON_BUNDLE_DISMISSED = 20;
    private static final boolean DBG = false;

    private final Object mNotificationLock = new Object();
    private final ArrayList<NotificationRecord> mNotificationList = new ArrayList<>();
    private final ArrayList<NotificationRecord> mEnqueuedNotifications = new ArrayList<>();
    private final Map<String, NotificationRecord> mNotificationsByKey = new HashMap<>();
    private final Worker mHandler = new Worker();
    private final GroupHelper mGroupHelper = new GroupHelper();
    private final SnoozeHelper mSnoozeHelper = new SnoozeHelper();
    private final UsageStats mUsageStats = new UsageStats();
    private final NotificationDelegate mNotificationDelegate = new NotificationDelegate();
    private final NotificationAttentionHelper mAttentionHelper = new NotificationAttentionHelper();
    private final ShortcutHelper mShortcutHelper = null;
    private final TestContext context = new TestContext();
    private long now = 100;
    private final TimeToLiveHelper mTtlHelper =
            new TimeToLiveHelper(new NotificationManagerPrivateImpl(), context, () -> now);

    private int canceled;
    private int refusals;
    private boolean removeMustHaveFlags;

    public static void main(String[] args) throws ReflectiveOperationException {
        for (boolean removeMustHave : new boolean[] {false, true}) {
            happyPath(removeMustHave);
            earlyDelivery(removeMustHave);
            replaceBeforeAlarm(removeMustHave);
            replaceBeforeWorker(removeMustHave);
            staleWorkerAfterRepost(removeMustHave);
            missingBeforeDispatch(removeMustHave);
            missingAtWorker(removeMustHave);
            protectedFlags(removeMustHave);
            System.out.printf("Passed 12 scenarios with nmRemoveMustHaveFlags=%s%n", removeMustHave);
        }
    }

    private static void happyPath(boolean flag) {
        NmsCheck test = new NmsCheck(flag);
        test.post("first", 10, 0, false);
        test.post("second", 10, 0, true);
        test.post("future", 20, 0, false);
        test.fire(110);
        same(2, test.mHandler.pending.size(), "Tied posted and enqueued tasks");
        test.runWorker();
        same(null, test.findNotificationByKeyLocked("first"), "Posted timeout removed");
        same(null, test.findNotificationByKeyLocked("second"), "Enqueued timeout removed");
        same(2, test.canceled, "Two timeouts canceled");
        same(120L, test.context.alarms.deadline, "Future alarm retained");
        test.fire(120);
        test.runWorker();
        same(null, test.findNotificationByKeyLocked("future"), "Future record removed at deadline");
    }

    private static void earlyDelivery(boolean flag) {
        NmsCheck test = new NmsCheck(flag);
        test.post("future", 10, 0, false);
        Intent early = test.context.alarms.pending.intent();
        test.deliver(early, 105);
        same(0, test.mHandler.pending.size(), "Early broadcast does not schedule cancellation");
        same(110L, test.context.alarms.deadline, "Original deadline preserved");
        test.fire(110);
        test.runWorker();
        same(1, test.canceled, "Future notification canceled only once");
    }

    private static void replaceBeforeAlarm(boolean flag) {
        NmsCheck test = new NmsCheck(flag);
        test.post("same", 10, 0, false);
        Intent old = test.context.alarms.pending.intent();
        NotificationRecord replacement = test.post("same", 20, 0, false);
        test.deliver(old, 110);
        same(0, test.mHandler.pending.size(), "Old alarm cannot schedule work");
        same(replacement, test.findNotificationByKeyLocked("same"), "Replacement retained");
        test.fire(120);
        test.runWorker();
        same(1, test.canceled, "Replacement canceled on its own deadline");
    }

    private static void replaceBeforeWorker(boolean flag) {
        NmsCheck test = new NmsCheck(flag);
        test.post("same", 10, 0, false);
        test.fire(110);
        same(1, test.mHandler.pending.size(), "Expiry queued");
        NotificationRecord replacement = test.post("same", 20, 0, false);
        test.runWorker();
        same(0, test.canceled, "Queued expiry invalidated by replacement");
        same(replacement, test.findNotificationByKeyLocked("same"), "Replacement retained");
        test.fire(130);
        test.runWorker();
        same(1, test.canceled, "Replacement canceled on its own deadline");
    }

    private static void staleWorkerAfterRepost(boolean flag) {
        NmsCheck test = new NmsCheck(flag);
        NotificationRecord old = test.post("same", 10, 0, false);
        test.fire(110);
        test.removeFromNotificationListsLocked(old);
        test.mTtlHelper.cancelScheduledTimeoutLocked(old);
        NotificationRecord repost = test.post("same", 1, 0, false);
        test.fire(111);
        same(2, test.mHandler.pending.size(), "Old and new generations both queued");
        test.mHandler.pending.removeFirst().run();
        same(0, test.canceled, "Old generation cannot claim the repost's timeout");
        same(repost, test.findNotificationByKeyLocked("same"), "Repost retained until own worker");
        test.runWorker();
        same(1, test.canceled, "Current generation canceled");
        same(null, test.findNotificationByKeyLocked("same"), "Repost expired");
    }

    private static void missingBeforeDispatch(boolean flag) throws ReflectiveOperationException {
        NmsCheck test = new NmsCheck(flag);
        NotificationRecord removed = test.post("gone", 10, 0, false);
        test.removeFromNotificationListsLocked(removed);
        test.fire(110);
        same(0, test.mHandler.pending.size(), "No cancellation posted for missing record");
        checkNoFallbackAndNoClaim(test);
    }

    private static void missingAtWorker(boolean flag) throws ReflectiveOperationException {
        NmsCheck test = new NmsCheck(flag);
        NotificationRecord removed = test.post("gone", 10, 0, false);
        test.fire(110);
        test.removeFromNotificationListsLocked(removed);
        test.runWorker();
        checkNoFallbackAndNoClaim(test);
    }

    private static void checkNoFallbackAndNoClaim(NmsCheck test) throws ReflectiveOperationException {
        same(0, test.canceled, "Missing notification was not canceled");
        same(0, test.mGroupHelper.fallbacks, "No grouping fallback for timeout");
        same(0, test.mSnoozeHelper.fallbacks, "No snooze fallback for timeout");
        Field dispatched = TimeToLiveHelper.class.getDeclaredField("mDispatchedTimeouts");
        dispatched.setAccessible(true);
        same(0, ((Map<?, ?>) dispatched.get(test.mTtlHelper)).size(), "Claim cleared");
    }

    private static void protectedFlags(boolean flag) {
        for (int protectedFlag : new int[] {FLAG_FOREGROUND_SERVICE, FLAG_USER_INITIATED_JOB,
                FLAG_LIFETIME_EXTENDED_BY_DIRECT_REPLY, FLAG_COMPUTER_CONTROL,
                FLAG_FOREGROUND_SERVICE | FLAG_LIFETIME_EXTENDED_BY_DIRECT_REPLY}) {
            NmsCheck test = new NmsCheck(flag);
            NotificationRecord protectedRecord = test.post("protected", 10, protectedFlag, false);
            test.post("ordinary", 10, 0, false);
            test.fire(110);
            test.runWorker();
            same(protectedRecord, test.findNotificationByKeyLocked("protected"),
                    "Protected notification retained, flag " + protectedFlag);
            same(1, test.canceled, "Unprotected control canceled");
            same(1, test.refusals, "Protected cancellation uses existing fallback");
        }
    }

    private NmsCheck(boolean removeMustHave) {
        removeMustHaveFlags = removeMustHave;
    }

    private NotificationRecord post(String key, long timeout, int flags, boolean enqueued) {
        synchronized (mNotificationLock) {
            NotificationRecord existing = findNotificationByKeyLocked(key);
            if (existing != null) {
                removeFromNotificationListsLocked(existing);
            }
            NotificationRecord record = new NotificationRecord(key, new Notification(timeout, flags));
            if (enqueued) {
                mEnqueuedNotifications.add(record);
            } else {
                mNotificationList.add(record);
                mNotificationsByKey.put(key, record);
            }
            mTtlHelper.scheduleTimeoutLocked(record, now);
            return record;
        }
    }

    private void fire(long time) {
        TestAlarms alarms = context.alarms;
        same(time, alarms.deadline, "Expected active alarm deadline");
        PendingIntent token = alarms.pending;
        alarms.pending = null;
        deliver(token.intent(), time);
    }

    private void deliver(Intent intent, long time) {
        now = time;
        mTtlHelper.mNotificationTimeoutReceiver.onReceive(context, intent);
    }

    private void runWorker() {
        while (!mHandler.pending.isEmpty()) {
            mHandler.pending.removeFirst().run();
        }
    }

    private static void same(Object expected, Object actual, String label) {
        if (!Objects.equals(expected, actual)) {
            throw new AssertionError(label + ": expected " + expected + ", got " + actual);
        }
    }

    private final class NotificationManagerPrivateImpl implements NotificationManagerPrivate {
        @Override
        @TIMEOUT@

        public NotificationRecord getNotificationByKey(String key) { return null; }
        public void triggerPolicyFileWrite() {}
        public void triggerRulesFileWrite() {}
        public boolean hasAutoGroupSummary(NotificationRecord record) { return false; }
        public List<NotificationRecord> getPostedNotifications() { return List.of(); }
        public Map<String, NotificationRecord> getSummaryMap() { return Map.of(); }
        public boolean hasEnabledNotificationAssistant(int userId) { return false; }
    }

    private static final class Worker {
        private final ArrayDeque<Runnable> pending = new ArrayDeque<>();

        @SCHEDULE@

        private void sendMessageDelayed(Message message, int delay) {
            same(0, delay, "Timeout worker uses immediate enqueue");
            pending.add(message.callback());
        }
    }

    private record Message(Runnable callback) {
        static Message obtain(Worker handler, Runnable callback) { return new Message(callback); }
    }

    @WORKER@
    @CHECKER@
    @GROUP_CHECKER@
    @LOOKUP@
    @LOOKUP_LIST@
    @REMOVE@

    private void cancelNotificationLocked(NotificationRecord record, boolean sendDelete, int reason,
            int rank, int count, boolean wasPosted, String listenerName, long elapsed) {
        same(true, Thread.holdsLock(mNotificationLock), "Cancellation holds NMS lock");
        same(REASON_TIMEOUT, reason, "Cancellation reason");
        same(true, sendDelete, "Timeout sends delete intent");
        canceled++;
        mTtlHelper.cancelScheduledTimeoutLocked(record);
    }

    private boolean nmRemoveMustHaveFlags() { return removeMustHaveFlags; }
    private int getPackageImportanceWithIdentity(String pkg) { return 0; }
    private void maybeNotifySystemUiListenerLifetimeExtendedLocked(NotificationRecord record,
            String pkg, int importance) { refusals++; }
    private NotificationRecord findNotificationLocked(String pkg, String tag, int id, int userId) {
        throw new AssertionError("TTL should look up exact notification key");
    }
    private void cancelGroupChildrenLocked(int userId, String pkg, int uid, int pid, String listener,
            boolean sendDelete, FlagChecker flags, GroupChildChecker children, String group,
            int reason, long elapsed) {}
    private static boolean isChildOfCurrentGroupChecker(NotificationRecord child, int user,
            String pkg, String group) { return false; }
    private void markOffloadedBitmapsForDeletion(NotificationRecord record) {}
    private void handleSavePolicyFile() {}

    private static final class TestContext extends Context {
        final TestAlarms alarms = new TestAlarms();
        public <T> T getSystemService(Class<T> type) { return type.cast(alarms); }
        public void registerReceiver(BroadcastReceiver receiver, IntentFilter filter, int flags) {}
        public void unregisterReceiver(BroadcastReceiver receiver) {}
    }

    private static final class TestAlarms extends AlarmManager {
        PendingIntent pending;
        long deadline;
        public void setExactAndAllowWhileIdle(int type, long trigger, PendingIntent operation) {
            same(ELAPSED_REALTIME_WAKEUP, type, "TTL uses wakeup alarm");
            pending = operation;
            deadline = trigger;
        }
        public void cancel(PendingIntent operation) {
            if (pending == operation) {
                pending = null;
            }
        }
    }

    private static final class GroupHelper {
        int fallbacks;
        void maybeCancelGroupChildrenForCanceledSummary(String pkg, String tag, int id, int userId,
                int reason) { fallbacks++; }
    }
    private static final class SnoozeHelper {
        int fallbacks;
        NotificationRecord cancel(int userId, String pkg, String tag, int id) {
            fallbacks++;
            return null;
        }
    }
    private static final class EventLogTags {
        static void writeNotificationCancel(int uid, int pid, String pkg, int id, String tag,
                int user, int mustHave, int mustNotHave, int reason, String listener) {}
    }
    private static final class UsageStats {
        void registerClickedByUser(NotificationRecord record) {}
    }
    private static final class NotificationDelegate {
        void onBubbleMetadataFlagChanged(String key, int flags) {}
    }
    private static final class NotificationAttentionHelper {
        static final int LIGHT_REASON_CANCEL_NOTIFICATION = 1;
        void updateLightsLocked(int reason) {}
    }
    private static final class ShortcutHelper {
        void maybeListenForShortcutChangesForBubbles(NotificationRecord record, boolean removed) {}
    }
    private static final class ManagedServiceInfo {
        Component component;
    }
    private static final class Component {
        String toShortString() { return ""; }
    }
    private @interface ElapsedRealtimeLong {}
}

record NotificationRecord(String key, Notification notification) {
    String getKey() { return key; }
    Notification getNotification() { return notification; }
    StatusBarNotification getSbn() { return new StatusBarNotification(key); }
    int getUid() { return 1000; }
    int getUserId() { return 0; }
    String getGroupKey() { return key; }
    boolean canBubble() { return false; }
    boolean isFlagBubbleRemoved() { return false; }
}

record StatusBarNotification(String key) {
    String getKey() { return key; }
    String getTag() { return key; }
    String getPackageName() { return "test.pkg"; }
    int getInitialPid() { return 1; }
    int getId() { return 1; }
}
