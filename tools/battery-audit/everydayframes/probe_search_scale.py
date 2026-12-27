#!/usr/bin/env python3
"""Reproduce why skipping the All Apps constant-scale animator changes interruptions."""
from pathlib import Path
import argparse
import hashlib
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent

def pinned(path, digest):
    data = path.read_bytes()
    if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != digest:
        raise ValueError(f"Unpinned source: {path}")
    return data.decode()

def method(java, signature):
    start = java.index("    public void " + signature)
    return java[start:java.index("\n    }\n", start) + 6]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory with pinned AnimatedFloat and AllAppsTransitionController")
    args = parser.parse_args()
    af = pinned(args.source / "AnimatedFloat.java", "44411640fbb55eac1143a940952a1b702f6dbaea")
    controller = pinned(args.source / "AllAppsTransitionController.java",
                        "5c6531286ab8301ff88874f801458949077650bd")
    af = af[af.index("public class AnimatedFloat {"):].replace("public class AnimatedFloat",
                                                               "static class AnimatedFloat", 1)
    real = method(controller, "animateAllAppsToNoScale()") + "\n" + method(controller, "onBackProgressed(")
    template = (HERE / "SearchScaleProbe.java.in").read_text()
    with tempfile.TemporaryDirectory(prefix="launcher-search-interruption-") as tmp:
        java = Path(tmp) / "SearchScaleProbe.java"
        java.write_text(template.replace("/* EXACT_CONTROLLER */", real)
                        .replace("/* EXACT_ANIMATED_FLOAT */", af))
        subprocess.run(["java", str(java)], check=True)

if __name__ == "__main__":
    main()
