#!/usr/bin/env python3
"""Compile and replay the PSDS provider from pinned upstream, prior fork and candidate."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PSDS = HERE.parent / "psds"
sys.dont_write_bytecode = True
sys.path.insert(0, str(PSDS))
from run_host import PROVIDER, extract

UPSTREAM = "008444ab4b0b846a884dcbe6de97d8d5cd4e7451"
PREVIOUS = "df60a40bd50cfe8d8b176b31e4ded11370150913"
BACKOFF = PROVIDER.with_name("ExponentialBackOff.java")
DOWNLOADER = PROVIDER.with_name("GnssPsdsDownloader.java")


def git_show(repo, version, path):
    return subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{version}:{path}"], text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="Path to the upstream source repository")
    parser.add_argument("framework", type=Path, help="Path to the working framework checkout")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    java = shutil.which("java")
    if java is None:
        raise SystemExit("OpenJDK 21 is required.")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    sources = {
        "Stock": git_show(args.upstream, UPSTREAM, PROVIDER),
        "Previous": git_show(args.framework, PREVIOUS, PROVIDER),
        "Candidate": (args.framework / PROVIDER).read_text(encoding="utf-8"),
    }
    backoff = git_show(args.upstream, UPSTREAM, BACKOFF)
    disk_backoff = args.framework / BACKOFF
    candidate_backoff = (disk_backoff.read_text(encoding="utf-8") if disk_backoff.is_file()
                         else git_show(args.framework, "HEAD", BACKOFF))
    if backoff != git_show(args.framework, PREVIOUS, BACKOFF) or backoff != candidate_backoff:
        raise SystemExit("Backoff source mismatch.")

    downloader = git_show(args.upstream, UPSTREAM, DOWNLOADER)
    disk_downloader = args.framework / DOWNLOADER
    candidate_downloader = (disk_downloader.read_text(encoding="utf-8") if disk_downloader.is_file()
                            else git_show(args.framework, "HEAD", DOWNLOADER))
    if (downloader != git_show(args.framework, PREVIOUS, DOWNLOADER)
            or downloader != candidate_downloader):
        raise SystemExit("Downloader source mismatch.")

    with tempfile.TemporaryDirectory(prefix="psds-refresh-") as directory:
        root = Path(directory)
        inputs = [str(PSDS / "PsdsHost.java"), str(HERE / "RefreshReplay.java"),
                  str(HERE / "LoopbackPsds.java")]
        for name, provider in sources.items():
            path = root / f"{name}.java"
            path.write_text(extract(provider, name), encoding="utf-8")
            inputs.append(str(path))
        path = root / "ExponentialBackOff.java"
        path.write_text(backoff.replace("package com.android.server.location.gnss;", ""),
                        encoding="utf-8")
        inputs.append(str(path))
        path = root / "PlatformPsdsDownloader.java"
        # Keep the real downloader's operations intact and give it a host-only name to
        # distinguish it from the provider-facing fixture that controls virtual timing.
        platform_source = "\n".join(line for line in downloader.splitlines() if not
            line.startswith(("package ", "import android.", "import com.android.internal.")))
        path.write_text(platform_source.replace("GnssPsdsDownloader", "PlatformPsdsDownloader"),
                        encoding="utf-8")
        inputs.append(str(path))
        subprocess.run([*compiler, "-d", str(root), *inputs], check=True)
        events = subprocess.check_output([java, "-cp", str(root), "RefreshReplay"], text=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(events, encoding="utf-8")


if __name__ == "__main__":
    main()
