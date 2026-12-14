"""Independent check of the network model with DPsim (EMT domain, three phase, run in Docker).

DPsim is an open source simulator of RWTH Aachen (https://github.com/sogno-platform/dpsim). The DPsim network is
written here from the element data of the XML file (verification/case_om_6kV.xml), with DPsim's own components:
  * generator and YNd5 step up transformer: Thevenin equivalent seen from the 220 kV side,
      positive and negative sequence Zt + Zg (kV_hv/kV_lv)^2, zero sequence Zt (the delta winding closes the
      zero sequence current), Zt from uk_pct and Pcu_pct, coupled 3x3 R and L (emt.ph3.Resistor, emt.ph3.Inductor),
      EMF: open circuit HV voltage of the generator EMF of the tfsim power flow (emt.ph3.VoltageSource),
  * closed breaker: 10 mOhm,
  * line: DPsim has no distributed line model in the EMT domain, so the line is a chain of coupled pi sections
      (emt.ph3.PiLine) of dx km, split at the fault position,
  * fault: emt.ph3.Switch to ground, closed at 20 ms (4 Ohm in phase A).
DPsim starts from the steady state. The initial node voltages are found here by a nodal phasor solution of the
same DPsim network, and each DPsim component initializes its states from them. DPsim integrates with the
trapezoidal rule (resistive companion models, KLU).

The script runs in two parts. On the host it writes the case (JSON), runs DPsim in Docker and compares.
In the container it is called with --run case.json and needs only numpy and dpsimpy.

usage: python verification/dpsim_network.py [--dx-km 0.5] [--dt-us 1] [--compare-only]
"""
import argparse
import cmath
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = "sogno/dpsim:latest"
F0 = 50.0


def circ(m1, m0):
    s, mu = (m0 + 2 * m1) / 3, (m0 - m1) / 3
    return [[s if i == j else mu for j in range(3)] for i in range(3)]


# --------------------------------------------------------------------------------------------------------------
# host side: case data from the XML file and the tfsim power flow
# --------------------------------------------------------------------------------------------------------------
def build_case(cfgpath, x_km, rf, dx_km, dt, t_end):
    sys.path.insert(0, os.path.join(HERE, "..", "src"))
    from tfsim import api
    from atp_network import element_data, thevenin, hv_emf
    f0, L, seq, gens = element_data(cfgpath)
    assert abs(f0 - F0) < 1e-9
    pf = api.Simulator(cfgpath).power_flow(verbose=False)
    w = 2 * math.pi * f0
    src = {}
    for side in ("left", "right"):
        g = gens[side]
        assert g["group"] == "YNd5"
        z = thevenin(g, f0)
        e = hv_emf(pf["emf"][(side, g["id"])], g["kV_hv"], g["kV_lv"])
        src[side] = {"R": circ(z["R1"], z["R0"]), "L": circ(z["L1_mH"] * 1e-3, z["L0_mH"] * 1e-3),
                     "E_re": [x.real for x in e], "E_im": [x.imag for x in e]}
    n1, n2 = max(1, round(x_km / dx_km)), max(1, round((L - x_km) / dx_km))
    sections = [x_km / n1] * n1 + [(L - x_km) / n2] * n2
    line = {k: circ(seq["1"][k], seq["0"][k]) for k in ("R", "L", "C")}
    line["G"] = circ(1e-7, 1e-7)
    return {"f0": f0, "dt": dt, "t_end": t_end, "t_fault": 0.020, "rf": rf, "r_on": 1e-2, "src": src,
            "sections": sections, "nf": n1, "line": line, "w": w}


# --------------------------------------------------------------------------------------------------------------
# container side
# --------------------------------------------------------------------------------------------------------------
def steady_state(c):
    """Nodal phasor solution (peak phase values) of the network that is given to DPsim, fault open."""
    w = 2 * math.pi * c["f0"]
    nsec = len(c["sections"])
    # nodes: 0 left inner (between R and L), 1 left bus, 2 line node 0 ... nsec+2 line node nsec, right bus, right inner
    nl = nsec + 1
    idx = {"iL": 0, "bL": 1, "line0": 2, "bR": 2 + nl, "iR": 3 + nl}
    N = 4 + nl
    Y = np.zeros((3 * N, 3 * N), complex)
    J = np.zeros(3 * N, complex)

    def add(a, b, y):
        for (p, q, s) in ((a, a, 1), (b, b, 1), (a, b, -1), (b, a, -1)):
            if p is None or q is None:
                continue
            Y[3 * p:3 * p + 3, 3 * q:3 * q + 3] += s * y

    Rl, Ll, Cl, Gl = (np.array(c["line"][k]) for k in ("R", "L", "C", "G"))
    for side, inner, bus, end in (("left", "iL", "bL", idx["line0"]), ("right", "iR", "bR", idx["line0"] + nsec)):
        s = c["src"][side]
        e = np.array(s["E_re"]) + 1j * np.array(s["E_im"])
        yr = np.linalg.inv(np.array(s["R"]))
        # source with series R: Norton equivalent into the inner node
        add(idx[inner], None, yr)
        J[3 * idx[inner]:3 * idx[inner] + 3] += yr @ e
        add(idx[inner], idx[bus], np.linalg.inv(1j * w * np.array(s["L"])))
        add(idx[bus], end, np.eye(3) / c["r_on"])
    for k, d in enumerate(c["sections"]):
        a, b = idx["line0"] + k, idx["line0"] + k + 1
        add(a, b, np.linalg.inv(d * (Rl + 1j * w * Ll)))
        ysh = d * (Gl + 1j * w * Cl) / 2
        add(a, None, ysh)
        add(b, None, ysh)
    v = np.linalg.solve(Y, J).reshape(N, 3)
    return v, idx


