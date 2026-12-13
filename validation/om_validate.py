"""Validation of tfsim network cases against an independent OpenModelica model.

For every case XML in validation/cases this script
  1. runs tfsim (power flow, then the transient with the fault switching of the case),
  2. writes a Modelica model of the same network in phase coordinates, from the element data only:
       * generator: sinusoidal EMF (the tfsim power flow EMF, constant) behind the 3x3 R and L matrices of its
         sequence data, star point grounded through Rn + Ln or floating,
       * load: series R L per phase from P and Q at the rated voltage, grounded or floating star,
       * transformer: three ideal single phase cores; each winding side is a star (grounded through its neutral
         impedance, or floating) or a delta; the delta orientation and the phase assignment are found here from
         the IEC clock number; leakage split in two halves (star equivalents at the terminals); magnetizing
         inductance across each winding of the end side,
       * pi section: series R L and half the shunt capacitance at both ends (3x3 from sequence data),
       * line: the same staggered grid as tfsim (node capacitance, series R L per segment, the series capacitor
         in its segment), so the comparison checks the network, transformers, power flow, fault branch and time
         integration and not the spatial discretization (see verification/nilt_line.py for that),
       * fault: conductance matrix of the fault type at the fault node, switched on at the closing time; on
         opening each phase is interrupted at its next current zero (grounded fault types),
  3. simulates it with DASSL (tolerance 1e-8) in Docker from rest, lets the start up decay for --settle seconds
     (an integer number of periods, so the EMF phase at the end of the settling equals tfsim at t = 0),
  4. compares the line terminal voltages and currents and the fault current.

The Modelica models are written to validation/models/<case>/, results and the comparison to
validation/results/<case>/. Docker (colima) must run: colima start.

usage: python validation/om_validate.py [case ...] [--settle 1.0] [--dx-km 2] [--dt-us 2.5] [--compare-only]
"""
import argparse
import cmath
import csv as _csv
import glob
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api, network as N, simulator as fsim  # noqa: E402

IMAGE = "openmodelica/openmodelica:v1.24.4-minimal"
A = cmath.exp(2j * math.pi / 3)


def fmt(x):
    return f"{float(x):.12e}"


def vec(v):
    return "{" + ", ".join(fmt(x) for x in v) + "}"


def mat(m):
    return "{" + ", ".join(vec(r) for r in m) + "}"


def circ(m1, m0):
    s, mu = (m0 + 2 * m1) / 3, (m0 - m1) / 3
    return np.array([[s if i == j else mu for j in range(3)] for i in range(3)])


# --------------------------------------------------------------------------------------------------------------
# vector groups
# --------------------------------------------------------------------------------------------------------------
def winding_matrix(kind, o):
    """Winding voltages from terminal voltages (relative to the star point for Y). D: winding k is k -> k + o."""
    if kind in ("Y", "YN"):
        return np.eye(3)
    M = np.zeros((3, 3))
    for k in range(3):
        M[k, k], M[k, (k + o) % 3] = 1.0, -1.0
    return M


def vector_group(code):
    """Find delta orientations, phase assignment and polarity that realize the internal code (side 1 = end,
    side 2 = bus, side 2 lags side 1 by clock x 30 degrees). Returns A1, A2 and the signed permutation P with
    winding voltages w2 = n P w1."""
    c = N.parse_connection(code)
    want = cmath.exp(-1j * c["clock"] * math.pi / 6)
    v1 = np.array([1, A ** 2, A])                      # positive sequence a, b, c
    for o1 in ((1, -1) if c["side1"] == "D" else (1,)):
        for o2 in ((1, -1) if c["side2"] == "D" else (1,)):
            A1, A2 = winding_matrix(c["side1"], o1), winding_matrix(c["side2"], o2)
            for s in range(3):
                for sg in (1, -1):
                    P = sg * np.roll(np.eye(3), s, axis=1)
                    w2 = P @ (A1 @ v1)
                    v2 = np.linalg.pinv(A2) @ w2
                    r = v2[0] / v1[0]
                    if abs(r / abs(r) - want) < 1e-9 and np.allclose(v2, v2[0] * np.array([1, A ** 2, A])):
                        return {"A1": A1, "A2": A2, "P": P, "side1": c["side1"], "side2": c["side2"],
                                "scale": 1.0 / abs(r)}
    raise ValueError(f"vector group {code} not realized")


