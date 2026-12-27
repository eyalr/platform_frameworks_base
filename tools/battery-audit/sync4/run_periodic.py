#!/usr/bin/env python3
"""Run the actual periodic decoder and key formatting against host bundle fixtures."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from run_host import CONTENT, HERE, get_method, pinned_text

def extract(source, name):
    signatures = [
        (r"static SyncOperation maybeCreateFromJobExtras\(PersistableBundle jobExtras\)", False),
        (r"static boolean isPeriodicSyncJob\(PersistableBundle jobExtras\)", True),
        (r"static SyncOperation maybeCreateFromJobExtras\(PersistableBundle jobExtras,\n.*?boolean skipPeriodic\)", True),
    ]
    return "\n".join([f"class {name} extends Decoder {{",
                      *(get_method(source, signature, optional) for signature, optional in signatures), "}"])

def main():
    source = Path(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="sync-periodic-") as directory:
        tree = Path(directory)
        content = tree / CONTENT
        content.mkdir(parents=True)
        stock = (source / "SyncOperation.java").read_text()
        (content / "SyncOperation.java").write_text(stock)
        (content / "SyncManager.java").write_text(pinned_text(source / "SyncManager.java"))
        patch = HERE / "experimental-periodic-decode-elision.patch"
        for options in (["--check"], []):
            subprocess.run(["git", "apply", *options, str(patch)], cwd=tree, check=True)
        key = get_method(stock, r"private String toKey\(\)")
        extras = get_method(stock, r"static void extrasToStringBuilder\(Bundle bundle, StringBuilder sb\)")
        template = (HERE / "PeriodicDecodeHost.java").read_text()
        program = template.replace("    // EXTRACT_KEY", key + "\n" + extras)
        program += (extract(stock, "Stock") + extract(stock, "StockRepeat")
                    + extract((content / "SyncOperation.java").read_text(), "Filtered"))
        (tree / "PeriodicDecodeHost.java").write_text(program)
        java = shutil.which("java")
        javac = shutil.which("javac")
        compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]
        subprocess.run([*compiler, "PeriodicDecodeHost.java"], cwd=tree, check=True)
        for trial in range(3):
            subprocess.run([java, "-Xms128m", "-Xmx128m", "-XX:+UseSerialGC",
                            "-Xbatch", "-XX:-TieredCompilation", "-XX:CompileThreshold=1000",
                            "PeriodicDecodeHost", str(trial)], cwd=tree, check=True)

if __name__ == "__main__":
    main()
