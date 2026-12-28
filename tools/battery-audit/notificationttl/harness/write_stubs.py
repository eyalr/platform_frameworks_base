"""Write minimal stand-ins for APIs referenced by both helper versions."""
import pathlib
import sys

STUBS = {
    "android/annotation/FlaggedApi.java": """
        package android.annotation;
        public @interface FlaggedApi {}
    """,
    "android/annotation/NonNull.java": """
        package android.annotation;
        public @interface NonNull {}
    """,
    "android/app/Notification.java": """
        package android.app;
        public record Notification(long timeoutAfter) {
            public long getTimeoutAfter() { return timeoutAfter; }
        }
    """,
    "android/app/AlarmManager.java": """
        package android.app;
        public abstract class AlarmManager {
            public static final int ELAPSED_REALTIME_WAKEUP = 2;
            public abstract void setExactAndAllowWhileIdle(int type, long trigger, PendingIntent pi);
            public abstract void cancel(PendingIntent pi);
        }
    """,
    "android/app/PendingIntent.java": """
        package android.app;
        import android.content.Context;
        import android.content.Intent;
        public record PendingIntent(int requestCode, Intent intent) {
            public static final int FLAG_CANCEL_CURRENT = 1;
            public static final int FLAG_UPDATE_CURRENT = 2;
            public static final int FLAG_IMMUTABLE = 4;
            public static PendingIntent getBroadcast(Context context, int code, Intent intent,
                    int flags) {
                return new PendingIntent(code, intent);
            }
            public Object identity() {
                return java.util.List.of(requestCode, intent.getAction(), intent.getPackage(),
                        intent.getData());
            }
        }
    """,
    "android/content/BroadcastReceiver.java": """
        package android.content;
        public abstract class BroadcastReceiver {
            public abstract void onReceive(Context context, Intent intent);
        }
    """,
    "android/content/Context.java": """
        package android.content;
        public abstract class Context {
            public static final int RECEIVER_NOT_EXPORTED = 1;
            public abstract <T> T getSystemService(Class<T> type);
            public abstract void registerReceiver(BroadcastReceiver receiver, IntentFilter filter,
                    int flags);
            public abstract void unregisterReceiver(BroadcastReceiver receiver);
        }
    """,
    "android/content/Intent.java": """
        package android.content;
        import android.net.Uri;
        import java.util.HashMap;
        import java.util.Map;
        public class Intent {
            public static final int FLAG_RECEIVER_FOREGROUND = 1;
            private final String action;
            private final Map<String, String> extras = new HashMap<>();
            private String targetPackage;
            private Uri data;
            public Intent(String action) { this.action = action; }
            public Intent setPackage(String value) { targetPackage = value; return this; }
            public Intent setData(Uri value) { data = value; return this; }
            public Intent putExtra(String key, String value) {
                extras.put(key, value);
                return this;
            }
            public Intent addFlags(int flags) { return this; }
            public String getAction() { return action; }
            public String getPackage() { return targetPackage; }
            public Uri getData() { return data; }
            public String getStringExtra(String key) { return extras.get(key); }
        }
    """,
    "android/content/IntentFilter.java": """
        package android.content;
        public class IntentFilter {
            public IntentFilter(String action) {}
            public void addDataScheme(String scheme) {}
        }
    """,
    "android/net/Uri.java": """
        package android.net;
        public record Uri(String scheme, String path) {
            public static final class Builder {
                private String scheme;
                private String path;
                public Builder scheme(String value) { scheme = value; return this; }
                public Builder appendPath(String value) { path = path == null ? value : path + "/" + value; return this; }
                public Uri build() { return new Uri(scheme, path); }
            }
        }
    """,
    "android/os/SystemClock.java": """
        package android.os;
        public class SystemClock {
            public static long elapsedRealtime() { return 0; }
        }
    """,
    "android/util/Pair.java": """
        package android.util;
        public class Pair<F, S> {
            public final F first;
            public final S second;
            private Pair(F first, S second) { this.first = first; this.second = second; }
            public static <F, S> Pair<F, S> create(F first, S second) {
                return new Pair<>(first, second);
            }
        }
    """,
    "android/util/Slog.java": """
        package android.util;
        import java.util.ArrayList;
        import java.util.List;
        public class Slog {
            public static final List<String> WTF_MESSAGES = new ArrayList<>();
            public static void wtf(String tag, String message) { WTF_MESSAGES.add(message); }
        }
    """,
    "com/android/internal/annotations/GuardedBy.java": """
        package com.android.internal.annotations;
        public @interface GuardedBy { String value(); }
    """,
    "com/android/internal/annotations/VisibleForTesting.java": """
        package com.android.internal.annotations;
        public @interface VisibleForTesting {}
    """,
    "com/android/server/pm/PackageManagerService.java": """
        package com.android.server.pm;
        public class PackageManagerService {
            public static final String PLATFORM_PACKAGE_NAME = "android";
        }
    """,
    "com/android/server/notification/NotificationManagerPrivate.java": """
        package com.android.server.notification;
        public interface NotificationManagerPrivate {
            void timeoutNotification(String key);
            void timeoutNotification(android.util.Pair<Long, String> timeout);
        }
    """,
    "com/android/server/notification/NotificationRecord.java": """
        package com.android.server.notification;
        import android.app.Notification;
        public record NotificationRecord(String key, Notification notification) {
            public String getKey() { return key; }
            public Notification getNotification() { return notification; }
        }
    """,
}

if __name__ == "__main__":
    destination = pathlib.Path(sys.argv[1])
    for filename, source in STUBS.items():
        path = destination / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
