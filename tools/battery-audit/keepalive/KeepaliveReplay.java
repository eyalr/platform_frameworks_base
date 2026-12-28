package replay;

import static android.net.SocketKeepalive.ERROR_INVALID_NETWORK;
import static android.net.SocketKeepalive.ERROR_UNSUPPORTED;

import android.app.PendingIntent;
import android.net.ConnectivityManager;
import android.net.IpSecManager.UdpEncapsulationSocket;
import android.net.Network;
import android.net.SocketKeepalive;
import android.net.ipsec.ike.IkeSessionParams;
import android.os.Message;

import com.android.internal.net.ipsec.ike.IkeContext;
import com.android.internal.net.ipsec.ike.keepalive.IkeNattKeepalive;
import com.android.internal.net.ipsec.ike.keepalive.IkeNattKeepalive.KeepaliveConfig;
import com.android.internal.net.ipsec.ike.utils.IkeAlarm;
import com.android.internal.net.ipsec.ike.utils.IkeAlarm.IkeAlarmConfig;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public final class KeepaliveReplay implements AutoCloseable {
    private static final int PORT = 4500;
    public static KeepaliveReplay current;
    public static long now;
    public static boolean applicationUid;

    public final List<SocketKeepalive> hardware = new ArrayList<>();
    public final List<String> hardwareStarts = new ArrayList<>();
    public int hardwareStops;
    public int failedSends;
    public int revocations;
    public int revokedFires;

    private final IkeContext context = new IkeContext();
    private final Map<Object, Alarm> pending = new LinkedHashMap<>();
    private final Map<Inet4Address, Endpoint> endpoints = new LinkedHashMap<>();
    private final List<String> packets = new ArrayList<>();
    private final List<String> deadlines = new ArrayList<>();
    private int canceledAlarms;
    private int timerFires;
    private int droppedAlarms;
    private IkeNattKeepalive owner;
    private IkeAlarmConfig alarmConfig;

    private static final class Alarm {
        final long at;
        final Runnable callback;

        Alarm(long at, Runnable callback) {
            this.at = at;
            this.callback = callback;
        }
    }

    private static final class Endpoint implements AutoCloseable {
        final String name;
        final Inet4Address address;
        final DatagramSocket listener;
        final DatagramSocket sender;

        Endpoint(String name) throws IOException {
            this.name = name;
            address = (Inet4Address) InetAddress.getByName("127.0.0." + (2 + name.charAt(0) - 'A'));
            sender = new DatagramSocket(new InetSocketAddress("127.0.0.1", 0));
            try {
                listener = new DatagramSocket(new InetSocketAddress(address, PORT));
                listener.setSoTimeout(2000);
            } catch (IOException e) {
                sender.close();
                throw e;
            }
        }

        @Override
        public void close() {
            sender.close();
            listener.close();
        }
    }

    public void schedule(Object key, long at, Runnable callback) {
        if (at <= now || at % 1000 != 0) {
            throw new AssertionError("Invalid one-shot deadline " + at);
        }
        deadlines.add(Long.toString(at / 1000));
        pending.put(key, new Alarm(at, callback));
    }

    public void cancel(Object key) {
        if (pending.remove(key) != null) {
            canceledAlarms++;
        }
    }

    public void receive(Inet4Address address, int sourcePort) throws IOException {
        Endpoint endpoint = endpoints.get(address);
        DatagramPacket packet = new DatagramPacket(new byte[8], 8);
        endpoint.listener.receive(packet);
        if (packet.getLength() != 1 || packet.getData()[0] != (byte) 0xff
                || packet.getPort() != sourcePort
                || packet.getPort() != endpoint.sender.getLocalPort()
                || !packet.getAddress().isLoopbackAddress()) {
            throw new AssertionError("Unexpected packet or socket for " + endpoint.name);
        }
        packets.add(endpoint.name + "@" + now / 1000);
    }

    private void dispatchAlarm() {
        if (owner == null) {
            droppedAlarms++;
        } else {
            owner.onAlarmFired();
        }
    }

    private KeepaliveConfig config(Endpoint endpoint) throws IOException {
        return new KeepaliveConfig(
                (Inet4Address) InetAddress.getByName("127.0.0.1"), endpoint.address,
                new UdpEncapsulationSocket(endpoint.sender), new Network(endpoint.name), null,
                alarmConfig, new IkeSessionParams());
    }

    private void advance(long seconds) {
        long until = seconds * 1000;
        if (until < now) {
            throw new AssertionError("Clock moved backward");
        }
        while (true) {
            Map.Entry<Object, Alarm> first = null;
            for (Map.Entry<Object, Alarm> entry : pending.entrySet()) {
                if (entry.getValue().at <= until
                        && (first == null || entry.getValue().at < first.getValue().at)) {
                    first = entry;
                }
            }
            if (first == null) {
                break;
            }
            Alarm alarm = first.getValue();
            pending.remove(first.getKey());
            now = alarm.at;
            timerFires++;
            alarm.callback.run();
        }
        now = until;
    }

    private void stopOwner() {
        ControllerTeardown controller = new ControllerTeardown();
        controller.mIkeNattKeepalive = owner;
        controller.mKeepaliveAlarmConfig = alarmConfig;
        controller.unregisterResources();
        owner = controller.mIkeNattKeepalive;
    }

    private void run(String scenario) throws Exception {
        for (String name : List.of("A", "B", "C")) {
            Endpoint endpoint = new Endpoint(name);
            endpoints.put(endpoint.address, endpoint);
        }
        List<Endpoint> values = new ArrayList<>(endpoints.values());
        Message message = new Message();
        message.obj = (Runnable) this::dispatchAlarm;
        PendingIntent token = IkeAlarm.buildIkeAlarmIntent(
                context.getContext(), "keepalive", "session-1", message);
        alarmConfig = new IkeAlarmConfig(context.getContext(), "keepalive", 50_000, token, message);
        owner = new IkeNattKeepalive(context, new ConnectivityManager(), config(values.get(0)));
        owner.start();
        SocketKeepalive old = hardware.get(0);
        switch (scenario) {
            case "hardware_only":
                advance(160);
                stopOwner();
                old.emitStopped();
                break;
            case "software_only":
                old.emitError(ERROR_UNSUPPORTED);
                advance(160);
                stopOwner();
                break;
            case "active_network_error":
                old.emitError(ERROR_INVALID_NETWORK);
                advance(160);
                stopOwner();
                break;
            case "normal_restart":
                owner.restart(config(values.get(1)));
                advance(60);
                old.emitStopped();
                advance(160);
                stopOwner();
                break;
            case "late_after_drop_open":
            case "late_after_drop_closed":
                stopOwner();
                if (scenario.endsWith("closed")) {
                    values.get(0).sender.close();
                }
                old.emitError(ERROR_UNSUPPORTED);
                advance(160);
                break;
            case "late_after_replacement":
                owner.restart(config(values.get(1)));
                old.emitStopped();
                old.emitError(ERROR_UNSUPPORTED);
                advance(160);
                stopOwner();
                break;
            case "late_network_after_replacement":
                owner.restart(config(values.get(1)));
                old.emitStopped();
                hardware.get(1).emitError(ERROR_UNSUPPORTED);
                old.emitError(ERROR_INVALID_NETWORK);
                advance(160);
                stopOwner();
                break;
            case "pending_offload_error":
            case "pending_network_error":
                owner.restart(config(values.get(1)));
                owner.restart(config(values.get(2)));
                old.emitError(scenario.equals("pending_offload_error")
                        ? ERROR_UNSUPPORTED : ERROR_INVALID_NETWORK);
                advance(160);
                stopOwner();
                break;
            case "pending_replacement_fallback":
                owner.restart(config(values.get(1)));
                owner.restart(config(values.get(2)));
                old.emitError(ERROR_INVALID_NETWORK);
                if (hardware.size() == 2) {
                    hardware.get(1).emitError(ERROR_UNSUPPORTED);
                }
                advance(160);
                stopOwner();
                break;
            case "repeated_migration_fallback":
                old.emitError(ERROR_UNSUPPORTED);
                advance(20);
                owner.restart(config(values.get(1)));
                hardware.get(1).emitError(ERROR_UNSUPPORTED);
                advance(35);
                owner.restart(config(values.get(2)));
                hardware.get(2).emitError(ERROR_UNSUPPORTED);
                advance(160);
                stopOwner();
                break;
            default:
                throw new AssertionError("Unknown scenario " + scenario);
        }
        advance(310);
        if (!pending.isEmpty()) {
            throw new AssertionError("Undrained alarms in " + scenario);
        }
        System.out.printf("%s,%s,%d,%s,%d,%d,%d,%d,%d,%d,%s,%d%n",
                scenario, String.join(";", packets), failedSends, String.join(";", deadlines),
                deadlines.size(), canceledAlarms, timerFires, droppedAlarms, revokedFires,
                revocations,
                String.join(";", hardwareStarts), hardwareStops);
    }

    @Override
    public void close() {
        for (SocketKeepalive keepalive : hardware) {
            keepalive.closeExecutor();
        }
        for (Endpoint endpoint : endpoints.values()) {
            endpoint.close();
        }
    }

    public static void main(String[] args) throws Exception {
        applicationUid = "application".equals(args[0]);
        System.out.println("scenario,udp,send_failures,deadlines,schedules,cancels,fires,dropped,"
                + "revoked_fires,token_revocations,hardware_requests,hardware_stops");
        for (String scenario : java.util.Arrays.copyOfRange(args, 1, args.length)) {
            try (KeepaliveReplay replay = new KeepaliveReplay()) {
                current = replay;
                now = 0;
                replay.run(scenario);
            }
        }
    }
}
