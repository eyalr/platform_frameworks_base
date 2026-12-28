#!/usr/bin/env python3
"""Compile the unmodified pinned source and its patched overlay for a loopback replay."""

import argparse
import csv
import io
from pathlib import Path
import shutil
import subprocess
import tempfile

from host_stubs import STUBS

HERE = Path(__file__).resolve().parent
PKG = Path("src/java/com/android/internal/net/ipsec/ike")
SOURCES = [
    PKG / "keepalive/IkeNattKeepalive.java",
    PKG / "keepalive/HardwareKeepaliveImpl.java",
    PKG / "keepalive/SoftwareKeepaliveImpl.java",
    PKG / "utils/IkeAlarm.java",
]
TEST_PKG = Path("tests/iketests") / PKG
CONTROLLER = PKG / "net/IkeConnectionController.java"
PATCH_ONLY = [
    CONTROLLER,
    TEST_PKG / "keepalive/IkeNattKeepaliveTest.java",
    TEST_PKG / "net/IkeConnectionControllerTest.java",
    TEST_PKG / "utils/IkeAlarmTest.java",
]
BACKENDS = ("system", "application")
SCENARIOS = [
    "hardware_only",
    "software_only",
    "active_network_error",
    "normal_restart",
    "late_after_drop_open",
    "late_after_drop_closed",
    "late_after_replacement",
    "late_network_after_replacement",
    "pending_offload_error",
    "pending_network_error",
    "pending_replacement_fallback",
    "repeated_migration_fallback",
]

CONTROLS = {
    "hardware_only": ("", "0", "0", "A:50"),
    "software_only": ("A@0;A@50;A@100;A@150", "4", "3", "A:50"),
    "active_network_error": ("", "0", "0", "A:50"),
    "normal_restart": ("B@0;B@50", "2", "1", "A:50;B:50"),
    "repeated_migration_fallback": ("A@0;B@20;C@35;C@85;C@135", "5", "2", "A:50;B:50;C:50"),
}
STOCK_APPLICATION = {
    "late_after_replacement": ("B@0;A@0", "2", "1", "A:50;B:50"),
    "pending_offload_error": ("B@0;C@0;A@0", "3", "1", "A:50"),
    "repeated_migration_fallback": ("A@0;B@20;C@35", "3", "1", "A:50;B:50;C:50"),
}
EXPECTED_STOCK = {
    "late_after_drop_open": ("A@0", "1", "1", "A:50"),
    "late_after_drop_closed": ("", "1", "1", "A:50"),
    "late_after_replacement": ("B@0;A@0;A@50;A@100;A@150", "5", "3", "A:50;B:50"),
    "late_network_after_replacement": ("B@0;B@0", "2", "0", "A:50;B:50"),
    "pending_offload_error": ("B@0;C@0;A@0;A@50;A@100;A@150", "6", "3", "A:50"),
    "pending_network_error": ("B@0;C@0", "2", "0", "A:50"),
    "pending_replacement_fallback": ("B@0;C@0", "2", "0", "A:50"),
}
EXPECTED_CANDIDATE = {
    "late_after_drop_open": ("", "0", "0", "A:50"),
    "late_after_drop_closed": ("", "0", "0", "A:50"),
    "late_after_replacement": ("B@0", "1", "0", "A:50;B:50"),
    "late_network_after_replacement": ("B@0;B@0;B@50;B@100;B@150", "5", "3", "A:50;B:50"),
    "pending_offload_error": ("B@0;C@0", "2", "0", "A:50;C:50"),
    "pending_network_error": ("B@0;C@0", "2", "0", "A:50;C:50"),
    "pending_replacement_fallback": ("B@0;C@0;C@0;C@50;C@100;C@150", "6", "3", "A:50;C:50"),
}