# --------------------------------------------------------------------------------------------------------------
# model writer
# --------------------------------------------------------------------------------------------------------------
class Writer:
    def __init__(self):
        self.decl, self.eq = [], []

    def p(self, name, value):
        if np.ndim(value) == 0:
            self.decl.append(f"  parameter Real {name} = {fmt(value)};")
        elif np.ndim(value) == 1:
            self.decl.append(f"  parameter Real {name}[{len(value)}] = {vec(value)};")
        else:
            self.decl.append(f"  parameter Real {name}[3, 3] = {mat(value)};")

    def v(self, decl):
        self.decl.append("  " + decl + ";")

    def e(self, line):
        self.eq.append("  " + line + ";")


C_STRAY = 10e-9      # F, transformer terminal and floating star point capacitance to ground (makes every node a state)


def star_point(W, name, currents, grounded, Rn, Ln):
    """Potential of a star point that collects the currents sum(currents): grounded through Rn + Ln, or floating
    with C_STRAY to ground."""
    if grounded:
        W.v(f"Real {name}")
        W.e(f"{name} = {fmt(Rn)} * sum({currents}) + {fmt(Ln)} * der(sum({currents}))")
    else:
        W.v(f"Real {name}(start = 0, fixed = true)")
        W.e(f"{fmt(C_STRAY)} * der({name}) = sum({currents})")


