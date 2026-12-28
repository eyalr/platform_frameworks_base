#!/usr/bin/env python3
"""Apply the patch, then run the real PSDS provider methods with deterministic stubs."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
PROVIDER = Path("services/core/java/com/android/server/location/gnss/GnssLocationProvider.java")
DIGESTS = [
    "34fb6154299f17498163b3bf884ae78f9db56a8bdbad85556dddbfbe3bb9245d",
    "46a1be0f9da17891cc3722e5c7a01ea3fd709ae5f7edcb944ee25ff926048f42",
]


def body(source, signature, optional=False):
    match = re.search(rf"^    {signature} \{{.*?^    }}$", source, re.M | re.S)
    if match is None and not optional:
        raise ValueError(f"Missing AOSP body: {signature}")
    return match[0] if match else ""


def extract(source, name):
    parts = [
        body(source, r"public void onRequestPsdsDownload\(int psdsType\)"),
        body(source, r"private void onNetworkAvailable\(\)"),
        body(source, r"private void handleDownloadPsdsData\(int psdsType\)"),
        body(source, r"private void handleDownloadPsdsData\(int psdsType, @Nullable Object retryToken\)", True),
        body(source, r"private void schedulePsdsRetry\(int psdsType\)", True),
        body(source, r"private void cancelPsdsRetries\(int psdsType\)", True),
    ]
    constants = re.findall(r"^    private static final long (?:RETRY_INTERVAL|MAX_RETRY_INTERVAL|"
                           r"DOWNLOAD_PSDS_DATA_TIMEOUT_MS) = [^;]+;", source, re.M)
    backoff = re.search(r"^    private final ExponentialBackOff mPsdsBackOff = [^;]+;", source, re.M)
    if len(constants) != 3 or backoff is None:
        raise ValueError("Pinned PSDS retry configuration not found.")
    return "\n".join([
        f"class {name} extends Fixture {{",
        *constants,
        backoff[0],
        "    private SparseArray<Object> mPsdsRetryTokens;" if name == "Candidate" else "",
        "    void reconnect() { onNetworkAvailable(); }",
        *parts, "}",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, help="Folder with pinned GnssLocationProvider.java and ExponentialBackOff.java")
    parser.add_argument("--candidate-provider", type=Path,
                        help="Also check the published provider while verifying the original patch")
    args = parser.parse_args()
    names = [PROVIDER.name, "ExponentialBackOff.java"]
    files = [(args.sources / name).read_bytes() for name in names]
    for name, data, checksum in zip(names, files, DIGESTS):
        if hashlib.sha256(data).hexdigest() != checksum:
            raise SystemExit(f"Source hash mismatch: {name}")
    java = shutil.which("java")
    if not java:
        raise SystemExit("OpenJDK 21 is required.")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    with tempfile.TemporaryDirectory(prefix="gnss-psds-host-") as directory:
        root = Path(directory)
        provider = root / PROVIDER
        provider.parent.mkdir(parents=True)
        provider.write_bytes(files[0])
        patch = str(HERE / "0001-gnss-retire-obsolete-psds-retries.patch")
        subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
        subprocess.run(["git", "apply", patch], cwd=root, check=True)
        (root / "Stock.java").write_text(extract(files[0].decode(), "Stock"), encoding="utf-8")
        candidate = args.candidate_provider or provider
        (root / "Candidate.java").write_text(extract(candidate.read_text(), "Candidate"),
                                               encoding="utf-8")
        (root / "ExponentialBackOff.java").write_text(files[1].decode().replace(
            "package com.android.server.location.gnss;", ""), encoding="utf-8")
        subprocess.run([*compiler, "-d", str(root), str(HERE / "PsdsHost.java"),
                        "Stock.java", "Candidate.java", "ExponentialBackOff.java"], cwd=root, check=True)
        subprocess.run([java, "-cp", str(root), "PsdsHost"], check=True)


if __name__ == "__main__":
    main()
