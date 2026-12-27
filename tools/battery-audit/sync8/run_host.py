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
    "SyncOperation.java": "1f10b9bac36c08e2c90577245ffcdd5859b468cfa041166f416caa5819f4593e",
    "SyncManager.java": "a501ba36349a1964ffbaa8d0b05666806e25ad5c51733441053d3a1d07b714e4",
    "SyncStorageEngine.java": "13c076e301d82ec7f31dfd8a1cb5960dfc5276f1e2cb2edd882dff4b97099b9b",
    "JobSchedulerService.java": "3f1b164751af6d8daa3b9d8f7f4636adbf221c944eb499e4792c41e39249f9f9",
}


def get_method(source, signature, optional=False):
    match = re.search(rf"^    {signature} \{{.*?^    }}$", source, re.MULTILINE | re.DOTALL)
    if match is None and not optional:
        raise ValueError(f"Missing source member: {signature}")
    return match[0] if match else ""


def extract_manager(source, name, storage, decoder):
    receiver = re.search(r"^    private BroadcastReceiver mConnectivityIntentReceiver =.*?^            \};$",
                         source, re.MULTILINE | re.DOTALL)
    if receiver is None:
        raise ValueError("Missing connectivity receiver")
    methods = [
        receiver[0],
        get_method(source, r"(?:private )?void clearAllBackoffs\(String why\)"),
        get_method(source, r"private void rescheduleSyncs\(EndPoint target, String why\)"),
        get_method(source, r"private void rescheduleSyncs\(EndPoint target,\n.*?String why\)", True),
        get_method(source, r"private void rescheduleSyncs\(EndPoint target, String why, (?:boolean preserveRunningAdapters|long boundSyncJobIdMask)\)", True),
        get_method(source, r"private long getBoundSyncJobIdMaskH\(\)", True),
        get_method(source, r"private boolean hasRunningSyncAdapterH\(SyncOperation op(?:, ActiveSyncContext onlyContext)?\)", True),
        get_method(source, r"private List<SyncOperation> getAllPendingSyncs\(\)"),
        get_method(source, r"private List<SyncOperation> getAllPendingSyncs\(boolean excludePeriodic\)", True),
        get_method(source, r"private List<SyncOperation> getAllPendingSyncs\(boolean excludePeriodic,\n[^\n]*(?:String matchingKey|SyncOperation matchingOperation)\)", True),
        get_method(source, r"(?:private )?void postScheduleSyncMessage\(SyncOperation syncOperation, long minDelayMillis\)"),
        get_method(source, r"private void cancelJob\(SyncOperation op, String why\)"),
        get_method(source, r"void scheduleSyncOperationH\(SyncOperation syncOperation, long minDelay\)"),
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
        '    void ordinarySweep() { rescheduleSyncs(EndPoint.USER_ALL_PROVIDER_ALL_ACCOUNTS_ALL, "ordinary fixture"); }',
        "    StorageFixture storage() { return mSyncStorageEngine; }",
        "    void broadcast() { mConnectivityIntentReceiver.onReceive(null, null); }",
        "    void requestDelay(EndPoint target, long seconds) { setDelayUntilTime(target, seconds); }",
        lookup[0].replace("private ActiveSyncContext", "ActiveSyncContext"),
        *[method.replace("SyncStorageEngine.ClearedBackoffs", "PatchedStorage.ClearedBackoffs")
          .replace("SyncStorageEngine.EndPoint", "EndPoint")
          .replace("SyncOperation.maybeCreateFromJobExtras", f"{decoder}.maybeCreateFromJobExtras")
          .replace("SyncOperation.isPeriodicSyncJob", f"{decoder}.isPeriodicSyncJob")
          .replace("SyncOperation.isSyncJob", f"{decoder}.isSyncJob")
          .replace("SyncStorageEngine.NOT_IN_BACKOFF_MODE", "StorageFixture.NOT_IN_BACKOFF_MODE")
          for method in methods],
        "}",
    ])


def extract_decoder(source, name, formatter=0):
    methods = [
        get_method(source, r"static SyncOperation maybeCreateFromJobExtras\(PersistableBundle jobExtras\)"),
        get_method(source, r"static boolean isSyncJob\(PersistableBundle jobExtras\)", True),
        get_method(source, r"static boolean isPeriodicSyncJob\(PersistableBundle jobExtras\)", True),
        get_method(source, r"static SyncOperation maybeCreateFromJobExtras\(PersistableBundle jobExtras,\n.*?boolean skipPeriodic\)", True),
    ]
    methods += [
        get_method(source, r"static SyncOperation maybeCreateFromJobExtras\(PersistableBundle jobExtras,\n[^\n]*boolean skipPeriodic, (?:@Nullable )?(?:String matchingKey|SyncOperation matchingOperation)\)", True),
        get_method(source, r"private static boolean canMatchKey\(SyncOperation requested, String provider,\n[^\n]*String accountName, int userId\)", True),
        get_method(source, r"private static boolean hasKeyPrefix\(String key, String provider, String accountName\)", True),
    ]
    constants = "\n".join(re.findall(r'^    private static final String KEY_(?:PROVIDER|ACCOUNT_NAME|USER) = .*?;$',
                                      source, re.MULTILINE))
    return ("import java.util.Objects;\nclass " + name + " {\n    static final int NO_JOB_ID = -1;\n"
            + constants + "\n" + "\n".join(methods).replace("SyncStorageEngine.EndPoint", "EndPoint")
            .replace("new SyncOperation(target,", f"new SyncOperation({formatter}, target,")
            + "\n}\n")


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