def verify(variants):
    if variants["stock"] != variants["previous"]:
        raise AssertionError("Stock and previous should agree for this pinned dependency")
    fields = ("udp", "schedules", "fires", "hardware_requests")
    for variant in ("stock", "candidate"):
        candidate = variant == "candidate"
        for backend in BACKENDS:
            rows = {row["scenario"]: row for row in variants[variant][backend]}
            expected = CONTROLS | (EXPECTED_CANDIDATE if candidate else EXPECTED_STOCK)
            revoked = ()
            if not candidate and backend == "application":
                expected |= STOCK_APPLICATION
                revoked = STOCK_APPLICATION
            for scenario, counts in expected.items():
                row = rows[scenario]
                actual = tuple(row[field] for field in fields)
                if actual != counts:
                    raise AssertionError(f"{variant} {backend} {scenario}: {actual} != {counts}")
                if int(row["revoked_fires"]) != (scenario in revoked):
                    raise AssertionError(f"{variant} {backend} {scenario}: wrong revoked deliveries")
                if candidate and row["token_revocations"] != "1":
                    raise AssertionError(f"{variant} {backend} {scenario}: token not revoked")
            for scenario in ("late_after_drop_open", "late_after_drop_closed"):
                if int(rows[scenario]["dropped"]) != (not candidate):
                    raise AssertionError(f"{variant} {backend} {scenario}: wrong drop count")
            if int(rows["late_after_drop_closed"]["send_failures"]) != (not candidate):
                raise AssertionError(f"{variant} {backend}: wrong closed-socket failure count")


def controller_teardown(source):
    contents = (source / CONTROLLER).read_text(encoding="utf-8")
    _, method, rest = contents.partition("    private void unregisterResources() {\n")
    keepalive_body, callback, _ = rest.partition("        if (mNetworkCallback != null) {")
    if not method or not callback:
        raise ValueError("Cannot locate keepalive teardown in " + str(source / CONTROLLER))
    return """package replay;
import android.app.PendingIntent;
import com.android.internal.net.ipsec.ike.keepalive.IkeNattKeepalive;
import com.android.internal.net.ipsec.ike.utils.IkeAlarm.IkeAlarmConfig;

final class ControllerTeardown {
    IkeNattKeepalive mIkeNattKeepalive;
    IkeAlarmConfig mKeepaliveAlarmConfig;

    void unregisterResources() {
""" + keepalive_body + """    }
}
"""


def run(source, javac, java, work):
    stubs = work / "stubs"
    stubs.mkdir()
    for relative, contents in STUBS.items():
        path = stubs / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents.lstrip(), encoding="utf-8")
    teardown = stubs / "replay/ControllerTeardown.java"
    teardown.parent.mkdir()
    teardown.write_text(controller_teardown(source), encoding="utf-8")

    classes = work / "classes"
    subprocess.run(
        [javac, "-g:none", "-d", str(classes), str(HERE / "KeepaliveReplay.java")]
        + [str(source / path) for path in SOURCES]
        + [str(path) for path in sorted(stubs.rglob("*.java"))],
        check=True,
    )
    rows = {}
    for backend in BACKENDS:
        result = subprocess.run(
            [java, "-cp", str(classes), "replay.KeepaliveReplay", backend, *SCENARIOS],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
        )
        rows[backend] = list(csv.DictReader(io.StringIO(result.stdout)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="checkout of IPsec at 931e45a1d714")
    parser.add_argument("--javac", default="javac")
    parser.add_argument("--java", default="java")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ike-keepalive-") as temporary:
        root = Path(temporary)
        source = root / "ipsec"
        # Include native-test source so the exact published patch can be checked and applied.
        for path in [*SOURCES, *PATCH_ONLY]:
            destination = source / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args.source / path, destination)
        patch = HERE / "ipsec-keepalive-lifecycle.patch"
        subprocess.run(["git", "apply", "--check", str(patch)], cwd=source, check=True)

        variants = {}
        for variant in ("stock", "previous", "candidate"):
            if variant == "candidate":
                subprocess.run(["git", "apply", str(patch)], cwd=source, check=True)
            work = root / variant
            work.mkdir()
            variants[variant] = run(source, args.javac, args.java, work)

    verify(variants)
    print("variant,backend,scenario,udp,send_failures,deadlines,schedules,cancels,fires,dropped,"
          "revoked_fires,token_revocations,hardware_requests,hardware_stops")
    for variant, backends in variants.items():
        for backend, rows in backends.items():
            for row in rows:
                print(",".join((variant, backend, *row.values())))


if __name__ == "__main__":
    main()
