#!/usr/bin/env python3
"""Apply patch and compare exact reconnect, backoff and namespace-lookup Java code."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
CONTENT = Path("services/core/java/com/android/server/content")
DIGESTS = {
    "SyncManager.java": "a501ba36349a1964ffbaa8d0b05666806e25ad5c51733441053d3a1d07b714e4",
    "SyncStorageEngine.java": "13c076e301d82ec7f31dfd8a1cb5960dfc5276f1e2cb2edd882dff4b97099b9b",
    "JobSchedulerService.java": "3f1b164751af6d8daa3b9d8f7f4636adbf221c944eb499e4792c41e39249f9f9",
}


def get_method(source, signature, optional=False):
    match = re.search(rf"^    {signature} \{{.*?^    }}$", source, re.MULTILINE | re.DOTALL)
    if match is None and not optional:
        raise ValueError(f"Missing source member: {signature}")
    return match[0] if match else ""


def extract_manager(source, name, storage):
    receiver = re.search(r"^    private BroadcastReceiver mConnectivityIntentReceiver =.*?^            \};$",
                         source, re.MULTILINE | re.DOTALL)
    if receiver is None:
        raise ValueError("Missing connectivity receiver")
    methods = [
        receiver[0],
        get_method(source, r"private void clearAllBackoffs\(String why\)"),
        get_method(source, r"private void rescheduleSyncs\(EndPoint target, String why\)"),
        get_method(source, r"private void rescheduleSyncs\(EndPoint target,\n.*?String why\)", True),
        get_method(source, r"private void rescheduleSyncs\(EndPoint target, String why, boolean preserveRunningAdapters\)", True),
        get_method(source, r"private boolean hasRunningSyncAdapterH\(SyncOperation op(?:, ActiveSyncContext onlyContext)?\)", True),
        get_method(source, r"private List<SyncOperation> getAllPendingSyncs\(\)"),
        get_method(source, r"private void postScheduleSyncMessage\(SyncOperation syncOperation, long minDelayMillis\)"),
        get_method(source, r"private void cancelJob\(SyncOperation op, String why\)"),
        get_method(source, r"private void setDelayUntilTime\(EndPoint target, long delayUntilSeconds\)"),
        get_method(source, r"public void clearScheduledSyncOperations\(SyncStorageEngine.EndPoint info\)"),
        get_method(source, r"public void cancelScheduledSyncOperation\(SyncStorageEngine.EndPoint info, Bundle extras\)"),
        get_method(source, r"private void setAuthorityPendingState\(EndPoint info\)"),
    ]
    lookup = re.search(r"^        private ActiveSyncContext findActiveSyncContextH.*?^        }$",
                       source, re.MULTILINE | re.DOTALL)
    if lookup is None:
        raise ValueError("Missing handler's active sync lookup")
    return "\n".join([
        "import java.util.*;",
        f"class {name} extends ManagerFixture {{",
        f"    private final {storage} mSyncStorageEngine = new {storage}();",
        "    StorageFixture storage() { return mSyncStorageEngine; }",
        "    void broadcast() { mConnectivityIntentReceiver.onReceive(null, null); }",
        "    void requestDelay(EndPoint target, long seconds) { setDelayUntilTime(target, seconds); }",
        lookup[0].replace("private ActiveSyncContext", "ActiveSyncContext"),
        *[method.replace("SyncStorageEngine.ClearedBackoffs", "PatchedStorage.ClearedBackoffs")
          .replace("SyncStorageEngine.EndPoint", "EndPoint")
          .replace("SyncStorageEngine.NOT_IN_BACKOFF_MODE", "StorageFixture.NOT_IN_BACKOFF_MODE")
          for method in methods],
        "}",
    ])


def extract_storage(source, name):
    methods = [
        get_method(source, r"public (?:void|boolean|ClearedBackoffs) clearAllBackoffsLocked\(\)"),
        get_method(source, r"static final class ClearedBackoffs", True),
        get_method(source, r"public void setBackoff\(EndPoint info, long nextSyncTime, long nextDelay\)"),
        get_method(source, r"private void setBackoff\(EndPoint info, long nextSyncTime, long nextDelay,\n.*?boolean fromCancellation\)", True),
        get_method(source, r"void resetBackoffAfterCancellation\(EndPoint info\)", True),
        get_method(source, r"private boolean setBackoffLocked\(Account account, int userId, String providerName,\n.*?long nextSyncTime, long nextDelay\)"),
    ]
    return "\n".join([
        f"class {name} extends StorageFixture {{",
        "    private boolean mNeedsFullBackoffReconciliation = true;" if name != "StockStorage" else "",
        *methods, "}",
    ])


def lookup_variants(source):
    enhanced = """            for (ActiveSyncContext asc: mActiveSyncContexts) {
                SyncOperation op = asc.mSyncOperation;
                if (op != null && op.jobId == jobId) {"""
    indexed = """            for (int i = 0, size = mActiveSyncContexts.size(); i < size; i++) {
                ActiveSyncContext asc = mActiveSyncContexts.get(i);
                SyncOperation op = asc.mSyncOperation;
                if (op != null && op.jobId == jobId) {"""
    before_loop = """        int count = 0;
        for (SyncOperation op: ops) {
            if (!op.isPeriodic && op.target.matchesSpec(target)
                    && (!preserveRunningAdapters || !hasRunningSyncAdapterH(op))) {"""
    cached_loop = """        int count = 0;
        final ActiveSyncContext onlyContext =
                preserveRunningAdapters && mActiveSyncContexts.size() == 1
                        ? mActiveSyncContexts.get(0) : null;
        for (SyncOperation op: ops) {
            if (!op.isPeriodic && op.target.matchesSpec(target)
                    && (!preserveRunningAdapters || !hasRunningSyncAdapterH(op, onlyContext))) {"""
    before_helper = """    private boolean hasRunningSyncAdapterH(SyncOperation op) {"""
    cached_helper = """    private boolean hasRunningSyncAdapterH(SyncOperation op, ActiveSyncContext onlyContext) {"""
    before_lookup = """        final ActiveSyncContext context = mSyncHandler.findActiveSyncContextH(op.jobId);
        if (context == null || context.mSyncAdapter == null) {"""
    cached_lookup = """        final ActiveSyncContext context = onlyContext == null
                ? mSyncHandler.findActiveSyncContextH(op.jobId) : onlyContext;
        if (context == null || context.mSyncAdapter == null || context.mSyncOperation == null
                || context.mSyncOperation.jobId != op.jobId) {"""
    for snippet in (enhanced, before_loop, before_helper, before_lookup):
        if source.count(snippet) != 1:
            raise ValueError("Expected the exact original bound-adapter candidate")
    indexed_source = source.replace(enhanced, indexed)
    cached_source = (indexed_source.replace(before_loop, cached_loop)
                     .replace(before_helper, cached_helper).replace(before_lookup, cached_lookup))
    return {"Indexed": indexed_source, "Cached": cached_source}


def pinned_text(path):
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != DIGESTS[path.name]:
        raise SystemExit(f"Source hash mismatch: {path}")
    return source.decode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content_sources", type=Path)
    parser.add_argument("scheduler_source", type=Path)
    parser.add_argument("--lookup-runs", type=int, default=0)
    args = parser.parse_args()
    source_manager = pinned_text(args.content_sources / "SyncManager.java")
    source_storage = pinned_text(args.content_sources / "SyncStorageEngine.java")
    scheduler = get_method(pinned_text(args.scheduler_source),
                           r"private List<JobInfo> getPendingJobsInNamespace\(int uid, @Nullable String namespace\)")
    java = shutil.which("java")
    if not java:
        raise SystemExit("OpenJDK 21 is required.")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]

    with tempfile.TemporaryDirectory(prefix="sync-reconnect-host-") as directory:
        root = Path(directory)
        content = root / CONTENT
        content.mkdir(parents=True)
        manager = content / "SyncManager.java"
        storage = content / "SyncStorageEngine.java"
        fixtures = {
            "Stock.java": extract_manager(source_manager, "Stock", "StockStorage"),
            "StockStorage.java": extract_storage(source_storage, "StockStorage"),
            "Scheduler.java": "\n".join(["import java.util.*;", "class Scheduler extends SchedulerFixture {",
                                         "    List<JobInfo> all() { return getPendingJobsInNamespace(1000, namespace); }",
                                         scheduler, "}"]),
        }
        for variant, (patch_name, storage_name) in {
            "Candidate": ("experimental-sync-exact-backoff-targets.patch", "PatchedStorage"),
            "NoOp": ("experimental-sync-skip-no-op-reconnect-pass.patch", "NoOpStorage"),
            "LiveOnly": ("0001-sync-preserve-live-adapters-on-reconnect.patch", "StockStorage"),
        }.items():
            manager.write_text(source_manager, encoding="utf-8")
            storage.write_text(source_storage, encoding="utf-8")
            patch = str(HERE / patch_name)
            subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
            subprocess.run(["git", "apply", patch], cwd=root, check=True)
            fixtures[f"{variant}.java"] = extract_manager(manager.read_text(), variant, storage_name)
            if storage_name != "StockStorage":
                fixtures[f"{storage_name}.java"] = extract_storage(storage.read_text(), storage_name)
            if variant == "LiveOnly":
                for name, modified in lookup_variants(manager.read_text()).items():
                    fixtures[f"{name}.java"] = extract_manager(modified, name, "StockStorage")
        for name, contents in fixtures.items():
            (root / name).write_text(contents, encoding="utf-8")
        subprocess.run([*compiler, "-d", str(root), str(HERE / "SyncReconnectHost.java"), *fixtures],
                       cwd=root, check=True)
        if args.lookup_runs:
            for trial in range(args.lookup_runs):
                subprocess.run([java, "-Xms128m", "-Xmx128m", "-XX:+UseSerialGC", "-cp", str(root),
                                "SyncReconnectHost", str(trial)], check=True)
        else:
            subprocess.run([java, "-cp", str(root), "SyncReconnectHost"], check=True)


if __name__ == "__main__":
    main()
