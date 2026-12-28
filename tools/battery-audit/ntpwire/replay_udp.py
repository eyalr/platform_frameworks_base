#!/usr/bin/env python3
"""Replay overlapping Android time requests over localhost UDP."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
NET = Path("core/java/android/net")
UTIL = Path("core/java/android/util")
WIRE_BLOBS = {
    NET / "SntpClient.java": "53d12129be482d6ba90911948a367b94c8627453",
    NET / "sntp/Duration64.java": "b8a3d0dc0282df77fe31205255624060a125a5b0",
    NET / "sntp/Timestamp64.java": "1665026e04a8d93606f6b66c7a0559f560c6335c",
}

UDP_STUBS = {
    "android.net.Network": """
        public record Network(String transport) {
            public Network getPrivateDnsBypassingCopy() { return this; }
            public java.net.InetAddress[] getAllByName(String host) throws java.net.UnknownHostException {
                if (!host.equals("127.0.0.1")) { throw new java.net.UnknownHostException(host); }
                return new java.net.InetAddress[] { java.net.InetAddress.getByAddress(new byte[]{127, 0, 0, 1}) };
            }
            public void bindSocket(java.net.DatagramSocket socket) {}
        }""",
    "android.net.TrafficStats": """
        public class TrafficStats {
            public static int getAndSetThreadStatsTag(int tag) { return 0; }
            public static void setThreadStatsTag(int tag) {}
        }""",
    "android.net.EventLogTags": """
        public class EventLogTags {
            public static final java.util.List<String> failures = new java.util.concurrent.CopyOnWriteArrayList<>();
            public static final java.util.concurrent.atomic.AtomicInteger successes = new java.util.concurrent.atomic.AtomicInteger();
            public static void writeNtpFailure(String host, String reason) { failures.add(reason); }
            public static void writeNtpSuccess(String host, long roundTrip, long offset) { successes.incrementAndGet(); }
        }""",
    "android.os.SystemClock": """
        public class SystemClock {
            private static final long start = System.nanoTime();
            public static long elapsedRealtime() { return 1_000_000L + (System.nanoTime() - start) / 1_000_000L; }
        }""",
    "android.text.TextUtils": """
        public class TextUtils {
            public static boolean isEmpty(CharSequence text) { return text == null || text.length() == 0; }
            public static String formatSimple(String format, Object... args) {
                return String.format(java.util.Locale.ROOT, format, args);
            }
        }""",
    "android.util.Slog": """
        public class Slog {
            public static void wtf(String tag, String msg, Throwable cause) { throw new AssertionError(msg, cause); }
        }""",
    "com.android.internal.util.TrafficStatsConstants": """
        public class TrafficStatsConstants { public static final int TAG_SYSTEM_NTP = -191; }""",
}


def checked_stock_sources(root):
    paths = []
    for path, expected in WIRE_BLOBS.items():
        source = root / path
        contents = source.read_bytes()
        git_blob = b"blob " + str(len(contents)).encode("ascii") + b"\0" + contents
        if hashlib.sha1(git_blob).hexdigest() != expected:
            raise ValueError(f"Unexpected Android 17 QPR2 source blob for {source}")
        paths.append(source)
    return paths


def run(tree, variant, wire_sources, fixture_dir, rounds):
    from host_stubs import STUBS
    from replay import GNSS, TIME_SERVICE, service_engine

    with tempfile.TemporaryDirectory(prefix="ntp-udp-") as temp:
        root = Path(temp)
        types = STUBS | UDP_STUBS
        del types["android.net.SntpClient"]
        sources = list(wire_sources)
        for name, body in types.items():
            path = root / (name.replace(".", "/") + ".java")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"package {name.rsplit('.', 1)[0]};\n{body}\n", encoding="utf-8")
            sources.append(path)
        engine = root / TIME_SERVICE.name
        engine.write_text(service_engine((tree / TIME_SERVICE).read_text(encoding="utf-8")),
                          encoding="utf-8")
        sources += [tree / UTIL / name for name in ("NtpTrustedTime.java", "TrustedTime.java")]
        sources += [tree / GNSS / name for name in (
            "NetworkTimeHelper.java", "NtpNetworkTimeHelper.java", "ExponentialBackOff.java",
        )]
        sources += [engine, fixture_dir / "GnssFixture.java", HERE / "NtpUdpReplay.java"]
        subprocess.run(["javac", "-d", str(root), *map(str, sources)], check=True)
        subprocess.run(["java", "-cp", str(root), "com.android.server.timedetector.NtpUdpReplay",
                        variant, str(rounds)], check=True, timeout=60 + 4 * rounds)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wire_root", type=Path, help="Pinned QPR2 checkout or exported wire sources")
    parser.add_argument("upstream", type=Path)
    parser.add_argument("previous", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--fixtures", type=Path, default=HERE.with_name("ntp"))
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100:
        parser.error("--rounds must be from 1 to 100")

    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.fixtures.resolve()))

    wire_sources = checked_stock_sources(args.wire_root)
    print("variant,scenario,rounds,requests,replies,client_successes,client_failures", flush=True)
    for variant in ("upstream", "previous", "candidate"):
        run(getattr(args, variant), variant, wire_sources, args.fixtures, args.rounds)


if __name__ == "__main__":
    main()
