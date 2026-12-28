# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Extend the APF host fixture with a replay clock and host-delivered RAs."""

import os
from pathlib import Path
import subprocess

from extract import extract_filter
from shims import write_shims

HERE = Path(__file__).resolve().parent
LIVE_METHODS = """
    public static HostFilter start(String[] args) throws Exception {
        return configure(args);
    }

    public void receive(int seconds, String frame) {
        final int replayTime = 1000 + seconds;
        if (replayTime < mReplayTimeSeconds) throw new IllegalArgumentException("Clock reversed");
        mReplayTimeSeconds = replayTime;
        byte[] packet = java.util.HexFormat.of().parseHex(frame);
        processRa(packet, packet.length);
        if (mNumParseErrorRas != 0) throw new IllegalStateException("RA parse failed");
    }

    public String snapshot() {
        return String.format("%d\\t%d\\t%d\\t%d\\t%d\\t%s", mNumProgramUpdates,
                mLastTimeInstalledProgram - 1000, mMaximumApfProgramSize, mNumFilteredRas,
                mRas.size(), java.util.HexFormat.of().formatHex(installedProgram));
    }

    /* PRODUCTION_DECLARATIONS */
"""
LIVE_TOKENS = """
    private final class InstallTokens {
        private int remaining = 20;
        private int lastRefill = 1000;

        boolean get() {
            final int newTokens = (mReplayTimeSeconds - lastRefill) / 3;
            remaining = Math.min(20, remaining + newTokens);
            lastRefill += newTokens * 3;
            if (remaining == 0) throw new IllegalStateException("APF replay exhausted tokens");
            remaining--;
            return true;
        }
    }
"""


def live_template(source):
    # Change only the fixture. Extraction copies the production declarations verbatim.
    edits = (
        ("public static void main(String[] args)", "private static HostFilter configure(String[] args)"),
        ("        Path output = Path.of(args[3]);\n", ""),
        ("        Files.write(output, filter.installedProgram);\n"
         "        System.out.printf(\"%d\\t%d\\t%d\\t%d%n\", filter.mMaximumApfProgramSize,\n"
         "                filter.installedProgram.length, filter.mNumFilteredRas,\n"
         "                filter.mOverEstimatedProgramSize);", "        return filter;"),
        ("    private int secondsSinceBoot() {\n        return 1000;\n    }",
         "    private int mReplayTimeSeconds = 1000;\n\n"
         "    private int secondsSinceBoot() {\n        return mReplayTimeSeconds;\n    }"),
        ("    // The burst uses a fixed clock and fewer than the 20 initial installation tokens.\n"
         "    private static final class InstallTokens {\n"
         "        private int remaining = 20;\n\n"
         "        boolean get() {\n"
         "            if (remaining == 0) throw new IllegalStateException(\"APF replay exhausted tokens\");\n"
         "            remaining--;\n"
         "            return true;\n"
         "        }\n"
         "    }", LIVE_TOKENS),
        ("    /* PRODUCTION_DECLARATIONS */", LIVE_METHODS),
    )
    for old, new in edits:
        if source.count(old) != 1:
            raise ValueError("APF host fixture does not match the timed adapter")
        source = source.replace(old, new)
    return source


def compile_live(source_root, host, build):
    apf = source_root / "src/android/net/apf"
    template = live_template((host / "HostFilter.java.in").read_text(encoding="utf-8"))
    generated = build / "HostFilter.java"
    generated.write_text(extract_filter((apf / "ApfFilter.java").read_text(encoding="utf-8"),
                                        template), encoding="utf-8")
    sources = [generated, *write_shims(build), *sorted(apf.glob("*Generator*.java")),
               apf / "ApfConstants.java", apf / "ApfCounterTracker.java"]
    subprocess.run([os.environ.get("JAVAC", "javac"), "-encoding", "UTF-8",
                    "-d", str(build), *map(str, sources)], check=True)


class TimedReplay:
    def __init__(self, classpaths):
        self.process = subprocess.Popen(
            [os.environ.get("JAVA", "java"), str(HERE / "TimedReplay.java"), *map(str, classpaths)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        self.process.stdin.close()
        code = self.process.wait()
        self.process.stdout.close()
        if exc_type is None and code:
            raise RuntimeError(f"Timed APF fixture exited with status {code}")

    def request(self, *fields):
        self.process.stdin.write("\t".join(map(str, fields)) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Timed APF fixture stopped producing snapshots")
        updates, installed, budget, admitted, learned, program = line.rstrip().split("\t")
        return (int(updates), int(installed), int(budget), int(admitted), int(learned),
                bytes.fromhex(program))
