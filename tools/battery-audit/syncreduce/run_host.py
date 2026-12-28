#!/usr/bin/env python3
"""Replay exact SyncManager reconnect and service handoff code on three source trees."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FRAMEWORK = HERE.parents[2]
MANAGER = Path("services/core/java/com/android/server/content/SyncManager.java")
FORK = "7ef7671f9597b0b070846e1f059ce633e68078b4"
UPSTREAM_HASH = "a501ba36349a1964ffbaa8d0b05666806e25ad5c51733441053d3a1d07b714e4"


def member(source, indent, signature, optional=False):
    pad = " " * indent
    match = re.search(rf"^{pad}{signature} \{{.*?^{pad}}}$",
                      source, re.MULTILINE | re.DOTALL)
    if match is None and not optional:
        raise ValueError(f"Missing source member {signature}")
    return match[0] if match else ""


def message_case(source, name):
    pattern = rf"^                    case {name}:.*?(?=\n                    case )"
    match = re.search(pattern, source, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"Missing handler case {name}")
    return match[0].rstrip()


def render(source):
    template = (HERE / "Replay.java.in").read_text()
    methods = [
        member(source, 4, r"(?:private )?void clearAllBackoffs\(String why\)"),
        member(source, 4, r"private void rescheduleSyncs\(EndPoint target, String why\)"),
        member(source, 4, r"private void rescheduleSyncs\(EndPoint target, String why, boolean \w+\)",
               optional=True),
        member(source, 4, r"private boolean hasRunningSyncAdapterH\(SyncOperation op\)",
               optional=True),
        member(source, 4, r"private boolean isSyncStillActiveH\(ActiveSyncContext activeSyncContext\)"),
        member(source, 4, r"private void cancelJob\(SyncOperation op, String why\)"),
        member(source, 4, r"(?:private )?void postScheduleSyncMessage\(SyncOperation syncOperation, long minDelayMillis\)"),
    ]
    return (template.replace("@METHODS@", "\n\n".join(methods))
            .replace("@LOOKUP@", member(source, 8, r"private ActiveSyncContext findActiveSyncContextH\(int jobId\)"))
            .replace("@CALLBACK@", member(source, 8, r"public void onServiceConnected\(ComponentName name, IBinder service\)"))
            .replace("@CONNECTED@", message_case(source, "SyncHandler.MESSAGE_SERVICE_CONNECTED"))
            .replace("@STOP@", message_case(source, "MESSAGE_STOP_SYNC")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="pinned upstream SyncManager.java")
    parser.add_argument("--fork", default=FORK, help="revision for the fork baseline")
    parser.add_argument("--output", type=Path, default=HERE / "events.csv")
    args = parser.parse_args()
    fork = subprocess.check_output(
        ["git", "-C", str(FRAMEWORK), "show", f"{args.fork}:{MANAGER}"], text=True
    )
    upstream = args.upstream.read_bytes()
    if hashlib.sha256(upstream).hexdigest() != UPSTREAM_HASH:
        raise SystemExit("Upstream SyncManager.java differs from the pinned Android 17 QPR2 source")
    arms = {
        "upstream": upstream.decode("utf-8"),
        "fork": fork,
        "candidate": (FRAMEWORK / MANAGER).read_text(),
    }
    javac = shutil.which("javac")
    compiler = [javac] if javac else ["java", "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    rows = []
    with tempfile.TemporaryDirectory(prefix="syncreduce-") as directory:
        work = Path(directory)
        replay = work / "Replay.java"
        for arm, source in arms.items():
            replay.write_text(render(source))
            subprocess.run([*compiler, str(replay)], cwd=work, check=True)
            rows.extend(subprocess.check_output(["java", "Replay", arm], cwd=work,
                                                text=True).splitlines())
    args.output.write_text("scenario,arm,time_ms,duration_ms,bytes,kind\n"
                           + "\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
