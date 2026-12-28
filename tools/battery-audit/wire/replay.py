#!/usr/bin/env python3
"""Compile the pinned AOSP DHCPv6 codecs and exercise their address-registration bytes."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PACKAGE = "com.android.net.module.util.dhcp6"
ADDRREG = HERE.parent / "addrreg"

# Only types from Android are stubbed. The codec, byte layout and option classes
# come from the unmodified Connectivity sources checked against the manifest.
STUBS = {
    "android.annotation.Hide": "public @interface Hide {}",
    "android.annotation.NonNull": "public @interface NonNull {}",
    "androidx.annotation.NonNull": "public @interface NonNull {}",
    "androidx.annotation.Nullable": "public @interface Nullable {}",
    "androidx.annotation.VisibleForTesting": "public @interface VisibleForTesting {}",
    "com.android.internal.annotations.VisibleForTesting": "public @interface VisibleForTesting {}",
    "android.net.MacAddress": """
        public final class MacAddress {
            private final byte[] address;
            private MacAddress(byte[] address) { this.address = address.clone(); }
            public static MacAddress fromBytes(byte[] address) {
                if (address.length != 6) throw new IllegalArgumentException("Expected Ethernet MAC");
                return new MacAddress(address);
            }
            public byte[] toByteArray() { return address.clone(); }
        }
    """,
    "android.net.IpPrefix": """
        public final class IpPrefix {
            public IpPrefix(String cidr) {}
            public IpPrefix(java.net.InetAddress address, int prefixLength) {}
        }
    """,
    "android.net.InetAddresses": """
        public final class InetAddresses {
            public static java.net.InetAddress parseNumericAddress(String address) {
                if (!address.matches("[0-9.]+|[0-9a-fA-F:]+:[0-9a-fA-F:]*")) {
                    throw new IllegalArgumentException("Expected numeric address");
                }
                try {
                    return java.net.InetAddress.getByName(address);
                } catch (java.net.UnknownHostException e) {
                    throw new IllegalArgumentException(e);
                }
            }
        }
    """,
    "android.util.Log": """
        public final class Log {
            public static void d(String tag, String message) {}
            public static void e(String tag, String message) {}
            public static void w(String tag, String message) {}
            public static void wtf(String tag, String message, Throwable error) {
                throw new AssertionError(message, error);
            }
        }
    """,
    "android.os.Parcel": """
        public final class Parcel {
            public void writeByteArray(byte[] value) { throw new UnsupportedOperationException(); }
            public void writeBoolean(boolean value) { throw new UnsupportedOperationException(); }
            public void writeInt(int value) { throw new UnsupportedOperationException(); }
            public byte[] createByteArray() { throw new UnsupportedOperationException(); }
            public boolean readBoolean() { throw new UnsupportedOperationException(); }
            public int readInt() { throw new UnsupportedOperationException(); }
        }
    """,
}

DISPATCHER = """
final class Dhcp6PacketDispatcher {
    interface MessageHandler { void handleMessage(Dhcp6Packet packet, Inet6Address dst); }
    record Transmission(long time, Dhcp6AddrRegInformPacket packet) {}
    final List<Transmission> tx = new ArrayList<>();
    MessageHandler registered;

    void registerHandler(MessageHandler handler, byte type) {
        AddrRegReplay.require(type == 37, "Tracker registers for ADDR-REG-REPLY");
        registered = handler;
    }

    void unregisterHandler(MessageHandler handler) {
        AddrRegReplay.require(handler == registered, "Only the registered handler can unregister");
        registered = null;
    }

    void transmitPacket(ByteBuffer buffer, Inet6Address src) {
        tx.add(new Transmission(SystemClock.now, WireReplay.decodeTrackerInform(buffer, src)));
    }

    void postReply(Dhcp6AddrRegInformPacket packet) {
        registered.handleMessage(WireReplay.replyTo(packet), packet.mIaAddress);
    }
}

"""


def pinned_sources(connectivity):
    for record in (HERE / "connectivity-blobs.txt").read_text().splitlines():
        expected, relative = record.split(maxsplit=1)
        path = connectivity / relative
        source = path.read_bytes()
        blob = hashlib.sha1(f"blob {len(source)}\0".encode() + source).hexdigest()
        if blob != expected:
            raise ValueError(f"Connectivity source differs from pinned blob: {path}")
        yield str(path)


def stub_sources(root):
    for name, body in STUBS.items():
        package, class_name = name.rsplit(".", 1)
        path = root.joinpath(*package.split("."), f"{class_name}.java")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"package {package};\n{body}\n", encoding="utf-8")
        yield str(path)


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Address-registration harness layout changed: {before}")
    return source.replace(before, after)


def run_tracker(root, classes, radio, java):
    # Adapt a temporary copy. Keep the original harness's tracker extraction,
    # controls, alarms and assertions around the production encoder and decoder.
    template = (ADDRREG / "AddrRegReplay.java.in").read_text()
    first = template.index("class Dhcp6Packet {")
    last = template.index("public final class AddrRegReplay {", first)
    template = f"package {PACKAGE};\nimport android.net.MacAddress;\n" + (
        template[:first] + DISPATCHER + template[last:]
    )
    template = replace_once(template, "final Object macAddr = new Object();",
                            "final MacAddress macAddr = WireReplay.clientMac();")
    template = re.sub(r"new Dhcp6AddrRegReplyPacket\((\w+)\)", r"WireReplay.replyTo(\1)", template)
    fields = {"transId": "getTransactionId()", "preferred": "mPreferred",
              "valid": "mValid", "elapsedCentiseconds": "mElapsedTime"}
    template = re.sub(r"\.(transId|preferred|valid|elapsedCentiseconds)\b",
                      lambda match: "." + fields[match[1]], template)
    template += """
final class TrackerWireMain {
    public static void main(String[] args) {
        AddrRegReplay.main(args);
        WireReplay.printTrackerCounts();
    }
}
"""
    (root / "AddrRegReplay.java.in").write_text(template, encoding="utf-8")

    runner = (ADDRREG / "replay.py").read_text()
    runner = replace_once(
        runner, "str(source)],", f'"-cp", {str(classes)!r}, "-d", temp, str(source)],',
    )
    runner = replace_once(
        runner, '"-cp", temp, "AddrRegReplay"',
        f'"-cp", temp + {os.pathsep!r} + {str(classes)!r}, "{PACKAGE}.TrackerWireMain"',
    )
    runner = runner.replace('"java"', repr(java))
    path = root / "tracker_replay.py"
    path.write_text(runner, encoding="utf-8")
    subprocess.run([sys.executable, str(path), str(radio)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("connectivity", type=Path, help="Android 17 QPR2 Connectivity checkout")
    parser.add_argument("--radio", type=Path,
                        help="Also exercise tracker traffic from upstream, previous, timeout, net")
    args = parser.parse_args()
    java = shutil.which("java")
    if not java:
        raise SystemExit("OpenJDK 21 is required.")
    with tempfile.TemporaryDirectory(prefix="dhcp6-wire-") as directory:
        root = Path(directory)
        classes = root / "classes"
        sources = [*pinned_sources(args.connectivity), *stub_sources(root)]
        subprocess.run([java, "-m", "jdk.compiler/com.sun.tools.javac.Main",
                        "-d", str(classes), *sources, str(HERE / "WireReplay.java")], check=True)
        subprocess.run([java, "-cp", str(classes), f"{PACKAGE}.WireReplay"], check=True)
        if args.radio:
            run_tracker(root, classes, args.radio.resolve(), java)


if __name__ == "__main__":
    main()
