"""Power flow and exact prefault state for the feeder network of the version 2 configuration.

Stage 1 is a positive sequence power flow. Unknowns are the internal EMF of every voltage source (generator,
grid forming IBR) and the two line bus voltages. Constraints:
  * SLACK generator: voltage magnitude and angle at its stator terminal. Several SLACK sources are allowed
    (for example both generators with a fixed voltage and angle); P and Q then follow from the angle difference.
  * PV generator and grid forming IBR: voltage magnitude and active power at the terminal.
  * Grid following IBR: P and Q delivered into the line bus (current source).
  * Kirchhoff's current law at the two line buses, with the exact two port of the line (telegrapher solution,
    including a series capacitor).
Transformers enter with their ratio and vector group phase shift, so every voltage level is in its own units.

Stage 2 is the exact three phase steady state with the EMFs of stage 1 (Norton equivalents of all feeders, phase
domain line). For a transposed line both stages agree to rounding. For an unsymmetrical line stage 1 uses the
positive sequence part of the transfer matrix, and stage 2 gives the exact unbalanced state.
"""
import math

import numpy as np
from scipy.optimize import root

from . import network as N
from . import simulator as fsim

A_VEC = N.A_VEC


def _pos(M, T):
    return (N.to_abc(M, T) @ A_VEC)[0]


def _base_peak(kv):
    return kv * 1e3 * math.sqrt(2.0 / 3.0)


