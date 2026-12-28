"""Android API boundaries for the host keepalive replay."""

STUBS = {
    "android/annotation/Nullable.java": """
package android.annotation;
public @interface Nullable {}
""",
    "com/android/internal/annotations/VisibleForTesting.java": """
package com.android.internal.annotations;
public @interface VisibleForTesting {}
""",
    "android/content/Context.java": """
package android.content;
import android.app.AlarmManager;
public class Context {
    private final AlarmManager manager = new AlarmManager();
    public <T> T getSystemService(Class<T> type) { return type.cast(manager); }
    public String getPackageName() { return "replay"; }
}
""",
    "android/content/Intent.java": """
package android.content;
import android.os.Bundle;
public class Intent {
    private Bundle extras;
    public Intent(String action) {}
    public void setIdentifier(String id) {}
    public void setPackage(String name) {}
    public void putExtras(Bundle bundle) { extras = bundle; }
    public Bundle getExtras() { return extras; }
}
""",
    "android/os/Bundle.java": """
package android.os;
public class Bundle {
    private Message message;
    public void putParcelable(String name, Message msg) { message = msg; }
    public Message getMessage() { return message; }
}
""",
    "android/os/Message.java": """
package android.os;
public class Message {
    public int what, arg1, arg2;
    public Object obj;
    public Runnable getTarget() { return (Runnable) obj; }
}
""",
    "android/os/Process.java": """
package android.os;
import replay.KeepaliveReplay;
public class Process {
    public static final int SYSTEM_UID = 1000;
    public static int myUid() { return KeepaliveReplay.applicationUid ? 10000 : SYSTEM_UID; }
}
""",
    "android/os/SystemClock.java": """
package android.os;
import replay.KeepaliveReplay;
public class SystemClock {
    public static long elapsedRealtime() { return KeepaliveReplay.now; }
}
""",
    "android/app/AlarmManager.java": """
package android.app;
import replay.KeepaliveReplay;
public class AlarmManager {
    public static final int ELAPSED_REALTIME_WAKEUP = 2;
    public void cancel(PendingIntent intent) { KeepaliveReplay.current.cancel(intent); }
    public void setExactAndAllowWhileIdle(int type, long time, PendingIntent intent) {
        if (type != ELAPSED_REALTIME_WAKEUP) throw new AssertionError("Unexpected alarm type");
        KeepaliveReplay.current.schedule(intent, time, intent::deliver);
    }
}
""",
    "android/app/PendingIntent.java": """
package android.app;
import android.content.Context;
import android.content.Intent;
import replay.KeepaliveReplay;
public class PendingIntent {
    public static final int FLAG_IMMUTABLE = 1;
    private final Runnable callback;
    private boolean revoked;
    private PendingIntent(Runnable callback) { this.callback = callback; }
    public void cancel() {
        if (!revoked) {
            revoked = true;
            KeepaliveReplay.current.revocations++;
            KeepaliveReplay.current.cancel(this);
        }
    }
    public void deliver() {
        if (revoked) {
            KeepaliveReplay.current.revokedFires++;
        } else {
            callback.run();
        }
    }
    public static PendingIntent getBroadcast(Context context, int id, Intent intent, int flags) {
        if (flags != FLAG_IMMUTABLE) throw new AssertionError("Unexpected alarm intent flags");
        return new PendingIntent(intent.getExtras().getMessage().getTarget());
    }
}
""",
    "com/android/internal/util/WakeupMessage.java": """
package com.android.internal.util;
import android.content.Context;
import replay.KeepaliveReplay;
public class WakeupMessage {
    private final Runnable callback;
    public WakeupMessage(Context ctx, Runnable target, String tag, int what, int a1, int a2,
            Object obj) { callback = target; }
    public void schedule(long millis) {
        KeepaliveReplay.current.schedule(this, millis, callback);
    }
    public void cancel() { KeepaliveReplay.current.cancel(this); }
}
""",
    "com/android/internal/net/ipsec/ike/utils/IkeAlarmReceiver.java": """
package com.android.internal.net.ipsec.ike.utils;
public class IkeAlarmReceiver {
    public static final String PARCELABLE_NAME_IKE_SESSION_MSG = "ike";
}
""",
    "android/net/Network.java": """
package android.net;
public class Network {
    public final String name;
    public Network(String name) { this.name = name; }
}
""",
    "android/net/IpSecManager.java": """
package android.net;
import java.net.DatagramSocket;
import java.net.SocketException;
public class IpSecManager {
    public static class UdpEncapsulationSocket {
        private final DatagramSocket socket;
        public UdpEncapsulationSocket(DatagramSocket socket) { this.socket = socket; }
        public DatagramSocket getFileDescriptor() throws SocketException {
            if (socket.isClosed()) throw new SocketException("Socket closed");
            return socket;
        }
    }
}
""",
    "android/system/ErrnoException.java": """
package android.system;
public class ErrnoException extends Exception {
    ErrnoException(Throwable cause) { super(cause); }
}
""",
    "android/system/Os.java": """
package android.system;
import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.nio.ByteBuffer;
import replay.KeepaliveReplay;
public class Os {
    public static void sendto(DatagramSocket socket, ByteBuffer buffer, int flags,
            Inet4Address dest, int port) throws ErrnoException {
        byte[] data = new byte[buffer.remaining()];
        buffer.get(data);
        try {
            socket.send(new DatagramPacket(data, data.length, dest, port));
            KeepaliveReplay.current.receive(dest, socket.getLocalPort());
        } catch (IOException error) {
            throw new ErrnoException(error);
        }
    }
}
""",
    "android/net/ConnectivityManager.java": """
package android.net;
import java.net.Inet4Address;
import java.util.concurrent.Executor;
import replay.KeepaliveReplay;
public class ConnectivityManager {
    public SocketKeepalive createSocketKeepalive(Network network,
            IpSecManager.UdpEncapsulationSocket socket, Inet4Address src, Inet4Address dst,
            Executor executor, SocketKeepalive.Callback callback) {
        SocketKeepalive keepalive = new SocketKeepalive(network, executor, callback);
        KeepaliveReplay.current.hardware.add(keepalive);
        return keepalive;
    }
}
""",
    "android/net/SocketKeepalive.java": """
package android.net;
import java.util.concurrent.Executor;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.TimeUnit;
import replay.KeepaliveReplay;
public class SocketKeepalive {
    public static final int ERROR_INVALID_NETWORK = -20, ERROR_INVALID_IP_ADDRESS = -21,
            ERROR_INVALID_PORT = -22, ERROR_INVALID_LENGTH = -23, ERROR_INVALID_INTERVAL = -24,
            ERROR_INVALID_SOCKET = -25, ERROR_SOCKET_NOT_IDLE = -26, ERROR_UNSUPPORTED = -30,
            ERROR_HARDWARE_ERROR = -31, ERROR_INSUFFICIENT_RESOURCES = -32;
    public static final int FLAG_AUTOMATIC_ON_OFF = 1;
    private final ExecutorService executor;
    private final Callback callback;
    private final Network network;
    public SocketKeepalive(Network network, Executor executor, Callback callback) {
        this.network = network;
        this.executor = (ExecutorService) executor;
        this.callback = callback;
    }
    public void start(int seconds, int flags, Network underpinnedNetwork) {
        KeepaliveReplay.current.hardwareStarts.add(network.name + ":" + seconds);
    }
    public void stop() { KeepaliveReplay.current.hardwareStops++; }
    public void emitError(int error) throws Exception {
        executor.submit(() -> callback.onError(error)).get(5, TimeUnit.SECONDS);
    }
    public void emitStopped() throws Exception {
        executor.submit(() -> callback.onStopped()).get(5, TimeUnit.SECONDS);
    }
    public void closeExecutor() { executor.shutdownNow(); }
    public static class Callback {
        public void onError(int error) {}
        public void onStopped() {}
    }
}
""",
    "android/net/ipsec/ike/IkeManager.java": """
package android.net.ipsec.ike;
import replay.KeepaliveReplay;
public class IkeManager {
    public static IkeManager getIkeLog() { return new IkeManager(); }
    public void d(String tag, String message) {}
    public void i(String tag, String message, Throwable error) {
        if ("SoftwareKeepaliveImpl".equals(tag)) KeepaliveReplay.current.failedSends++;
    }
}
""",
    "android/net/ipsec/ike/IkeSessionParams.java": """
package android.net.ipsec.ike;
public class IkeSessionParams {
    public static final int IKE_OPTION_AUTOMATIC_KEEPALIVE_ON_OFF = 1;
    public boolean hasIkeOption(int option) { return false; }
}
""",
    "android/util/Log.java": """
package android.util;
public class Log {
    public static void d(String tag, String message) {}
}
""",
    "com/android/internal/net/ipsec/ike/IkeContext.java": """
package com.android.internal.net.ipsec.ike;
import android.content.Context;
public class IkeContext {
    private final Context context = new Context();
    public Context getContext() { return context; }
}
""",
    "com/android/internal/net/ipsec/ike/IkeSocket.java": """
package com.android.internal.net.ipsec.ike;
public class IkeSocket {
    public static final int SERVER_PORT_UDP_ENCAPSULATED = 4500;
}
""",
    "com/android/internal/net/ipsec/ike/shim/ShimUtils.java": """
package com.android.internal.net.ipsec.ike.shim;
import android.net.Network;
import android.net.SocketKeepalive;
public class ShimUtils {
    public static ShimUtils getInstance() { return new ShimUtils(); }
    public void startKeepalive(SocketKeepalive socket, int period, int options,
            Network underpinnedNetwork) { socket.start(period, options, underpinnedNetwork); }
}
""",
}