def run_dpsim(path):
    import dpsimpy as dp
    c = json.load(open(path))
    v, idx = steady_state(c)
    k_ll = math.sqrt(1.5)                       # DPsim phasors are line to line rms: peak phase * sqrt(3/2)
    emt = dp.emt
    gnd = emt.SimNode.gnd
    nsec = len(c["sections"])

    def node(name, i):
        n = emt.SimNode(name, dp.PhaseType.ABC)
        n.set_initial_voltage(list(v[i] * k_ll))
        return n

    nodes, comps = [], []
    line_nodes = [node(f"n{k}", idx["line0"] + k) for k in range(nsec + 1)]
    nodes += line_nodes
    loggers = dp.Logger("dpsim_ag")
    for side, inner, bus, end in (("left", "iL", "bL", line_nodes[0]), ("right", "iR", "bR", line_nodes[-1])):
        s = c["src"][side]
        ne = emt.SimNode(f"e_{side}", dp.PhaseType.ABC)
        e = np.array(s["E_re"]) + 1j * np.array(s["E_im"])
        ne.set_initial_voltage(list(e * k_ll))
        ni, nb = node(f"i_{side}", idx[inner]), node(f"b_{side}", idx[bus])
        nodes += [ne, ni, nb]
        vs = emt.ph3.VoltageSource(f"vs_{side}")
        vs.set_parameters(np.array(e * k_ll).reshape(3, 1), c["f0"])
        r = emt.ph3.Resistor(f"r_{side}")
        r.set_parameters(np.array(s["R"]))
        l = emt.ph3.Inductor(f"l_{side}")
        l.set_parameters(np.array(s["L"]))
        brk = emt.ph3.Resistor(f"brk_{side}")
        brk.set_parameters(np.eye(3) * c["r_on"])
        vs.connect([gnd, ne])
        r.connect([ne, ni])
        l.connect([ni, nb])
        brk.connect([nb, end])
        comps += [vs, r, l, brk]
        loggers.log_attribute(f"v_{side}", "v", nb)
        loggers.log_attribute(f"i_{side}", "i_intf", brk)
    Rl, Ll, Cl, Gl = (np.array(c["line"][k]) for k in ("R", "L", "C", "G"))
    for k, d in enumerate(c["sections"]):
        pl = emt.ph3.PiLine(f"pi{k}")
        pl.set_parameters(d * Rl, d * Ll, d * Cl, d * Gl)
        pl.connect([line_nodes[k], line_nodes[k + 1]])
        comps.append(pl)
    fsw = emt.ph3.Switch("fault")
    big = 1e9
    fsw.set_parameters(np.eye(3) * big, np.diag([c["rf"], big, big]), False)
    fsw.connect([gnd, line_nodes[c["nf"]]])
    comps.append(fsw)
    loggers.log_attribute("i_fault", "i_intf", fsw)
    loggers.log_attribute("v_fault", "v", line_nodes[c["nf"]])
    system = dp.SystemTopology(c["f0"], nodes, comps)
    sim = dp.Simulation("dpsim_ag", dp.LogLevel.off)
    sim.set_system(system)
    sim.set_domain(dp.Domain.EMT)
    sim.set_time_step(c["dt"])
    sim.set_final_time(c["t_end"])
    sim.add_logger(loggers)
    sim.add_event(dp.event.SwitchEvent3Ph(c["t_fault"], fsw, True))
    t0 = time.time()
    sim.run()
    print(f"DPsim wall time {time.time() - t0:.1f} s, {len(comps)} components, {len(nodes)} nodes")


