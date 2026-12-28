#!/usr/bin/env python3
"""Run the pinned host harnesses and export their observed event timelines."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from replay import COHORTS, FEATURES


NTP_PATHS = (
    ("core/java/android/util/NtpTrustedTime.java", "c84046006fd5c8efddfa4c39a10deb33b8db44e26e326987404a2afbeebba461"),
    ("core/java/android/util/TrustedTime.java", "02ca19d2c9778a0a7c5b4e5bd81e7371406f58a1ebe952a053472c2fa92c95f7"),
    ("services/core/java/com/android/server/location/gnss/NtpNetworkTimeHelper.java", "e9c216635284fa3702010b9239f95dba1e69be731715bc7cbe883bedc8959316"),
    ("services/core/java/com/android/server/location/gnss/NetworkTimeHelper.java", "38729336b7e459addfb51016a3b983c1136a73559c8cdf32cde0aa9aefd03b78"),
    ("services/core/java/com/android/server/location/gnss/ExponentialBackOff.java", "46a1be0f9da17891cc3722e5c7a01ea3fd709ae5f7edcb944ee25ff926048f42"),
    ("services/core/java/com/android/server/timedetector/NetworkTimeUpdateService.java", "e690643b63db5745c33840e3adc8f739f77086b7de97aa2529b9f0b13d85cbfe"),
)
IPSEC_STOCK = {
    "keepalive/IkeNattKeepalive.java": "bb2f92c1fbba82c98a3d2596950151c1a09b9f65",
    "keepalive/HardwareKeepaliveImpl.java": "5433a80300a50c434259a78062eb89a4bfcaac7b",
    "keepalive/SoftwareKeepaliveImpl.java": "b0e0309f40dc845bd703c434554b3aa00f4e01d2",
    "utils/IkeAlarm.java": "7cf106abb83f683827908b6fb73b1487bda8af34",
    "net/IkeConnectionController.java": "7d6a2d9544dbebc3e59da2064cc46a50b6d9880f",
}


def run(program, *args):
    return subprocess.run(
        [sys.executable, "-B", str(program), *map(str, args)],
        check=True, stdout=subprocess.PIPE, text=True, timeout=180,
    ).stdout


def replace(path, anchor, replacement):
    text = path.read_text()
    if text.count(anchor) != 1:
        raise ValueError(f"Expected one fixture instrumentation anchor in {path}: {anchor!r}")
    path.write_text(text.replace(anchor, replacement))


def trace_sync(root, args):
    folder = root / "periodicsync"
    replace(folder / "run_host.py", "                scenario, metrics = row.split(maxsplit=1)",
            "                if row.startswith('MIXED,'):\n"
            "                    continue\n"
            "                scenario, metrics = row.split(maxsplit=1)")
    call = "                    replay(manager, scenario, candidate, app, cycle);"
    replace(folder / "SyncReplay.java", call, """                    final int packetStart = manager.packets.size();
                    final int startCount = manager.starts.size();
                    final int cancelCount = manager.cancelCount;
                    final int completedCount = manager.completed.size();
