#!/usr/bin/env python3
"""Stage pinned sources from local Git, verify published blobs, and run host smoke tests."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

BASE = "008444ab4b0b846a884dcbe6de97d8d5cd4e7451"
BATTERY_PRIOR = "060bfa8cdb62efb3359229883a97ad06cfa649a2"
WAKE_PRIOR = "080151fb57a0237e1917680aab92bd17c7d0076d"
SCROLL_BASE = "e4383d5b6508c8114e7d58c5a7e0e9d8197d7394"
SYNC4 = "fd893a2a54e13c15702335a11990f944a9117c6f"
LAUNCHER_BASE = "91b64952f67240db038e90bfeed2c7e297697d9c"
FAST_SCROLL_BASE = "c59b50a73046edb3100a361912e69746cfc61769"
LAUNCHER_PERF = "63a5b821c5c9e3f38f957c61616c4c016bd84e3b"

WIDGET = Path("core/java/android/widget")
LIST_VIEW = WIDGET / "AbsListView.java"
EDITOR_SUPPORT = (
    "core/java/android/os/Handler.java", "core/java/android/view/ViewConfiguration.java",
    "core/res/res/values/integers.xml", "core/res/res/values/arrays.xml",
)
EDGE = WIDGET / "EdgeEffect.java"
SHARED_EDGE = WIDGET / "ScrollStretchEdgeEffect.java"
CONTENT = Path("services/core/java/com/android/server/content")
SCHEDULER = Path("apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java")
CONTROLLERS = SCHEDULER.parent / "controllers"
ALARMS = SCHEDULER.parent.parent / "alarm"
CONTROLLER_TESTS = Path("services/tests/mockingservicestests/src/com/android/server/job/controllers")
ALARM_SERVICE = ALARMS / "AlarmManagerService.java"
ALARM_WINDOW = ALARMS / "AlarmDeliveryWindow.java"
SCHEDULER_OUTPUTS = (
    SCHEDULER, CONTROLLERS / "ConnectivityController.java", CONTROLLERS / "TimeController.java",
    CONTROLLER_TESTS / "ConnectivityControllerTest.java", CONTROLLER_TESTS / "TimeControllerTest.java",
    ALARM_SERVICE, ALARM_WINDOW,
)
SCHEDULER_REPLAY_INPUTS = (
    *SCHEDULER_OUTPUTS[:3], CONTROLLERS / "JobStatus.java", CONTROLLERS / "StateController.java",
)
GNSS = Path("services/core/java/com/android/server/location/gnss")
GNSS_PROVIDER = GNSS / "GnssLocationProvider.java"
ALARM_JNI = Path("apex/jobscheduler/service/jni/com_android_server_alarm_AlarmManagerService.cpp")
ALARM_TEST = CONTROLLER_TESTS.parent.parent / "alarm/AlarmManagerServiceTest.java"
IDLE_REPLAY_INPUTS = (
    CONTROLLERS / "IdleController.java", CONTROLLERS / "FlexibilityController.java",
    *(CONTROLLERS / "idle" / name for name in
      ("DeviceIdlenessTracker.java", "IdlenessListener.java", "IdlenessTracker.java")),
)
IDLE_TEST = CONTROLLER_TESTS / "idle/DeviceIdlenessTrackerTest.java"
WAKE_REPLAYS = {
    "disarm": (ALARM_SERVICE, ALARM_JNI),
    "gnssbatch": (GNSS_PROVIDER,),
    "idledemand": IDLE_REPLAY_INPUTS,
}
WAKE_OUTPUTS = (
    *(path for paths in WAKE_REPLAYS.values() for path in paths), ALARM_TEST, IDLE_TEST,
)
FAST_SCROLL = Path("src/com/android/launcher3/views/RecyclerViewFastScroller.java")
HERE = Path(__file__).resolve().parent


def git(repo, *args):
    # Do not contact the remote when reading a partial clone with missing objects.
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.check_output(["git", "-C", repo, *args], env=env)


def revision(repo, ref):
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()


def export(repo, ref, root, paths, flat=False):
    for path in map(Path, paths):
        data = git(repo, "show", f"{ref}:{path.as_posix()}")
        target = root / (path.name if flat else path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root


def patch_entries(patch):
    entries = {}
    for section in patch.read_text().split("diff --git ")[1:]:
        match = re.match(r"a/(\S+) b/(\S+)\n", section)
        index = re.search(r"^index ([a-f0-9]{40})\.\.([a-f0-9]{40})(?: |$)", section, re.M)
        if not match or not index or match[1] != match[2]:
            raise ValueError(f"Expected a full-index patch without renames: {patch}")
        entries[Path(match[1])] = index.groups()
    if not entries:
        raise ValueError(f"No patch entries: {patch}")
    return entries


def verify_patch(repo, before, after, patch, temp):
    entries = patch_entries(patch)
    original = [path for path, (old, _) in entries.items() if old != "0" * 40]
    source = export(repo, before, temp / "before", original)
    applied = export(repo, before, temp / "applied", original)
    applied.mkdir(parents=True, exist_ok=True)
    git(applied, "apply", "--check", patch)
    git(applied, "apply", patch)
    for path, (old, expected) in entries.items():
        if old != "0" * 40 and git(source, "hash-object", source / path).decode().strip() != old:
            raise ValueError(f"{before}:{path} differs from the patch input blob {old}")
        published = git(repo, "rev-parse", "--verify", f"{after}:{path.as_posix()}").decode().strip()
        actual = git(applied, "hash-object", applied / path).decode().strip()
        if actual != expected or published != expected:
            raise ValueError(
                f"{after}:{path}: expected {expected}, applied {actual}, published {published}"
            )
        print(f"PASS published {path} {published}", flush=True)
    return source


def deliver(fixtures, name, filename):
    directory = fixtures / name
    for path in (directory / filename, directory / "deliver" / filename):
        if path.is_file():
            return path
    raise FileNotFoundError(f"Missing fixture {name}/{filename} under {fixtures}")


def run(script, *args):
    subprocess.run([sys.executable, script, *map(str, args)], check=True)


def handoff_fixture(fixtures, work):
    sources = ("replay.py", "network_activity_handoff.patch", "HandoffReplay.java.in")
    mirror = work / "functional-handoff"
    mirror.mkdir()
    for name in sources:
        content = deliver(fixtures, "activehandoff", name).read_text()
        if name.endswith(".in"):
            marker = '        System.out.println("burst_size,stock_thread_cpu_ns_per_burst,'
            if content.count(marker) != 1:
                raise ValueError("Handoff fixture benchmark boundary changed")
            content = content.split(marker, 1)[0] + "    }\n}\n"
        (mirror / name).write_text(content)
    return mirror / "replay.py"


def verify_final_sync(fixtures, framework, reconnect, perf, work):
    try:
        patch = deliver(fixtures, "sync8", "combined-after-reconnect.patch")
    except FileNotFoundError:
        print("SKIP final sync blobs: sync8/combined-after-reconnect.patch is absent", flush=True)
        return
    verify_patch(framework, reconnect, perf, patch, work)


def published_blob(framework, perf, path, optional=False):
    try:
        return git(framework, "rev-parse", "--verify", "--quiet",
                   f"{perf}:{path.as_posix()}").decode().strip()
    except subprocess.CalledProcessError:
        if not optional:
            raise
        return None


def blob_manifest(fixtures, filename, paths, optional=False):
    try:
        manifest = deliver(fixtures, "smoke4", filename)
    except FileNotFoundError:
        if not optional:
            raise
        return {}
    entries = {}
    for line in manifest.read_text().splitlines():
        match = re.fullmatch(r"([0-9a-f]{40})  (\S+)", line)
        if not match or Path(match[2]) in entries:
            raise ValueError(f"Invalid blob manifest: {manifest}")
        entries[Path(match[2])] = match[1]
    if entries.keys() != set(paths):
        raise ValueError(f"Unexpected paths in blob manifest: {manifest}")
    return entries


def verify_blobs(framework, perf, expected):
    for path, sha in expected.items():
        actual = published_blob(framework, perf, path)
        if actual != sha:
            raise ValueError(f"{perf}:{path}: expected {sha}, published {actual}")
        print(f"PASS published {path} {actual}", flush=True)


def wake_hashes(fixtures, framework, perf):
    if perf == WAKE_PRIOR:
        return {}
    expected = blob_manifest(fixtures, "wakeup-blobs.txt", WAKE_OUTPUTS, optional=True)
    # A selected commit may be staged with only the required source blobs. Detect the
    # wakeup fixes by the new fixture path or any pinned blob and verify every output.
    marker = Path("tools/battery-audit/smoke4/wakeup-blobs.txt")
    if (published_blob(framework, perf, marker, optional=True) is not None
            or any(published_blob(framework, perf, path, optional=True) == sha
                   for path, sha in expected.items())):
        if not expected:
            raise ValueError("Missing smoke4/wakeup-blobs.txt for the selected performance ref")
        return expected
    return {}


def smoke_wakeup_fixes(fixtures, framework, perf, work):
    for name, paths in WAKE_REPLAYS.items():
        roots = [export(framework, ref, work / name / label, paths)
                 for label, ref in (("upstream", BASE), ("prior", WAKE_PRIOR),
                                    ("candidate", perf))]
        arguments = ("--rounds", 1) if name == "disarm" else ()
        run(deliver(fixtures, name, "replay.py"), *roots, *arguments)


def smoke_scheduler(fixtures, framework, perf, wake, work):
    patch = deliver(fixtures, "activehandoff", "network_activity_handoff.patch")
    handoff_outputs = {path: pair[1] for path, pair in patch_entries(patch).items()}
    expected = blob_manifest(fixtures, "jobscheduler-blobs.txt", SCHEDULER_OUTPUTS, optional=True)

    def published(path, optional=False):
        return published_blob(framework, perf, path, optional)

    legacy = all(published(path) == sha for path, sha in handoff_outputs.items())
    if legacy and expected:
        legacy = not any(published(path, optional=True) == sha for path, sha in expected.items())
    handoff = verify_patch(framework, BASE, perf if legacy else BATTERY_PRIOR,
                           patch, work / "activehandoff")
    run(handoff_fixture(fixtures, work), handoff)
    if legacy:
        return
    if not expected:
        raise ValueError("Missing smoke4/jobscheduler-blobs.txt for the selected performance ref")
    if wake:
        expected[ALARM_SERVICE] = wake[ALARM_SERVICE]
    verify_blobs(framework, perf, expected)

    roots = [export(framework, ref, work / label, SCHEDULER_REPLAY_INPUTS)
             for label, ref in (("scheduler-base", BASE), ("scheduler-prior", BATTERY_PRIOR),
                                ("scheduler-candidate", perf))]
    export(framework, BATTERY_PRIOR, roots[1], (ALARM_SERVICE,))
    export(framework, perf, roots[2], (ALARM_SERVICE, ALARM_WINDOW))
    for name in ("activation", "deadlines"):
        run(deliver(fixtures, name, "replay.py"), *roots)

    energy = deliver(fixtures, "energy", "idle_window.py").parent
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", energy], check=True)


def smoke(args, work):
    fw, launcher = args.framework, args.launcher
    perf, lists = revision(fw, args.framework_perf), revision(fw, args.list_perf)
    wake = wake_hashes(args.fixtures, fw, perf)
    if wake:
        verify_blobs(fw, perf, wake)
    launch_perf = revision(launcher, LAUNCHER_PERF)
    sync_perf = revision(fw, SYNC4)
    verify_final_sync(args.fixtures, fw, sync_perf, perf, work / "sync8")

    def fixture(name, filename):
        return deliver(args.fixtures, name, filename)

    def verified(name, filename, repo=fw, before=BASE, after=perf):
        return verify_patch(repo, before, after, fixture(name, filename), work / name / filename)

    stock = verified("stretch4", "0011-standalone-park-held-stretch-both-scroll-views.patch")
    verified("widget4", "test-held-stretch-recording.patch")
    previous = export(fw, SCROLL_BASE, work / "scroll-earlier",
                      (EDGE, WIDGET / "ScrollView.java", "core/java/android/view/View.java"))
    for axis in ("vertical", "horizontal"):
        run(fixture("stretch4", "verify_stretch.py"), stock, previous, "--axis", axis)

    cursor = verified("cursor3", "stop-solid-cursor-blink-loop.patch")
    export(fw, BASE, cursor, EDITOR_SUPPORT)
    run(fixture("cursor3", "replay.py"), cursor)

    list_stock = verified("lists4", "0012-park-held-stretch-in-list-and-grid.patch", after=lists)
    verified("lists4", "0012-list-grid-held-stretch-platform-tests.patch", after=lists)
    helpers = export(fw, lists, work / "list-helpers", (EDGE, SHARED_EDGE), flat=True)
    run(fixture("lists4", "replay.py"), list_stock / LIST_VIEW, helpers)

    dot_patch = "0007-launcher-skip-unchanged-notification-dot-scale.patch"
    verified("launcherframes", dot_patch, launcher, LAUNCHER_BASE, launch_perf)
    dots = export(launcher, LAUNCHER_BASE, work / "dots",
                  patch_entries(fixture("launcherframes", dot_patch)), flat=True)
    run(fixture("launcherframes", "verify_launcher_frames.py"), dots)

    fast = verified("launcher4", "fast-scroller-android-regression.patch",
                    launcher, FAST_SCROLL_BASE, launch_perf)
    fast_stock = export(launcher, LAUNCHER_BASE, work / "fast-scroll-stock", (FAST_SCROLL,))
    run(fixture("launcher4", "verify_fast_scroller_test.py"), fast, fast_stock,
        fixture("everydayframes", "verify_fast_scroll.py").parent)

    gnss = verified("psds", "0001-gnss-retire-obsolete-psds-retries.patch",
                    after=WAKE_PRIOR if wake else perf)
    export(fw, BASE, gnss / GNSS, (GNSS / "ExponentialBackOff.java",), flat=True)
    psds_args = ()
    if wake:
        provider = export(fw, perf, work / "psds-candidate", (GNSS_PROVIDER,), flat=True)
        psds_args = ("--candidate-provider", provider / GNSS_PROVIDER.name)
    run(fixture("psds", "run_host.py"), gnss / GNSS, *psds_args)

    smoke_scheduler(args.fixtures, fw, perf, wake, work)
    if wake:
        smoke_wakeup_fixes(args.fixtures, fw, perf, work)

    sync = verified("sync4", "0001-sync-preserve-bound-adapters.patch", after=sync_perf)
    export(fw, BASE, sync, (CONTENT / "SyncStorageEngine.java", SCHEDULER))
    run(fixture("sync4", "run_host.py"), sync / CONTENT, sync / SCHEDULER,
        fixture("sync3", "0001-sync-preserve-live-adapters-on-reconnect.patch"), "--forks", 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("framework", type=Path, help="local frameworks/base Git checkout")
    parser.add_argument("launcher", type=Path, help="local Launcher3 Git checkout")
    parser.add_argument("--fixtures", type=Path, default=HERE.parent,
                        help="parent of audit fixture directories, default beside smoke4")
    parser.add_argument("--framework-perf", default="refs/remotes/origin/perf/android17-battery")
    parser.add_argument("--list-perf", default="refs/remotes/origin/perf/android17-list-stretch")
    args = parser.parse_args()
    args.fixtures = args.fixtures.resolve()
    with tempfile.TemporaryDirectory(prefix="battery-host-smoke-") as temp:
        smoke(args, Path(temp))
    print("PASS battery-audit host smoke suite")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"FAIL host smoke: {error}") from error
