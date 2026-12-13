"""Run the demonstration networks in configs/ and write their output files.

For every network the script runs tfSim with the settings stored in the file. It writes the COMTRADE records of
both line terminals, the labels, the power flow and a figure into output/<name>/. The figure is drawn from the
COMTRADE files, so it shows what a protection relay or a fault recorder would see.

Usage:
    python run_demos.py                 # all demonstrations
    python run_demos.py arc_primary inrush
    python run_demos.py --out /tmp/demo_out
"""
import argparse
import glob
import os
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import tfsim  # noqa: E402
from tfsim.comtrade_io import read_comtrade  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def plot_records(out_dir, tag, title):
    """Four plots of one scenario: voltages and currents at the left and the right terminal."""
    fig, ax = plt.subplots(2, 2, figsize=(10, 6), sharex=True)
    for col, side in enumerate(("LEFT", "RIGHT")):
        cfg = glob.glob(os.path.join(out_dir, f"{tag}_*Hz_*bit_{side}.cfg"))[0]
        rec = read_comtrade(cfg)
        t = rec["time_ms"]
        for row, (unit, scale, label) in enumerate((("V", 1e-3, "voltage (kV)"), ("A", 1e-3, "current (kA)"))):
            a = ax[row, col]
            k = 0
            for ch, y in zip(rec["channels"], rec["data"]):
                if ch["unit"].strip().upper() == unit:
                    a.plot(t, y * scale, lw=0.7, color=("C0", "C1", "C2")[k % 3], label=ch["name"])
                    k += 1
            a.set_ylabel(label)
            a.grid(alpha=0.3)
            a.legend(fontsize=7, loc="upper right")
        ax[0, col].set_title(f"{side.lower()} terminal")
        ax[1, col].set_xlabel("time (ms)")
    fig.suptitle(title)
    fig.tight_layout()
    path = os.path.join(out_dir, f"{tag}.png")
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def title_of(name, lab):
    """Title of the figure: fault (if a fault switch is used) and the trips."""
    trips = "; ".join(f"{e['target']} {e['t_ms']:g}" for e in lab["events"] if str(e["target"]).startswith("S"))
    if any(e["target"] in ("S4", "S5") for e in lab["events"]):
        return f"{name}: {lab['fault_type']} at {lab['location_km']:g} km, trips {trips}"
    return f"{name}: no fault, trips {trips}"


def run(name, out_root, keep_truth=False):
    xml = os.path.join(HERE, "configs", name + ".xml")
    out_dir = os.path.join(out_root, name)
    t0 = time.time()
    sim = tfsim.Simulator(xml)
    res = sim.run()
    res.save(out_dir, tag=name)
    if not keep_truth:
        os.remove(os.path.join(out_dir, name + "_truth.npz"))
    png = plot_records(out_dir, name, title_of(name, res.labels()))
    print(f"{name}: {time.time() - t0:.1f} s, {png}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", help="demonstrations to run (default: all files in configs/)")
    ap.add_argument("--out", default=os.path.join(HERE, "output"), help="output folder")
    ap.add_argument("--keep-truth", action="store_true", help="keep the <name>_truth.npz waveforms")
    a = ap.parse_args()
    names = a.names or sorted(os.path.splitext(os.path.basename(p))[0]
                              for p in glob.glob(os.path.join(HERE, "configs", "*.xml")))
    for n in names:
        run(n, a.out, a.keep_truth)