def prefault_v2(cfg: dict, net, verbose=False) -> dict:
    T = net.T
    S_base = cfg["base_MVA"] * 1e6
    vb_line = _base_peak(cfg["base_kV_ll"])
    ib_line = S_base / (1.5 * vb_line)
    ss = fsim.PhaseLineSteadyState(cfg)
    P = ss.phi(ss.length)
    P11, P12, P21, P22 = (_pos(P[:3, :3], np.eye(3)), _pos(P[:3, 3:], np.eye(3)),
                          _pos(P[3:, :3], np.eye(3)), _pos(P[3:, 3:], np.eye(3)))
    # the phase domain transfer matrix acts on abc vectors already: positive sequence part = (M a)[0]
    sides = ("left", "right")
    vs, gfl, passive = [], [], []
    for sd in sides:
        for f in net.feeders[sd]:
            ph = N.feeder_phasor(f, net, sd)
            d = {"side": sd, "f": f, "Y": _pos(ph["Y"], T), "G": _pos(ph["G"], T), "y11": _pos(ph["y11"], T),
                 "y12": _pos(ph["y12"], T), "ph": ph}
            if f.kind == "ibr" and f.mode == "gfl":
                if net.switch_state[(sd, f.name)]:
                    gfl.append(d)
                else:
                    passive.append(d)          # open switch: no injection, its internal voltage is set below
            elif f.vsource:
                if not net.switch_state[(sd, f.name)]:
                    d["off"] = True
                vs.append(d)
            else:
                passive.append(d)
    on = [d for d in vs if not d.get("off")]
    if not on:
        raise ValueError("at least one generator or grid forming IBR must be connected")
    for d in vs:
        s = d["f"].s
        d["vb"] = _base_peak(s.get("kV_end", cfg["base_kV_ll"]))
        d["Ze"] = s["end"]["R1"] + 1j * net.w * s["end"]["L1"]
        p = s.get("pf") or {"type": "PV", "V_pu": 1.0, "P_MW": 0.0}
        d["type"] = p["type"].upper() if d in on else "OFF"
        d["Vset"], d["ang"] = p.get("V_pu", 1.0), math.radians(p.get("angle_deg", 0.0) or 0.0)
        d["Pset"] = (p.get("P_MW") or 0.0) * 1e6
        if d["f"].kind == "ibr":
            d["type"] = "PV" if d in on else "OFF"
            d["Pset"] = d["f"].s["ibr"]["P_MW"] * 1e6
    if not any(d["type"] == "SLACK" for d in on):
        on[0]["type"] = "SLACK"

    bus_S = dict(getattr(net, "bus_load_S", None) or {})

    def gfl_I(d, Vb):
        ib = d["f"].s["ibr"]
        return np.conj((ib["P_MW"] + 1j * ib["Q_MVar"]) * 1e6 / (1.5 * Vb))

    n_e = len(on)

    def unpack(x):
        z = x[0::2] + 1j * x[1::2]
        E = z[:n_e] * np.array([d["vb"] for d in on])
        return E, z[n_e] * vb_line, z[n_e + 1] * vb_line

    def residual(x):
        E, VL, VR = unpack(x)
        Vb = {"left": VL, "right": VR}
        inj = {"left": 0j, "right": 0j}
        for d, e in zip(on, E):
            inj[d["side"]] += d["Y"] * Vb[d["side"]] + d["G"] * e
        for d in passive + [d for d in vs if d.get("off")]:
            inj[d["side"]] += d["Y"] * Vb[d["side"]]
        for d in gfl:
            inj[d["side"]] += gfl_I(d, Vb[d["side"]])
        for sd_, S_ in bus_S.items():                   # nonlinear loads at the bus: fundamental power drawn
            inj[sd_] -= np.conj(S_ / (1.5 * Vb[sd_]))
        IL = (VR - P11 * VL) / P12
        IRo = P21 * VL + P22 * IL
        r = [(inj["left"] - IL) / ib_line, (inj["right"] + IRo) / ib_line]
        for d, e in zip(on, E):
            i1 = d["y11"] * e + d["y12"] * Vb[d["side"]]
            vt = e - d["Ze"] * i1
            if d["type"] == "SLACK":
                r.append(vt / d["vb"] - d["Vset"] * np.exp(1j * d["ang"]))
            else:
                pe = 1.5 * (vt * np.conj(i1)).real
                r.append(complex(abs(vt) / d["vb"] - d["Vset"], (pe - d["Pset"]) / S_base))
        r = np.array(r)
        out = np.empty(2 * len(r))
        out[0::2], out[1::2] = r.real, r.imag
        return out

    # initial guess: open circuit bus voltage of the slack feeder, the other sources from the bus voltage
    sl = next(d for d in on if d["type"] == "SLACK")
    Es = sl["Vset"] * sl["vb"] * np.exp(1j * sl["ang"])
    Vb0 = -sl["G"] * Es / sl["Y"] if abs(sl["Y"]) > 0 else vb_line
    Vb0 = Vb0 / abs(Vb0) * vb_line
    x0 = []
    for d in on:
        if d is sl:
            e = Es
        elif d["type"] == "SLACK":
            e = d["Vset"] * d["vb"] * np.exp(1j * d["ang"])
        else:
            e = -d["Y"] * Vb0 / d["G"]
        e = e / abs(e) * d["Vset"] * d["vb"]
        x0 += [(e / d["vb"]).real, (e / d["vb"]).imag]
    for _ in sides:
        x0 += [(Vb0 / vb_line).real, (Vb0 / vb_line).imag]
    sol = root(residual, np.array(x0), method="hybr", tol=1e-13)
    res_norm = float(np.max(np.abs(residual(sol.x))))
    if res_norm > 1e-8:
        raise RuntimeError(f"power flow did not converge (largest mismatch {res_norm:.2e} pu): {sol.message}")
    E, VL, VR = unpack(sol.x)
    Vb = {"left": VL, "right": VR}
    net.bus_load_I = {sd_: np.conj(S_ / (1.5 * Vb[sd_])) for sd_, S_ in bus_S.items()}

    # ---- stage 2: exact three phase steady state ---------------------------------------
    e = {(d["side"], d["f"].name): Ei * A_VEC for d, Ei in zip(on, E)}
    # sources behind an open switch run unloaded: a SLACK generator at its own voltage and angle, the others
    # synchronized to the bus of their side (open circuit voltage in phase with the bus voltage)
    for d in [d for d in vs if d.get("off")] + [d for d in passive if d["f"].is_source]:
        f = d["f"]
        p = f.s.get("pf") or {}
        vb = _base_peak(f.s.get("kV_end", cfg["base_kV_ll"]))
        vset = p.get("V_pu", 1.0) or 1.0
        if f.is_gen and (p.get("type") or "").upper() == "SLACK":
            ek = vset * vb * np.exp(1j * math.radians(p.get("angle_deg", 0.0) or 0.0))
        else:
            ek = -d["Y"] * Vb[d["side"]] / d["G"] if abs(d["G"]) > 0 else vb
            ek = ek / abs(ek) * vset * vb
        e[(d["side"], f.name)] = ek * A_VEC
    Iib = {(d["side"], d["f"].name): gfl_I(d, Vb[d["side"]]) for d in gfl}
    for d in passive:
        if d["f"].kind == "ibr" and d["f"].mode == "gfl":
            Iib[(d["side"], d["f"].name)] = 0j
    for _ in range(50):
        YL, JL = N.norton(net, "left", e, Iib)
        YR, JR = N.norton(net, "right", e, Iib)
        M = np.block([[-YL, np.eye(3)], [P[3:, :3] + YR @ P[:3, :3], P[3:, 3:] + YR @ P[:3, 3:]]])
        u0 = np.linalg.solve(M, np.concatenate([JL, -JR]))
        uR = P @ u0
        if not Iib:
            break
        new = {k: (gfl_I(next(d for d in gfl if (d["side"], d["f"].name) == k), (u0[0] if k[0] == "left" else uR[0]))
                   if any((d["side"], d["f"].name) == k for d in gfl) else 0j) for k in Iib}
        err = max(abs(new[k] - Iib[k]) for k in Iib)
        Iib = new
        if err <= 1e-11 * max(max(abs(v) for v in Iib.values()), 1.0):
            break
    YL, JL = N.norton(net, "left", e, Iib)
    YR, JR = N.norton(net, "right", e, Iib)
    M = np.block([[-YL, np.eye(3)], [P[3:, :3] + YR @ P[:3, :3], P[3:, 3:] + YR @ P[:3, 3:]]])
    u0 = np.linalg.solve(M, np.concatenate([JL, -JR]))
    uR = P @ u0
    s3 = {"u0": u0, "V_L": u0[:3], "I_L": u0[3:], "V_R": uR[:3], "I_R_out": uR[3:], "e": e, "ibr_I": Iib}
    for d in gfl:                      # internal converter voltage that drives the prefault current (open ones: set above)
        k = (d["side"], d["f"].name)
        Vb3 = (s3["V_L"] if d["side"] == "left" else s3["V_R"])[0]
        e[k] = (Iib[k] - d["Y"] * Vb3) / d["G"] * A_VEC

    x_mid = 0.5 * (net.x_nodes[:-1] + net.x_nodes[1:])
    nodes = ss.propagate(u0, net.x_nodes)
    mids = ss.propagate(u0, x_mid)
    fx = {}
    report = []
    for sd, Vb3 in (("left", s3["V_L"]), ("right", s3["V_R"])):
        for f in net.feeders[sd]:
            ph = N.feeder_phasor(f, net, sd)
            Ef = e.get((sd, f.name), np.zeros(3, complex)) if f.is_source else np.zeros(3, complex)
            X = ph["R"] @ (ph["Afb"] @ (T @ Vb3) + ph["Be"] @ (T @ Ef))
            fx[(sd, f.name)] = X
            i_bus = T.T @ (ph["Cx"] @ X + ph["D"] @ (T @ Vb3))
            S = 1.5 * np.sum(Vb3 * np.conj(i_bus)) / 3.0 * 3.0 / 3.0
            row = {"id": f.id, "side": sd, "kind": f.kind, "P_bus_MW": float((1.5 * Vb3[0] * np.conj(i_bus[0])).real * 3 / 3) / 1e6 * 1.0,
                   "Q_bus_MVar": float((1.5 * Vb3[0] * np.conj(i_bus[0])).imag) / 1e6}
            if f.is_source:
                i1 = T.T @ X[f.idx["i1"]]
                Ze = f.s["end"]["R1"] + 1j * net.w * f.s["end"]["L1"]
                vt = Ef - Ze * i1
                vb = _base_peak(f.s.get("kV_end", cfg["base_kV_ll"]))
                row.update(V_term_pu=float(abs(vt[0]) / vb), V_term_angle_deg=float(np.degrees(np.angle(vt[0]))), P_term_MW=float((1.5 * vt[0] * np.conj(i1[0])).real) / 1e6,
                           Q_term_MVar=float((1.5 * vt[0] * np.conj(i1[0])).imag) / 1e6,
                           E_pu=float(abs(Ef[0]) / vb), E_angle_deg=float(np.degrees(np.angle(Ef[0]))))
            report.append(row)
    res = {"nr": {"iterations": int(sol.nfev), "mismatch": res_norm}, "sol": s3, "V_nodes": nodes[:3], "I_mid": mids[3:],
           "emf": e, "ss": ss, "ibr_I": Iib, "feeder_phasors": fx, "report": report,
           "V_bus_pu": {"left": float(abs(s3["V_L"][0]) / vb_line), "right": float(abs(s3["V_R"][0]) / vb_line)}}
    if verbose:
        print_report(res)
    return res


def print_report(pf: dict) -> None:
    print(f"Power flow: mismatch {pf['nr']['mismatch']:.1e} pu. Line bus voltages: left {pf['V_bus_pu']['left']:.4f} pu, "
          f"right {pf['V_bus_pu']['right']:.4f} pu")
    for r in pf["report"]:
        s = f"  {r['id']:4s} {r['side']:5s} {r['kind']:9s} P into bus {r['P_bus_MW']:9.3f} MW  Q {r['Q_bus_MVar']:9.3f} MVar"
        if "V_term_pu" in r:
            s += f"   terminal {r['V_term_pu']:.4f} pu {r['V_term_angle_deg']:8.3f} deg, P {r['P_term_MW']:9.3f} MW, Q {r['Q_term_MVar']:8.3f} MVar"
        print(s)
