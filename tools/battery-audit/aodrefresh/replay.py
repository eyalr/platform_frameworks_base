#!/usr/bin/env python3
"""Compile the original DozeUi classes against a deterministic host timeline."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SYSTEM_UI = Path("packages/SystemUI/src/com/android/systemui")
DOZE_UI = SYSTEM_UI / "doze/DozeUi.java"
CONTROL_BLOB = "c3533f42b64749e4b682049f8b7a06da93982854"
WAKE_LOCK_SOURCES = {
    "WakeLock": ("f00e3d12d2380791e3eb428f4116e261780fb15f",
                 [r'^    String REASON_WRAP = "[^"]+";', r"^    static Runnable wrapImpl"]),
    "DelayedWakeLock": ("55cdfb2edded41f087d71f72ddcb9939802f7bb5",
                        [r"^    private static final long RELEASE_DELAY_MS = \d+;",
                         r"^    public void acquire", r"^    public void release",
                         r"^    public Runnable wrap"]),
}


def read(root, path, expected=None):
    data = (root / path).read_bytes()
    blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if expected and blob != expected:
        raise SystemExit(f"{root / path} has blob {blob}, expected {expected}")
    print(f"{root / path} {blob}", file=sys.stderr)
    return data.decode()


def write_wake_lock(root, template):
    for name, (blob, headers) in WAKE_LOCK_SOURCES.items():
        source = read(root, SYSTEM_UI / f"util/wakelock/{name}.java", blob)
        blocks = []
        for header in headers:
            start = re.search(header, source, re.M).start()
            if header.endswith(";"):
                end = source.index(";", start) + 1
            else:
                end = start + re.search(r"^    }", source[start:], re.M).end()
            blocks.append(source[start:end])
        template = template.replace(f"/* {name} */", "\n".join(blocks))
    return template


def run(root, label, template):
    source = read(root, DOZE_UI, CONTROL_BLOB if label != "candidate" else None)
    # Keep the entire production class, including its minute ticker and lifecycle.
    body = source[source.index("public class DozeUi"):].replace(
        "public class DozeUi", "static class DozeUi", 1
    )
    with tempfile.TemporaryDirectory(prefix="aod-refresh-replay-") as tmp:
        generated = Path(tmp) / "Replay.java"
        generated.write_text(template.replace("/* DozeUi */", body))
        return subprocess.check_output(["java", "-XX:-UsePerfData", str(generated), label],
                                       text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "baseline", "candidate"):
        parser.add_argument(f"--{label}", required=True, type=Path)
    args = parser.parse_args()
    template = Path(__file__).with_name("Replay.java.in").read_text()
    template = write_wake_lock(args.candidate, template)
    header = None
    for label in ("upstream", "baseline", "candidate"):
        lines = run(getattr(args, label), label, template).splitlines()
        if header is None:
            header = lines[0]
            print(f"source\t{header}")
        if lines[0] != header:
            raise SystemExit(f"Unexpected result columns for {label}: {lines[0]}")
        for line in lines[1:]:
            print(f"{label}\t{line}")


if __name__ == "__main__":
    main()
