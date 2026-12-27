#!/usr/bin/env python3
"""Verify the pinned patch and execute its source methods beside stock."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CONTROLLER = "apex/jobscheduler/service/java/com/android/server/job/controllers/ConnectivityController.java"
TEST = "services/tests/mockingservicestests/src/com/android/server/job/controllers/ConnectivityControllerTest.java"

def method(source, signature):
    start = source.index("    " + signature)
    return source[start:source.index("\n    }\n", start) + 6]

def implementation(name, java):
    start = java.index("                    case MSG_PROCESS_ACTIVE_NETWORK:")
    end = java.index("\n                }\n", start)
    patched = name == "Patched"
    signatures = ["public void onNetworkActive()", "boolean isNetworkInStateForJobRunLocked(@NonNull Network network)",
                  "public boolean isNetworkInStateForJobRunLocked(@NonNull JobStatus jobStatus)"]
    if patched:
        signatures.append("private boolean isNetworkInStateForJobRunLocked(@NonNull Network network,")
    return (f"    static final class {name} extends Controller {{\n" +
            ("    CachedNetworkMetadata mPendingActiveNetwork;\n" if patched else "") +
            "\n".join(method(java, signature) for signature in signatures) +
            "\n    void handleWindow() { switch (MSG_PROCESS_ACTIVE_NETWORK) {\n" +
            java[start:end] + "\n    }}\n    }")

source = Path(sys.argv[1])
with tempfile.TemporaryDirectory(prefix="activity-handoff-") as tmp:
    folder = Path(tmp)
    for path, blob in [(CONTROLLER, "cf0fefc2b5b29910e41d7a10cabe1c0e6512a0e0"),
                       (TEST, "8c233459f0b1347b6e97b32a66df646b7f95f5fa")]:
        source_file = source / path
        if not source_file.exists():
            source_file = source / Path(path).name
        data = source_file.read_bytes()
        assert hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == blob, source_file
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    original = (folder / CONTROLLER).read_text()
    patch = str(HERE / "network_activity_handoff.patch")
    subprocess.run(["git", "apply", "--check", patch], cwd=folder, check=True)
    subprocess.run(["git", "apply", patch], cwd=folder, check=True)
    code = (HERE / "HandoffReplay.java.in").read_text()
    harness = folder / "HandoffReplay.java"
    harness.write_text(code.replace("/* BEFORE */", implementation("Original", original))
                       .replace("/* AFTER */", implementation("Patched", (folder / CONTROLLER).read_text())))
    subprocess.run(["java", "-Xbatch", "-XX:-TieredCompilation", "-XX:CompileThreshold=2500", str(harness)], check=True)
