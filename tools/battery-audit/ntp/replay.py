#!/usr/bin/env python3
"""Compile each source tree against Android stubs and replay identical NTP races."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path

from host_stubs import STUBS

HERE = Path(__file__).resolve().parent
UTIL = Path("core/java/android/util")
SERVICE = Path("services/core/java/com/android/server")
GNSS = SERVICE / "location/gnss"
TIME_SERVICE = SERVICE / "timedetector/NetworkTimeUpdateService.java"


def service_engine(source: str) -> str:
    """Retain the service's Engine/EngineImpl source exactly and omit its Binder shell."""
    start = source.index("    @VisibleForTesting\n    interface Engine {")
    package = re.search(r"^package .+;$", source, re.M).group()
    imports = re.findall(
        r"^import (?:android\.app\.time\..+|android\.annotation\.(?:ElapsedRealtimeLong"
        r"|NonNull|Nullable)|android\.net\.Network|android\.util\..+"
        r"|com\.android\.internal\.annotations\..+"
        r"|java\.io\.PrintWriter|java\.time\..+|java\.util\..+);$", source, re.M
    )
    return "\n".join([package, *imports, "class NetworkTimeUpdateService {",
                      "    private static final String TAG = \"NetworkTimeUpdateService\";",
                      "    private static final boolean DBG = false;", source[start:]])


def run(tree: Path, variant: str, rounds: int) -> None:
    with tempfile.TemporaryDirectory(prefix="ntp-replay-") as tmp:
        root = Path(tmp)
        sources = []
        for name, body in STUBS.items():
            path = root / (name.replace(".", "/") + ".java")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"package {name.rsplit('.', 1)[0]};\n{body}\n")
            sources.append(path)
        engine = root / TIME_SERVICE.name
        engine.write_text(service_engine((tree / TIME_SERVICE).read_text()))
        sources += [tree / UTIL / file for file in ("NtpTrustedTime.java", "TrustedTime.java")]
        sources += [tree / GNSS / file for file in (
            "NtpNetworkTimeHelper.java", "NetworkTimeHelper.java", "ExponentialBackOff.java"
        )]
        sources += [engine, HERE / "GnssFixture.java", HERE / "NtpReplay.java"]
        subprocess.run(["javac", "-d", str(root), *map(str, sources)], check=True)
        subprocess.run(["java", "-cp", str(root), "com.android.server.timedetector.NtpReplay",
                        variant, str(rounds)], check=True, timeout=90)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", metavar="SOURCE_ROOT", nargs="*", type=Path,
                        help="Upstream, previous and candidate frameworks/base directories")
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--tree", choices=("upstream", "previous", "new"))
    args = parser.parse_args()
    if args.rounds <= 0:
        parser.error("--rounds must be positive")
    root = HERE.parents[3]
    variants = ("upstream", "previous", "new")
    if args.roots and len(args.roots) != len(variants):
        parser.error("Provide all three source roots, or use the sibling replay source trees")
    roots = dict(zip(variants, args.roots or [root / variant for variant in variants]))
    print("variant,first_worker,first_transport,second_transport,tail_ms,rounds,"
          "queries,cellular_queries,modeled_activations,modeled_active_ms", flush=True)
    for variant in [args.tree] if args.tree else ("upstream", "previous", "new"):
        run(roots[variant], variant, args.rounds)


if __name__ == "__main__":
    main()
