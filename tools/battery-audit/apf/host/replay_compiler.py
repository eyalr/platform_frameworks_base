# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Compile production APF generators and emit fixture programs in one JVM."""

from itertools import groupby
import os
from pathlib import Path
import subprocess

from extract import extract_filter
from shims import write_shims

HOST = Path(__file__).resolve().parent
EXECUTABLE_BUDGETS = sorted(set(range(650, 3805, 16)) | {732, 1024, 1244, 1756, 3804})


def compile_variant(root, build):
    apf = root / "src/android/net/apf"
    generated = build / "HostFilter.java"
    generated.write_text(extract_filter((apf / "ApfFilter.java").read_text(encoding="utf-8"),
                                        (HOST / "HostFilter.java.in").read_text(encoding="utf-8")),
                         encoding="utf-8")
    sources = [generated, *write_shims(build), *sorted(apf.glob("*Generator*.java")),
               apf / "ApfConstants.java", apf / "ApfCounterTracker.java"]
    subprocess.run([os.environ.get("JAVAC", "javac"), "-encoding", "UTF-8",
                    "-d", str(build), *map(str, sources)], check=True)


def run_batch(temporary, jobs):
    jobs = list(jobs)
    classpaths = [classpath for classpath, _ in groupby(jobs, lambda job: job.split("\t", 1)[0])]
    if len(classpaths) != len(set(classpaths)):
        raise ValueError("APF compiler jobs must be grouped by Java classpath.")
    job_file = temporary / "jobs.tsv"
    results_file = temporary / "compiled.tsv"
    job_file.write_text("\n".join(jobs) + "\n", encoding="utf-8")
    subprocess.run([os.environ.get("JAVA", "java"), str(HOST / "ReplayBatch.java"),
                    str(job_file), str(results_file)], check=True, stdout=subprocess.DEVNULL)
    results = [tuple(map(int, line.split("\t")))
               for line in results_file.read_text(encoding="utf-8").splitlines()]
    if len(results) != len(jobs):
        raise ValueError(f"APF compiler returned {len(results)} results for {len(jobs)} jobs.")
    return results
