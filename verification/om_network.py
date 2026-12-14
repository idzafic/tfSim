"""Independent check of the network model with OpenModelica (run in Docker).

The Modelica model is written here from the element data of the XML file, with its own equations:
  * generators: sinusoidal EMF behind the 3x3 R and L matrices built from the sequence data,
  * transformers: three single phase ideal cores in the vector group YNd5 (delta winding k across the LV
    terminals k-1 and k), leakage split between the two sides, as given by uk_pct and Pcu_pct,
  * closed switch: 10 mOhm with 1 nF to ground at the switch node,
  * line: the same staggered grid as tfsim (node capacitance, series R L per segment), so the comparison checks
    the network assembly, the transformer, the power flow and the time integration, not the spatial grid
    (ngspice_line.py checks the line against an exact solution),
  * fault: resistor to ground at the fault node, closed at t_settle + 20 ms.
OpenModelica starts from rest. After t_settle the transient of the start up has decayed and the steady state
is compared with the tfsim power flow. tfsim starts from its power flow at the same phase of the EMFs.

usage: python verification/om_network.py [--settle 1.5] [--dx-km 0.5]
"""
import argparse
import math
import os
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api  # noqa: E402

IMAGE = "openmodelica/openmodelica:v1.24.4-minimal"


def mat(m):
    return "{" + ", ".join("{" + ", ".join(f"{v:.12e}" for v in row) + "}" for row in m) + "}"


def circ(m1, m0):
    s, mu = (m0 + 2 * m1) / 3, (m0 - m1) / 3
    return [[s if i == j else mu for j in range(3)] for i in range(3)]