def feeder_model(W, f, key, w, emf, bus):
    """Equations of one closed feeder. Returns the expression of its current into the bus (3 vector)."""
    s = f.s
    e = s["end"]
    x = key
    W.v(f"Real i{x}[3](each start = 0, each fixed = true) \"end element current, towards the bus\"")
    if f.kind == "generator":
        R0, L0 = (e["R1"] if e["R0"] is None else e["R0"]), (e["L1"] if e["L0"] is None else e["L0"])
        W.p(f"E{x}", np.abs(emf)); W.p(f"ph{x}", np.angle(emf))
        W.p(f"Rg{x}", circ(e["R1"], R0)); W.p(f"Lg{x}", circ(e["L1"], L0))
        src = "{" + ", ".join(f"E{x}[{k}] * cos(w0 * time + ph{x}[{k}])" for k in (1, 2, 3)) + "}"
    elif f.kind == "load":
        v = e["V_kV_ll"] * 1e3
        z = v ** 2 / np.conj((e["P_MW"] + 1j * e["Q_MVar"]) * 1e6)
        W.p(f"Rg{x}", np.eye(3) * z.real); W.p(f"Lg{x}", np.eye(3) * z.imag / w)
        src = "zeros(3)"
    else:
        raise ValueError(f"{f.name}: {f.kind} is not part of the OpenModelica validation")
    star_point(W, f"vn{x}", f"i{x}", e.get("grounded", True), e["Rn"], e["Ln"])
    W.v(f"Real ut{x}[3] \"end element terminals\"")
    W.e(f"ut{x} = {src} - Rg{x} * i{x} - Lg{x} * der(i{x}) - fill(vn{x}, 3)")
    if f.has_pi:
        pi = s["pi"]
        R0, L0, C0 = (pi["R1"] if pi["R0"] is None else pi["R0"]), (pi["L1"] if pi["L0"] is None else pi["L0"]), \
            (pi["C1"] if pi["C0"] is None else pi["C0"])
        W.p(f"Rq{x}", circ(pi["R1"], R0)); W.p(f"Lq{x}", circ(pi["L1"], L0)); W.p(f"Cq{x}", 0.5 * circ(pi["C1"], C0))
        W.v(f"Real iq{x}[3](each start = 0, each fixed = true) \"pi series current\"")
        W.v(f"Real vq{x}[3](each start = 0, each fixed = true) \"pi node on the feeder side\"")
        out_node = f"vq{x}"
    else:
        out_node = bus
    if f.has_xf:
        xf = s["transformer"]
        vg = vector_group(xf["connection"])
        n = float(xf["ratio"]) * vg["scale"]
        k1 = 3.0 if vg["side1"] == "D" else 1.0          # star equivalent -> winding (delta) impedance
        k2 = 3.0 if vg["side2"] == "D" else 1.0
        W.p(f"n{x}", n); W.p(f"P{x}", vg["P"]); W.p(f"A1{x}", vg["A1"]); W.p(f"A2{x}", vg["A2"])
        W.p(f"R1w{x}", k1 * xf["R1_p"]); W.p(f"L1w{x}", k1 * xf["L1_p"])
        W.p(f"R2w{x}", k2 * xf["R1_s"]); W.p(f"L2w{x}", k2 * xf["L1_s"])
        W.p(f"Lmw{x}", k1 * xf["Lm1"])
        W.v(f"Real up{x}[3](each start = 0, each fixed = true) \"end side terminals (stray C)\"")
        W.v(f"Real iw1{x}[3](each start = 0, each fixed = true)")
        W.v(f"Real iw2{x}[3](each start = 0, each fixed = true)")
        W.v(f"Real e1{x}[3] \"core voltage, end windings\"")
        W.v(f"Real w1{x}[3]"); W.v(f"Real w2{x}[3]")
        # end element into the end terminals
        W.e(f"ut{x} = up{x}")
        W.e(f"{fmt(C_STRAY)} * der(up{x}) = i{x} - transpose(A1{x}) * iw1{x}")
        for side, A_, kind, rn, ln, u, iw in (("1", "A1", vg["side1"], xf["Rn_p"], xf["Ln_p"], f"up{x}", f"iw1{x}"),
                                             ("2", "A2", vg["side2"], xf["Rn_s"], xf["Ln_s"], out_node, f"iw2{x}")):
            if kind == "D":
                W.e(f"w{side}{x} = {A_}{x} * {u}")
            else:
                star_point(W, f"nn{side}{x}", iw, kind == "YN", rn, ln)
                W.e(f"w{side}{x} = {u} - fill(nn{side}{x}, 3)")
        # two winding cores: leakage in the windings, magnetizing on the end side
        W.e(f"w1{x} = R1w{x} * iw1{x} + L1w{x} * der(iw1{x}) + e1{x}")
        W.e(f"w2{x} = R2w{x} * iw2{x} + L2w{x} * der(iw2{x}) + n{x} * P{x} * e1{x}")
        W.e(f"e1{x} = Lmw{x} * der(iw1{x} + n{x} * transpose(P{x}) * iw2{x})")
        into = f"(-transpose(A2{x}) * iw2{x})"
    else:
        W.e(f"ut{x} = {out_node}")
        into = f"i{x}"
    if f.has_pi:
        W.e(f"Cq{x} * der(vq{x}) = {into} - iq{x}")
        W.e(f"vq{x} - Rq{x} * iq{x} - Lq{x} * der(iq{x}) = {bus}")
        W.v(f"Real ibus{x}[3]")
        W.e(f"ibus{x} = iq{x} - Cq{x} * der({bus})")
        return f"ibus{x}"
    return into


def fault_matrix(ftype, R, legs):
    """Independent restatement of the fault branch: grounded types each phase to ground, XY one R between the
    phases, ABC an isolated star."""
    s = ftype.upper().replace("-", "")
    g = 1.0 / R
    grounded = s.endswith("G")
    ph = [ "ABC".index(c) for c in (s[:-1] if grounded else s)]
    ph = [p for p in ph if p in legs]
    G = np.zeros((3, 3))
    if grounded:
        for p in ph:
            G[p, p] = g
    elif len(ph) == 2 and len(s) == 2:
        p, q = ph
        G[p, p] = G[q, q] = g
        G[p, q] = G[q, p] = -g
    elif len(ph) == 3:
        G = g * (np.eye(3) - np.ones((3, 3)) / 3)
    elif len(ph) == 2:
        m = np.array([i in ph for i in range(3)], float)
        G = g * (np.diag(m) - np.outer(m, m) / 2)
    return G


