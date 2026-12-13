#!/usr/bin/env python3
"""Compare the GL PDE solver with the EMT-type Bergeron reference (emt_reference.py).

The reference is a Python re-implementation of the constant parameter line algorithm of EMT
programs. It is not the output of EMTP or Simulink. Real Simulink or EMTP results can be
compared with the same metrics through import_external.py.
"""
import argparse, json, time
import numpy as np
from scipy.interpolate import CubicSpline
from scipy.signal import butter, sosfiltfilt

from . import simulator as fsim
from . import emt_reference as emt

V_ROWS, I_ROWS = [0, 1, 2, 6, 7, 8], [3, 4, 5, 9, 10, 11]


def pde_terminals(cfg, xf, ftype, rf, T, dt=2.5e-6, dx=0.5, order=4, t_pre=0.02):
    net = fsim.ClarkeLineNetwork(cfg, xf, dx)
    pf = fsim.solve_prefault(cfg, net.x_nodes, verbose=False)
    net.set_sources(pf["E_L"], pf["E_R"])
    gl = fsim.GaussLegendreTimeIntegrator(net.build_fault_matrix(ftype, rf), dt, order)
    y = net.initial_state(pf, t_pre)
    n = int(round(T / dt))
    hist = np.empty((n, net.n_state)); t = t_pre
    for k in range(n):
        hist[k] = y
        y = gl.step(y, t, net.source_vector)
        t += dt
    return pf, net.modal_to_abc(net.terminals_modal_series(hist)), dt


def resample(sig, dt, out_dt, T):
    t = np.arange(sig.shape[1]) * dt
    to = np.arange(0.0, min(T, t[-1]), out_dt)
    return CubicSpline(t, sig, axis=1)(to), to


def metrics(a, b, out_dt, fc=None, trim=0.5e-3, start=None):
    if fc:
        sos = butter(4, fc / (0.5 / out_dt), output="sos")
        a, b = sosfiltfilt(sos, a, axis=1), sosfiltfilt(sos, b, axis=1)
    k = int(trim / out_dt)
    k0 = int((start if start is not None else trim) / out_dt)
    a, b = a[:, k0:-k], b[:, k0:-k]
    d = a - b
    res = {}
    for nm, rows in (("v", V_ROWS), ("i", I_ROWS)):
        res[nm + "_max"] = float(np.max(np.abs(d[rows])) / np.max(np.abs(b[rows])))
        res[nm + "_rms"] = float(np.sqrt(np.mean(d[rows] ** 2)) / np.sqrt(np.mean(b[rows] ** 2)))
    return res


def run(cfg, xf, ftype, rf, dts, T=0.04, fc=3500.0, out_dt=10e-6):
    pf, ref, dtp = pde_terminals(cfg, xf, ftype, rf, T)
    ref_r, _ = resample(ref, dtp, out_dt, T)
    _, ref2, dtp2 = pde_terminals(cfg, xf, ftype, rf, T, dt=1.25e-6, dx=0.25)
    ref2_r, _ = resample(ref2, dtp2, out_dt, T)
    unc = {"band": metrics(ref_r, ref2_r, out_dt, fc), "band1k": metrics(ref_r, ref2_r, out_dt, 1000.0),
           "late": metrics(ref_r, ref2_r, out_dt, fc, start=5e-3)}
    print(f"  PDE reference uncertainty (dx 0.5, dt 2.5 us vs dx 0.25, dt 1.25 us), band err v={unc['band']['v_max']:.2e} "
          f"i={unc['band']['i_max']:.2e}; late v={unc['late']['v_max']:.2e} i={unc['late']['i_max']:.2e}", flush=True)
    rows = [{"pde_uncertainty": unc}]
    for dt in dts:
        t0 = time.time()
        m = emt.EMTLineModel(cfg, xf, ftype, rf, dt, pf["E_L"], pf["E_R"], 0.02)
        o = m.run(int(round(T / dt)))
        o_r, _ = resample(o, dt, out_dt, T)
        n = min(o_r.shape[1], ref_r.shape[1])
        r = {"dt_us": dt * 1e6, "clamped": m.n_clamped, "time_s": time.time() - t0}
        r["raw"] = metrics(o_r[:, :n], ref_r[:, :n], out_dt)
        r["band"] = metrics(o_r[:, :n], ref_r[:, :n], out_dt, fc)
        r["band1k"] = metrics(o_r[:, :n], ref_r[:, :n], out_dt, 1000.0)
        r["late"] = metrics(o_r[:, :n], ref_r[:, :n], out_dt, fc, start=5e-3)
        rows.append(r)
        print(f"  {ftype} {xf:5.1f} km Rf={rf:g}  dt={dt*1e6:6.1f} us clamped={m.n_clamped}  "
              f"band err v={r['band']['v_max']:.2e} i={r['band']['i_max']:.2e} (rms i {r['band']['i_rms']:.2e}) "
              f"| late (5-40 ms) v={r['late']['v_max']:.2e} i={r['late']['i_max']:.2e}", flush=True)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default="network_config.xml")
    ap.add_argument("--out", default="compare_emt.json")
    ap.add_argument("--dts-us", nargs="*", type=float, default=[100, 50, 25, 10, 5])
    a = ap.parse_args()
    cfg = fsim.load_or_create_xml(a.xml)
    dts = [d * 1e-6 for d in a.dts_us]
    allr = {}
    for ft, xf, rf in (("A-G", 38.0, 4.0), ("A-G", 5.0, 4.0), ("AB-G", 62.5, 4.0), ("ABC", 80.0, 4.0)):
        allr[f"{ft}@{xf:g}"] = run(cfg, xf, ft, rf, dts)
    json.dump(allr, open(a.out, "w"), indent=1)