def modelica(sim, pf, scen, t_settle, dx_km):
    cfg = sim.cfg
    w, f0 = cfg["omega"], cfg["freq"]
    s1, s0 = cfg["seq1"], cfg["seq0"]
    L, xf = cfg["length_km"], scen["fault"]["location_km"]
    n1, n2 = max(4, round(xf / dx_km)), max(4, round((L - xf) / dx_km))
    dx1, dx2 = xf / n1, (L - xf) / n2
    N = n1 + n2
    seg = [dx1] * n1 + [dx2] * n2
    wn = [0.0] * (N + 1)
    for k, d in enumerate(seg):
        wn[k] += d / 2
        wn[k + 1] += d / 2
    Rl, Ll, Cl, Gl = (circ(s1[k], s0[k]) for k in ("R", "L", "C", "G"))
    lines = ["model TFSimCheck",
             "  constant Real pi = 3.14159265358979323846;",
             f"  parameter Real f0 = {f0};",
             f"  parameter Integer N = {N};",
             f"  parameter Integer nf = {n1 + 1} \"fault node\";",
             f"  parameter Real seg[N] = {{{', '.join(f'{d:.12e}' for d in seg)}}};",
             f"  parameter Real wn[N + 1] = {{{', '.join(f'{d:.12e}' for d in wn)}}};",
             f"  parameter Real Rl[3, 3] = {mat(Rl)};", f"  parameter Real Ll[3, 3] = {mat(Ll)};",
             f"  parameter Real Cl[3, 3] = {mat(Cl)};", f"  parameter Real Gl[3, 3] = {mat(Gl)};",
             f"  parameter Real tf = {t_settle + 0.020:.9f};",
             f"  parameter Real Rf = {scen['fault']['resistor']['R']};",
             "  Real v[N + 1, 3](each start = 0, each fixed = true) \"line node voltages\";",
             "  Real i[N, 3](each start = 0, each fixed = true) \"line segment currents\";",
             "  Real ifault;", "  Real vEnd[3];"]
    eqs = ["equation"]
    for side, bus in (("left", "1"), ("right", "N + 1")):
        f = next(x for x in scen["sides"][side]["feeders"] if x["kind"] == "generator")
        e = pf["emf"][(side, f["id"])]
        xfm = f["transformer"]
        g = f["end"]
        p = side[0].upper()
        Rg, Lg = circ(g["R1"], g["R0"] + 3 * g["Rn"]), circ(g["L1"], g["L0"] + 3 * g["Ln"])
        n = (xfm["ratio"] * f["kV_end"] / math.sqrt(3)) / f["kV_end"]     # HV phase winding / LV delta winding
        # leakage halves as star equivalents (the same split that the XML reader uses)
        lines += [f"  parameter Real E{p}[3] = {{{', '.join(f'{abs(x):.9f}' for x in e)}}};",
                  f"  parameter Real ph{p}[3] = {{{', '.join(f'{float(np.angle(x)):.12f}' for x in e)}}};",
                  f"  parameter Real Rg{p}[3, 3] = {mat(Rg)};", f"  parameter Real Lg{p}[3, 3] = {mat(Lg)};",
                  f"  parameter Real Rp{p} = {xfm['R1_p']:.12e};", f"  parameter Real Lp{p} = {xfm['L1_p']:.12e};",
                  f"  parameter Real Rs{p} = {xfm['R1_s']:.12e};", f"  parameter Real Ls{p} = {xfm['L1_s']:.12e};",
                  f"  parameter Real n{p} = {n:.12e};",
                  f"  Real ig{p}[3](each start = 0) \"generator current (LV terminal)\";",
                  f"  Real ih{p}[3](each start = 0, each fixed = true) \"HV terminal current towards the switch\";",
                  f"  Real vs{p}[3](each start = 0, each fixed = true) \"switch node voltage\";",
                  f"  Real u{p}[3] \"LV terminal voltage behind the LV leakage\";",
                  f"  Real vh{p}[3] \"HV winding voltage\";", f"  Real iw{p}[3] \"LV delta winding current\";",
                  f"  Real isw{p}[3] \"current into the bus\";"]
        assert xfm["group_iec"] == "YNd5", "this check is written for YNd5 generator transformers"
        eqs += [f"  for k in 1:3 loop",
                f"    E{p}[k] * cos(2 * pi * f0 * time + ph{p}[k]) - Rg{p}[k, :] * ig{p} - Lg{p}[k, :] * der(ig{p})"
                f" - Rp{p} * ig{p}[k] - Lp{p} * der(ig{p}[k]) = u{p}[k];",
                # YNd5: delta winding k is connected from LV terminal k to terminal k-1, reversed: u[k-1] - u[k] = vh[k] / n
                f"    u{p}[if k == 1 then 3 else k - 1] - u{p}[k] = vh{p}[k] / n{p};",
                f"    iw{p}[k] = n{p} * ih{p}[k];",
                f"    vh{p}[k] - Rs{p} * ih{p}[k] - Ls{p} * der(ih{p}[k]) = vs{p}[k];",
                f"    1e-9 * der(vs{p}[k]) = ih{p}[k] - isw{p}[k];",
                f"    isw{p}[k] = (vs{p}[k] - v[{bus}, k]) / 0.01;",
                f"  end for;",
                # current balance of the delta: terminal current k leaves into winding k (to k-1, reversed) ...
                f"  for k in 1:3 loop",
                f"    ig{p}[k] = -iw{p}[k] + iw{p}[if k == 3 then 1 else k + 1];",
                f"  end for;"]
    eqs += ["  vEnd = v[N + 1, :];", "  ifault = if time < tf then 0 else (v[nf, 1]) / Rf;",
            "  for k in 2:N loop",
            "    wn[k] * Cl * der(v[k, :]) = i[k - 1, :] - i[k, :] - wn[k] * Gl * v[k, :] - (if k == nf then {ifault, 0, 0} else zeros(3));",
            "  end for;",
            "  wn[1] * Cl * der(v[1, :]) = iswL - i[1, :] - wn[1] * Gl * v[1, :];",
            "  wn[N + 1] * Cl * der(v[N + 1, :]) = i[N, :] + iswR - wn[N + 1] * Gl * v[N + 1, :];",
            "  for k in 1:N loop",
            "    Ll * der(i[k, :]) = (v[k, :] - v[k + 1, :]) / seg[k] - Rl * i[k, :];",
            "  end for;",
            "end TFSimCheck;"]
    return "\n".join(lines + eqs) + "\n", n1 + 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--settle", type=float, default=1.5)
    ap.add_argument("--window-ms", type=float, default=60.0)
    ap.add_argument("--dx-km", type=float, default=0.5)
    ap.add_argument("--dt-us", type=float, default=2.5)
    ap.add_argument("--solver", default="gl4")
    ap.add_argument("--om-solver", default="dassl")
    ap.add_argument("--tol", type=float, default=1e-8)
    ap.add_argument("--x-km", type=float, default=38.0)
    ap.add_argument("--rf", type=float, default=4.0)
    ap.add_argument("--out", default=os.path.join(HERE, "out", "om"))
    ap.add_argument("--compare-only", action="store_true")
    a = ap.parse_args(argv)
    a.out = os.path.abspath(a.out)
    cfgpath = a.config or os.path.join(HERE, "case_om_6kV.xml")
    sim = api.Simulator(cfgpath)
    scen = sim.scenario(fault="A-G", x_km=a.x_km, rf=a.rf, trips="S7 20", duration_ms=a.window_ms)
    res = sim.run(fault="A-G", x_km=a.x_km, rf=a.rf, trips="S7 20", duration_ms=a.window_ms, dt_us=a.dt_us,
                  dx_km=a.dx_km, solver=a.solver)
    os.makedirs(a.out, exist_ok=True)
    mo, nf = modelica(sim, res.power_flow, scen, a.settle, a.dx_km)
    open(os.path.join(a.out, "TFSimCheck.mo"), "w").write(mo)
    t_end = a.settle + a.window_ms * 1e-3
    n_int = int(round(t_end / 20e-6))
    mos = (f'loadFile("TFSimCheck.mo"); getErrorString();\n'
           f'simulate(TFSimCheck, startTime=0, stopTime={t_end}, numberOfIntervals={n_int}, tolerance={a.tol}, '
           f'method="{a.om_solver}", outputFormat="csv", '
           f'variableFilter="v.1,.*|v.{nf},.*|iswL.*|iswR.*|ifault|time|vEnd.*"); getErrorString();\n')
    open(os.path.join(a.out, "run.mos"), "w").write(mos)
    if a.compare_only:
        compare(res, a, os.path.join(a.out, "TFSimCheck_res.csv"), nf)
        return res, a
    cmd = ["docker", "run", "--rm", "-v", f"{a.out}:/work", "-w", "/work", IMAGE, "omc", "run.mos"]
    import time
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout[-2500:], r.stderr[-1500:])
    print(f"OpenModelica wall time {time.time() - t0:.1f} s")
    compare(res, a, os.path.join(a.out, "TFSimCheck_res.csv"), nf)
    return res, a


