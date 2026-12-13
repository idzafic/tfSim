"""50 Hz check of the OpenModelica feeder equations against tfsim, feeder by feeder.

The equations of validation/om_validate.py (end element, star points, coupled winding transformer, stray C,
pi section) are written here as a complex linear system with d/dt = j w. For every closed feeder the Norton
equivalent seen from the line bus (I into the bus = Y V + J) is compared with tfsim's network.norton data.
usage: python validation/phasor_check.py validation/cases/c1_gui_default_ag.xml
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
from tfsim import api, network as N  # noqa: E402
import om_validate as V  # noqa: E402


class Sys:
    def __init__(self):
        self.n, self.rows, self.names = 0, [], {}

    def var(self, name, k=3):
        self.names[name] = list(range(self.n, self.n + k))
        self.n += k
        return self.names[name]

    def eq(self, terms, rhs=0j):
        """terms: list of (matrix or scalar, var name); one equation per row of the matrices."""
        self.rows.append((terms, rhs))


def feeder_norton(f, w, emf):
    jw = 1j * w
    e = f.s["end"]
    S = Sys()
    I3 = np.eye(3)
    rows = []

    def add(blocks, rhs):
        rows.append((blocks, rhs))

    i = S.var("i")
    vn = S.var("vn", 1)
    if f.kind == "generator":
        R0, L0 = (e["R1"] if e["R0"] is None else e["R0"]), (e["L1"] if e["L0"] is None else e["L0"])
        Zg = V.circ(e["R1"], R0) + jw * V.circ(e["L1"], L0)
        src = emf
    else:
        v = e["V_kV_ll"] * 1e3
        z = v ** 2 / np.conj((e["P_MW"] + 1j * e["Q_MVar"]) * 1e6)
        Zg = I3 * z
        src = np.zeros(3, complex)
    ones = np.ones((1, 3))
    if e.get("grounded", True):
        add({"vn": np.eye(1), "i": -(e["Rn"] + jw * e["Ln"]) * ones}, np.zeros(1))
    else:
        add({"vn": jw * V.C_STRAY * np.eye(1), "i": -ones}, np.zeros(1))
    ut = S.var("ut")
    add({"ut": I3, "i": Zg, "vn": np.ones((3, 1))}, src)          # ut = src - Zg i - vn
    bus = "bus"
    if f.has_pi:
        pi = f.s["pi"]
        R0, L0, C0 = (pi["R1"] if pi["R0"] is None else pi["R0"]), (pi["L1"] if pi["L0"] is None else pi["L0"]), \
            (pi["C1"] if pi["C0"] is None else pi["C0"])
        Zq = V.circ(pi["R1"], R0) + jw * V.circ(pi["L1"], L0)
        Cq = 0.5 * V.circ(pi["C1"], C0)
        S.var("iq"); S.var("vq")
        out = "vq"
    else:
        out = bus
    if f.has_xf:
        xf = f.s["transformer"]
        vg = V.vector_group(xf["connection"])
        n = float(xf["ratio"]) * vg["scale"]
        k1 = 3.0 if vg["side1"] == "D" else 1.0
        k2 = 3.0 if vg["side2"] == "D" else 1.0
        Z1 = k1 * (xf["R1_p"] + jw * xf["L1_p"]); Z2 = k2 * (xf["R1_s"] + jw * xf["L1_s"])
        Lmw = k1 * xf["Lm1"]
        for nm in ("up", "iw1", "iw2", "e1", "w1", "w2"):
            S.var(nm)
        add({"ut": I3, "up": -I3}, np.zeros(3))
        add({"up": jw * V.C_STRAY * I3, "i": -I3, "iw1": vg["A1"].T}, np.zeros(3))
        for side, A_, kind, rn, ln, u, iw in (("1", vg["A1"], vg["side1"], xf["Rn_p"], xf["Ln_p"], "up", "iw1"),
                                             ("2", vg["A2"], vg["side2"], xf["Rn_s"], xf["Ln_s"], out, "iw2")):
            if kind == "D":
                add({"w" + side: I3, u: -A_}, np.zeros(3))
            else:
                S.var("nn" + side, 1)
                add({"w" + side: I3, u: -I3, "nn" + side: np.ones((3, 1))}, np.zeros(3))
                if kind == "YN":
                    add({"nn" + side: np.eye(1), iw: -(rn + jw * ln) * ones}, np.zeros(1))
                else:
                    add({"nn" + side: jw * V.C_STRAY * np.eye(1), iw: -ones}, np.zeros(1))
        P = vg["P"]
        add({"w1": I3, "iw1": -Z1 * I3, "e1": -I3}, np.zeros(3))
        add({"w2": I3, "iw2": -Z2 * I3, "e1": -n * P}, np.zeros(3))
        add({"e1": I3, "iw1": -jw * Lmw * I3, "iw2": -jw * Lmw * n * P.T}, np.zeros(3))
        into = {"iw2": -vg["A2"].T}
    else:
        add({"ut": I3, out: -I3}, np.zeros(3))
        into = {"i": I3}
    if f.has_pi:
        add(dict({"vq": -jw * Cq, "iq": -I3}, **into), np.zeros(3))   # Cq dvq/dt = into - iq
        add({"vq": I3, "iq": -Zq, "bus": -I3}, np.zeros(3))
        out_terms = {"iq": I3, "bus": -jw * Cq}
    else:
        out_terms = into
    # solve for two bus voltages: J at V = 0 and the response to unit voltages
    names = S.names
    nv = S.n

    def solve(Vbus):
        Mx = np.zeros((nv, nv), complex)
        b = np.zeros(nv, complex)
        r = 0
        for blocks, rhs in rows:
            m = len(rhs)
            for nm, blk in blocks.items():
                blk = np.atleast_2d(blk) if np.ndim(blk) else blk * np.eye(m)
                if nm == "bus":
                    b[r:r + m] -= blk @ Vbus
                else:
                    Mx[r:r + m, names[nm]] += blk
            b[r:r + m] += rhs
            r += m
        assert r == nv, (r, nv)
        x = np.linalg.solve(Mx, b)
        out = np.zeros(3, complex)
        for nm, blk in out_terms.items():
            out += (blk @ Vbus) if nm == "bus" else blk @ x[names[nm]]
        return out
    J = solve(np.zeros(3, complex))
    Y = np.column_stack([solve(np.eye(3)[k].astype(complex)) - J for k in range(3)])
    return Y, J


def main(path):
    sim = api.Simulator(path)
    scen = sim.scenario()
    pf = sim.power_flow(verbose=False)
    net = N.ScenarioNetwork(sim.cfg, scen, 2.0)
    w = sim.cfg["omega"]
    for side in ("left", "right"):
        for f in net.feeders[side]:
            if not net.switch_state[(side, f.name)]:
                continue
            ph = N.feeder_phasor(f, net, side)
            Yt = N.to_abc(ph["Y"], net.T)
            Jt = N.to_abc(ph["G"], net.T) @ pf["emf"][(side, f.name)] if f.vsource else np.zeros(3)
            Y, J = feeder_norton(f, w, pf["emf"].get((side, f.name)))
            T = N.A_VEC
            a = np.exp(2j * np.pi / 3)
            Fs = np.array([[1, 1, 1], [1, a, a * a], [1, a * a, a]]) / 3     # abc -> 0, 1, 2
            Fi = np.linalg.inv(Fs)
            ys, yt = Fs @ Y @ Fi, Fs @ Yt @ Fi
            print(f"{side} {f.name}: Y sequence diag OM-eq {np.round(np.diag(ys), 6)}  tfsim {np.round(np.diag(yt), 6)}")
            print(f"   J rel diff {np.max(np.abs(J - Jt)) / max(np.max(np.abs(Jt)), 1e-12):.2e}, "
                  f"Y rel diff {np.max(np.abs(Y - Yt)) / np.max(np.abs(Yt)):.2e}")


if __name__ == "__main__":
    main(sys.argv[1])
