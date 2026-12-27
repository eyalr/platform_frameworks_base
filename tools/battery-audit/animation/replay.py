#!/usr/bin/env python3
"""Run a host replay using exact methods from pinned AOSP ValueAnimator."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = "core/java/android"
BLOBS = {
    f"{ROOT}/animation/ValueAnimator.java": "02baa7f9d603fde1eb7aa1ebc32943a44517f280",
    f"{ROOT}/animation/AnimationHandler.java": "3737b93c45759086391ce77a4ac5a3469a7415b1",
    f"{ROOT}/view/Choreographer.java": "7e583c5814eb8aeb13739ca001432ad23b1031fe",
}
SIGNATURES = (
    "public final boolean doAnimationFrame(long frameTime)",
    "private void start(boolean playBackwards)", "public void start()",
    "public void cancel()", "public void pause()", "public void resume()",
    "public void setCurrentPlayTime(long playTime)",
    "public void setCurrentFraction(float fraction)",
    "private int getCurrentIteration(float fraction)",
    "private float getCurrentIterationFraction(float fraction, boolean inReverse)",
    "private float clampFraction(float fraction)",
    "private boolean shouldPlayBackward(int iteration, boolean inReverse)",
    "private long getScaledDuration()", "private boolean isPulsingInternal()",
    "boolean animateBasedOnTime(long currentTime)", "private void startAnimation()",
    "private void endAnimation()", "private void endAnimation(boolean fromLastFrame)",
    "void completeEndAnimation(boolean isReversing, String notifyListenerTraceName)",
)


def pinned_sources(root):
    scripts = {}
    for relative, blob in BLOBS.items():
        pathname = root / relative
        if not pathname.is_file():
            pathname = root / Path(relative).name
        data = pathname.read_bytes()
        current = hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()
        if current != blob:
            raise ValueError(f"source is not the pinned AOSP file: {pathname}")
        scripts[Path(relative).name] = data.decode("utf-8")
    return scripts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pinned frameworks/base checkout or exported files")
    args = parser.parse_args()
    sources = pinned_sources(args.source)
    source = sources["ValueAnimator.java"]
    methods = []
    for signature in SIGNATURES:
        start = source.index("    " + signature + " {")
        end = source.index("\n    }\n", start) + len("\n    }")
        methods.append(source[start:end])
    template = (HERE / "AnimatorReplay.java.in").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="hwui-animator-replay-") as working:
        harness = Path(working) / "AnimatorReplay.java"
        harness.write_text(template.replace("    /* INSERT_EXACT_METHODS */", "\n\n".join(methods)),
                           encoding="utf-8")
        subprocess.run(["java", str(harness)], check=True)


if __name__ == "__main__":
    main()
