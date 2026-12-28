#!/usr/bin/env python3
"""Run complete address-registration tracker sources in a deterministic alarm replay."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
TRACKER = "src/android/net/dhcp6/Dhcp6AddrRegTracker.java"
BASELINE = "7772cd4ae5883a288cd89bc59f76c286dfd719ecb852eeeaa82e6dee236f786f"


def replay(radio):
    definitions = []
    for label, directory in [("Upstream", "upstream"), ("Previous", "previous"),
                             ("Timeout", "timeout"), ("Candidate", "net")]:
        path = radio / directory / TRACKER
        data = path.read_bytes()
        if label in ("Upstream", "Previous") and hashlib.sha256(data).hexdigest() != BASELINE:
            raise SystemExit(f"Reference source differs from pin: {path}")
        print(f"{hashlib.sha256(data).hexdigest()}  {label} {TRACKER}", flush=True)
        java = re.sub(r"^(?:package |import ).*;\n", "", data.decode(), flags=re.M)
        java = java.replace("public class Dhcp6AddrRegTracker {",
                            "class Dhcp6AddrRegTracker {")
        java = java.replace("RT_SCOPE_UNIVERSE", "LinkAddress.RT_SCOPE_UNIVERSE")
        java, replaced = re.subn(r"\(new Random\(\)\)\.nextDouble\(\)",
                                 "(new Random(0)).nextDouble()", java)
        if replaced != 1:
            raise SystemExit(f"Expected one static refresh desynchronization draw in {path}")
        definitions.append(re.sub(r"\bDhcp6AddrRegTracker\b", label + "Tracker", java))
    template = (HERE / "AddrRegReplay.java.in").read_text()
    with tempfile.TemporaryDirectory(prefix="addrreg-replay-") as temp:
        source = Path(temp) / "AddrRegReplay.java"
        source.write_text(template.replace("/* PRODUCTION */", "\n".join(definitions)))
        subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", str(source)],
                       check=True)
        subprocess.run(["java", "-cp", temp, "AddrRegReplay"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("radio", type=Path)
    args = parser.parse_args()
    replay(args.radio)
