#!/usr/bin/env python3
"""Apply the pinned HWUI probe patch and exercise the real dirty-rect method on a host."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FILES = {
    "libs/hwui/renderthread/Frame.h": "d266faa4f7c956c842c4c6ae08931ad94988aa0a",
    "libs/hwui/renderthread/CanvasContext.cpp": "d2ada9f8211dd21b040a5305ae1699a1bfc5ee05",
    "libs/hwui/pipeline/skia/SkiaVulkanPipeline.cpp": "55a01d3553bbf6ae93f4b3776dcb7e23c7192249",
}
CANVAS = "libs/hwui/renderthread/CanvasContext.cpp"
RENDERTHREAD = "libs/hwui/renderthread"
PATCH = HERE / "vulkan_sparse_damage_trace.patch"


def copy_verified_sources(source, scratch):
    for path, blob in FILES.items():
        filename = source / path
        if not filename.exists():
            filename = source / Path(path).name
        data = filename.read_bytes()
        actual = hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()
        if actual != blob:
            raise ValueError(f"{filename} does not match pinned AOSP blob {blob}")
        target = scratch / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def methods(implementation):
    start = implementation.index("SkRect CanvasContext::computeDirtyRect(")
    end = implementation.index("\n}\n", start) + 3
    if "static void traceDamageRect(" in implementation:
        helper = implementation.index("static void traceDamageRect(")
        start = implementation.rindex("#if", 0, helper)
    return implementation[start:end]


def execute(scratch, label, implementation, enabled=False):
    harness = scratch / f"{label}.cpp"
    harness.write_text((HERE / "damage_test.cpp.in").read_text().replace(
        "@COMPUTE_DIRTY_RECT@", methods(implementation)
    ))
    command = [os.environ.get("CXX", "g++"), "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
               "-fsanitize=undefined", "-fno-sanitize-recover=all",
               "-I", str(scratch / RENDERTHREAD), str(harness), "-o", str(scratch / label)]
    if enabled:
        command.insert(1, "-DHWUI_ENABLE_SPARSE_DAMAGE_TRACE=1")
    subprocess.run(command, check=True)
    return subprocess.check_output([str(scratch / label)], text=True).splitlines()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pinned AOSP checkout or directory of source files")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hwui-sparse-probe-") as temp:
        scratch = Path(temp)
        copy_verified_sources(args.source, scratch)
        original = execute(scratch, "original", (scratch / CANVAS).read_text())
        subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=scratch, check=True)
        subprocess.run(["git", "apply", str(PATCH)], cwd=scratch, check=True)
        implementation = (scratch / CANVAS).read_text()
        disabled = execute(scratch, "patched_disabled", implementation)
        enabled = execute(scratch, "patched_enabled", implementation, enabled=True)
        assert original == disabled, "disabled patch changed stock outputs or Frame size"
        assert original[-1] == enabled[-1], "enabled probe changed stock outputs"
        print("\n".join(enabled[:-2]))
        print(f"original_and_disabled_{original[-2]}")
        print(f"enabled_{enabled[-2]}")
        print(f"matching_{enabled[-1]}")


if __name__ == "__main__":
    main()
