#!/usr/bin/env python3
"""Apply the probe and exercise original queue methods on a virtual display."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).parent.resolve()

def checked(path, blob):
    data = Path(path).read_bytes()
    assert hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == blob
    return data

def member(source, signature):
    a = source.index("    " + signature)
    return source[a:source.index("\n    }\n", a)+6]

base = checked(sys.argv[1], "7e583c5814eb8aeb13739ca001432ad23b1031fe")
clock = checked(sys.argv[2], "d2f41a3f821cd659f908012b9805f69417081900")
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    file = root / "core/java/android/view/Choreographer.java"
    file.parent.mkdir(parents=True)
    file.write_bytes(base)
    for flags in (["--check"], []):
        subprocess.run(["git", "apply", *flags, str(HERE / "choreographer_vsync_shadow.patch")],
                       cwd=root, check=True)
    names = ["private void postCallbackDelayedInternal(", "private void scheduleFrameLocked(",
             "private void removeCallbacksInternal(", "void doScheduleCallback(", "void doCallbacks(",
             "private boolean isRunningOnLooperThreadLocked(", "private CallbackRecord obtainCallbackLocked(",
             "private void recycleCallbackLocked(", "private static final class CallbackRecord",
             "private final class CallbackQueue", "private void traceLaterPhaseVsyncAtFrameStartLocked("]
    real = "\n".join(member(file.read_text(), name) for name in names)
    real += "\n" + member(base.decode(), names[0]).replace("postCallbackDelayedInternal", "stockPost", 1)
    real = real.replace("System.nanoTime()", "SystemClock.uptimeNanos()")
    real = real.replace("                scheduleFrameLocked(now);\n            } else {",
                         "                if (!omitLater(callbackType, delayMillis)) "
                         "scheduleFrameLocked(now);\n            } else {", 1)
    template = (HERE / "FrameReplay.java.in").read_text()
    java = root / "FrameReplay.java"
    java.write_text(template.replace("/* METHODS */", real).replace(
        "/* CLOCK */", member(clock.decode(), "public static class AnimationTime")))
    subprocess.run(["java", str(java)], check=True)