""" + call + """
                    if (app == 0 && cycle == 0) {
                        long origin = manager.opportunities.getLast();
                        for (Packet packet : manager.packets.subList(packetStart, manager.packets.size())) {
                            System.out.printf("MIXED,event,%s,%s,%d,0,%d,cellular,chunk%n",
                                    args[0], scenario, packet.time() - origin, CHUNK);
                        }
                        System.out.printf("MIXED,work,%s,%s,starts=%d;cancels=%d;completions=%d%n",
                                args[0], scenario, manager.starts.size() - startCount,
                                manager.cancelCount - cancelCount, manager.completed.size() - completedCount);
                    }""")
    output = run(folder / "run_host.py", args.upstream, args.sync_prior, args.candidate)
    return output, {v: output.split(f"{v} ", 1)[1].splitlines()[0].split()
                    for v in ("upstream", "fork", "candidate")}


def trace_psds(root, args):
    folder = root / "mobiledata"
    java = folder / "MobileDataReplay.java"
    replace(java, '        int bytes = cellular.stream().mapToInt(Fixture.Transfer::bytes).sum();', """
        for (Fixture.Transfer transfer : fixture.transfers) {
            System.out.printf("MIXED,event,%s,%s,%d,%d,%d,%s,download%n",
                    version, scenario, transfer.elapsed() - CELLULAR_EVENT_MS,
                    transfer.transport().equals("cellular") ? CELLULAR_TRANSFER_MS : 0,
                    transfer.bytes(), transfer.transport());
        }
        System.out.printf("MIXED,work,%s,%s,downloads=%d;injections=%d;download_locks=%d;event_locks=%d%n",
                version, scenario, fixture.downloads.size(), fixture.injected.size(),
                fixture.mDownloadPsdsWakeLock.acquires, fixture.mWakeLock.acquires);
        int bytes = cellular.stream().mapToInt(Fixture.Transfer::bytes).sum();""".lstrip("\n"))
    for method, label in (("freshOfflineDemand", "fresh_offline_demand"),
                          ("priorFailure", "prior_failure_recovery")):
        signature = f"    private static void {method}(Fixture fixture) {{"
        replace(java, signature, signature.replace("Fixture fixture", "Fixture fixture, String version"))
        begin = f"    private static void {method}("
        old = java.read_text().split(begin, 1)[1].split("\n    }", 1)[0]
        replace(java, begin + old, begin + old + f'\n        printTraffic("{label}", version, fixture);')
        call = f"        {method}(factory.get());"
        replace(java, call, call.replace("factory.get()", "factory.get(), version"))
    return run(folder / "replay.py", args.upstream, args.psds_prior, args.candidate)


def trace_ntp(root, args):
    for path, expected in NTP_PATHS:
        for tree in (args.ntp_upstream, args.ntp_prior):
            if hashlib.sha256((tree / path).read_bytes()).hexdigest() != expected:
                raise ValueError(f"NTP stock/prior hash mismatch: {tree / path}")
    folder = root / "ntp"
    java = folder / "NtpReplay.java"
    anchor = "        return time.queries;"
    replace(java, anchor, """        if (mode == Mode.FIRST_FAILED && !gnssFirst) {
            long reference = time.getCachedTimeResult().getElapsedRealtimeMillis();
            expect(gnss.injections, List.of(reference));
            // The detector may see GNSS's new sample after its own failure, or it
            // may have already scheduled the retry by the time GNSS publishes it.
            if (callbacks.suggestions.isEmpty()) {
                expect(callbacks.scheduled, BOOT + SHORT);
                SystemClock.now = callbacks.scheduled;
                engine.refreshAndRescheduleIfRequired(detectorNetwork, "retry", callbacks);
            }
            expect(time.queries.size(), 2);
            expect(callbacks.suggestions, gnss.injections);
            expect(callbacks.scheduled, reference + NORMAL);
        }
        String scenario = String.format("%s_%s_%s_%s_%s", mode,
                gnssFirst ? "gnss" : "detector", firstNetwork.transport(),
                secondNetwork.transport(), staleCache ? "stale" : "empty");
        emitTrace(scenario, time, gnss, callbacks);
""" + anchor)
    main = "    public static void main(String[] args) throws Exception {"
    replace(java, main, """    private static String variant;

    private static void emitTrace(String scenario, Time time, GnssFixture gnss, Callbacks callbacks) {
        for (Query query : time.queries) {
            System.out.printf("MIXED,event,%s,%s,%d,0,48,%s,%s%n", variant, scenario,
                    query.started() - BOOT, query.network().transport(),
                    query.success() ? "request" : "request_timeout");
            if (query.success()) {
                System.out.printf("MIXED,event,%s,%s,%d,0,48,%s,reply%n", variant,
                        scenario, query.finished() - BOOT, query.network().transport());
            }
        }
        System.out.printf("MIXED,work,%s,%s,queries=%d;gnss_injections=%d;suggestions=%d%n",
                variant, scenario, time.queries.size(), gnss.injections.size(),
                callbacks.suggestions.size());
    }

    private static void solo() throws Exception {
        SystemClock.now = BOOT;
        Time time = new Time();
        time.defaultNetwork = CELL;
        time.outcomes.add(new Outcome(true, 0));
        GnssFixture gnss = new GnssFixture(time, () -> time.defaultNetwork, false);
        Callbacks callbacks = new Callbacks();
        engine(time).refreshAndRescheduleIfRequired(CELL, "single request", callbacks);
        gnss.demand();
        gnss.finish();
        expect(time.queries.size(), 1);
        expect(callbacks.suggestions, List.of(SystemClock.now));
        expect(gnss.injections, callbacks.suggestions);
        emitTrace("solo_cellular", time, gnss, callbacks);
    }