def pinned_text(path):
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != DIGESTS[path.name]:
        raise SystemExit(f"Source hash mismatch: {path}")
    return source.decode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content_sources", type=Path)
    parser.add_argument("scheduler_source", type=Path)
    parser.add_argument("reconnect_patch", type=Path)
    parser.add_argument("periodic_patch", type=Path)
    parser.add_argument("--forks", type=int, default=3)
    parser.add_argument("prefix_patch", type=Path)
    parser.add_argument("--focused-c2", action="store_true")
    parser.add_argument("profile_patch", type=Path)
    args = parser.parse_args()
    source_manager = pinned_text(args.content_sources / "SyncManager.java")
    source_operation = pinned_text(args.content_sources / "SyncOperation.java")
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
        operation = content / "SyncOperation.java"
        operation.write_text(source_operation, encoding="utf-8")
        manager.write_text(source_manager, encoding="utf-8")
        command = ["git", "apply", "--exclude=*Test.java"]
        def apply_patch(path):
            for flags in (["--check"], []):
                subprocess.run([*command, *flags, str(path)], cwd=root, check=True)
        apply_patch(args.reconnect_patch.resolve())
        baseline = manager.read_text()
        apply_patch(args.periodic_patch.resolve())
        prior = manager.read_text()
        prior_operation = operation.read_text()
        apply_patch(args.prefix_patch.resolve())
        prefix = manager.read_text()
        prefix_operation = operation.read_text()
        manager.write_text(baseline, encoding="utf-8")
        operation.write_text(source_operation, encoding="utf-8")
        apply_patch(args.profile_patch.resolve())
        profile = manager.read_text()
        profile_operation = operation.read_text()
        manager.write_text(baseline, encoding="utf-8")
        operation.write_text(source_operation, encoding="utf-8")
        apply_patch(HERE / "combined-after-reconnect.patch")
        candidate = manager.read_text()
        candidate_operation = operation.read_text()
        fixtures = {
            "Aosp.java": extract_manager(source_manager, "Aosp", "StockStorage", "AospDecode"),
            "AospDecode.java": extract_decoder(source_operation, "AospDecode"),
            "BaseA.java": extract_manager(baseline, "BaseA", "StockStorage", "BaseDecode"),
            "BaseB.java": extract_manager(baseline, "BaseB", "StockStorage", "BaseDecodeRepeat"),
            "Prior.java": extract_manager(prior, "Prior", "StockStorage", "PriorDecode"),
            "PriorDecode.java": extract_decoder(prior_operation, "PriorDecode"),
            "Prefix.java": extract_manager(prefix, "Prefix", "StockStorage", "PrefixDecode"),
            "PrefixDecode.java": extract_decoder(prefix_operation, "PrefixDecode", 1),
            "FormatOn5.java": extract_manager(prior, "FormatOn5", "StockStorage", "FormatOn5Decode"),
            "FormatOn5Decode.java": extract_decoder(prior_operation, "FormatOn5Decode", 2),
            "FormatOnly.java": extract_manager(baseline, "FormatOnly", "StockStorage", "FormatOnlyDecode"),
            "FormatOnlyDecode.java": extract_decoder(source_operation, "FormatOnlyDecode", 2),
            "Profile.java": extract_manager(profile, "Profile", "StockStorage", "ProfileDecode"),
            "ProfileDecode.java": extract_decoder(profile_operation, "ProfileDecode", 2),
            "Candidate.java": extract_manager(candidate, "Candidate", "StockStorage", "CandidateDecode"),
            "BaseDecode.java": extract_decoder(source_operation, "BaseDecode"),
            "BaseDecodeRepeat.java": extract_decoder(source_operation, "BaseDecodeRepeat"),
            "CandidateDecode.java": extract_decoder(candidate_operation, "CandidateDecode", 3),
            "StockStorage.java": extract_storage(source_storage, "StockStorage"),
            "Scheduler.java": "\n".join(["import java.util.*;", "class Scheduler extends SchedulerFixture {",
                                         "    List<JobInfo> all() { return getPendingJobsInNamespace(1000, namespace); }",
                                         scheduler, "}"]),
        }
        host = (HERE / "SyncReconnectHost.java").read_text()
        key_methods = [
            *re.findall(r'^    private static final String KEY_(?:PROVIDER|ACCOUNT_NAME|USER) = .*?;$',
                        candidate_operation, re.MULTILINE),
            get_method(profile_operation, r"private String toKey\(\)").replace("private String toKey", "String chainedKey"),
            get_method(candidate_operation, r"private String toKey\(\)").replace("private String toKey", "String sizedKey"),
            get_method(prefix_operation, r"private String toKey\(\)").replace("private String toKey", "String sharedConcatKey"),
            get_method(source_operation, r"private String toKey\(\)").replace("private String toKey", "String stockKey"),
            get_method(source_operation, r"static void extrasToStringBuilder\(Bundle bundle, StringBuilder sb\)"),
        ]
        fixtures["SyncReconnectHost.java"] = host.replace("    // EXTRACT_KEY", "\n".join(key_methods))
        for name, contents in fixtures.items():
            (root / name).write_text(contents, encoding="utf-8")
        subprocess.run([*compiler, "-d", str(root), *fixtures],
                       cwd=root, check=True)
        for trial in range(args.forks):
            jvm_flags = ["-Xbatch", "-XX:-TieredCompilation", "-XX:CompileThreshold=1000",
                         "-XX:+PerfDisableSharedMem"] if args.focused_c2 else []
            host_args = ["focus"] if args.focused_c2 else []
            subprocess.run([java, "-Xms128m", "-Xmx128m", "-XX:+UseSerialGC", *jvm_flags,
                            "-cp", str(root), "SyncReconnectHost", str(trial), *host_args],
                           check=True)


if __name__ == "__main__":
    main()
