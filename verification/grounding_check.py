"""Steady state of the faulted network for every grounding scenario: time domain (last cycle) against the
independent frequency domain solution (network.faulted_phasors, exact hyperbolic line, Norton terminals).

usage: python verification/grounding_check.py [--out verification/out/grounding]
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api, network as N  # noqa: E402

SC = os.path.join(HERE, "..", "src", "tfsim", "data", "scenarios")
CASES = [("impedance_grounded", 400), ("isolated_delta", 400), ("isolated_star", 400), ("petersen", 2000),
         ("series_compensated", 400)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "out", "grounding"))
    ap.add_argument("--dt-us", type=float, default=20.0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rows = []
    for name, ms in CASES:
        sim = api.Simulator(os.path.join(SC, name + ".xml"))
        r = sim.run(trips="S4 20", duration_ms=ms, dt_us=a.dt_us, verbose=False)
        net, pf = r.raw["net"], r.raw["pf"]
        if net.sc:
            print(f"{name}: series capacitor with MOV is nonlinear, steady state comparison skipped")
        w = sim.cfg["omega"]
        T = 2 * np.pi / w
        sel = r.t > r.t[-1] - T
        t = r.t[sel]
        E = np.exp(1j * w * t)
        fit = lambda x: 2 * (x[:, sel] @ np.conj(E)) / len(t)            # peak phasor of the last cycle
        ph = N.faulted_phasors(sim.cfg, net, pf, sim.model["scen"]["fault"]["type"], sim.model["scen"]["fault"]["resistor"]["R"])
        row = {"case": name, "duration_ms": ms, "dt_us": a.dt_us}
        for k, x, ref in (("V_L", r.v_left, ph["V_L"]), ("I_L", r.i_left, ph["I_L"]), ("V_R", r.v_right, ph["V_R"])):
            td = fit(x)
            row[k + "_time_domain"] = [[float(abs(z)), float(np.degrees(np.angle(z)))] for z in td]
            row[k + "_phasor"] = [[float(abs(z)), float(np.degrees(np.angle(z)))] for z in ref]
            row[k + "_rel_err"] = float(np.max(np.abs(td - ref)) / np.max(np.abs(ref)))
        If = fit(r.fault_current)
        row["I_fault_peak_A"] = float(np.max(np.abs(If)))
        if sim.cfg.get("petersen"):
            row["petersen"] = sim.cfg["petersen"]
        rows.append(row)
        np.savez_compressed(os.path.join(a.out, name + ".npz"), t=r.t, v_left=r.v_left, i_left=r.i_left, v_right=r.v_right,
                            i_right=r.i_right, fault_current=r.fault_current)
        print(f"{name:20s} I_fault {row['I_fault_peak_A']:8.1f} A peak   err V_L {row['V_L_rel_err']:.2e}  I_L {row['I_L_rel_err']:.2e}  V_R {row['V_R_rel_err']:.2e}")
    json.dump(rows, open(os.path.join(a.out, "grounding_check.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
