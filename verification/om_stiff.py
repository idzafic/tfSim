"""Stiff and conservative test problems: tfsim integrators against the OpenModelica solvers.

Both sides integrate the same semi discrete single phase line (staggered grid, node capacitance, series R L per
segment). The Modelica model is written here; the tfsim side uses its implicit Runge Kutta integrator class.

E1  Lossless line, open at both ends, Gaussian voltage pulse as initial state, 20 ms (about 30 transits).
    The exact semi discrete solution conserves the energy 1/2 C v^2 + 1/2 L i^2. Measured: energy ratio and the
    error against a matrix exponential reference.
E2  Stiff switching. The line is fed by an EMF behind R L. At 10 ms a fault closes at 38 km through 0.1 Ohm,
    behind a switch node with 1 nF to ground and 10 mOhm (time constant 10 ps). Fixed step methods at 2.5 us.
    Reference: tfsim Radau IIA 5 at 0.25 us. Measured: error of the fault current and of the terminal current.

usage: python verification/om_stiff.py [--e1] [--e2]
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time

import numpy as np
import scipy.sparse as sp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim.simulator import GaussLegendreTimeIntegrator as IRK  # noqa: E402

IMAGE = "openmodelica/openmodelica:v1.24.4-minimal"
Lp, Cp, Rp = 0.92e-3, 12.5e-9, 0.035          # per km, positive sequence of the default line
LEN, DX = 100.0, 0.5


def line_matrix(R, n, closed_fault=False, src=False):
    """States: v[0..n] then i[0..n-1] (then i_src, v_sw). Returns A (sparse) and index helpers."""
    nv, ni = n + 1, n
    wn = np.full(nv, DX); wn[0] = wn[-1] = DX / 2
    N = nv + ni + (2 if src else 0)
    A = sp.lil_matrix((N, N))
    for k in range(ni):
        A[nv + k, k] += 1 / (DX * Lp); A[nv + k, k + 1] += -1 / (DX * Lp); A[nv + k, nv + k] += -R / Lp
        A[k, nv + k] += -1 / (wn[k] * Cp); A[k + 1, nv + k] += 1 / (wn[k + 1] * Cp)
    if src:
        isrc, vsw = nv + ni, nv + ni + 1
        # EMF behind Rs Ls -> switch node (1 nF) -> 10 mOhm -> line node 0
        Rs, Ls, Cs, Ron = 2.0, 0.08, 1e-9, 0.01
        A[isrc, isrc] = -Rs / Ls; A[isrc, vsw] = -1 / Ls
        A[vsw, isrc] = 1 / Cs; A[vsw, vsw] = -1 / (Ron * Cs); A[vsw, 0] = 1 / (Ron * Cs)
        A[0, vsw] += 1 / (Ron * wn[0] * Cp); A[0, 0] += -1 / (Ron * wn[0] * Cp)
        A[nv - 1, nv - 1] += -1 / (400.0 * wn[-1] * Cp)              # 400 Ohm load at the far end
        if closed_fault:
            kf = int(round(38.0 / DX))
            A[kf, kf] += -1 / (0.1 * wn[kf] * Cp)
    return A.tocsc(), nv, ni, wn


def modelica_e1(n, R):
    return f"""model E1
  parameter Integer n = {n};
  parameter Real dx = {DX}, L = {Lp}, C = {Cp}, R = {R};
  parameter Real wn[n + 1] = cat(1, {{dx / 2}}, fill(dx, n - 1), {{dx / 2}});
  Real v[n + 1](start = {{exp(-((k - 1) * dx - 50.0) ^ 2 / (2 * 2.0 ^ 2)) for k in 1:n + 1}}, each fixed = true);
  Real i[n](each start = 0, each fixed = true);
  Real energy;
equation
  wn[1] * C * der(v[1]) = -i[1];
  for k in 2:n loop
    wn[k] * C * der(v[k]) = i[k - 1] - i[k];
  end for;
  wn[n + 1] * C * der(v[n + 1]) = i[n];
  for k in 1:n loop
    L * der(i[k]) = (v[k] - v[k + 1]) / dx - R * i[k];
  end for;
  energy = 0.5 * C * sum(wn[k] * v[k] ^ 2 for k in 1:n + 1) + 0.5 * L * dx * sum(i[k] ^ 2 for k in 1:n);
end E1;
"""


def modelica_e2(n):
    kf = int(round(38.0 / DX)) + 1
    return f"""model E2
  constant Real pi = 3.14159265358979323846;
  parameter Integer n = {n};
  parameter Real dx = {DX}, L = {Lp}, C = {Cp}, R = {Rp};
  parameter Real wn[n + 1] = cat(1, {{dx / 2}}, fill(dx, n - 1), {{dx / 2}});
  parameter Real Rs = 2.0, Ls = 0.08, Cs = 1e-9, Ron = 0.01, Rload = 400.0, Rf = 0.1, tf = 0.010;
  Real v[n + 1](each start = 0, each fixed = true);
  Real i[n](each start = 0, each fixed = true);
  Real isrc(start = 0, fixed = true), vsw(start = 0, fixed = true);
  Real ifault, iterm;
