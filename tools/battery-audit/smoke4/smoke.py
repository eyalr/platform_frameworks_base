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
GNSS = Path("services/core/java/com/android/server/location/gnss")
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


def smoke(args, work):
    fw, launcher = args.framework, args.launcher
    perf, lists = revision(fw, args.framework_perf), revision(fw, args.list_perf)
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

    gnss = verified("psds", "0001-gnss-retire-obsolete-psds-retries.patch")
    export(fw, BASE, gnss / GNSS, (GNSS / "ExponentialBackOff.java",), flat=True)
    run(fixture("psds", "run_host.py"), gnss / GNSS)

    handoff = verified("activehandoff", "network_activity_handoff.patch")
    run(handoff_fixture(args.fixtures, work), handoff)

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
