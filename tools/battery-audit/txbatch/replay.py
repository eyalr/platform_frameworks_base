#!/usr/bin/env python3
"""Compile Android's DHCP alarm logic and alarm stores for a host event replay."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DHCP = Path("src/android/net/dhcp/DhcpClient.java")
STORE = Path("apex/jobscheduler/service/java/com/android/server/alarm/LazyAlarmStore.java")
WAKEUP = Path("core/java/com/android/internal/util/WakeupMessage.java")
PATCH = HERE / "experiment.patch"
PATCH_INPUTS = (
    DHCP,
    Path("src/android/net/ip/IpClient.java"),
    Path("tests/unit/src/android/net/ip/DhcpClientTest.kt"),
)
PACKAGE = "com.android.server.alarm"

STUBS = {
    "com.android.internal.annotations.VisibleForTesting": "public @interface VisibleForTesting {}",
    "android.os.Process": """
        public class Process {
            public static final int FIRST_APPLICATION_UID = 10000;
            public static int uid = 1073;
            public static int myUid() { return uid; }
        }
    """,
    "android.os.SystemClock": """
        public class SystemClock {
            public static long now;
            public static long elapsedRealtime() { return now; }
        }
    """,
    "android.os.Message": """
        public class Message {
            public int what;
            Runnable action;
            public void recycle() {}
            public static Message obtain(Handler handler, Runnable action) {
                Message message = new Message();
                message.action = action;
                return message;
            }
        }
    """,
    "android.os.Handler": """
        public class Handler {
            private final java.util.function.IntConsumer dispatch;
            public Handler(java.util.function.IntConsumer dispatch) { this.dispatch = dispatch; }
            public Message obtainMessage(int what, int arg1, int arg2, Object obj) {
                Message message = new Message();
                message.what = what;
                return message;
            }
            public void dispatchMessage(Message message) {
                if (message.action == null) dispatch.accept(message.what);
                else message.action.run();
            }
        }
    """,
    "android.util.Log": """
        public class Log {
            public static void d(String tag, String text) {}
        }
    """,
    "android.content.Context": """
        public class Context {
            public static final String ALARM_SERVICE = "alarm";
            private final android.app.AlarmManager manager;
            public Context(android.app.AlarmManager manager) { this.manager = manager; }
            public Object getSystemService(String name) { return manager; }
        }
    """,
    "android.app.AlarmManager": """
        import android.os.Handler;
        import com.android.server.alarm.TxBatchReplay;
        public class AlarmManager {
            public static final int ELAPSED_REALTIME_WAKEUP = 2;
            public static final int FLAG_STANDALONE = 1;
            public static final int FLAG_WAKE_FROM_IDLE = 2;
            public interface OnAlarmListener { void onAlarm(); }
            private final TxBatchReplay.Kernel kernel;
            public AlarmManager(TxBatchReplay.Kernel kernel) { this.kernel = kernel; }
            public void setExact(int type, long when, String tag, OnAlarmListener listener,
                    Handler handler) {
                setWindow(type, when, 0, tag, listener, handler);
            }
            public void setWindow(int type, long when, long length, String tag,
                    OnAlarmListener listener, Handler handler) {
                if (type != ELAPSED_REALTIME_WAKEUP) {
                    throw new AssertionError("DHCP alarm must wake the system");
                }
                cancel(listener);
                kernel.add(tag, when, when + length, true, length == 0, listener);
            }
            public void cancel(OnAlarmListener listener) { kernel.cancel(listener); }
        }
    """,
    "android.util.IndentingPrintWriter": """
        public class IndentingPrintWriter {
            public void println(String text) {}
            public void increaseIndent() {}
            public void decreaseIndent() {}
        }
    """,
    "android.util.proto.ProtoOutputStream": "public class ProtoOutputStream {}",
    "com.android.internal.util.StatLogger": """
        public class StatLogger {
            public StatLogger(String tag, String[] labels) {}
            public long getTime() { return 0; }
            public void logDurationStat(int index, long start) {}
            public void dump(android.util.IndentingPrintWriter writer) {}
        }
    """,
    f"{PACKAGE}.AlarmManagerService": """
        class AlarmManagerService {
            static void dumpAlarmList(android.util.IndentingPrintWriter writer,
                    java.util.ArrayList<Alarm> alarms, long now, java.text.SimpleDateFormat sdf) {}
        }
    """,
    f"{PACKAGE}.AlarmManagerServiceDumpProto": """
        class AlarmManagerServiceDumpProto { static final long PENDING_ALARMS = 0; }
    """,
    f"{PACKAGE}.AlarmStore": """
        import java.util.ArrayList;
        import java.util.function.Predicate;
        interface AlarmStore {
            interface AlarmDeliveryCalculator { boolean updateAlarmDelivery(Alarm alarm); }
            void add(Alarm alarm);
            void addAll(ArrayList<Alarm> alarms);
            ArrayList<Alarm> remove(Predicate<Alarm> predicate);
            void setAlarmClockRemovalListener(Runnable listener);
            Alarm getNextWakeFromIdleAlarm();
            int size();
            default boolean hasAlarmDueBy(long elapsedDeadline) {
                return getCount(alarm -> alarm.getWhenElapsed() <= elapsedDeadline) > 0;
            }
            long getNextWakeupDeliveryTime();
            long getNextDeliveryTime();
            ArrayList<Alarm> removePendingAlarms(long now);
            boolean updateAlarmDeliveries(AlarmDeliveryCalculator calculator);
            ArrayList<Alarm> asList();
            void dump(android.util.IndentingPrintWriter writer, long now,
                    java.text.SimpleDateFormat sdf);
            void dumpProto(android.util.proto.ProtoOutputStream stream, long now);
            String getName();
            int getCount(Predicate<Alarm> condition);
        }
    """,
    f"{PACKAGE}.Alarm": """
        import android.app.AlarmManager.OnAlarmListener;
        record AlarmFields(String tag, long earliest, long latest) {}
        class Alarm {
            final AlarmFields times;
            final boolean wakeup;
            final int flags;
            final OnAlarmListener listener;
            final Object alarmClock = null;
            Alarm(String tag, long earliest, long latest, boolean wakeup, int flags,
                    OnAlarmListener listener) {
                times = new AlarmFields(tag, earliest, latest);
                this.wakeup = wakeup;
                this.flags = flags;
                this.listener = listener;
            }
            long getWhenElapsed() { return times.earliest(); }
            long getMaxWhenElapsed() { return times.latest(); }
            void dumpDebug(android.util.proto.ProtoOutputStream stream, long field, long now) {}
        }
    """,
}

COMMON_METHODS = (
    "makeWakeupMessage",
    "confirmDhcpLease",
    "setDhcpLeaseExpiry",
    "scheduleLeaseTimers",
    "clearDhcpState",
    "preDhcpTransitionTo",
)
WINDOW_METHODS = (
    "getAlarmTag",
    "getRenewalBatchWindowMs",
    "scheduleRenewal",
    "cancelRenewalBatchAlarm",
)


def method(source, name, indent=4):
    space = " " * indent
    expression = rf"^{space}(?:private|protected|public) [^\n]*\b{name}\(.*?^{space}}}$"
    match = re.search(expression, source, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"Missing method {name}")
    return match[0]


def extract_client(path, name, label=None):
    source = read(path, label)
    additions = "class RenewalBatchAlarm " in source
    fields = ["mDhcpLeaseExpiry", "mT2", "mLastBoundExitTime"]
    methods = list(COMMON_METHODS)
    extras = []
    if additions:
        fields += ["mBatchFirstRenewal", "mRenewalBatchAlarm"]
        methods += WINDOW_METHODS
        constants = ("SECONDS", "MIN_LEASE_FOR_RENEWAL_BATCH_MS", "MAX_RENEWAL_BATCH_WINDOW_MS")
        extras += [re.search(rf"^    private static final \w+ {key} = .*?;", source, re.M)[0]
                   for key in constants]
        extras.append(re.search(r"^    private final class RenewalBatchAlarm\b.*?^    }$",
                                source, re.M | re.S)[0])

    members = [re.search(rf"^    private \w+ {field};$", source, re.M)[0] for field in fields]
    members += [method(source, key) for key in methods]
    # Keep the actual method bodies that cancel timers and operate on T2. Calling the
    # projected exit hooks represents StateMachine leaving Bound and HaveLease.
    bound = source[source.index("    class DhcpBoundState extends"):]
    have_lease = source[source.index("    class DhcpHaveLeaseState extends"):]
    members += [
        method(bound, "exit", 8).replace("            super.exit();\n", "")
        .replace("exit()", "exitBound()"),
        method(have_lease, "exit", 8).replace("exit()", "exitHaveLease()"),
        method(source, "scheduleSlowKick", 8),
    ]
    renewing = source[source.index("    class DhcpRenewingState extends"):]
    members += [
        method(bound, "processMessage", 8).replace("processMessage(Message", "processBound(Message"),
        method(renewing, "processMessage", 8)
        .replace("processMessage(Message", "processRenewing(Message"),
        method(renewing, "scheduleKick", 8),
        "    @Override long t2() { return mT2; }",
        "    @Override long expiry() { return mDhcpLeaseExpiry; }",
    ]
    members.append(re.search(r"^        private static final long MIN_DELAY_BEFORE_NEXT_REQUEST"
                             r" = .*?;", source, re.M)[0])
    return (
        f"package {PACKAGE};\n"
        "import android.app.AlarmManager;\n"
        "import android.os.Message;\n"
        "import android.os.Process;\n"
        "import android.os.SystemClock;\n"
        "import android.util.Log;\n"
        "import com.android.internal.annotations.VisibleForTesting;\n"
        "import com.android.internal.util.WakeupMessage;\n\n"
        f"final class {name} extends Fixture {{\n"
        f"    {name}(TxBatchReplay.Kernel kernel) {{\n"
        "        super(kernel);\n"
        '        mRenewAlarm = makeWakeupMessage("RENEW", CMD_RENEW_DHCP);\n'
        '        mRebindAlarm = makeWakeupMessage("REBIND", CMD_REBIND_DHCP);\n'
        '        mExpiryAlarm = makeWakeupMessage("EXPIRY", CMD_EXPIRE_DHCP);\n'
        '        mKickAlarm = makeWakeupMessage("KICK", CMD_KICK);\n'
        "    }\n"
        + "\n\n".join(members + extras)
        + "\n    @Override void bind(DhcpPacket packet) {\n"
        "        state = State.BOUND;\n"
        "        confirmDhcpLease(packet, new DhcpResults());\n"
        "        scheduleLeaseTimers();\n"
        "    }\n"
        "    @Override void ack(DhcpPacket packet) {\n"
        "        setDhcpLeaseExpiry(packet);\n"
        "        scheduleLeaseTimers();\n"
        "    }\n"
        "}\n"
    )


def read(path, label=None):
    data = path.read_bytes()
    if label is None:
        label = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    print(f"{hashlib.sha256(data).hexdigest()}  {label}", flush=True)
    return data.decode()


def write(root, name, code):
    path = root.joinpath(*name.split(".")).with_suffix(".java")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-networkstack", type=Path, required=True)
    parser.add_argument("--previous-networkstack", type=Path, required=True)
    parser.add_argument("--upstream-framework", type=Path, required=True)
    parser.add_argument("--previous-framework", type=Path, required=True)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="dhcp-renewal-replay-") as directory:
        root = Path(directory)
        candidate = root / "candidate"
        for relative in PATCH_INPUTS:
            copy = candidate / relative
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args.previous_networkstack.resolve() / relative, copy)
        print(f"{hashlib.sha256(PATCH.read_bytes()).hexdigest()}  {PATCH.relative_to(ROOT)}",
              flush=True)
        subprocess.run(["patch", "-p1", "--batch", "--forward", "--fuzz=0", "-i", PATCH],
                       cwd=candidate, check=True)
        sources = [
            write(root, name, f"package {name.rsplit('.', 1)[0]};\n{code}")
            for name, code in STUBS.items()
        ]
        for name, tree in (("Upstream", args.upstream_networkstack),
                           ("Previous", args.previous_networkstack), ("Candidate", candidate)):
            label = f"candidate (experiment.patch)/{DHCP}" if tree == candidate else None
            sources.append(write(root, f"{PACKAGE}.{name}",
                                 extract_client(tree.resolve() / DHCP, name, label)))
        for name, tree in (("UpstreamAlarmStore", args.upstream_framework),
                           ("PreviousAlarmStore", args.previous_framework)):
            source = read(tree.resolve() / STORE)
            sources.append(write(root, f"{PACKAGE}.{name}", source.replace("LazyAlarmStore", name)))
        sources.append(write(root, "com.android.internal.util.WakeupMessage",
                             read(args.previous_framework.resolve() / WAKEUP)))
        subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-d", root,
                        HERE / "TxBatchReplay.java", *sources], check=True)
        subprocess.run(["java", "-cp", root, f"{PACKAGE}.TxBatchReplay"], check=True)


if __name__ == "__main__":
    main()
