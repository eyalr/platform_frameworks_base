#!/usr/bin/env python3
"""Compare the GNSS PSDS reconnect path from three frameworks/base snapshots."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PSDS = HERE.parent / "psds"
sys.path.insert(0, str(PSDS))
from run_host import PROVIDER, extract

BASELINES = {
    "Upstream": "67b5977492cdb4cfaa3f1b5116f4997d69395337",
    "Previous": "557d279bffc0bab7929e6d93f9fa9c648ad259d7",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="Root of the AOSP Android 17 QPR2 snapshot")
    parser.add_argument("previous", type=Path, help="Root of the prior framework fork")
    parser.add_argument("candidate", type=Path, help="Root of the patched framework fork")
    args = parser.parse_args()
    java = shutil.which("java")
    if java is None:
        raise SystemExit("OpenJDK 21 is required.")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]

    backoff_path = PROVIDER.with_name("ExponentialBackOff.java")
    backoff = (args.upstream / backoff_path).read_bytes()
    for source in [args.previous, args.candidate]:
        path = source / backoff_path
        if path.exists() and path.read_bytes() != backoff:
            raise SystemExit(f"Backoff source mismatch: {path}")

    with tempfile.TemporaryDirectory(prefix="psds-mobiledata-") as directory:
        root = Path(directory)
        java_sources = [str(PSDS / "PsdsHost.java"), str(HERE / "MobileDataReplay.java")]
        for name, source in (("Upstream", args.upstream), ("Previous", args.previous),
                             ("Candidate", args.candidate)):
            provider_path = source / PROVIDER
            provider = provider_path.read_bytes()
            if name in BASELINES:
                blob = hashlib.sha1(f"blob {len(provider)}\0".encode() + provider).hexdigest()
                if blob != BASELINES[name]:
                    raise SystemExit(f"{name} provider blob mismatch: {provider_path}")
            # The existing PSDS regression suite refers to its upstream class as Stock.
            name = "Stock" if name == "Upstream" else name
            path = root / f"{name}.java"
            path.write_text(extract(provider.decode(), name), encoding="utf-8")
            java_sources.append(str(path))
        path = root / "ExponentialBackOff.java"
        path.write_text(backoff.decode().replace(
            "package com.android.server.location.gnss;", ""), encoding="utf-8")
        java_sources.append(str(path))
        subprocess.run([*compiler, "-d", str(root), *java_sources], check=True)
        subprocess.run([java, "-cp", str(root), "MobileDataReplay"], check=True)


if __name__ == "__main__":
    main()
