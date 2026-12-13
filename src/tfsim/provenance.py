"""Provenance records (JSON) for generated results. No secrets are stored."""
import datetime, hashlib, json, platform, subprocess, sys

import numpy, scipy


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def source_revision():
    import os
    if os.environ.get("TFSIM_REVISION"):
        return os.environ["TFSIM_REVISION"]
    try:
        here = os.path.dirname(__file__)
        r = subprocess.run(["git", "-C", here, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else "unknown (not a git checkout)"
    except Exception:
        return "unknown"


def environment():
    from . import __version__
    return {"tfsim_version": __version__, "source_revision": source_revision(), "python": sys.version.split()[0], "numpy": numpy.__version__,
            "scipy": scipy.__version__, "platform": platform.platform(), "machine": platform.machine(),
            "utc_time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}


def write(path, **items):
    rec = environment()
    rec.update(items)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=str)
    return rec