def modelica(sim, res, scen, a):
    cfg = sim.cfg
    w, f0 = cfg["omega"], cfg["freq"]
    s1, s0 = cfg["seq1"], cfg["seq0"]
    L, xf = cfg["length_km"], scen["fault"]["location_km"]
    n1, n2 = max(4, int(round(xf / a.dx_km))), max(4, int(round((L - xf) / a.dx_km)))
    x_nodes = np.concatenate([np.linspace(0, xf, n1 + 1), np.linspace(xf, L, n2 + 1)[1:]])
    N_ = n1 + n2
    seg = np.diff(x_nodes)
    wn = np.zeros(N_ + 1)
    wn[:-1] += seg / 2
    wn[1:] += seg / 2
    sc = fsim.resolve_series_comp(cfg, x_nodes)
    W = Writer()
    W.decl += ["model Case", f"  parameter Real w0 = {fmt(w)};", f"  parameter Integer N = {N_};",
               f"  parameter Integer nf = {n1 + 1} \"fault node\";"]
    W.p("seg", seg); W.p("wn", wn)
    W.p("Rl", circ(s1["R"], s0["R"])); W.p("Ll", circ(s1["L"], s0["L"]))
    W.p("Cl", circ(s1["C"], s0["C"])); W.p("Gl", circ(s1["G"], s0["G"]))
    W.v("Real v[N + 1, 3](each start = 0, each fixed = true)")
    W.v("Real i[N, 3](each start = 0, each fixed = true)")
    W.v("Real vL[3]"); W.v("Real vR[3]")
    net = N.ScenarioNetwork(cfg, scen, a.dx_km)
    inj = {"left": [], "right": []}
    names = []
    for side, busv, bidx in (("left", "vL", "1"), ("right", "vR", "N + 1")):
        for f in net.feeders[side]:
            if not net.switch_state[(side, f.name)]:
                continue
            key = f.name
            emf = res.power_flow["emf"].get((side, f.name)) if f.kind == "generator" else None
            inj[side].append(feeder_model(W, f, key, w, emf, busv))
            names.append(f"{side}:{f.name}")
    W.v("Real iL[3] \"into the line, left\""); W.v("Real iR[3] \"into the line, right\"")
    W.e("vL = v[1, :]"); W.e("vR = v[N + 1, :]")
    W.e("iL = " + (" + ".join(inj["left"]) or "zeros(3)"))
    W.e("iR = " + (" + ".join(inj["right"]) or "zeros(3)"))
    # fault branch
    fr = scen["fault"]["resistor"]
    ev = [e for e in scen["events"] if e.get("target") == fr.get("id")]
    t_on = [a.settle + e["t_ms"] * 1e-3 for e in ev if e["state"] == "closed"]
    t_off = [a.settle + e["t_ms"] * 1e-3 for e in ev if e["state"] == "open"]
    if len(t_on) > 1 or len(t_off) > 1:
        raise ValueError("one closing and at most one opening of the fault resistor")
    ft = scen["fault"]["type"]
    grounded = ft.replace("-", "").upper().endswith("G")
    if t_off and not grounded:
        raise ValueError("opening at current zeros is written here for grounded fault types only")
    W.p("Gf", fault_matrix(ft, fr["R"], {0, 1, 2}))
    W.v("Real ifault[3]")
    W.v("discrete Boolean leg[3](each start = true, each fixed = true)")
    W.v("Boolean pos[3]")
    ton = t_on[0] if t_on else 1e9
    toff = t_off[0] if t_off else 1e9
    W.e("for k in 1:3 loop pos[k] = (Gf[k, :] * v[nf, :]) > 0; end for")
    W.eq.append(f"  for k in 1:3 loop\n    when time > {toff:.9f} and change(pos[k]) then\n"
                f"      leg[k] = false;\n    end when;\n  end for;")
    W.e(f"for k in 1:3 loop ifault[k] = if time >= {ton:.9f} and leg[k] then Gf[k, :] * v[nf, :] else 0; end for"
        if grounded else f"ifault = if time >= {ton:.9f} then Gf * v[nf, :] else zeros(3)")
    W.e("for k in 2:N loop wn[k] * Cl * der(v[k, :]) = i[k - 1, :] - i[k, :] - wn[k] * Gl * v[k, :] "
        "- (if k == nf then ifault else zeros(3)); end for")
    W.e("wn[1] * Cl * der(v[1, :]) = iL - i[1, :] - wn[1] * Gl * v[1, :]")
    W.e("wn[N + 1] * Cl * der(v[N + 1, :]) = i[N, :] + iR - wn[N + 1] * Gl * v[N + 1, :]")
    if sc:
        ks = sc["ks"] + 1
        W.p("Csc", sc["C"])
        W.v("Real vc[3](each start = 0, each fixed = true)")
        W.e(f"Csc * der(vc) = i[{ks}, :]")
        W.e(f"for k in 1:N loop Ll * der(i[k, :]) = (v[k, :] - v[k + 1, :] - (if k == {ks} then vc else zeros(3))) "
            f"/ seg[k] - Rl * i[k, :]; end for")
    else:
        W.e("for k in 1:N loop Ll * der(i[k, :]) = (v[k, :] - v[k + 1, :]) / seg[k] - Rl * i[k, :]; end for")
    mo = "\n".join(W.decl) + "\nequation\n" + "\n".join(W.eq) + "\nend Case;\n"
    return mo, names


