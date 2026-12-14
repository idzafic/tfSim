"""Independent check of the line model with ngspice (three modal LTRA lines).

The case has two Thevenin sources at 220 kV and the 200 km line with a phase to ground fault through 4 Ohm at
38 km. ngspice solves the line with its own transmission line algorithm and its own integrator. Its sources are
set to the internal EMFs of the tfsim power flow, so both runs describe the same circuit. ngspice starts from
rest and runs for t_settle until the steady state is reached; tfsim starts from the exact steady state. The fault
closes 20 ms after the common time origin in both.

usage: python verification/ngspice_line.py [--x-km 38] [--fault A-G] [--rf 4] [--dt-us 2.5]
"""
import argparse
import math
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api, simulator as fsim  # noqa: E402

FAULT_NODES = {"A-G": [("a", "0")], "B-G": [("b", "0")], "C-G": [("c", "0")], "AB": [("a", "b")],
               "BC": [("b", "c")], "CA": [("c", "a")], "ABC": [("a", "b"), ("b", "c")]}


def netlist(sim, pf, scen, t_settle, t_end, dt, fault_node=None, t_fault=0.02):
    cfg = sim.cfg
    w = cfg["omega"]
    s1, s0 = cfg["seq1"], cfg["seq0"]
    pm = {k: ((s0[k] + 2 * s1[k]) / 3e3, (s0[k] - s1[k]) / 3e3) for k in ("R", "L", "G", "C")}   # per metre
    tri = lambda k: " ".join(f"{v:.9e}" for v in (pm[k][0], pm[k][1], pm[k][1], pm[k][0], pm[k][1], pm[k][0]))
    xf = scen["fault"]["location_km"]
    L = cfg["length_km"]
    tf = t_settle
    out = [f"* tfsim line check (modal LTRA), fault {scen['fault']['type']} at {xf} km", ".options method=gear maxord=2 reltol=1e-6 abstol=1e-6 vntol=1e-3"]
    # Modal decomposition: the line is transposed, so the power invariant Clarke matrix T decouples it into three
    # single conductor lines (0, alpha, beta). Each is an LTRA line (exact convolution solution of the RLC line).
    # At every junction (left end, fault point, right end) behavioural sources apply v_m = T v_ph and
    # i_ph = T^T i_m, with zero volt probes measuring the modal currents.
    T = fsim.clarke_matrix()
    mval = {0: {k: s0[k] / 1e3 for k in ("R", "L", "C")}, 1: {k: s1[k] / 1e3 for k in ("R", "L", "C")}}
    for mode in range(3):
        d = mval[0 if mode == 0 else 1]
        for seg, ln in enumerate((xf, L - xf)):
            out.append(f".model M{mode}S{seg} LTRA R={d['R']:.9e} L={d['L']:.9e} G=0 C={d['C']:.9e} LEN={ln * 1e3:.6f}")
    junctions = {"L": [("S0", "a")], "F": [("S0", "b"), ("S1", "a")], "R": [("S1", "b")]}
    for jn, ends in junctions.items():
        for seg, end in ends:
            for mode in range(3):
                mn = f"m{mode}{seg}{end}"
                expr = " + ".join(f"({T[mode, j]:.15f})*V({jn}{'abc'[j]})" for j in range(3))
                out.append(f"BV{mn} {mn}s 0 V = {expr}")
                out.append(f"VP{mn} {mn}s {mn} 0")
            for j, ph in enumerate("abc"):
                expr = " + ".join(f"({T[mode, j]:.15f})*i(VPm{mode}{seg}{end})" for mode in range(3))
                out.append(f"BI{jn}{seg}{end}{ph} {jn}{ph} 0 I = {expr}")
    for mode in range(3):
        for seg in (0, 1):
            out.append(f"O{mode}{seg} m{mode}S{seg}a 0 m{mode}S{seg}b 0 M{mode}S{seg}")
    for side, bus in (("left", "L"), ("right", "R")):
        f = next(x for x in scen["sides"][side]["feeders"] if x["kind"] == "generator")
        e = pf["emf"][(side, f["id"])]
        R1, L1, L0 = f["end"]["R1"], f["end"]["L1"], f["end"]["L0"]
        Ls, M = (L0 + 2 * L1) / 3, (L0 - L1) / 3
        for k, ph in enumerate("abc"):
            amp, phase = abs(e[k]), math.degrees(np.angle(e[k])) + 90.0        # Re(E e^jwt) = |E| sin(wt + arg E + 90)
            out.append(f"V{bus}{ph} e{bus}{ph} 0 0")                          # superposition: EMFs set to zero
            out.append(f"R{bus}{ph} e{bus}{ph} m{bus}{ph} {R1:.9e}")
            out.append(f"L{bus}{ph} m{bus}{ph} s{bus}{ph} {Ls:.9e}")
            out.append(f"RS{bus}{ph} s{bus}{ph} {bus}{ph} 0.01")                 # closed switch, R_on
            out.append(f"CS{bus}{ph} s{bus}{ph} 0 1e-9")                        # stray capacitance of the switch node
            out.append(f"VI{bus}{ph} {bus}{ph}x {bus}{ph} 0")
        for p1, p2 in (("a", "b"), ("b", "c"), ("c", "a")):
            out.append(f"K{bus}{p1}{p2} L{bus}{p1} L{bus}{p2} {M / Ls:.12f}")
    # current probes: the source current flows through VI from the x node into the bus node
    fixed = []
    for l in out:
        for b in "LR":
            for p in "abc":
                if l.startswith(f"RS{b}{p} "):
                    l = f"RS{b}{p} s{b}{p} {b}{p}x 0.01"
        fixed.append(l)
    out = fixed
    # fault branch of the superposition network: Rf in series with -v_pre(t), the prefault voltage at the fault
    # point, applied at the fault instant (t = 0 here, t = t_fault in tfsim)
    rf = scen["fault"]["resistor"]["R"]
    if scen["fault"]["type"] != "A-G":
        raise SystemExit("the superposition check is written for A-G faults")
    vpre = pf["V_nodes"][:, fault_node]
    amp, phase = abs(vpre[0]), math.degrees(np.angle(vpre[0]) + cfg["omega"] * t_fault) + 90.0
    out.append(f"RF0 Fa fx {rf}")
    out.append(f"VSUP fx 0 SIN(0 {-amp:.6f} {cfg['freq']} 0 0 {phase:.9f})")
    out.append(f".tran {dt:.3e} {t_end:.6f} 0 {dt:.3e} uic")
    out.append(".control\nset filetype=ascii\nrun\nwrdata OUT v(La) v(Lb) v(Lc) i(VILa) i(VILb) i(VILc) v(Ra) v(Rb) v(Rc) i(VIRa) i(VIRb) i(VIRc)\n.endc\n.end")
    return "\n".join(out), tf


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "case_line_220kV.xml"))
    ap.add_argument("--x-km", type=float, default=38.0)
    ap.add_argument("--fault", default="A-G")
    ap.add_argument("--rf", type=float, default=4.0)
    ap.add_argument("--dt-us", type=float, default=2.5)
    ap.add_argument("--settle", type=float, default=0.6)
    ap.add_argument("--window-ms", type=float, default=60.0)
    ap.add_argument("--solver", default="gl4")
    ap.add_argument("--dx-km", type=float, default=0.25)
    ap.add_argument("--fc", type=float, default=3500.0)
    ap.add_argument("--reuse-spice", action="store_true", help="reuse out/OUT when the netlist is unchanged")
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    a = ap.parse_args(argv)
    sim = api.Simulator(a.config)
    scen = sim.scenario(fault=a.fault, x_km=a.x_km, rf=a.rf, trips="S7 20", duration_ms=a.window_ms)
    res = sim.run(fault=a.fault, x_km=a.x_km, rf=a.rf, trips="S7 20", duration_ms=a.window_ms, dt_us=a.dt_us,
                  solver=a.solver, dx_km=a.dx_km)
    pf = res.power_flow
    base = sim.run(fault=a.fault, x_km=a.x_km, rf=a.rf, trips="", duration_ms=a.window_ms, dt_us=a.dt_us,
                   solver=a.solver, dx_km=a.dx_km)
    os.makedirs(a.out, exist_ok=True)
    from tfsim import network as N
    fn = N.ScenarioNetwork(sim.cfg, scen, a.dx_km).fault_node
    t_win = (a.window_ms - 20.0) * 1e-3
    net, _ = netlist(sim, pf, scen, 0.0, t_win, a.dt_us * 1e-6, fn, 0.020)
    cir = os.path.join(a.out, "ngspice_line.cir")
    dat = os.path.join(a.out, "OUT")
    same = os.path.exists(cir) and open(cir).read() == net and os.path.exists(dat)
    r = None
    if not (a.reuse_spice and same):
        open(cir, "w").write(net)
        if os.path.exists(dat):
            os.remove(dat)
        import time
        t0 = time.time()
        r = subprocess.run(["ngspice", "-b", os.path.basename(cir)], cwd=a.out, capture_output=True, text=True)
        print(f"ngspice wall time {time.time() - t0:.1f} s")
    else:
        print("reusing the ngspice result")
    if not os.path.exists(dat):
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit("ngspice failed")
    d = np.loadtxt(dat)
    ts = d[:, 0]
    cols = d[:, 1::2]
    # i(VI) flows into the bus; the line is the only other branch at the bus: it is the current into the line
    sp_ = {"VL": cols[:, 0:3].T, "IL": cols[:, 3:6].T, "VR": cols[:, 6:9].T, "IR": cols[:, 9:12].T}
    k0 = int(round(0.020 / (a.dt_us * 1e-6)))
    tt = res.t[k0:] - res.t[k0]
    ref = {}
    for k, x, y in (("VL", res.v_left, base.v_left), ("IL", res.i_left, base.i_left), ("VR", res.v_right, base.v_right),
                    ("IR", res.i_right, base.i_right)):
        ref[k] = (x - y)[:, k0:]
    rows = []
    sel = (tt > 2e-5) & (tt < ts[-1])
    from scipy.signal import butter, sosfiltfilt
    sos = butter(4, a.fc, fs=1.0 / (tt[1] - tt[0]), output="sos")
    for k in ("VL", "IL", "VR", "IR"):
        x = np.vstack([np.interp(tt, ts, sp_[k][p]) for p in range(3)])
        pk = np.max(np.abs(ref[k]))
        xf_, rf_ = sosfiltfilt(sos, x, axis=1), sosfiltfilt(sos, ref[k], axis=1)
        sel2 = sel & (tt > 1e-3) & (tt < tt[-1] - 1e-3)
        rows.append((k, np.sqrt(np.mean((x[:, sel] - ref[k][:, sel]) ** 2)) / pk, np.max(np.abs(x[:, sel] - ref[k][:, sel])) / pk,
                     np.sqrt(np.mean((xf_[:, sel2] - rf_[:, sel2]) ** 2)) / pk, np.max(np.abs(xf_[:, sel2] - rf_[:, sel2])) / pk))
    print(f"ngspice LTRA (modal, exact line) against tfsim ({a.solver}, dt {a.dt_us} us, dx {a.dx_km} km): fault component "
          f"(superposition), {a.fault} at {a.x_km} km, Rf {a.rf} Ohm, {t_win * 1e3:.0f} ms after inception")
    print(f"signal  rms err   max err   | band limited to {a.fc:.0f} Hz: rms err  max err   (relative to the peak of the tfsim fault component)")
    for k, e2, e3, e4, e5 in rows:
        print(f"{k:6s}  {e2:8.2e}  {e3:8.2e}  |  {e4:8.2e}  {e5:8.2e}")
    np.savez_compressed(os.path.join(a.out, "ngspice_line.npz"), t=tt, ts=ts, **{k + "_tfsim": v for k, v in ref.items()},
                        **{k + "_ngspice": v for k, v in sp_.items()})
    return rows


if __name__ == "__main__":
    main()
