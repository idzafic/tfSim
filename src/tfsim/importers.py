#!/usr/bin/env python3
"""Compare terminal signals exported from Simulink or EMTP with the GL PDE solver.

CSV format, one header line, columns (SI units, time in seconds, current into the line at both ends):
  t, VLa, VLb, VLc, ILa, ILb, ILc, VRa, VRb, VRc, IRa, IRb, IRc
The time column must start at the fault inception (t = 0 is the instant the fault is applied)
and must be equally spaced. The same metrics as in compare_emt.py are reported. Use the same
sources, line data and fault as in the XML file. The prefault steady state of the external model
should match the simulator, otherwise the first cycle contains a start up transient.

Usage: python3 import_external.py --xml network_config.xml --csv simulink_AG38.csv --fault-type A-G --fault-loc 38 --rf 4
"""
import argparse
import numpy as np

from . import simulator as fsim
from . import comparison as ce


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default="network_config.xml")
    ap.add_argument("--csv", required=True)
    ap.add_argument("--fault-type", default="A-G")
    ap.add_argument("--fault-loc", type=float, default=38.0)
    ap.add_argument("--rf", type=float, default=4.0)
    ap.add_argument("--fc", type=float, default=3500.0)
    a = ap.parse_args(argv)
    cfg = fsim.load_or_create_xml(a.xml)
    d = np.loadtxt(a.csv, delimiter=",", skiprows=1)
    t, ext = d[:, 0], d[:, 1:].T
    T = float(t[-1])
    out_dt = 10e-6
    pf, ref, dtp = ce.pde_terminals(cfg, a.fault_loc, a.fault_type, a.rf, T)
    ref_r, _ = ce.resample(ref, dtp, out_dt, T)
    ext_r, _ = ce.resample(ext, float(t[1] - t[0]), out_dt, T)
    n = min(ref_r.shape[1], ext_r.shape[1])
    for name, fc, start in (("raw", None, None), (f"band {a.fc:.0f} Hz", a.fc, None), ("late 5 ms on", a.fc, 5e-3)):
        m = ce.metrics(ext_r[:, :n], ref_r[:, :n], out_dt, fc, start=start)
        print(f"{name:14s}: voltage max {m['v_max']:.3e}, rms {m['v_rms']:.3e} | current max {m['i_max']:.3e}, rms {m['i_rms']:.3e}")


if __name__ == "__main__":
    main()