def run_om(work, mo, t_end, tol):
    os.makedirs(work, exist_ok=True)
    open(os.path.join(work, "Case.mo"), "w").write(mo)
    n_int = int(round(t_end / 10e-6))
    mos = ('loadFile("Case.mo"); getErrorString();\n'
           f'res := simulate(Case, startTime=0, stopTime={t_end}, numberOfIntervals={n_int}, tolerance={tol}, '
           'method="dassl", outputFormat="csv", variableFilter="time|vL.*|vR.*|iL.*|iR.*|ifault.*"); '
           'getErrorString();\nprint(res.messages);\n')
    open(os.path.join(work, "run.mos"), "w").write(mos)
    t0 = time.time()
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/work", "-w", "/work", IMAGE, "omc", "run.mos"],
                       capture_output=True, text=True)
    open(os.path.join(work, "omc.log"), "w").write(r.stdout + r.stderr)
    for junk in glob.glob(os.path.join(work, "Case*")):
        if not junk.endswith((".mo", "_res.csv")):
            os.remove(junk) if os.path.isfile(junk) else None
    return time.time() - t0


def compare(res, csv, a, out):
    with open(csv) as fh:
        hdr = next(_csv.reader(fh))
    d = np.loadtxt(csv, delimiter=",", skiprows=1)
    col = {h: d[:, j] for j, h in enumerate(hdr)}
    ts = col["time"] - a.settle
    om = {"VL": np.vstack([col[f"vL[{k}]"] for k in (1, 2, 3)]), "IL": np.vstack([col[f"iL[{k}]"] for k in (1, 2, 3)]),
          "VR": np.vstack([col[f"vR[{k}]"] for k in (1, 2, 3)]), "IR": np.vstack([col[f"iR[{k}]"] for k in (1, 2, 3)]),
          "IF": np.vstack([col[f"ifault[{k}]"] for k in (1, 2, 3)])}
    ref = {"VL": res.v_left, "IL": res.i_left, "VR": res.v_right, "IR": res.i_right, "IF": res.fault_current}
    tt = res.t
    m = ts >= -1e-9
    from scipy.signal import butter, sosfiltfilt
    sos = butter(4, 3500.0, fs=1.0 / (tt[1] - tt[0]), output="sos")
    t_ev = sorted(e["t_ms"] * 1e-3 for e in res.scen["events"]) or [tt[-1]]
    pre = tt < t_ev[0] - 5e-4
    rows = {}
    for k in ref:
        x = np.vstack([np.interp(tt, ts[m], om[k][p, m]) for p in range(3)])
        pk = max(np.max(np.abs(ref[k])), 1e-9)
        dd = x - ref[k]
        band = sosfiltfilt(sos, dd, axis=1)
        inner = (tt > 1e-3) & (tt < tt[-1] - 1e-3)
        rows[k] = {"peak": float(pk),
                   "prefault_max": float(np.max(np.abs(dd[:, pre])) / pk) if np.any(pre) and k != "IF" else None,
                   "rms": float(np.sqrt(np.mean(dd[:, inner] ** 2)) / pk),
                   "band_rms": float(np.sqrt(np.mean(band[:, inner] ** 2)) / pk),
                   "band_max": float(np.max(np.abs(band[:, inner])) / pk)}
    np.savez_compressed(os.path.join(out, "compare.npz"), t=tt, **{k + "_tfsim": v for k, v in ref.items()},
                        **{k + "_om": np.vstack([np.interp(tt, ts[m], om[k][p, m]) for p in range(3)]) for k in om})
    return rows


