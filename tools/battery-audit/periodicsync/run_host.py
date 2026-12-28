#!/usr/bin/env python3
"""Compile pinned SyncManager paths with real SyncOperation and SyncJobService on a host."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CONTENT = Path("services/core/java/com/android/server/content")
FILES = ("SyncManager.java", "SyncOperation.java", "SyncJobService.java")

PINNED_BASELINES = {
    "upstream": (
        "a501ba36349a1964ffbaa8d0b05666806e25ad5c51733441053d3a1d07b714e4",
        "1f10b9bac36c08e2c90577245ffcdd5859b468cfa041166f416caa5819f4593e",
        "8b8199f7de8f7ad42620d1560d9b312b0e2d623fe333c2e7dbfda2990a170997",
    ),
    "fork": (
        "5cfd272d51e96e1c8790f41b7c90eea20095099cecbc537c6b778121f27881f0",
        "7be19efe15b2de8574d80a45d36d6345d3f5a83e7f2247f2eafdfbc863e5f529",
        "8b8199f7de8f7ad42620d1560d9b312b0e2d623fe333c2e7dbfda2990a170997",
    ),
}
STALE_REQUESTS = {"STALE_EXPEDITED", "LOST_ACCOUNT", "LOST_ACCESS"}

MANAGER_MEMBERS = (
    "getAllPendingSyncs", "scheduleSyncOperationH", "cancelJob", "setAuthorityPendingState",
    "rescheduleSyncs", "postScheduleSyncMessage", "hasRunningSyncAdapterH",
    "setDelayUntilTime", "isAdapterDelayed", "clearBackoffSetting", "increaseBackoffSetting",
    "jitterize", "maybeRescheduleSync",
    "syncExtrasEquals", "isSyncSetting",
)
HANDLER_MEMBERS = (
    "startSyncH", "computeSyncOpState", "logAccountError", "deferActiveSyncH", "deferSyncH",
    "deferStoppedSyncH", "reschedulePeriodicSyncH", "runSyncFinishedOrCanceledH",
    "closeActiveSyncContext", "syncResultToErrorNumber", "finishIneligibleSyncH",
)


def method(source, indent, name):
    pattern = rf"^{indent}(?:[\w<>@]+ )+{name}\([^;]*?\) \{{\n.*?^{indent}\}}"
    return re.findall(pattern, source, re.MULTILINE | re.DOTALL)


def extract_manager(source):
    def members(names, indent):
        extracted = []
        for name in names:
            matches = method(source, indent, name)
            if not matches and name not in ("hasRunningSyncAdapterH", "finishIneligibleSyncH"):
                raise ValueError(f"missing method {name}")
            extracted.extend(matches)
        return extracted

    outer = members(MANAGER_MEMBERS, "    ")
    # findActiveSyncContextH is declared inside SyncHandler.
    inner = members(HANDLER_MEMBERS + ("findActiveSyncContextH",), "        ")
    constants = re.findall(
        r"^    private static final (?:int|long|boolean) (?:SYNC_OP_STATE_[A-Z_]+"
        r"|USE_WTF_FOR_ACCOUNT_ERROR|DELAY_RETRY_SYNC_IN_PROGRESS_IN_SECONDS"
        r"|SYNC_DELAY_ON_CONFLICT) = [^\n]+", source, re.MULTILINE)
    if len(constants) != 8:
        raise ValueError(f"unexpected state constant count: {constants}")
    cases = []
    for begin, end in (("case MESSAGE_STOP_SYNC:", "case MESSAGE_UPDATE_PERIODIC_SYNC:"),
                       ("case SyncHandler.MESSAGE_SYNC_FINISHED:", "case SyncHandler.MESSAGE_SERVICE_CONNECTED:")):
        cases.append(begin + source.split(begin, 1)[1].split(end, 1)[0])
    return "\n".join((
        "import java.util.*;",
        "class SyncManager extends ManagerFixture {",
        *constants,
        "    final SyncHandler mSyncHandler = new SyncHandler();",
        "    static void sendMessage(Message message) { current.mSyncHandler.handle(message); }",
        *outer,
        "    class SyncHandler extends HandlerFixture {",
        *inner,
        "        void handle(Message msg) {",
        "            SyncOperation op;",
        "            boolean isLoggable = false;",
        "            switch (msg.what) {",
        "                case MESSAGE_START_SYNC: startSyncH((SyncOperation) msg.obj); break;",
        *cases,
        "                default: throw new AssertionError(msg.what);",
        "            }",
        "        }",
        "    }",
        "}",
    )).replace("AuthorityInfo.", "SyncStorageEngine.AuthorityInfo.").replace(
        "SyncStorageEngine.EndPoint", "EndPoint")


def flatten(source):
    source = re.sub(r"^(?:import|package) .*\n", "", source, flags=re.MULTILINE)
    return ("import java.util.*;\n" + source
            .replace("SyncStorageEngine.EndPoint", "EndPoint")
            .replace("@SyncExemption", "@ContentResolver.SyncExemption")
            .replace("trimToSize(", "TextUtils.trimToSize("))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("fork", type=Path)
    parser.add_argument("candidate", type=Path, help="full tree or overlay on fork")
    args = parser.parse_args()
    java = shutil.which("java")
    if not java:
        raise SystemExit("OpenJDK 21 is required")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    reports = {}
    with tempfile.TemporaryDirectory(prefix="periodic-sync-") as temp:
        for name in ("upstream", "fork", "candidate"):
            root = getattr(args, name)
            tree = Path(temp) / name
            tree.mkdir()
            digests = []
            for filename in FILES:
                source = root / CONTENT / filename
                if name == "candidate" and filename != FILES[0] and not source.exists():
                    source = args.fork / CONTENT / filename
                data = source.read_bytes()
                digests.append(hashlib.sha256(data).hexdigest())
                text = data.decode("utf-8")
                adapted = extract_manager(text) if filename == FILES[0] else flatten(text)
                (tree / filename).write_text(adapted)
            if name in PINNED_BASELINES and tuple(digests) != PINNED_BASELINES[name]:
                raise SystemExit(f"{name} source hashes do not match the pinned baseline")
            print(name, *digests, flush=True)
            subprocess.run([*compiler, "-d", tree, *tree.glob("*.java"), *HERE.glob("*.java")],
                           check=True)
            output = subprocess.check_output([java, "-cp", tree, "SyncReplay", name], text=True)
            print(output, end="", flush=True)
            reports[name] = {}
            for row in output.splitlines():
                scenario, metrics = row.split(maxsplit=1)
                reports[name][scenario] = dict(re.findall(r"(\w+)= *(\w+(?:\.\d+)?)", metrics))
    verify_reports(reports)
    print("PASS identical controls and successful content across all three trees")


def verify_reports(reports):
    if reports["upstream"] != reports["fork"]:
        raise AssertionError("baselines disagree")
    baseline, candidate = reports["fork"], reports["candidate"]
    if baseline.keys() != candidate.keys() or not STALE_REQUESTS <= baseline.keys():
        raise AssertionError("unequal replay coverage")
    for scenario, control in baseline.items():
        trial = candidate[scenario]
        if scenario not in STALE_REQUESTS:
            if control != trial:
                raise AssertionError(f"{scenario}: unchanged control diverged")
            continue
        for metric in ("completed", "digest", "long_promotions"):
            if trial[metric] != control[metric]:
                raise AssertionError(f"{scenario}: {metric} changed")
        for metric in ("starts", "cancels", "bytes", "wakeups", "promotions", "tail_ms", "idle_mJ",
                       "long_mJ", "shared_mJ"):
            if float(trial[metric]) >= float(control[metric]):
                raise AssertionError(f"{scenario}: {metric} did not improve")


if __name__ == "__main__":
    main()