""" + main + """
        variant = args[0];""")
    replace(java, "        offlineAndFresh();", "        offlineAndFresh();\n        solo();")
    # One round per built-in tail is enough to cover both worker orders and empty caches.
    # This extra run captures the warm stale success branch separately.
    replace(java, "        for (boolean gnssFirst : List.of(false, true)) {\n"
                  "            overlap(gnssFirst, WIFI, CELL, Mode.FIRST_FAILED, candidate, true);",
            "        overlap(true, WIFI, CELL, Mode.FRESH, candidate, true);\n"
            "        for (boolean gnssFirst : List.of(false, true)) {\n"
            "            overlap(gnssFirst, WIFI, CELL, Mode.FIRST_FAILED, candidate, true);")
    return run(folder / "replay.py", args.ntp_upstream, args.ntp_prior, args.candidate, "--rounds", 1)


def trace_keepalive(root, args):
    for path, expected in IPSEC_STOCK.items():
        data = (args.ipsec / "src/java/com/android/internal/net/ipsec/ike" / path).read_bytes()
        if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != expected:
            raise ValueError(f"IPsec stock source hash mismatch for {path}")
    output = run(root / "keepalive/run_host.py", args.ipsec)
    return list(csv.DictReader(io.StringIO(output)))


def parse(output, scenarios=None):
    groups = {}
    unique = set()
    versions = {"upstream": "upstream", "fork": "prior", "previous": "prior",
                "candidate": "candidate", "new": "candidate"}
    for line in output.splitlines():
        if not line.startswith("MIXED,"):
            continue
        _, kind, version, scenario, *fields = line.split(",")
        if scenarios is not None and scenario not in scenarios:
            continue
        key = version, scenario, kind, *fields
        if key in unique:
            # The NTP host reruns the same deterministic scenarios for each tail.
            continue
        unique.add(key)
        group = groups.setdefault(versions[version], {}).setdefault(scenario, {"events": [], "work": {}})
        if kind == "event":
            elapsed, duration, payload, transport, label = fields
            group["events"].append([int(elapsed), int(duration), int(payload), transport, label])
        else:
            if group["work"]:
                raise ValueError(f"Repeated inconsistent work records for {version}/{scenario}")
            group["work"] = {key: int(value) for key, value in
                            (metric.split("=") for metric in fields[0].split(";"))}
    return groups


def parse_ntp(output):
    # The host still runs the cleared-cache controls. The first consumer can observe
    # the sample before or after the other worker clears it, and the replay uses
    # neither ordering. Export only NTP cases selected by the modeled cohorts.
    ntp_index = FEATURES.index("ntp")
    selected = {cases[ntp_index] for cases in COHORTS.values()} - {None}
    records = parse(output, selected)
    for version in ("upstream", "prior", "candidate"):
        if records.get(version, {}).keys() != selected:
            raise ValueError(f"Missing mixed-replay NTP cases for {version}")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    for arg in ("upstream", "sync-prior", "psds-prior", "ntp-upstream", "ntp-prior", "ipsec", "wire"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    fixtures = args.candidate / "tools/battery-audit"
    with tempfile.TemporaryDirectory(prefix="mixed-radio-") as tmp:
        root = Path(tmp) / "snapshot" / "tools" / "battery-audit"
        for dirname in ("periodicsync", "mobiledata", "psds", "ntp", "ntpwire", "keepalive"):
            shutil.copytree(fixtures / dirname, root / dirname)
        sync, sync_hashes = trace_sync(root, args)
        psds = trace_psds(root, args)
        ntp = trace_ntp(root, args)
        keepalive = trace_keepalive(root, args)
        wire = run(root / "ntpwire/replay_udp.py", args.wire, args.ntp_upstream,
                   args.ntp_prior, args.candidate, "--rounds", 3).strip()
    payload = {
        "sync": parse(sync), "ntp": parse_ntp(ntp), "psds": parse(psds),
        "keepalive": keepalive, "ntpwire": list(csv.DictReader(io.StringIO(wire))),
        "source_hashes": {
            "sync_sha256": sync_hashes,
            "ntp_sha256": {
                variant: {path: hashlib.sha256((tree / path).read_bytes()).hexdigest()
                          for path, _ in NTP_PATHS}
                for variant, tree in (("upstream", args.ntp_upstream), ("prior", args.ntp_prior),
                                      ("candidate", args.candidate))
            },
            "psds_sha256": {
                variant: hashlib.sha256((tree / "services/core/java/com/android/server/location/gnss/"
                                         "GnssLocationProvider.java").read_bytes()).hexdigest()
                for variant, tree in (("upstream", args.upstream), ("prior", args.psds_prior),
                                      ("candidate", args.candidate))
            },
            "ipsec_stock_git_blobs": IPSEC_STOCK,
            "ipsec_candidate_patch_sha256": hashlib.sha256(
                (fixtures / "keepalive/ipsec-keepalive-lifecycle.patch").read_bytes()).hexdigest(),
        },
    }
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