def run_case(path, a):
    name = os.path.splitext(os.path.basename(path))[0]
    sim = api.Simulator(path)
    scen = sim.scenario()
    print(f"== {name}: {scen['fault']['type']} at {scen['fault']['location_km']} km, "
          f"events {[(e['target'], e['t_ms'], e['state']) for e in scen['events']]}")
    t0 = time.time()
    res = sim.run(dt_us=a.dt_us, dx_km=a.dx_km, solver=a.solver, t_start_ms=0)
    wall_tf = time.time() - t0
    mo, names = modelica(sim, res, scen, a)
    mdir, rdir = os.path.join(HERE, "models", name), os.path.join(HERE, "results", name)
    os.makedirs(mdir, exist_ok=True); os.makedirs(rdir, exist_ok=True)
    open(os.path.join(mdir, "Case.mo"), "w").write(mo)
    work = os.path.join(HERE, "work", name)
    t_end = a.settle + scen["duration_ms"] * 1e-3
    csv = os.path.join(work, "Case_res.csv")
    wall_om = None
    if not a.compare_only:
        wall_om = run_om(work, mo, t_end, a.tol)
        if not os.path.exists(csv):
            raise SystemExit(f"OpenModelica failed for {name}, see {os.path.join(work, 'omc.log')}")
    rows = compare(res, csv, a, rdir)
    pf = api.power_flow_summary(res.power_flow, sim.cfg)
    summary = {"case": name, "feeders": names, "fault": scen["fault"]["type"], "x_km": scen["fault"]["location_km"],
               "R_ohm": scen["fault"]["resistor"]["R"], "events": scen["events"], "dx_km": a.dx_km, "dt_us": a.dt_us,
               "solver": a.solver, "om": {"method": "dassl", "tol": a.tol, "settle_s": a.settle},
               "wall_tfsim_s": wall_tf, "wall_om_s": wall_om, "errors": rows, "power_flow": pf,
               "fault_log": res.raw["fault_log"]["resistor"]}
    json.dump(summary, open(os.path.join(rdir, "summary.json"), "w"), indent=1, default=str)
    print(f"  tfsim {wall_tf:.1f} s, OpenModelica {wall_om or 0:.1f} s")
    print("  signal  prefault max   rms      3.5 kHz rms  3.5 kHz max   (relative to the tfsim peak)")
    for k, r in rows.items():
        pm = f"{r['prefault_max']:.2e}" if r["prefault_max"] is not None else "   -    "
        print(f"  {k:6s}  {pm:12s} {r['rms']:.2e}  {r['band_rms']:.2e}     {r['band_max']:.2e}")
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="*")
    ap.add_argument("--settle", type=float, default=1.0)
    ap.add_argument("--dx-km", type=float, default=2.0)
    ap.add_argument("--dt-us", type=float, default=2.5)
    ap.add_argument("--solver", default="gl4")
    ap.add_argument("--tol", type=float, default=1e-8)
    ap.add_argument("--compare-only", action="store_true")
    a = ap.parse_args(argv)
    f0 = 50.0
    if abs(a.settle * f0 - round(a.settle * f0)) > 1e-9:
        raise SystemExit("--settle must be an integer number of periods")
    cases = a.cases or sorted(glob.glob(os.path.join(HERE, "cases", "*.xml")))
    out = []
    for c in cases:
        if not os.path.exists(c):
            c = os.path.join(HERE, "cases", c if c.endswith(".xml") else c + ".xml")
        out.append(run_case(c, a))
    table = {s["case"]: {k: {kk: v[kk] for kk in ("prefault_max", "rms", "band_rms")} for k, v in s["errors"].items()}
             for s in out}
    json.dump(table, open(os.path.join(HERE, "results", "table.json" if not a.cases else "table_partial.json"), "w"),
              indent=1)


if __name__ == "__main__":
    main()