# --------------------------------------------------------------------------------------------------------------
# comparison
# --------------------------------------------------------------------------------------------------------------
def compare(a, out):
    sys.path.insert(0, os.path.join(HERE, "..", "src"))
    from tfsim import api
    from scipy.signal import butter, sosfiltfilt
    sim = api.Simulator(a.config)
    res = sim.run(fault="A-G", x_km=a.x_km, rf=a.rf, trips="S7 20", duration_ms=a.window_ms, dt_us=a.tfsim_dt_us,
                  dx_km=a.dx_km, solver=a.solver, startup_steps=a.startup_steps)
    d = np.genfromtxt(os.path.join(out, "logs", "dpsim_ag.csv"), delimiter=",", names=True)
    ts = d["time"]

    def g(name, n=3):
        return np.vstack([d[f"{name}_{k}"] for k in range(n)])
    # DPsim interface currents flow from the second terminal to the first: the breaker current
    # from the line end to the bus. tfsim measures the current from the bus into the line.
    dps = {"VL": g("v_left"), "IL": g("i_left"), "VR": g("v_right"), "IR": g("i_right"), "IF": (np.where(ts >= 0.020 - 1e-9, d["v_fault_0"] / a.rf, 0.0))[None, :]}
    ref = {"VL": res.v_left, "IL": res.i_left, "VR": res.v_right, "IR": res.i_right, "IF": res.fault_current[:1]}
    tt = res.t
    for k in ("IL", "IR", "IF"):            # fix the sign convention once from the prefault or fault data
        x = np.interp(tt, ts, dps[k][0])
        if np.dot(x, ref[k][0]) < 0:
            dps[k] = -dps[k]
    pre = tt < 0.0195
    post = (tt > 0.0205) & (tt < tt[-1] - 1e-4)
    sos = butter(4, 3500.0, fs=1.0 / (tt[1] - tt[0]), output="sos")
    rows = []
    print(f"DPsim (trapezoidal, dt {a.dt_us} us, pi sections {a.dx_km} km) against tfsim ({a.solver}, dt {a.tfsim_dt_us} us)")
    print("signal  prefault max err  fault rms err  fault max err | 3.5 kHz band: rms err  max err  (relative to the tfsim peak)")
    for k in ("VL", "IL", "VR", "IR", "IF"):
        x = np.vstack([np.interp(tt, ts, dps[k][p]) for p in range(dps[k].shape[0])])
        pk = np.max(np.abs(ref[k]))
        e1 = np.max(np.abs(x[:, pre] - ref[k][:, pre])) / pk if k != "IF" else float("nan")
        e2 = np.sqrt(np.mean((x[:, post] - ref[k][:, post]) ** 2)) / pk
        e3 = np.max(np.abs(x[:, post] - ref[k][:, post])) / pk
        dd = sosfiltfilt(sos, x - ref[k], axis=1)
        post2 = post & (tt > 0.021) & (tt < tt[-1] - 1e-3)
        e4, e5 = np.sqrt(np.mean(dd[:, post2] ** 2)) / pk, np.max(np.abs(dd[:, post2])) / pk
        rows.append({"signal": k, "pre_max": e1, "rms": e2, "max": e3, "band_rms": e4, "band_max": e5})
        print(f"{k:6s}  {e1:16.2e}  {e2:13.2e}  {e3:13.2e} | {e4:13.2e}  {e5:8.2e}")
    np.savez_compressed(os.path.join(out, "dpsim_compare.npz"), t=tt, ts=ts,
                        **{k + "_tfsim": v for k, v in ref.items()}, **{k + "_dpsim": v for k, v in dps.items()})
    json.dump({"rows": rows, "dx_km": a.dx_km, "dt_us": a.dt_us, "tfsim_dt_us": a.tfsim_dt_us, "solver": a.solver},
              open(os.path.join(out, "summary.json"), "w"), indent=1)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", help="container side: run DPsim on this case file")
    ap.add_argument("--config", default=os.path.join(HERE, "case_om_6kV.xml"))
    ap.add_argument("--x-km", type=float, default=38.0)
    ap.add_argument("--rf", type=float, default=4.0)
    ap.add_argument("--dx-km", type=float, default=0.5)
    ap.add_argument("--dt-us", type=float, default=1.0)
    ap.add_argument("--tfsim-dt-us", type=float, default=2.5)
    ap.add_argument("--solver", default="radau5")
    ap.add_argument("--startup-steps", type=int, default=None)
    ap.add_argument("--window-ms", type=float, default=60.0)
    ap.add_argument("--out", default=os.path.join(HERE, "out", "dpsim"))
    ap.add_argument("--compare-only", action="store_true")
    a = ap.parse_args(argv)
    if a.run:
        run_dpsim(a.run)
        return
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    if not a.compare_only:
        case = build_case(a.config, a.x_km, a.rf, a.dx_km, a.dt_us * 1e-6, a.window_ms * 1e-3)
        json.dump(case, open(os.path.join(out, "case.json"), "w"))
        import shutil
        shutil.copy(__file__, os.path.join(out, "dpsim_network.py"))
        cmd = ["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{out}:/w", "-w", "/w", IMAGE,
               "python3", "dpsim_network.py", "--run", "case.json"]
        t0 = time.time()
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(r.stdout[-2000:], r.stderr[-2000:])
        print(f"docker wall time {time.time() - t0:.1f} s")
    compare(a, out)


if __name__ == "__main__":
    main()
