"""Archive verification data in the repository.

Copies the inputs and results of the verification runs from verification/out (the working folder, which also holds
compiled OpenModelica code) to verification/data/<name>. Kept: models and scripts (.mo, .mos, .cir, .xml), results
(.csv compressed to .csv.gz, .npz, .json, .log) and a MANIFEST.json with SHA-256 sums, tool versions and the git
commit. Compiled files (.c, .o, .h, .makefile, executables) are left out. Existing archives are never overwritten.

usage: python verification/archive.py NAME [--src verification/out]
"""
import argparse
import gzip
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP = (".mo", ".mos", ".cir", ".xml", ".csv", ".npz", ".json", ".log", ".txt", ".md", ".cfg", ".dat")
SKIP_SUFFIX = ("_info.json",)          # OpenModelica variable listing, large and reproducible from the model


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout.strip()
    except Exception as e:                # tool not installed
        return f"unavailable ({e.__class__.__name__})"


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--src", default=os.path.join(HERE, "out"))
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    dst = os.path.join(HERE, "data", a.name)
    if os.path.exists(dst):
        raise SystemExit(f"{dst} exists: archives are not overwritten")
    files = []
    for root, _, names in os.walk(a.src):
        for n in sorted(names):
            p = os.path.join(root, n)
            if not n.endswith(KEEP) or n.endswith(SKIP_SUFFIX) or n == "OUT":
                if n == "OUT":                 # ngspice raw output
                    files.append((p, os.path.relpath(p, a.src) + ".dat"))
                continue
            files.append((p, os.path.relpath(p, a.src)))
    manifest = {"created": time.strftime("%Y-%m-%d %H:%M:%S %z"), "note": a.note, "source": os.path.abspath(a.src),
                "git_commit": _run(["git", "-C", HERE, "rev-parse", "HEAD"]),
                "git_dirty": bool(_run(["git", "-C", HERE, "status", "--porcelain"])),
                "python": sys.version.split()[0], "platform": platform.platform(),
                "ngspice": _run(["ngspice", "-v"]).splitlines()[1:2],
                "openmodelica_image": "openmodelica/openmodelica:v1.24.4-minimal", "files": []}
    for p, rel in files:
        out = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if rel.endswith(".csv") or rel.endswith(".dat"):
            out += ".gz"
            with open(p, "rb") as fi, gzip.open(out, "wb", compresslevel=6) as fo:
                shutil.copyfileobj(fi, fo)
        else:
            shutil.copy2(p, out)
        manifest["files"].append({"path": os.path.relpath(out, dst), "bytes": os.path.getsize(out), "sha256": sha256(out),
                                  "source_mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(p)))})
    json.dump(manifest, open(os.path.join(dst, "MANIFEST.json"), "w"), indent=1)
    tot = sum(f["bytes"] for f in manifest["files"])
    print(f"{len(manifest['files'])} files, {tot / 1e6:.1f} MB in {dst}")


if __name__ == "__main__":
    main()