def compare(res, a, csv, nf):
    import csv as _csv
    with open(csv) as fh:
        hdr = next(_csv.reader(fh))
    d = np.loadtxt(csv, delimiter=",", skiprows=1)
    col = {h: d[:, j] for j, h in enumerate(hdr)}
    ts = col["time"] - a.settle
    om = {"VL": np.vstack([col[f"v[1,{k}]"] for k in (1, 2, 3)]), "IL": np.vstack([col[f"iswL[{k}]"] for k in (1, 2, 3)]),
          "VR": np.vstack([col[f"vEnd[{k}]"] for k in (1, 2, 3)]), "IR": np.vstack([col[f"iswR[{k}]"] for k in (1, 2, 3)]),
          "IF": col["ifault"][None, :]}
    ref = {"VL": res.v_left, "IL": res.i_left, "VR": res.v_right, "IR": res.i_right, "IF": res.fault_current[:1]}
    tt = res.t
    m = ts >= -1e-9
    pre = tt < 0.0195
    post = (tt > 0.0205) & (tt < tt[-1] - 1e-4)
    rows = []
    print(f"OpenModelica ({a.om_solver}, tol {a.tol}) against tfsim ({a.solver}, dt {a.dt_us} us), dx {a.dx_km} km, settle {a.settle} s")
    from scipy.signal import butter, sosfiltfilt
    sos = butter(4, 3500.0, fs=1.0 / (tt[1] - tt[0]), output="sos")
    print("signal  prefault max err  fault rms err  fault max err | 3.5 kHz band: rms err  max err  (relative to the tfsim peak)")
    for k in ("VL", "IL", "VR", "IR", "IF"):
        x = np.vstack([np.interp(tt, ts[m], om[k][p, m]) for p in range(om[k].shape[0])])
        pk = np.max(np.abs(ref[k]))
        e1 = np.max(np.abs(x[:, pre] - ref[k][:, pre])) / pk if k != "IF" else float("nan")
        e2 = np.sqrt(np.mean((x[:, post] - ref[k][:, post]) ** 2)) / pk
        e3 = np.max(np.abs(x[:, post] - ref[k][:, post])) / pk
        d = sosfiltfilt(sos, x - ref[k], axis=1)
        post2 = post & (tt > 0.021) & (tt < tt[-1] - 1e-3)
        e4, e5 = np.sqrt(np.mean(d[:, post2] ** 2)) / pk, np.max(np.abs(d[:, post2])) / pk
        rows.append((k, e1, e2, e3, e4, e5))
        print(f"{k:6s}  {e1:16.2e}  {e2:13.2e}  {e3:13.2e} | {e4:13.2e}  {e5:8.2e}")
    np.savez_compressed(os.path.join(a.out, "om_compare.npz"), t=tt, ts=ts, **{k + "_tfsim": v for k, v in ref.items()},
                        **{k + "_om": v for k, v in om.items()})
    return rows


if __name__ == "__main__":
    main()
