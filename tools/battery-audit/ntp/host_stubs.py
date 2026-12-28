"""Android boundary stubs for the deterministic NTP replay."""

STUBS = {
    "android.compat.annotation.UnsupportedAppUsage": "public @interface UnsupportedAppUsage { int maxTargetSdk() default 0; long trackingBug() default 0; }",
    "android.ravenwood.annotation.RavenwoodKeepWholeClass": "public @interface RavenwoodKeepWholeClass {}",
    "com.android.internal.annotations.GuardedBy": "public @interface GuardedBy { String value(); }",
    "com.android.internal.annotations.VisibleForTesting": "public @interface VisibleForTesting {}",
    "com.android.internal.R": """
        public class R {
            public static class array { public static final int config_ntpServers = 1; }
            public static class integer { public static final int config_ntpTimeout = 1; }
        }""",
    "android.content.Context": """
        public class Context {
            public static final String CONNECTIVITY_SERVICE = "connectivity", POWER_SERVICE = "power";
            public Object getSystemService(String name) { throw new UnsupportedOperationException(name); }
            public <T> T getSystemService(Class<T> type) { throw new UnsupportedOperationException(type.getName()); }
            public Context getApplicationContext() { return this; }
            public ContentResolver getContentResolver() { throw new UnsupportedOperationException(); }
            public android.content.res.Resources getResources() { throw new UnsupportedOperationException(); }
        }""",
    "android.content.ContentResolver": "public class ContentResolver {}",
    "android.content.res.Resources": "public class Resources { public int getInteger(int id) { throw new UnsupportedOperationException(); } public String[] getStringArray(int id) { throw new UnsupportedOperationException(); } }",
    "android.app.time.UnixEpochTime": "public record UnixEpochTime(long elapsedRealtimeMillis, long unixEpochTimeMillis) {}",
    "android.net.ConnectivityManager": """
        public class ConnectivityManager {
            public Network getActiveNetwork() { throw new UnsupportedOperationException(); }
            public NetworkInfo getActiveNetworkInfo() { return getNetworkInfo(getActiveNetwork()); }
            public NetworkInfo getNetworkInfo(Network network) {
                return network == null ? null : new NetworkInfo();
            }
        }""",
    "android.net.Network": "public record Network(String transport) {}",
    "android.net.NetworkInfo": "public class NetworkInfo { public boolean isConnected() { return true; } }",
    "android.net.SntpClient": """
        public class SntpClient {
            public static final int STANDARD_NTP_PORT = 123;
            public boolean requestTime(String host, int port, int timeout, Network network) { throw new UnsupportedOperationException(); }
            public long getRoundTripTime() { throw new UnsupportedOperationException(); }
            public java.net.InetSocketAddress getServerSocketAddress() { throw new UnsupportedOperationException(); }
            public long getNtpTime() { throw new UnsupportedOperationException(); }
            public long getNtpTimeReference() { throw new UnsupportedOperationException(); }
            public String getFailureReason() { throw new UnsupportedOperationException(); }
        }""",
    "android.os.Build": "public class Build { public static class VERSION_CODES { public static final int R = 30; } }",
    "android.os.Handler": """
        public class Handler {
            private final Looper looper;
            public Handler(Looper looper) { this.looper = looper; }
            public boolean post(Runnable runnable) { looper.immediate.add(runnable); return true; }
            public boolean postDelayed(Runnable runnable, long delay) {
                looper.delayed.add(new Looper.Delayed(runnable, delay));
                return true;
            }
        }""",
    "android.os.Looper": """
        public class Looper {
            public record Delayed(Runnable runnable, long delay) {}
            public final java.util.Queue<Runnable> immediate = new java.util.concurrent.ConcurrentLinkedQueue<>();
            public final java.util.Queue<Delayed> delayed = new java.util.concurrent.ConcurrentLinkedQueue<>();
        }""",
    "android.os.PowerManager": """
        public class PowerManager {
            public static final int PARTIAL_WAKE_LOCK = 1;
            public final WakeLock lock = new WakeLock();
            public WakeLock newWakeLock(int level, String tag) { return lock; }
            public static class WakeLock {
                public final java.util.concurrent.Semaphore completed = new java.util.concurrent.Semaphore(0);
                public volatile int held;
                public void acquire(long timeout) { held++; }
                public void release() { held--; completed.release(); }
            }
        }""",
    "android.os.SystemClock": "public class SystemClock { public static volatile long now; public static long elapsedRealtime() { return now; } }",
    "android.provider.Settings": """
        public class Settings {
            public static class Global {
                public static final String NTP_SERVER = "ntp_server", NTP_TIMEOUT = "ntp_timeout";
                public static String getString(android.content.ContentResolver resolver, String key) { return null; }
                public static int getInt(android.content.ContentResolver resolver, String key, int fallback) { return fallback; }
            }
        }""",
    "android.text.TextUtils": "public class TextUtils { public static boolean isEmpty(CharSequence text) { return text == null || text.length() == 0; } }",
    "android.util.IndentingPrintWriter": """
        public class IndentingPrintWriter extends java.io.PrintWriter {
            public IndentingPrintWriter(java.io.PrintWriter pw) { super(pw); }
            public IndentingPrintWriter(java.io.PrintWriter pw, String indent) { super(pw); }
            public void increaseIndent() {}
            public void decreaseIndent() {}
        }""",
    "android.util.LocalLog": """
        public class LocalLog {
            private final java.util.List<String> lines = new java.util.ArrayList<>();
            public LocalLog(int size) {}
            public LocalLog(int size, boolean useLocalTimestamps) {}
            public synchronized void log(String msg) { lines.add(msg); }
            public synchronized void dump(java.io.PrintWriter pw) { lines.forEach(pw::println); }
        }""",
    "android.util.Log": """
        public class Log {
            public static final int DEBUG = 3;
            public static boolean isLoggable(String tag, int level) { return false; }
            public static void d(String tag, String message) {}
            public static void w(String tag, String message) {}
            public static void w(String tag, String message, Throwable failure) {}
            public static void e(String tag, String message) {}
        }""",
    "com.android.server.timedetector.NetworkTimeSuggestion": """
        public record NetworkTimeSuggestion(android.app.time.UnixEpochTime epoch, int uncertainty) {
            public void addDebugInfo(String info) {}
        }""",
}
for annotation in ("CurrentTimeMillisLong", "ElapsedRealtimeLong", "Hide", "NonNull", "Nullable"):
    STUBS[f"android.annotation.{annotation}"] = f"public @interface {annotation} {{}}"
