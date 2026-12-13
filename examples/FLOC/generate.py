"""Generate the COMTRADE data set with tfSim.

    python generate.py main      # 7 configurations x 4 fault types x 5 locations x 4 inception angles
    python generate.py rf        # fault resistance sweep
    python generate.py tinc      # inception time sweep 20 to 40 ms, 10 ohm
Records go to $FLOC_DATA/<set>/<config>/ (default ./comtrade) at 4, 10 and 20 kHz (16 bit, binary).
"""
import itertools
import json
import os
import sys
import time
import zlib
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenarios as S  # noqa: E402

ROOT = os.environ.get("FLOC_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "comtrade"))
FS = (4000, 10000, 20000)
NPROC = int(os.environ.get("NPROC", "3"))


def job(a):
    set_name, cfg, ft, x, t_ms, rf, extra = a
    d = os.path.join(ROOT, set_name, cfg)
    os.makedirs(d, exist_ok=True)
    tag = f"{cfg}_{ft}_{x:g}km_{t_ms:g}ms_{rf:g}ohm"
    if os.path.exists(os.path.join(d, tag + "_labels.json")):
        return tag, 0.0
    xml = os.path.join(ROOT, "xml", f"{cfg}{extra.get('suffix', '')}.xml")
    t0 = time.time()
    try:
        res = S.simulate(xml, ft, x, rf, t_fault_ms=t_ms, duration_ms=t_ms + 25.0, switch=S.FAULT_SWITCH.get(cfg, "S4"))
    except Exception as e:  # report and go on
        return tag, repr(e)
    for fs in FS:
        S.write_comtrade(res, d, tag, fs=fs, bits=16, noise_lsb=3.0, seed=zlib.crc32(tag.encode()) % 1000)
    lab = {"config": cfg, "fault": ft, "x_km": x, "t_fault_ms": t_ms, "rf": rf, "line_km": 200.0,
           "xml": xml, **extra}
    json.dump(lab, open(os.path.join(d, tag + "_labels.json"), "w"))
    return tag, time.time() - t0


FT4 = ("A-G", "BC", "BC-G", "ABC")


def jobs(set_name):
    if set_name == "main":
        for cfg, ft, x, t in itertools.product(S.CONFIGS, ("A-G", "BC", "BC-G", "ABC"), (10, 55, 100, 145, 190),
                                               (40.0, 42.5, 45.0, 47.5)):
            yield (set_name, cfg, ft, x, t, 2.0, {})
    elif set_name == "rf":
        for cfg, ft, x, rf in itertools.product(("SG-SG", "IBR-IBR", "SG-IBR"), ("A-G", "BC"), (55, 145),
                                                (0.5, 10.0, 50.0, 100.0)):
            yield (set_name, cfg, ft, x, 42.5, rf, {})
    elif set_name == "tinc":
        for cfg, (ft, x), t in itertools.product(("SG-SG", "SG-IBR", "IBR-IBR", "NL"), (("A-G", 55), ("BC-G", 145)),
                                                 range(20, 41)):
            yield (set_name, cfg, ft, x, float(t), 10.0, {})
    elif set_name == "line":
        for typ, km, ft, frac in itertools.product(S.LINE_TYPES, S.LINE_LENGTHS, FT4, (0.1, 0.5, 0.9)):
            yield (set_name, f"LN-{typ}-{km}", ft, round(frac * km, 1), 42.5, 2.0, {"line_km": float(km)})
    elif set_name == "ren":
        for cfg, ft, x in itertools.product(("GFM-GFL", "GFM-GFM", "NO-FRT", "FRT-4", "DSC", "WEAK", "CABLE", "IH"),
                                            FT4, (30, 100, 170)):
            yield (set_name, cfg, ft, x, 42.5, 2.0, {})
    elif set_name == "ct":
        for ft, x, t in itertools.product(("A-G", "BC-G", "ABC"), (10, 190), (40.0, 42.5, 45.0, 47.5)):
            yield (set_name, "CT-SAT", ft, x, t, 2.0, {})
    elif set_name == "hif":
        for cfg, ft, x, t in itertools.product(("HIF",), ("A-G", "B-G"), (30, 100, 170), (40.0, 45.0)):
            yield (set_name, cfg, ft, x, t, 400.0, {})
        for cfg, ft, x in itertools.product(("ARC",), FT4, (30, 100, 170)):
            yield (set_name, cfg, ft, x, 42.5, 0.0, {})
        for cfg, ft, x, t in itertools.product(("PET",), ("A-G", "BC-G"), (30, 100, 170), (40.0, 45.0)):
            yield (set_name, cfg, ft, x, t, 2.0, {})
    elif set_name == "dn":
        for g, ft, x in itertools.product(("ISO", "PET", "RES"), ("A-G", "BC", "BC-G", "ABC"), (2, 6, 10, 14, 18)):
            yield (set_name, f"DN-{g}", ft, x, 40.0, 2.0, {})
        for g, x in itertools.product(("ISO", "PET", "RES"), (2, 6, 10, 14, 18)):
            yield (set_name, f"DN-{g}-HIF", "A-G", x, 40.0, 500.0, {})
    elif set_name == "sc":
        for cfg, ft, x in itertools.product(("SC-0", "SC-50"), FT4, (20, 60, 140, 180)):
            yield (set_name, cfg, ft, x, 42.5, 2.0, {})


if __name__ == "__main__":
    os.makedirs(os.path.join(ROOT, "xml"), exist_ok=True)
    todo = list(jobs(sys.argv[1]))
    for cfg in sorted({j[1] for j in todo}):
        S.build_xml(cfg, os.path.join(ROOT, "xml", f"{cfg}.xml"))
    t0 = time.time()
    with Pool(NPROC) as p:
        for k, (tag, r) in enumerate(p.imap_unordered(job, todo)):
            print(f"{k + 1}/{len(todo)} {tag} {r if isinstance(r, str) else f'{r:.1f}s'}  total {time.time() - t0:.0f}s",
                  flush=True)
