#!/usr/bin/env python3
"""Batch generation of labelled fault records for data driven fault location (machine learning).

Each scenario draws a fault type, a location, a fault resistance and optional device flags (series capacitor,
arresters). It calls tfsim.simulator, which does the power flow initialization, the PDE solution and the
COMTRADE output in one step. A CSV file with the labels is written next to the records.

Example: python3 generate_dataset.py --n 40 --out dataset --workers 2 --seed 1
"""
import argparse, csv, os, subprocess, sys, time
import numpy as np
from concurrent.futures import ThreadPoolExecutor

TYPES = ["A-G", "B-G", "C-G", "AB", "BC", "CA", "AB-G", "BC-G", "CA-G", "ABC"]


def draw(rng, n, sc_prob, arr_prob):
    rows = []
    for k in range(n):
        rows.append(dict(id=k, ft=str(rng.choice(TYPES)), xf=round(float(rng.uniform(2.0, 98.0)), 2),
                         rf=round(float(10 ** rng.uniform(-1.0, 2.3)), 3),
                         sc=bool(rng.random() < sc_prob), arr=bool(rng.random() < arr_prob)))
    return rows


def run(row, a):
    d = os.path.join(a.out, f"case_{row['id']:04d}")
    cmd = [sys.executable, "-m", "tfsim.simulator", "--xml", a.xml, "--fault-type", row["ft"], "--fault-loc", str(row["xf"]),
           "--rf", str(row["rf"]), "--fs", str(a.fs), "--bits", "24", "--total-ms", str(a.total_ms),
           "--out-dir", d, "--seed", str(row["id"])]
    if row["sc"]:
        cmd.append("--use-sc")
    if row["arr"]:
        cmd.append("--use-arresters")
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    row["seconds"] = round(time.time() - t0, 1)
    row["ok"] = r.returncode == 0
    row["dir"] = d
    return row


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--xml", default="network_config.xml")
    p.add_argument("--out", default="dataset")
    p.add_argument("--fs", type=int, default=8000)
    p.add_argument("--total-ms", type=float, default=100.0)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--sc-prob", type=float, default=0.3)
    p.add_argument("--arr-prob", type=float, default=0.3)
    a = p.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    rows = draw(np.random.default_rng(a.seed), a.n, a.sc_prob, a.arr_prob)
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        rows = list(ex.map(lambda r: run(r, a), rows))
    wall = time.time() - t0
    with open(os.path.join(a.out, "labels.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "ft", "xf", "rf", "sc", "arr", "seconds", "ok", "dir"])
        w.writeheader()
        w.writerows(rows)
    ok = sum(r["ok"] for r in rows)
    print(f"{ok} of {len(rows)} records written to {a.out}. Wall time {wall:.0f} s, "
          f"mean {np.mean([r['seconds'] for r in rows]):.1f} s per record with {a.workers} workers, "
          f"{wall / len(rows):.1f} s per record in total.")


if __name__ == "__main__":
    main()