equation
  Ls * der(isrc) = 179600.0 * sin(2 * pi * 50 * time) - Rs * isrc - vsw;
  Cs * der(vsw) = isrc - (vsw - v[1]) / Ron;
  iterm = (vsw - v[1]) / Ron;
  ifault = if time >= tf then v[{kf}] / Rf else 0;
  wn[1] * C * der(v[1]) = iterm - i[1];
  for k in 2:n loop
    wn[k] * C * der(v[k]) = i[k - 1] - i[k] - (if k == {kf} then ifault else 0);
  end for;
  wn[n + 1] * C * der(v[n + 1]) = i[n] - v[n + 1] / Rload;
  for k in 1:n loop
    L * der(i[k]) = (v[k] - v[k + 1]) / dx - R * i[k];
  end for;
end E2;
"""


GBODE = lambda m, dt: ("gbode", f"-gbm={m} -gbctrl=const -initialStepSize={dt:g}")


def om_run(workdir, model, name, stop, method, tol=1e-6, step=None, n_out=2000, flt="time|energy", simflags=""):
    os.makedirs(workdir, exist_ok=True)
    open(os.path.join(workdir, f"{name}.mo"), "w").write(model)
    intervals = n_out if step is None else int(round(stop / step))
    tag = simflags.split()[0][5:] if simflags else method
    fp = f"{name}_{tag}_{tol:g}_{step or 0:g}".replace(".", "p").replace("-", "m")
    extra = f', simflags="{simflags}"' if simflags else ""
    mos = (f'loadFile("{name}.mo"); getErrorString();\n'
           f'res := simulate({name}, stopTime={stop}, numberOfIntervals={intervals}, tolerance={tol}, method="{method}", '
           f'outputFormat="csv", fileNamePrefix="{fp}", variableFilter="{flt}"{extra}); getErrorString();\n'
           f'print(res.messages);\n')
    open(os.path.join(workdir, f"{fp}.mos"), "w").write(mos)
    t0 = time.time()
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{workdir}:/work", "-w", "/work", IMAGE, "omc", f"{fp}.mos"],
                       capture_output=True, text=True)
    wall = time.time() - t0
    csv = os.path.join(workdir, f"{fp}_res.csv")
    ok = os.path.exists(csv)
    data = None
    if ok:
        import csv as _csv
        with open(csv) as fh:
            hdr = next(_csv.reader(fh))
        try:
            d = np.loadtxt(csv, delimiter=",", skiprows=1, ndmin=2)
            data = {h: d[:, j] for j, h in enumerate(hdr)}
            if d.shape[0] < 2 or d[-1, 0] < 0.999 * stop:
                ok = False
        except ValueError:
            ok = False
    msg = r.stdout[-600:].replace("\n", " ")
    return {"ok": ok, "wall_s": wall, "data": data, "msg": msg}


def e1(out):
    n = int(round(LEN / DX))
    A, nv, ni, wn = line_matrix(0.0, n)
    x = np.arange(nv) * DX
    y0 = np.concatenate([np.exp(-(x - 50.0) ** 2 / (2 * 2.0 ** 2)), np.zeros(ni)])
    W = np.concatenate([0.5 * Cp * wn, 0.5 * Lp * DX * np.ones(ni)])
    E0 = float(W @ y0 ** 2)
    T = 0.020
    from scipy.sparse.linalg import expm_multiply
    yref = expm_multiply(A * T, y0)
    rows = []
    for m in ("GL4", "GL6", "RADAU5", "LIIIA6", "LIIIC6"):
        for dt in (2.5e-6, 10e-6):
            t0 = time.time()
            it = IRK(A, dt, m); y = y0.copy()
            for k in range(int(round(T / dt))):
                y = it.step(y, k * dt, lambda t: 0.0)
            rows.append({"tool": "tfsim", "method": m, "dt_us": dt * 1e6, "tol": None, "energy_ratio": float(W @ y ** 2) / E0,
                         "err": float(np.max(np.abs(y[:nv] - yref[:nv]))), "wall_s": time.time() - t0, "ok": True})
            print(rows[-1])
    mo = modelica_e1(n, 0.0)
    flt = "time|energy|v.*"
    cases = [("dassl", 1e-4, None, ""), ("dassl", 1e-6, None, ""), ("dassl", 1e-8, None, ""), ("ida", 1e-6, None, "")]
    for m in ("trapezoid", "impl_euler", "gauss2", "gauss3", "radauIIA3"):
        for dt in (2.5e-6, 10e-6):
            cases.append((*GBODE(m, dt)[:1], 1e-6, dt, GBODE(m, dt)[1]))
    for method, tol, step, fl in cases:
        r = om_run(os.path.join(out, "e1"), mo, "E1", T, method, tol, step, n_out=200, flt=flt, simflags=fl)
        label = fl.split()[0][5:] if fl else method
        row = {"tool": "OpenModelica", "method": label, "dt_us": step * 1e6 if step else None, "tol": tol,
               "wall_s": r["wall_s"], "ok": r["ok"]}
        if r["ok"]:
            d = r["data"]
            row["energy_ratio"] = float(d["energy"][-1] / d["energy"][0])
            vT = np.array([d[f"v[{k + 1}]"][-1] for k in range(nv)])
            row["err"] = float(np.max(np.abs(vT - yref[:nv])))
        else:
            row["msg"] = r["msg"]
        rows.append(row)
        print({k: v for k, v in row.items() if k != "msg"})
    json.dump(rows, open(os.path.join(out, "e1.json"), "w"), indent=1)
    return rows


def e2(out):
    n = int(round(LEN / DX))
    T, tf = 0.030, 0.010
    A0, nv, ni, wn = line_matrix(Rp, n, False, True)
    A1, *_ = line_matrix(Rp, n, True, True)
    isrc = nv + ni
    kf = int(round(38.0 / DX))
    Lsrc = 0.08

    def b(t):
        v = np.zeros(A0.shape[0]); v[isrc] = 179600.0 * math.sin(2 * math.pi * 50 * t) / Lsrc
        return v

    def run(m, dt, startup=0):
        it0, it1 = IRK(A0, dt, m), IRK(A1, dt, m)
        rd = IRK(A1, dt, "RADAU5") if startup else None
        y = np.zeros(A0.shape[0]); t = 0.0
        nst = int(round(T / dt)); kf_step = int(round(tf / dt))
        out_t, out_if, out_it = [], [], []
        for k in range(nst):
            if k < kf_step:
                it = it0
            else:
                it = rd if (startup and k - kf_step < startup) else it1
            y = it.step(y, t, b); t += dt
            out_t.append(t); out_if.append(y[kf] / 0.1 if k + 1 >= kf_step else 0.0); out_it.append((y[isrc + 1] - y[0]) / 0.01)
        return np.array(out_t), np.array(out_if), np.array(out_it)

    t0 = time.time()
    tr, ifr, itr = run("RADAU5", 0.25e-6)
    print("reference", time.time() - t0)
    rows = []

    def score(t, i_f, i_t):
        sel = (t > tf + 1e-4) & (t < T - 1e-4)
        rf_ = np.interp(t[sel], tr, ifr); rt_ = np.interp(t[sel], tr, itr)
        return (float(np.sqrt(np.mean((i_f[sel] - rf_) ** 2)) / np.max(np.abs(ifr))),
                float(np.sqrt(np.mean((i_t[sel] - rt_) ** 2)) / np.max(np.abs(itr))))

    for m, st in (("GL4", 0), ("GL4", 6), ("GL2", 0), ("RADAU5", 0), ("LIIIC4", 0), ("LIIIC6", 0), ("LIIIA6", 0), ("GL6", 6)):
        t0 = time.time()
        t, i_f, i_t = run(m, 2.5e-6, st)
        e_f, e_t = score(t, i_f, i_t)
        rows.append({"tool": "tfsim", "method": m + (f"+{st} Radau steps" if st else ""), "dt_us": 2.5, "err_fault": e_f,
                     "err_term": e_t, "wall_s": time.time() - t0, "ok": True})
        print(rows[-1])
    mo = modelica_e2(n)
    cases = [("dassl", 1e-6, None, ""), ("dassl", 1e-8, None, ""), ("ida", 1e-6, None, "")]
    for m in ("expl_euler", "rungekutta", "trapezoid", "impl_euler", "gauss2", "gauss3", "radauIIA3", "lobattoIIIC3"):
        cases.append((*GBODE(m, 2.5e-6)[:1], 1e-6, 2.5e-6, GBODE(m, 2.5e-6)[1]))
    for method, tol, step, fl in cases:
        r = om_run(os.path.join(out, "e2"), mo, "E2", T, method, tol, step, n_out=12000, flt="time|ifault|iterm", simflags=fl)
        label = fl.split()[0][5:] if fl else method
        row = {"tool": "OpenModelica", "method": label, "dt_us": step * 1e6 if step else None, "tol": tol, "wall_s": r["wall_s"], "ok": r["ok"]}
        if r["ok"]:
            d = r["data"]
            fin = np.all(np.isfinite(d["ifault"])) and np.all(np.isfinite(d["iterm"]))
            if fin:
                row["err_fault"], row["err_term"] = score(d["time"], d["ifault"], d["iterm"])
            else:
                row["ok"] = False; row["msg"] = "non finite values"
        else:
            row["msg"] = r["msg"]
        rows.append(row)
        print({k: v for k, v in row.items() if k != "msg"})
    json.dump(rows, open(os.path.join(out, "e2.json"), "w"), indent=1)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--e1", action="store_true")
    ap.add_argument("--e2", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "out", "stiff"))
    a = ap.parse_args()
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    if a.e1 or not a.e2:
        e1(a.out)
    if a.e2 or not a.e1:
        e2(a.out)
