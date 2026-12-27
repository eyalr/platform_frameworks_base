#!/usr/bin/env python3
"""Verify pinned AOSP XML and expand literal layout includes into cache traces."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


HERE = Path(__file__).resolve().parent
LAYOUT = re.compile(r"@(android:)?layout/([a-z0-9_]+)")


def source_bytes(layout, repositories, roots, source_mode):
    repository = layout["repository"]
    root = roots[repository]
    path = layout["sourcePath"]
    if source_mode == "git":
        revision = repositories[repository]["revision"]
        data = subprocess.check_output(["git", "-C", str(root), "show", f"{revision}:{path}"])
    else:
        data = (root / path).read_bytes()

    header = f"blob {len(data)}\0".encode("ascii")
    blob = hashlib.sha1(header + data).hexdigest()
    if blob != layout["blob"]:
        raise ValueError(f"pinned Git blob mismatch for {repository}:{path}: {blob}")
    return data


def parse_includes(data, cookie, source):
    includes = []
    for node in ET.fromstring(data).iter("include"):
        reference = node.attrib.get("layout", "")
        match = LAYOUT.fullmatch(reference)
        if match is None:
            raise ValueError(f"unexpected include layout {reference!r} in {source}")
        namespace, name = match.groups()
        includes.append((1 if namespace else cookie, f"res/layout/{name}.xml"))
    return includes


def generate(manifest, roots, source_mode):
    edges = {}
    for layout in manifest["layouts"]:
        key = (layout["cookie"], layout["file"])
        if key in edges:
            raise ValueError(f"duplicate layout key {key}")
        data = source_bytes(layout, manifest["repositories"], roots, source_mode)
        edges[key] = parse_includes(data, layout["cookie"], layout["sourcePath"])

    used = set()

    def expand(key, active):
        if key in active:
            raise ValueError(f"recursive layout include: {(*active, key)}")
        if key not in edges:
            raise ValueError(f"source manifest has no layout for {key}")
        used.add(key)
        yield key
        for child in edges[key]:
            yield from expand(child, (*active, key))

    results = {}
    for session, planned_roots in manifest["sessions"].items():
        rows = ["cookie\tfile"]
        for cookie, root in planned_roots:
            for row in expand((cookie, f"res/layout/{root}.xml"), ()):
                rows.append(f"{row[0]}\t{row[1]}")
        results[f"{session}.tsv"] = "\n".join(rows) + "\n"
    if set(edges) != used:
        raise ValueError(f"unreachable manifest layouts: {sorted(set(edges) - used)}")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="frameworks/base checkout root")
    parser.add_argument("--launcher", type=Path, required=True, help="Launcher3 checkout root")
    parser.add_argument("--source-mode", choices=("git", "files"), default="git",
                        help="git revision lookup or byte-exact pinned files in the checkout tree")
    parser.add_argument("--out", type=Path, default=HERE / "traces")
    parser.add_argument("--check", action="store_true", help="compare generated TSVs with files")
    args = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    roots = {"base": args.base, "launcher": args.launcher}
    traces = generate(manifest, roots, args.source_mode)
    if not args.check:
        args.out.mkdir(parents=True, exist_ok=True)
    for filename, trace in traces.items():
        path = args.out / filename
        expected = trace.encode("utf-8")
        if args.check:
            if path.read_bytes() != expected:
                raise ValueError(f"trace differs from pinned generator output: {path}")
        else:
            path.write_bytes(expected)
        rows = trace.splitlines()[1:]
        print(f"{filename}\t{len(rows)} accesses\t{len(set(rows))} unique keys")


if __name__ == "__main__":
    main()
