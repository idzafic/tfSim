"""Scenario network: generator, load and (later) IBR feeders attached to the line terminals.

A feeder is the chain  end element -> [transformer] -> [pi equivalent] -> [switch] -> line terminal.
The end element is a generator (EMF behind sequence impedance) or a load (passive sequence impedance).
All feeder elements are three phase symmetric. They are modelled per Clarke mode (0, alpha, beta), so
the sequence parameters Z0, Z1 enter directly. The negative sequence impedance Z2 equals Z1 in this
time domain realisation (see docs/SCENARIOS.md). Only the faulted line may be unsymmetrical.

Sign convention: every feeder delivers a current INTO the line terminal bus.
"""
import copy
import math

import numpy as np
import scipy.sparse as sp

from . import simulator as fsim
from . import machines

OMEGA = [2 * math.pi * 50.0]   # set by ScenarioNetwork from the configuration
G_OFF = 1e-9          # open switch conductance, S
R_ON = 1e-2           # closed switch resistance, Ohm
C_STRAY = 1e-9        # stray capacitance of a switch node without a pi equivalent, F
TAU_PIN = 1e-3        # decay constant of states that are pinned to zero (blocked zero sequence)


def rot2(theta):
    c, s = math.cos(theta), math.sin(theta)
    return np.array([[c, -s], [s, c]])


def mdiag(m0, m1):
    return np.diag([m0, m1, m1]).astype(float)


def parse_connection(code: str) -> dict:
    """'YNd11' -> side 1 grounded star, side 2 delta, clock 11. Letters: YN, Y, D (case insensitive)."""
    s = code.strip()
    low = s.lower()
    i = 0
    sides = []
    for _ in range(2):
        if low.startswith("yn", i):
            sides.append("YN"); i += 2
        elif low.startswith("y", i):
            sides.append("Y"); i += 1
        elif low.startswith("d", i):
            sides.append("D"); i += 1
        else:
            raise ValueError(f"transformer connection '{code}' not understood")
    clock = int(s[i:]) if s[i:].strip() else 0
    if not 0 <= clock <= 11:
        raise ValueError("clock number must be 0..11")
    if sides[0] == "YN" and sides[1] == "YN":
        zero = "through"
    elif sides[0] == "D" and sides[1] == "YN":
        zero = "shunt_sec"
    else:
        zero = "blocked"
    return {"side1": sides[0], "side2": sides[1], "clock": clock, "zero": zero, "theta": -clock * math.pi / 6.0}


DEFAULT_FEEDER = {
    "kind": "generator", "use": True, "name": "gen",
    "end": {"R1": 0.0, "L1": 0.0, "R0": None, "L0": None, "grounded": True, "Rn": 0.0, "Ln": 0.0},
    "transformer": {"use": False, "connection": "YNyn0", "ratio": 1.0,
                    "R1_p": 0.0, "L1_p": 0.0, "R1_s": 0.0, "L1_s": 0.0,
                    "R0_p": None, "L0_p": None, "R0_s": None, "L0_s": None,
                    "hysteresis": None, "Lm1": 1e6, "Lm0": 1e6, "Rfe1": None, "Rfe0": None, "Rn_p": 0.0, "Ln_p": 0.0, "Rn_s": 0.0, "Ln_s": 0.0},
    "pi": {"use": False, "R1": 0.0, "L1": 1e-6, "C1": 0.0, "R0": None, "L0": None, "C0": None},
    "switch": {"use": False, "closed": True},
    "id": None, "gen": {}, "ibr": {}, "load_model": {"mode": "zip"},
}


def merged(spec: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_FEEDER.items()}
    for k, v in spec.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


class Feeder:
    """Linear modal model of one feeder. x' = A x + Afb V0 + Be E, I_out = Cx x + D V0."""

    def __init__(self, spec: dict, T: np.ndarray):
        s = merged(spec)
        self.s, self.T = s, T
        self.name = s["name"]
        self.kind = s["kind"]
        self.scale = 1.0
        self.Lm_eff = None          # optional 3x3 modal magnetizing inductance (hysteresis)
        self.Yov = None             # optional time varying admittance (Y1, Y0) in S per phase
        self._ver = 0
        self._mc = None
        self._build()
        self._layout()

    def _build(self):
        s = self.s
        e, xf, pi, sw = s["end"], s["transformer"], s["pi"], s["switch"]
        self.has_xf, self.has_pi, self.has_sw = bool(xf["use"]), bool(pi["use"]), bool(sw["use"])
        self.closed = bool(sw["closed"])
        self.is_source = self.kind in ("generator", "ibr")
        self.is_gen = self.kind == "generator"
        self.id = s.get("id", None)
        self.mode_name = (s.get("ibr") or {}).get("mode", "gfl") if self.kind == "ibr" else None
        self.mode = machines.ibr_family(self.mode_name) if self.kind == "ibr" else None
        self.vsource = self.is_gen or (self.kind == "ibr" and self.mode == "gfm")
        self._ver += 1
        self._mc = None
        if self.kind == "load" and self.Yov is not None:
            def zs(Y):
                z = 1.0 / complex(Y)
                if z.imag < -1e-12:
                    raise ValueError(f"{self.name}: capacitive admittance (Im Z < 0) is not supported by the series R L load")
                return z.real, max(z.imag, 0.0) / OMEGA[0]
            R1, L1 = zs(self.Yov[0])
            R0, L0 = zs(self.Yov[1])
            e = dict(e, R1=R1, L1=L1, R0=R0, L0=L0)
        elif self.kind == "load" and "P_MW" in e:
            v = e["V_kV_ll"] * 1e3
            S = (e["P_MW"] + 1j * e["Q_MVar"]) * 1e6 * self.scale
            z = v ** 2 / np.conj(S)
            e = dict(e, R1=float(z.real), L1=float(z.imag) / OMEGA[0], R0=None, L0=None)
        elif self.kind == "load":
            e = dict(e, R1=e["R1"] / self.scale, L1=e["L1"] / self.scale)
        R0e = e["R1"] if e["R0"] is None else e["R0"]
        L0e = e["L1"] if e["L0"] is None else e["L0"]
        self.zero_end = e["grounded"]
        # end element, zero sequence includes three times the neutral impedance
        self.Re = mdiag(R0e + 3 * e["Rn"], e["R1"])
        self.Le = mdiag(L0e + 3 * e["Ln"], e["L1"])
        self.conn = parse_connection(xf["connection"]) if self.has_xf else None
        if self.has_xf:
            c = self.conn
            R0p = xf["R1_p"] if xf["R0_p"] is None else xf["R0_p"]
            L0p = xf["L1_p"] if xf["L0_p"] is None else xf["L0_p"]
            R0s = xf["R1_s"] if xf["R0_s"] is None else xf["R0_s"]
            L0s = xf["L1_s"] if xf["L0_s"] is None else xf["L0_s"]
            self.R1m = self.Re + mdiag(R0p + 3 * xf["Rn_p"], xf["R1_p"])
            self.L1m = self.Le + mdiag(L0p + 3 * xf["Ln_p"], xf["L1_p"])
            self.R2m = mdiag(R0s + 3 * xf["Rn_s"], xf["R1_s"])
            self.L2m = mdiag(L0s + 3 * xf["Ln_s"], xf["L1_s"])
            self.Lm = mdiag(xf["Lm0"], xf["Lm1"])
            # core loss resistance in parallel with the magnetizing inductance (end side Ohm); None = no loss
            rf1, rf0 = xf.get("Rfe1"), xf.get("Rfe0")
            self.has_fe = bool(rf1) or bool(rf0)
            if self.has_fe:
                self.Rfe = mdiag(rf0 or rf1, rf1 or rf0)
            if self.Lm_eff is not None:
                self.Lm = self.Lm_eff
            k = float(xf["ratio"])
            K = np.zeros((3, 3)); K[0, 0] = k; K[1:, 1:] = k * rot2(c["theta"])
            self.K, self.k = K, k
            # D-YN: the zero sequence current of the YN winding is balanced by a current circulating in the delta,
            # so the zero sequence path seen from the YN side is the full leakage (both halves, end half referred)
            self.z0_delta = (k * k * R0p, k * k * L0p)
        else:
            self.R1m, self.L1m = self.Re, self.Le
            self.has_fe = False
        if self.has_pi:
            R0 = pi["R1"] if pi["R0"] is None else pi["R0"]
            L0 = pi["L1"] if pi["L0"] is None else pi["L0"]
            C0 = pi["C1"] if pi["C0"] is None else pi["C0"]
            self.Rp, self.Lp = mdiag(R0, pi["R1"]), mdiag(L0, pi["L1"])
            self.Ch = 0.5 * mdiag(C0, pi["C1"])
        self._layout()

    def set_scale(self, scale):
        self.scale = float(scale)
        self._build()

    def set_admittance(self, Y1, Y0):
        self.Yov = (complex(Y1), complex(Y0))
        self._build()

    def set_lm(self, Lm):
        self.Lm_eff = Lm
        self._build()

    def state_key(self):
        yo = None if self.Yov is None else (round(self.Yov[0].real, 12), round(self.Yov[0].imag, 12),
                                              round(self.Yov[1].real, 12), round(self.Yov[1].imag, 12))
        return (self.scale, yo, self._ver if self.Lm_eff is not None else 0)

    def mats(self):
        """Cached matrices for the present switch state."""
        g = self.g_now() if self.closed else (G_OFF if self.has_sw else 0.0)
        if self._mc is None or self._mc[0] != g:
            self._mc = (g, self.matrices(g))
        return self._mc[1]

    def vm(self, x, E, V0):
        """Magnetizing node voltage (modal) from the states, the EMF and the bus voltage."""
        if self.has_fe:
            ix = self.idx
            return self.Rfe @ (x[ix["i1"]] - self.K.T @ x[ix["i2"]] - x[ix["iL"]])
        aE, a1, a2, an = self._coef
        if self.has_pi:
            vn = x[self.idx["vp1"]]
        elif self.has_sw:
            vn = x[self.idx["vs"]]
        else:
            vn = V0
        return aE @ E + a1 @ x[self.idx["i1"]] + a2 @ x[self.idx["i2"]] + an @ vn

    # state layout, in units of 3 vectors
    def _layout(self):
        names = ["i1"]
        if self.has_xf:
            names.append("i2")
            if self.has_fe:
                names.append("iL")            # current of the magnetizing inductance (core loss branch in parallel)
        if self.has_pi:
            names += ["vp1", "ip"]
            if self.has_sw:
                names.append("vp2")
        elif self.has_sw:
            names.append("vs")
        self.names = names
        self.n = 3 * len(names)
        self.idx = {nm: slice(3 * j, 3 * j + 3) for j, nm in enumerate(names)}

    @property
    def csh(self):
        """Shunt capacitance that this feeder adds directly to the bus node (modal 3x3)."""
        return self.Ch.copy() if (self.has_pi and not self.has_sw) else np.zeros((3, 3))

    def _zero_pin(self):
        """Names of the zero sequence current states that are pinned to zero."""
        if self.has_xf:
            z = self.conn["zero"]
            fe = ["iL"] if self.has_fe else []
            if z == "blocked":
                return ["i1", "i2"] + fe
            if z == "shunt_sec":
                return ["i1"] + fe
            return []
        return [] if self.zero_end else ["i1"]

    def matrices(self, g: float):
        n, ix = self.n, self.idx
        A = np.zeros((n, n)); Afb = np.zeros((n, 3)); Be = np.zeros((n, 3))
        Cx = np.zeros((3, n)); D = np.zeros((3, 3))
        I3 = np.eye(3)
        inv = np.linalg.inv
        L1i = inv(self.L1m)
        # node N1 voltage, defined through selectors from states or from the bus
        def vn_terms():
            if self.has_pi:
                return ix["vp1"], None
            if self.has_sw:
                return ix["vs"], None
            return None, I3                                        # bus voltage

        sN1, bN1 = vn_terms()
        def add_vn(row, coeff):
            """add coeff * V_N1 to the derivative of state slice row"""
            if sN1 is not None:
                A[row, sN1] += coeff
            else:
                Afb[row, :] += coeff

        if self.has_xf and self.has_fe:
            # Vm = Rfe (i1 - K^T i2 - iL) is algebraic; iL' = Lm^-1 Vm
            Lm, K, L2i = (self.Lm_eff if self.Lm_eff is not None else self.Lm), self.K, inv(self.L2m)
            Rf, Lmi = self.Rfe, inv(Lm)
            vm_cols = {"i1": Rf, "i2": -Rf @ K.T, "iL": -Rf}
            A[ix["i1"], ix["i1"]] += -L1i @ self.R1m
            Be[ix["i1"], :] += L1i
            add_vn(ix["i1"], 0.0 * I3)
            A[ix["i2"], ix["i2"]] += -L2i @ self.R2m
            add_vn(ix["i2"], -L2i)
            for nm, cm in vm_cols.items():
                A[ix["i1"], ix[nm]] += -L1i @ cm
                A[ix["i2"], ix[nm]] += L2i @ K @ cm
                A[ix["iL"], ix[nm]] += Lmi @ cm
            io = ix["i2"]
        elif self.has_xf:
            Lm, K, L2i = (self.Lm_eff if self.Lm_eff is not None else self.Lm), self.K, inv(self.L2m)
            Dm = inv(I3 + Lm @ L1i + Lm @ K.T @ L2i @ K)           # general form of the derived factor
            aE = Dm @ Lm @ L1i
            a1 = -Dm @ Lm @ L1i @ self.R1m
            a2 = Dm @ Lm @ K.T @ L2i @ self.R2m
            an = Dm @ Lm @ K.T @ L2i
            self._coef = (aE, a1, a2, an)
            # i1' = L1^-1 (E - R1 i1 - Vm), i2' = L2^-1 (K Vm - R2 i2 - Vn)
            A[ix["i1"], ix["i1"]] += -L1i @ self.R1m - L1i @ a1
            A[ix["i1"], ix["i2"]] += -L1i @ a2
            Be[ix["i1"], :] += L1i - L1i @ aE
            add_vn(ix["i1"], -L1i @ an)
            A[ix["i2"], ix["i1"]] += L2i @ K @ a1
            A[ix["i2"], ix["i2"]] += L2i @ K @ a2 - L2i @ self.R2m
            Be[ix["i2"], :] += L2i @ K @ aE
            add_vn(ix["i2"], L2i @ K @ an - L2i)
            io = ix["i2"]
        else:
            A[ix["i1"], ix["i1"]] += -L1i @ self.R1m
            Be[ix["i1"], :] += L1i
            add_vn(ix["i1"], -L1i)
            io = ix["i1"]

        # node N1 and what follows
        if self.has_pi:
            Chi = inv(self.Ch + 1e-30 * I3) if np.all(np.diag(self.Ch) > 0) else None
            if Chi is None:
                raise ValueError(f"{self.name}: pi equivalent needs C1 > 0 (and C0 > 0)")
            Lpi = inv(self.Lp)
            A[ix["vp1"], io] += Chi
            A[ix["vp1"], ix["ip"]] += -Chi
            A[ix["ip"], ix["vp1"]] += Lpi
            A[ix["ip"], ix["ip"]] += -Lpi @ self.Rp
            if self.has_sw:
                A[ix["ip"], ix["vp2"]] += -Lpi
                A[ix["vp2"], ix["ip"]] += Chi
                A[ix["vp2"], ix["vp2"]] += -g * Chi
                Afb[ix["vp2"], :] += g * Chi
                Cx[:, ix["vp2"]] += g * I3
                D += -g * I3
            else:
                Afb[ix["ip"], :] += -Lpi
                Cx[:, ix["ip"]] += I3                               # current into the bus. Cap C/2 sits on the bus.
        elif self.has_sw:
            Cs = C_STRAY * I3
            Csi = inv(Cs)
            A[ix["vs"], io] += Csi
            A[ix["vs"], ix["vs"]] += -g * Csi
            Afb[ix["vs"], :] += g * Csi
            Cx[:, ix["vs"]] += g * I3
            D += -g * I3
        else:
            Cx[:, io] += I3

        # zero sequence special cases
        pins = self._zero_pin()
        shunt = self.has_xf and self.conn["zero"] == "shunt_sec"
        def pin(name):
            r = ix[name].start
            A[r, :] = 0.0; A[:, r] = 0.0; Afb[r, :] = 0.0; Be[r, :] = 0.0
            A[r, r] = -1.0 / TAU_PIN
        for nm in pins:
            pin(nm)
        if shunt:
            # i2_0' = (-Rz i2_0 - Vn0) / Lz: full zero sequence leakage referred to the YN side plus three times its neutral impedance
            r = ix["i2"].start
            A[r, :] = 0.0; Afb[r, :] = 0.0; Be[r, :] = 0.0
            Rz = self.R2m[0, 0] + self.z0_delta[0]
            Lz = self.L2m[0, 0] + self.z0_delta[1]
            A[r, r] = -Rz / Lz
            if sN1 is not None:
                A[r, sN1.start] += -1.0 / Lz
            else:
                Afb[r, 0] += -1.0 / Lz
            # column of i2_0 in other rows stays (current into node N1). Column of i1_0 is already pinned.
        return A, Afb, Be, Cx, D

    def g_now(self):
        if not self.has_sw:
            return 0.0
        return 1.0 / R_ON if self.closed else G_OFF


# ============================================================================
# Scenario
# ============================================================================
def _tp(with_tp, conn="YNyn0"):
    return {"use": with_tp, "connection": conn, "ratio": 1.0, "R1_p": 0.2, "L1_p": 0.02, "R1_s": 0.2, "L1_s": 0.02,
            "Lm1": 2.0e3, "Lm0": 2.0e3}


def _pi(with_tp):
    return {"use": with_tp, "R1": 0.175, "L1": 4.6e-3, "C1": 6.25e-8, "R0": 1.4, "L0": 15.5e-3, "C0": 4.1e-8}


# Device and switch identifiers of the default schematic. Left terminal: S1 I1, S2 G1, S3 L1.
# Right terminal: S4 L2, S5 G2, S6 I2. Fault: S7 resistor, S8 arc. The transformer XFMRn is in the feeder of Sn.
DEVICE_IDS = {"left": {"ibr": ("I1", "S1"), "gen": ("G1", "S2"), "load": ("L1", "S3")},
              "right": {"ibr": ("I2", "S6"), "gen": ("G2", "S5"), "load": ("L2", "S4")}}


def default_scenario(cfg: dict, with_transformer_pi: bool = True) -> dict:
    """Default scenario: the present two generator network (G1, G2), plus a transformer and a pi equivalent
    between each generator and its terminal. An IBR (I1, I2) and a load (L1, L2) feeder exist on each side with
    use = false. The fault resistor switch S7 closes at the prefault time. The arc switch S8 is unused."""
    sides = {}
    for side, key in (("left", "left_gen"), ("right", "right_gen")):
        g = cfg[key]
        ids = DEVICE_IDS[side]
        gen = {"name": "gen", "id": ids["gen"][0], "kind": "generator", "use": True,
               "end": {"R1": g["R1"], "L1": g["L1"], "R0": g["R0"], "L0": g["L0"], "grounded": True},
               "gen": {}, "transformer": _tp(with_transformer_pi), "pi": _pi(with_transformer_pi),
               "switch": {"use": with_transformer_pi, "closed": True, "id": ids["gen"][1]}}
        ibr = {"name": "ibr", "id": ids["ibr"][0], "kind": "ibr", "use": False,
               "end": {"R1": 0.05, "L1": 0.02, "R0": 0.05, "L0": 0.02, "grounded": True},
               "ibr": {"mode": "gfl", "P_MW": 20.0, "Q_MVar": 0.0},
               "transformer": _tp(True), "pi": _pi(True), "switch": {"use": True, "closed": True, "id": ids["ibr"][1]}}
        load = {"name": "load", "id": ids["load"][0], "kind": "load", "use": False,
                "end": {"P_MW": 20.0, "Q_MVar": 5.0, "V_kV_ll": cfg["base_kV_ll"], "R0": None, "L0": None,
                        "grounded": True, "Rn": 0.0, "Ln": 0.0, "R1": 0.0, "L1": 0.0},
                "load_model": {"mode": "zip", "aZ": 1.0, "aI": 0.0, "aP": 0.0},
                "transformer": _tp(True), "pi": _pi(True), "switch": {"use": True, "closed": True, "id": ids["load"][1]}}
        sides[side] = {"feeders": [gen, ibr, load]}
    return {"duration_ms": 80.0, "control": {"Ts_us": 100.0},
            "fault": {"type": cfg["fault"]["type"], "location_km": cfg["fault"]["location_km"],
                      "resistor": {"use": True, "R": cfg["fault"]["resistance_ohm"], "closed": False, "id": "S7"},
                      "arc": {"use": False, "closed": False, "id": "S8"}},
            "events": [{"t_ms": 20.0, "target": "S7", "state": "closed"}],
            "sides": sides}


class ScenarioNetwork(fsim.ClarkeLineNetwork):
    """PDE line with feeders at both terminals. Switch states can change in time."""

    def __init__(self, cfg, scen, dx_target_km=0.5):
        self.scen = scen
        OMEGA[0] = cfg["omega"]
        self.arc_g, self.arc_bin = None, None
        from . import arc as arcmod
        fa = scen["fault"]
        self.arc = arcmod.arc_from(fa["arc"]) if fa["arc"].get("use") else None
        self.arc_bin_ratio = float(fa["arc"].get("bin_ratio", 1.05))
        self.branch = {nm: arcmod.hysteresis_from(fa[nm]) for nm in ("resistor", "arc")}
        self.feeders = {"left": [Feeder(s, fsim.clarke_matrix()) for s in scen["sides"]["left"]["feeders"] if s.get("use", True)],
                        "right": [Feeder(s, fsim.clarke_matrix()) for s in scen["sides"]["right"]["feeders"] if s.get("use", True)]}
        self._ready = False
        self.dyn = {}
        self.fd = {(sd, f.name): f for sd in ("left", "right") for f in self.feeders[sd]}
        super().__init__(cfg, scen["fault"]["location_km"], dx_target_km)
        if self.sc:
            self.sc["idx"] = 3 * (self.nv + self.ni) + np.arange(3)      # capacitor voltage states follow the line states
        self.n_line = 3 * (self.nv + self.ni) + (3 if self.sc else 0)
        self.fdl = cfg.get("fdline")                                    # frequency dependent series impedance
        if self.fdl:
            self.fd_off = self.n_line
            self.n_line += 3 * self.ni * len(self.fdl["pk"])
        off = self.n_line
        self.off = {}
        for side in ("left", "right"):
            for f in self.feeders[side]:
                self.off[(side, f.name)] = off
                off += f.n
        self.n_state = off
        self.ids = {}
        for key, f in self.fd.items():
            for ident in (f.id, f.s["switch"].get("id")):
                if ident:
                    self.ids[ident] = key
        for nm in ("resistor", "arc"):
            ident = scen["fault"][nm].get("id")
            if ident:
                self.ids[ident] = ("fault", nm)
        self.switch_state = {(sd, f.name): f.closed for sd in ("left", "right") for f in self.feeders[sd]}
        self.fault_closed = {"resistor": bool(scen["fault"]["resistor"].get("closed", False)),
                             "arc": bool(scen["fault"]["arc"].get("closed", False))}
        # conduction state of each fault branch (ignition and extinction hysteresis, see arc.py)
        self.fault_cond = {nm: self.fault_closed[nm] and self.branch[nm].v_ign == 0.0 for nm in ("resistor", "arc")}
        # phases of the resistor branch still conducting while it interrupts at current zeros (None: all)
        self.fault_legs = None
        self.fault_open_t = None
        if self.arc is not None and self.fault_cond["arc"]:
            self.arc_bin = self._arc_bin(self.arc.g)
        self._ready = True

    def _assemble(self, g):
        if not getattr(self, "_ready", False):
            return None
        return self.assemble(g)

    def bus_cols(self, side):
        return np.array([m * self.nv + (0 if side == "left" else self.nv - 1) for m in range(3)])

    def assemble(self, g_fault_modal=None):
        nv, ni, m = self.nv, self.ni, self.mod
        dx_seg = np.r_[np.full(self.n1, self.dx1), np.full(self.n2, self.dx2)]
        w_node = np.zeros(nv)
        w_node[:-1] += 0.5 * dx_seg
        w_node[1:] += 0.5 * dx_seg
        k = np.arange(ni)
        B_vi = sp.csc_matrix((np.r_[-np.ones(ni), np.ones(ni)], (np.r_[k, k + 1], np.r_[k, k])), shape=(nv, ni))
        D_vi = sp.csc_matrix((np.r_[1.0 / dx_seg, -1.0 / dx_seg], (np.r_[k, k], np.r_[k, k + 1])), shape=(ni, nv))
        S_vi = sp.diags(1.0 / w_node) @ B_vi
        Cinv = np.linalg.inv(m["C"])
        if self.fdl:
            Linv = np.linalg.inv(self.fdl["Linf"])
            Rser = self.fdl["R0"] + sum(np.diag(r) for r in self.fdl["Rk"])
        else:
            Linv, Rser = np.linalg.inv(m["L"]), m["R"]

        def K(M3, S):
            M3 = np.where(np.abs(M3) < 1e-13 * max(np.max(np.abs(M3)), 1e-300), 0.0, M3)
            return sp.kron(sp.csr_matrix(M3), S, format="csc")

        A_VV = K(-Cinv @ m["G"], sp.eye(nv))
        if g_fault_modal is not None:
            ef = sp.csc_matrix(([1.0], ([self.fault_node], [self.fault_node])), shape=(nv, nv))
            A_VV = A_VV + K(-Cinv @ g_fault_modal / w_node[self.fault_node], ef)
        if self.sc is None:
            A_line = sp.bmat([[A_VV, K(Cinv, S_vi)], [K(Linv, D_vi), K(-Linv @ Rser, sp.eye(ni))]], format="lil")
        else:
            ks = self.sc["ks"]
            col = sp.csc_matrix(([1.0 / dx_seg[ks]], ([ks], [0])), shape=(ni, 1))
            row = sp.csc_matrix(([1.0], ([0], [ks])), shape=(1, ni))
            csinv = self.T @ np.diag(1.0 / self.sc["C_abc"]) @ self.T.T
            A_line = sp.bmat([[A_VV, K(Cinv, S_vi), None],
                              [K(Linv, D_vi), K(-Linv @ Rser, sp.eye(ni)), K(-Linv, col)],
                              [None, K(csinv, row), None]], format="lil")
        if self.fdl:
            # extra currents j_k of the parallel R_k L_k branches: L_inf i' = ... - R0 i - sum R_k (i - j_k),
            # j_k' = p_k (i - j_k). Every pole adds 3 ni states.
            n0 = A_line.shape[0]
            npk = len(self.fdl["pk"])
            I0 = 3 * nv
            blocks = sp.lil_matrix((self.n_line, self.n_line))
            blocks[:n0, :n0] = A_line
            Ei = sp.eye(ni, format="csc")
            for q, (pk, rk) in enumerate(zip(self.fdl["pk"], self.fdl["Rk"])):
                o = n0 + 3 * ni * q
                blocks[I0:I0 + 3 * ni, o:o + 3 * ni] = K(Linv @ np.diag(rk), Ei)
                blocks[o:o + 3 * ni, I0:I0 + 3 * ni] = K(pk * np.eye(3), Ei)
                blocks[o:o + 3 * ni, o:o + 3 * ni] = K(-pk * np.eye(3), Ei)
            A_line = blocks
        N = self.n_state
        A = sp.lil_matrix((N, N))
        A[: self.n_line, : self.n_line] = A_line
        for side, wn in (("left", w_node[0]), ("right", w_node[-1])):
            bc = self.bus_cols(side)
            csh = sum((f.csh for f in self.feeders[side]), np.zeros((3, 3)))
            Cb = m["C"] * wn
            Minj = np.linalg.inv(Cb + csh)
            P = Minj @ Cb
            rows = A[bc, :].toarray()
            A[bc, :] = P @ rows if False else (P @ rows)
            for f in self.feeders[side]:
                o = self.off[(side, f.name)]
                Af, Afb, Be, Cx, D = f.matrices(f.g_now() if self.switch_state[(side, f.name)] else G_OFF if f.has_sw else 0.0)
                A[o:o + f.n, o:o + f.n] = Af
                for a in range(f.n):
                    for b in range(3):
                        if Afb[a, b] != 0.0:
                            A[o + a, bc[b]] += Afb[a, b]
                MC, MD = Minj @ Cx, Minj @ D
                for a in range(3):
                    for b in range(f.n):
                        if MC[a, b] != 0.0:
                            A[bc[a], o + b] += MC[a, b]
                    for b in range(3):
                        if MD[a, b] != 0.0:
                            A[bc[a], bc[b]] += MD[a, b]
        return A.tocsc()

    # ---- state dependent matrix -----------------------------------------
    def fault_modal(self):
        f = self.scen["fault"]
        g = np.zeros((3, 3))
        if f["resistor"].get("use") and self.fault_closed["resistor"] and self.fault_cond["resistor"]:
            g += fsim.fault_conductance_abc(f["type"], f["resistor"]["R"], self.fault_legs)
        if f["arc"].get("use") and self.fault_closed["arc"] and self.fault_cond["arc"]:
            g += fsim.fault_conductance_abc(f["type"], self.arc_resistance())
        return fsim.to_clarke(g, self.T) if np.any(g) else None

    def _arc_bin(self, g):
        return int(round(math.log(max(g, 1e-12)) / math.log(self.arc_bin_ratio)))

    def arc_resistance(self):
        """Resistance of the arc branch used in the system matrix: the binned conductance of the arc model."""
        if self.arc is None:
            return 1e6
        gb = self.arc_bin_ratio ** (self.arc_bin if self.arc_bin is not None else self._arc_bin(self.arc.g))
        return self.arc.Ra + 1.0 / gb

    def feeder(self, side, name):
        return next(x for x in self.feeders[side] if x.name == name)

    def matrix(self):
        # switch conductance enters through Feeder.matrices(g). Closed state selects R_ON, open G_OFF.
        for sd in ("left", "right"):
            for f in self.feeders[sd]:
                f.closed = self.switch_state[(sd, f.name)]
        return self.assemble(self.fault_modal())

    def set_emf(self, e_abc: dict):
        self.emf = e_abc

    def src_modal(self, key, t):
        """Instantaneous modal (0, alpha, beta) source voltage of a feeder."""
        if key in self.dyn:
            tk, z, w = self.dyn[key]
            zz = z * np.exp(1j * w * (t - tk))
            return np.array([0.0, zz.real, zz.imag])
        return self.T @ np.real(self.emf[key] * np.exp(1j * self.w * t))

    def source_vector(self, t):
        b = np.zeros(self.n_state)
        for key in self.emf:
            f = self.fd[key]
            o = self.off[key]
            b[o:o + f.n] += f.mats()[2] @ self.src_modal(key, t)
        return b

    def measure(self, key, y, t):
        """Modal current i1 delivered by the source and the voltage at the source terminal (behind the end impedance)."""
        side, name = key
        f = self.fd[key]
        f.closed = self.switch_state[key]
        o = self.off[key]
        x = y[o:o + f.n]
        A, Afb, Be, Cx, D = f.mats()
        E = self.src_modal(key, t)
        V0 = y[self.bus_cols(side)]
        di = (A @ x + Afb @ V0 + Be @ E)[f.idx["i1"]]
        i1 = x[f.idx["i1"]]
        return i1, E - f.Re @ i1 - f.Le @ di, x, E, V0

    def term_matrix(self, side):
        """(3, n_state) matrix of the current delivered into the bus, summed over the feeders, plus the
        feedthrough with respect to the bus voltage. Returns (Cx_total, D_total)."""
        Cx = np.zeros((3, self.n_state)); D = np.zeros((3, 3))
        for f in self.feeders[side]:
            g = f.g_now() if self.switch_state[(side, f.name)] else (G_OFF if f.has_sw else 0.0)
            _, _, _, cx, d = f.matrices(g)
            o = self.off[(side, f.name)]
            Cx[:, o:o + f.n] += cx
            D += d
        return Cx, D


# ============================================================================
# Prefault: Norton equivalents, power flow, exact steady state, feeder states
# ============================================================================
A_VEC = np.array([1.0, np.exp(-2j * np.pi / 3), np.exp(2j * np.pi / 3)])


def feeder_phasor(f: Feeder, net: ScenarioNetwork, side: str):
    """Complex modal transfer matrices at the fundamental frequency."""
    g = f.g_now() if net.switch_state[(side, f.name)] else (G_OFF if f.has_sw else 0.0)
    f.closed = net.switch_state[(side, f.name)]
    A, Afb, Be, Cx, D = f.matrices(g)
    jw = 1j * net.w
    R = np.linalg.inv(jw * np.eye(f.n) - A)
    i1 = np.zeros((3, f.n)); i1[:, f.idx["i1"]] = np.eye(3)
    return {"R": R, "Afb": Afb, "Be": Be, "Cx": Cx, "D": D, "i1": i1,
            "Y": Cx @ R @ Afb + D, "G": Cx @ R @ Be, "y11": i1 @ R @ Be, "y12": i1 @ R @ Afb}


def to_abc(M, T):
    return T.T @ M @ T


def norton(net: ScenarioNetwork, side: str, e_abc: dict, ibr_I: dict = None):
    """Y (3x3, abc) and J (3, abc) such that the current delivered into the bus is Y V + J.
    A grid following IBR is an ideal current source at the bus (Y = 0, J = I)."""
    Y = np.zeros((3, 3), complex); J = np.zeros(3, complex)
    for f in net.feeders[side]:
        if f.kind == "ibr" and f.mode == "gfl":
            if ibr_I is None or (side, f.name) not in ibr_I:
                raise ValueError("a grid following IBR needs its prefault current (ibr_I)")
            J += ibr_I[(side, f.name)] * A_VEC
            continue
        ph = feeder_phasor(f, net, side)
        Y += to_abc(ph["Y"], net.T)
        if f.vsource:
            J += to_abc(ph["G"], net.T) @ e_abc[(side, f.name)]
    ld = (getattr(net, "bus_load_I", None) or {}).get(side)
    if ld is not None:                     # fundamental current of nonlinear bus loads (power flow only)
        J -= ld * A_VEC
    return Y, J


def prefault(cfg: dict, net: ScenarioNetwork, verbose=False) -> dict:
    T, w = net.T, net.w
    base_v = cfg["base_kV_ll"] * 1e3 / math.sqrt(3.0)
    z_base = (cfg["base_kV_ll"] * 1e3) ** 2 / (cfg["base_MVA"] * 1e6)
    Yleg, line, _ = fsim.build_ybus(cfg)
    Y = Yleg.copy()
    for (i, j, zg) in ((0, 1, line["zg_l"]), (2, 3, line["zg_r"])):
        y = 1.0 / zg
        Y[i, i] -= y; Y[j, j] -= y; Y[i, j] += y; Y[j, i] += y
    vs, gfl = {}, {}
    for side in ("left", "right"):
        v = [f for f in net.feeders[side] if f.vsource]
        g = [f for f in net.feeders[side] if f.kind == "ibr" and f.mode == "gfl"]
        if len(v) > 1 or len(g) > 1:
            raise NotImplementedError("at most one voltage source (generator or grid forming IBR) and one grid following IBR per side")
        vs[side] = v[0] if v else None
        gfl[side] = g[0] if g else None
    s_spec = np.zeros(4, complex)
    for side, e_bus, b_bus in (("left", 0, 1), ("right", 3, 2)):
        for f in net.feeders[side]:
            if f is gfl[side]:
                ib = f.s["ibr"]
                s_spec[b_bus] += (ib["P_MW"] + 1j * ib["Q_MVar"]) / cfg["base_MVA"]
                continue
            ph = feeder_phasor(f, net, side)
            y22 = (to_abc(ph["Y"], T) @ A_VEC)[0]
            Y[b_bus, b_bus] -= y22 * z_base
            if f.vsource:
                y21 = (to_abc(ph["G"], T) @ A_VEC)[0]
                y11 = (to_abc(ph["y11"], T) @ A_VEC)[0]
                y12 = (to_abc(ph["y12"], T) @ A_VEC)[0]
                Y[b_bus, e_bus] -= y21 * z_base
                Y[e_bus, e_bus] += y11 * z_base
                Y[e_bus, b_bus] += y12 * z_base
    gl_, gr_ = cfg["left_gen"], cfg["right_gen"]
    vph = lambda g: (g["V_ll_rms"] / math.sqrt(3.0)) / base_v
    cfgn = {0: gl_, 3: gr_}
    used = sorted([n for n, sd in ((0, "left"), (3, "right")) if vs[sd] is not None] + [1, 2])
    if len(used) == 2:
        raise ValueError("at least one voltage source (generator or grid forming IBR) is required")
    types_full = {0: gl_["bus_type"], 1: "PQ", 2: "PQ", 3: gr_["bus_type"]}
    if not any(types_full[n] == "SLACK" for n in (0, 3) if n in used):
        n0 = [n for n in (0, 3) if n in used][0]
        types_full[n0] = "SLACK"
    vm_f = {0: vph(gl_), 1: 1.0, 2: 1.0, 3: vph(gr_)}
    va_f = {n: (cfgn[n]["angle_rad"] if (n in cfgn and types_full[n] == "SLACK") else 0.0) for n in range(4)}
    for n in (0, 3):
        if types_full[n] == "PV":
            s_spec[n] = cfgn[n]["P_MW"] / cfg["base_MVA"]
    ix = np.array(used)
    nr = fsim.newton_raphson_power_flow(Y[np.ix_(ix, ix)], [types_full[n] for n in used], np.array([vm_f[n] for n in used]),
                                        np.array([va_f[n] for n in used]), s_spec[ix], verbose=verbose)
    Vpu = np.zeros(4, complex)
    Vpu[ix] = nr["V"]
    k_peak = base_v * math.sqrt(2.0)
    mag = {"left": abs(Vpu[0]) * k_peak, "right": abs(Vpu[3]) * k_peak}
    ang = {"left": float(np.angle(Vpu[0])), "right": float(np.angle(Vpu[3]))}
    pv_side = next((sd for n, sd in ((0, "left"), (3, "right")) if n in used and types_full[n] == "PV"), None)
    ss = fsim.PhaseLineSteadyState(cfg)
    P = ss.phi(ss.length)

    def ibr_current(side, Vbus):
        ib = gfl[side].s["ibr"]
        S = (ib["P_MW"] + 1j * ib["Q_MVar"]) * 1e6
        return np.conj(S / (1.5 * Vbus))

    def solve_b(delta):
        a = {s: (delta if s == pv_side else ang[s]) for s in ("left", "right")}
        e = {(s, vs[s].name): mag[s] * np.exp(1j * a[s]) * A_VEC for s in ("left", "right") if vs[s] is not None}
        Iib = {(s, gfl[s].name): ibr_current(s, Vpu[1 if s == "left" else 2] * k_peak) for s in ("left", "right") if gfl[s] is not None}
        for it in range(12):
            YL, JL = norton(net, "left", e, Iib)
            YR, JR = norton(net, "right", e, Iib)
            M = np.block([[-YL, np.eye(3)], [P[3:, :3] + YR @ P[:3, :3], P[3:, 3:] + YR @ P[:3, 3:]]])
            u0 = np.linalg.solve(M, np.concatenate([JL, -JR]))
            uR = P @ u0
            if not Iib:
                break
            newI = {k: ibr_current(k[0], (u0[0] if k[0] == "left" else uR[0])) for k in Iib}
            err = max(abs(newI[k] - Iib[k]) for k in Iib)
            Iib = newI
            if err < 1e-9 * max(abs(v) for v in Iib.values()):
                YL, JL = norton(net, "left", e, Iib); YR, JR = norton(net, "right", e, Iib)
                M = np.block([[-YL, np.eye(3)], [P[3:, :3] + YR @ P[:3, :3], P[3:, 3:] + YR @ P[:3, 3:]]])
                u0 = np.linalg.solve(M, np.concatenate([JL, -JR])); uR = P @ u0
                break
        sol = {"u0": u0, "V_L": u0[:3], "I_L": u0[3:], "e": e, "ibr_I": Iib}
        sol["V_R"], sol["I_R_out"] = uR[:3], uR[3:]
        for (s, nm), I in Iib.items():
            f = gfl[s]
            ph = feeder_phasor(f, net, s)
            g = (to_abc(ph["G"], T) @ A_VEC)[0]
            yy = (to_abc(ph["Y"], T) @ A_VEC)[0]
            Vb = (sol["V_L"] if s == "left" else sol["V_R"])[0]
            e[(s, nm)] = (I - yy * Vb) / g * A_VEC
        if pv_side:
            f = vs[pv_side]
            ph = feeder_phasor(f, net, pv_side)
            Vb = sol["V_L"] if pv_side == "left" else sol["V_R"]
            Ei = e[(pv_side, f.name)]
            i1 = to_abc(ph["y11"], T) @ Ei + to_abc(ph["y12"], T) @ Vb
            sol["P_mw"] = 0.5 * float(np.real(np.sum(Ei * np.conj(i1)))) / 1e6
        return sol

    delta = ang[pv_side] if pv_side else 0.0
    sol = solve_b(delta)
    if pv_side:
        p_spec = (gl_ if pv_side == "left" else gr_)["P_MW"]
        for it in range(21):
            mis = sol["P_mw"] - p_spec
            if abs(mis) < 1e-9 * max(1.0, abs(p_spec)):
                break
            h = 1e-6
            dP = (solve_b(delta + h)["P_mw"] - solve_b(delta - h)["P_mw"]) / (2 * h)
            delta -= mis / dP
            sol = solve_b(delta)
        else:
            raise RuntimeError("PV angle iteration did not converge")
    x_mid = 0.5 * (net.x_nodes[:-1] + net.x_nodes[1:])
    nodes = ss.propagate(sol["u0"], net.x_nodes)
    mids = ss.propagate(sol["u0"], x_mid)
    res = {"nr": nr, "sol": sol, "V_nodes": nodes[:3], "I_mid": mids[3:], "emf": sol["e"], "ss": ss, "ibr_I": sol["ibr_I"]}
    fx = {}
    for side, Vb in (("left", sol["V_L"]), ("right", sol["V_R"])):
        for f in net.feeders[side]:
            ph = feeder_phasor(f, net, side)
            E = sol["e"].get((side, f.name), np.zeros(3, complex)) if f.is_source else np.zeros(3, complex)
            fx[(side, f.name)] = ph["R"] @ (ph["Afb"] @ (T @ Vb) + ph["Be"] @ (T @ E))
    res["feeder_phasors"] = fx
    return res


def initial_state(net: ScenarioNetwork, pf: dict, t: float) -> np.ndarray:
    rot = np.exp(1j * net.w * t)
    modal = lambda ph: net.T @ np.real(ph * rot)
    y = np.zeros(net.n_state)
    parts = [modal(pf["V_nodes"]).ravel(), modal(pf["I_mid"]).ravel()]
    if net.sc:
        parts.append(modal((pf["I_mid"][:, net.sc["ks"]] * net.sc["Zc"]).reshape(3)))    # Vc = Zc I, Zc = 1/(j w C)
    if net.fdl:
        for pk in net.fdl["pk"]:                                    # J = I p / (p + j w) in every mode
            parts.append(modal(pf["I_mid"] * (pk / (pk + 1j * net.w))).ravel())
    y[: net.n_line] = np.concatenate(parts)
    for key, X in pf["feeder_phasors"].items():
        o = net.off[key]
        y[o:o + len(X)] = np.real(X * rot)
    return y


# ============================================================================
# Time domain run with a switch schedule
# ============================================================================
def _event_target(net, target):
    if target in net.ids:
        return net.ids[target]
    if target.startswith("fault."):
        return ("fault", target.split(".", 1)[1])
    side, name = target.split(".", 1)
    return (side, name)


def _expand_events(scen, net, t_first_user):
    """User events plus ramps and the events generated from load admittance waveforms."""
    events = []
    for e in scen["events"]:
        if e.get("param") and float(e.get("ramp_ms", 0.0)) > 0.0:
            n_sub = max(1, int(round(float(e["ramp_ms"]) / 0.5)))
            v0 = float(e.get("from", 1.0))
            for j in range(1, n_sub + 1):
                events.append({"t_ms": e["t_ms"] + e["ramp_ms"] * j / n_sub, "target": e["target"], "param": e["param"],
                               "value": v0 + (float(e["value"]) - v0) * j / n_sub})
        else:
            events.append(e)
    t_end = scen["duration_ms"] * 1e-3
    for key, f in net.fd.items():
        lm = f.s.get("load_model", {})
        if f.kind == "load" and lm.get("mode") == "admittance":
            w1, w0_ = lm["Y1"], lm.get("Y0", lm["Y1"])
            pts = sorted(set(machines.wave_breakpoints(w1, t_first_user, t_end)) | set(machines.wave_breakpoints(w0_, t_first_user, t_end)))
            for tp in pts:
                tt = tp + 1e-9
                events.append({"t_ms": tp * 1e3, "target": f"{key[0]}.{key[1]}", "param": "Y",
                               "value": [machines.wave_value(w1, tt), machines.wave_value(w0_, tt)]})
    return sorted(events, key=lambda e: e["t_ms"])


def expand_load_modulation(scen: dict) -> dict:
    """Expand scen["load_modulation"] into scale events of the scenario (copy, the input is not changed).

    Each entry: {"target": "right.load1", "y_offset": 1.0, "amplitude": 0.5, "freq_Hz": 5.0, "t_start_ms": 20.0,
    "t_end_ms": None}. The admittance scale of the load is y(t) = y_offset + amplitude * u(t), where u is a square
    wave (oscillating step) of 50 percent duty that is 0 on the first half period and 1 on the second one, so the
    load switches between y_offset and y_offset + amplitude with the frequency freq_Hz. The constant impedance load
    then draws a current that is amplitude modulated by this step. This creates sidebands at 50 Hz +/- (2k+1) f_mod
    in the whole network. Edges are placed on the event grid of the scenario, the edge times are rounded by the
    solver to its time step.
    """
    mods = scen.get("load_modulation") or []
    if not mods:
        return scen
    out = copy.deepcopy(scen)
    dur = out["duration_ms"]
    for m in mods:
        f = float(m["freq_Hz"])
        if f <= 0:
            raise ValueError("freq_Hz of a load modulation must be positive")
        y0, a = float(m.get("y_offset", 1.0)), float(m["amplitude"])
        if y0 < 0 or y0 + a < 0:
            raise ValueError("load modulation would make the load admittance scale negative")
        t0 = float(m.get("t_start_ms", 0.0))
        t1 = float(m["t_end_ms"]) if m.get("t_end_ms") is not None else dur
        half = 500.0 / f
        out["events"].append({"t_ms": t0, "target": m["target"], "param": "scale", "value": y0})
        k, t = 1, t0 + half
        while t < min(t1, dur) - 1e-9:
            out["events"].append({"t_ms": t, "target": m["target"], "param": "scale", "value": y0 + a * (k % 2)})
            k += 1
            t = t0 + k * half
    out["events"].sort(key=lambda e: e["t_ms"])
    out["load_modulation"] = []
    return out


def init_mode(cfg: dict, scen: dict, net=None):
    """Choose how the time integration starts.

    "rotate": the network is linear and time invariant in the prefault interval. Its steady state is the power
    flow solution, so the state is rotated in time to the first event and the prefault part of the record is
    filled with the rotated steady state.
    "ivp": an element makes the prefault state non sinusoidal or time varying (hysteresis core, oscillating
    or time varying load, harmonic or rectifier load, a burning arc). The power flow solution is used as the
    initial value at t = 0 and the time integration starts at once, so the prefault record contains the
    harmonics and the modulation of these elements.
    Returns (mode, reasons)."""
    reasons = []
    if scen.get("load_modulation"):
        reasons += [f"oscillating load {m['target']}" for m in scen["load_modulation"]]
    devs = cfg.get("devices") or {}
    for kind, label in (("hload", "harmonic load"), ("rect", "rectifier load")):
        for term, p in (devs.get(kind) or {}).items():
            if p.get("use"):
                reasons.append(f"{label} at the {term} terminal")
    if net is not None:
        for key, f in net.fd.items():
            if not net.switch_state.get(key, True):
                continue
            hs = f.s["transformer"].get("hysteresis") if f.has_xf else None
            if hs and hs.get("use"):
                reasons.append(f"hysteresis core of {key[0]}.{key[1]}")
            lm = f.s.get("load_model", {})
            if f.kind == "load" and lm.get("mode") == "admittance":
                for k_ in ("Y1", "Y0"):
                    if isinstance(lm.get(k_), dict) and lm[k_].get("type", "constant") != "constant":
                        reasons.append(f"time varying load {key[0]}.{key[1]}")
                        break
    arc = (scen.get("fault") or {}).get("arc") or {}
    if arc.get("use") and arc.get("closed"):
        reasons.append("arc burning at the start")
    return ("ivp" if reasons else "rotate"), reasons


def run_scenario(cfg, scen, dx=0.5, dt=2.5e-6, order=4, startup_steps=6, verbose=True, t_start_ms=None,
                 prefault_fn=None, startup_order=5, progress=None, settle_ms=0.0):
    """Integrate the scenario. Returns dict with time axis and terminal data (abc, into the line).

    The initial state is the exact steady state rotated to the time of the first event (or t_start_ms).
    Output starts there. Controllers (generator, IBR), hysteresis and ZIP loads act every sample.
    progress(phase, t_ms, duration_ms) is called with phase pf, init and sim (every step; the callee thins it).
    """
    from . import simulator as F
    from . import instruments
    scen_in = scen
    scen = expand_load_modulation(scen)
    net = ScenarioNetwork(cfg, scen, dx)
    mode, mode_reasons = init_mode(cfg, scen_in, net)
    fill_prefault = False
    if isinstance(t_start_ms, str):
        if t_start_ms != "auto":
            raise ValueError("t_start_ms must be a number, None or 'auto'")
        t_start_ms = -float(settle_ms) if mode == "ivp" else None
        fill_prefault = mode == "rotate"
    if verbose:
        print(f"[Init] {mode}" + (": " + ", ".join(mode_reasons) if mode_reasons else ""))
    w0 = cfg["omega"]
    t_end = scen["duration_ms"] * 1e-3
    t_first_user = (min([e["t_ms"] for e in scen["events"]]) if scen["events"] else 0.0) * 1e-3
    if t_start_ms is not None:
        t_first_user = t_start_ms * 1e-3
    for key, f in net.fd.items():
        lm = f.s.get("load_model", {})
        if f.kind == "load" and lm.get("mode") == "admittance":
            if "Y2" in lm and lm["Y2"] != lm["Y1"]:
                raise ValueError("Y2 must equal Y1: the time domain model has no separate negative sequence admittance")
            f.set_admittance(machines.wave_value(lm["Y1"], t_first_user), machines.wave_value(lm.get("Y0", lm["Y1"]), t_first_user))
    if progress:
        progress("pf", 0.0, scen["duration_ms"])
    rb = instruments.RectifierLoadBank(cfg.get("devices") or {}, net, cfg["base_kV_ll"])
    pf = (prefault_fn or prefault)(cfg, net, verbose=False)
    for _ in range(4 if rb.items else 0):        # fixed point: bridge periodic state <-> fundamental power in the power flow
        S_ = rb.initialize({"left": pf["sol"]["V_L"], "right": pf["sol"]["V_R"]}, 0.0, dt)
        net.bus_load_S = S_
        pf = (prefault_fn or prefault)(cfg, net, verbose=False)
    net.set_emf(pf["emf"])
    if progress:
        progress("init", 0.0, scen["duration_ms"])
    events = _expand_events(scen, net, t_first_user)
    t_first = t_first_user if (t_start_ms is not None or not events) else min(t_first_user, events[0]["t_ms"] * 1e-3)
    n_steps = int(round((t_end - t_first) / dt))
    ev_step = [(int(round((e["t_ms"] * 1e-3 - t_first) / dt)), e) for e in events]
    for k, e in ev_step:
        if abs(t_first + k * dt - e["t_ms"] * 1e-3) > 1e-9 * max(1.0, abs(e["t_ms"])) and verbose and not e.get("param"):
            print(f"[Note] event at {e['t_ms']} ms moved to the step grid ({(t_first + k * dt) * 1e3:.6f} ms)")
    y = initial_state(net, pf, t_first)
    if rb.items:
        rb.initialize({"left": pf["sol"]["V_L"], "right": pf["sol"]["V_R"]}, t_first, dt)
        rb.t = t_first
    n_pre = int(round(t_first / dt)) if (fill_prefault and t_first > 0) else 0
    cache = {}
    Ts = float(scen.get("control", {}).get("Ts_us", 100.0)) * 1e-6
    ctl_every = max(1, int(round(Ts / dt)))
    Ts = ctl_every * dt
    base_v = cfg["base_kV_ll"] * 1e3 / math.sqrt(3.0)
    # ---- controllers -------------------------------------------------------
    ctrl, ctl_log = {}, {}
    for key, f in net.fd.items():
        if f.is_gen:
            if not f.s.get("gen", {}).get("dynamic", False):
                continue          # constant EMF behind the sequence impedances (classical model)
            vb_f = f.s["kV_end"] * 1e3 / math.sqrt(3.0) if f.s.get("kV_end") else base_v
            if f.s["gen"].get("engine") == "subtransient":
                from . import gencontrol
                ctrl[key] = gencontrol.SubtransientGen(f.s["gen"], w0 * f.s["end"]["L1"], w0, vb_f * math.sqrt(2.0),
                                                       cfg["base_MVA"] * 1e6, Ts)
            else:
                ctrl[key] = machines.SyncGen(f.s.get("gen", {}), w0 * f.s["end"]["L1"], w0, vb_f * math.sqrt(2.0), cfg["base_MVA"] * 1e6, Ts)
        elif f.kind == "ibr":
            cls = machines.IBR_REGISTRY[f.mode_name][0]
            ib = dict(f.s.get("ibr", {}))
            if not ib.get("L_ctl"):
                ib["L_ctl"] = f.s["end"]["L1"] + (f.s["transformer"]["L1_p"] if f.has_xf else 0.0)
            ctrl[key] = cls(ib, f.s["end"]["R1"], f.s["end"]["L1"], w0, Ts)
    def to_dyn(key, c, out, t):
        if f_is_gen(key):
            return (t, machines.SQ32 * out * np.exp(1j * w0 * t), w0)
        return (t, out, c.w_pll if machines.ibr_family(net.fd[key].mode_name) == "gfl" else w0)
    f_is_gen = lambda key: net.fd[key].is_gen
    for key, c in ctrl.items():
        i0, vt0, _, _, _ = net.measure(key, y, t_first)
        c.blocked = not net.switch_state[key]
        out = c.init(t_first, pf["emf"][key][0], i0, vt0)
        net.dyn[key] = to_dyn(key, c, out, t_first)
        ctl_log[key] = {"t": [], "rows": []}
    # ---- hysteresis --------------------------------------------------------
    hyst = {}
    for key, f in net.fd.items():
        hs = f.s["transformer"].get("hysteresis") if f.has_xf else None
        if hs and hs.get("use"):
            xf = f.s["transformer"]
            lam = base_v * math.sqrt(2.0) / f.k / w0
            hc = machines.CoreHysteresis(hs, xf["Lm1"], lam, net.T, w0, f.conn["zero"])
            X = pf["feeder_phasors"][key]
            im_mod = X[f.idx["iL"]] if f.has_fe else X[f.idx["i1"]] - f.K.T @ X[f.idx["i2"]]
            im_abc = net.T.T @ im_mod
            L0 = hc.init(im_abc if np.max(np.abs(im_abc)) > 1e-12 else None)
            hyst[key] = {"core": hc, "bins": hc.binned(L0), "log": {"t": [], "L": [], "H": [], "B": []}}
            f.set_lm(hc.lm_matrix(hyst[key]["bins"]))
    hyst_every = max(1, int(round(min([c["core"].p["update_us"] for c in hyst.values()] or [20.0]) * 1e-6 / dt)))
    # ---- ZIP loads ----------------------------------------------------------
    zips = {}
    for key, f in net.fd.items():
        lm = f.s.get("load_model", {})
        if f.kind == "load" and lm.get("mode", "zip") == "zip":
            co = (lm.get("aZ", 1.0), lm.get("aI", 0.0), lm.get("aP", 0.0))
            if abs(sum(co) - 1.0) > 1e-9:
                raise ValueError("ZIP coefficients must sum to one")
            if co != (1.0, 0.0, 0.0):
                bc = net.bus_cols(key[0])
                v0 = machines.SQ23 * abs(machines.zmod(y[bc]))
                zips[key] = {"co": co, "v0": max(v0, 1.0), "vf": 1.0, "bin": 0, "user": 1.0,
                             "n": max(1, int(round(lm.get("update_ms", 2.0) * 1e-3 / dt))), "tau": lm.get("tau_ms", 10.0) * 1e-3}
    user_scale = {key: 1.0 for key in net.fd}

    def integrators():
        key = (tuple(sorted(net.switch_state.items())), tuple(sorted(net.fault_closed.items())),
               tuple(sorted(net.fault_cond.items())), net.arc_bin,
               None if net.fault_legs is None else tuple(sorted(net.fault_legs)),
               tuple(net.fd[k].state_key() for k in sorted(net.fd)))
        if key not in cache:
            A = net.matrix()
            cache[key] = (F.GaussLegendreTimeIntegrator(A, dt, order),
                          F.GaussLegendreTimeIntegrator(A, dt, startup_order) if startup_steps > 0 else None)
        return cache[key]

    from . import instruments
    devs = cfg["devices"]
    bank = instruments.ArresterBank(devs, net)
    scb = instruments.SeriesCapBank(devs["series"], net) if net.sc else None
    hb = instruments.HarmonicLoadBank(devs, net)
    for it in bank.items + hb.items + rb.items:                 # node capacitance includes the pi capacitance that sits on the bus
        side = it["term"]
        wn = 0.5 * (net.dx1 if side == "left" else net.dx2)
        csh = sum((f_.csh for f_ in net.feeders[side]), np.zeros((3, 3)))
        it["Minv"] = np.linalg.inv(wn * net.mod["phase"]["C"] + net.T.T @ csh @ net.T)
        it["Mbus"] = it["Minv"].copy()
        it["bidx"] = np.array([m * net.nv + it["node"] for m in range(3)])
    nonlin = [b_ for b_ in (bank if bank.active else None, scb) if b_ is not None]
    # Bus current sources (harmonic and rectifier loads) enter the linear step as a source term b(t) at the bus
    # nodes, so the stiff part of the network around the bus is integrated by the implicit method. The harmonic
    # source is a known function of time. The rectifier current is held over the step (zero order hold) and its
    # DC states are advanced after the step with the mean bus voltage of the step.
    for it_ in hb.items:
        v_ = net.T.T @ y[it_["bidx"]]
        m_ = net.T @ v_
        it_["theta"] = math.atan2(m_[2], m_[1]) - w0 * t_first
    rect_hold = {}

    def bus_sources(t_):
        b_ = net.source_vector(t_)
        for it_ in hb.items:
            b_[it_["bidx"]] -= net.T @ (it_["Mbus"] @ hb.injected(it_, t_))
        for it_ in rb.items:
            b_[it_["bidx"]] -= net.T @ (it_["Mbus"] @ rect_hold[it_["term"]])
        return b_
    src_fn = bus_sources if (hb.items or rb.items) else net.source_vector
    if nonlin and startup_steps == 0 and verbose:
        print("[Note] nonlinear devices in service without Radau start up steps")
    fprobe = {}
    fault_i = np.zeros((3, n_pre + n_steps + 1))
    arc_log = []
    fidx = np.array([m * net.nv + net.fault_node for m in range(3)])
    g_unit = fsim.fault_conductance_abc(scen["fault"]["type"], 1.0)
    ph0 = int(np.flatnonzero(np.diag(g_unit))[0])

    i_leg_prev = None

    def leg_currents(y_):
        """Currents of the resistor branch per phase (nodal injection)."""
        vf_ = net.T.T @ y_[fidx]
        return fsim.fault_conductance_abc(scen["fault"]["type"], scen["fault"]["resistor"]["R"], net.fault_legs) @ vf_

    def branch_vi(y_, nm_):
        """Peak voltage across the branch (as if open) and the signed current of its first phase."""
        vf_ = net.T.T @ y_[fidx]
        vabs_ = float(np.max(np.abs(g_unit @ vf_)))
        if not net.fault_cond[nm_]:
            return vabs_, 0.0
        r_ = scen["fault"]["resistor"]["R"] if nm_ == "resistor" else net.arc_resistance()
        return vabs_, float((g_unit @ vf_)[ph0] / r_)

    def refresh():
        nonlocal gl, rd, CxL, DL, CxR, DR
        gl, rd = integrators()
        CxL, DL = net.term_matrix("left"); CxR, DR = net.term_matrix("right")
        for it_ in bank.items + hb.items + rb.items:      # pi capacitance behind a closed switch follows the bus voltage rigidly
            side_ = it_["term"]
            wn_ = 0.5 * (net.dx1 if side_ == "left" else net.dx2)
            ctot = net.T.T @ sum((f_.csh for f_ in net.feeders[side_]), np.zeros((3, 3))) @ net.T
            it_["shift"] = []
            for f_ in net.feeders[side_]:
                if f_.has_pi and f_.has_sw and net.switch_state[(side_, f_.name)] and "vp2" in f_.idx:
                    ctot = ctot + net.T.T @ f_.Ch @ net.T
                    o_ = net.off[(side_, f_.name)] + f_.idx["vp2"].start
                    it_["shift"].append(np.arange(o_, o_ + 3))
            it_["Minv"] = np.linalg.inv(wn_ * net.mod["phase"]["C"] + ctot)
        for key_, f_ in net.fd.items():
            f_.closed = net.switch_state[key_]
            _, _, _, cx_, d_ = f_.matrices(f_.g_now() if f_.closed else (G_OFF if f_.has_sw else 0.0))
            fprobe[key_] = (net.off[key_], f_.n, cx_, d_, net.bus_cols(key_[0]))

    gl = rd = CxL = DL = CxR = DR = None
    refresh()
    bcL, bcR = net.bus_cols("left"), net.bus_cols("right")
    out = np.empty((12, n_pre + n_steps + 1))
    fcur = {key_: np.empty((3, n_pre + n_steps + 1)) for key_ in net.fd}
    scv = np.zeros((3, n_pre + n_steps + 1)) if net.sc else None
    scg = np.zeros((3, n_pre + n_steps + 1), bool) if net.sc else None
    t = t_first
    pending = list(ev_step)
    since_event = 10 ** 9
    def record(k, y):
        out[:, k] = np.concatenate([y[bcL], CxL @ y + DL @ y[bcL], y[bcR], CxR @ y + DR @ y[bcR]])
        if net.sc:
            scv[:, k] = net.T.T @ y[net.sc["idx"]]
            scg[:, k] = scb.closed_now
        for it_ in bank.items:                # current into the line is the feeder current minus the arrester current
            idx_ = np.array([m * net.nv + it_["node"] for m in range(3)])
            ia_ = bank._i(it_, net.T.T @ y[idx_])[0]
            r0_ = 3 if it_["term"] == "left" else 9
            out[r0_:r0_ + 3, k] -= net.T @ ia_
        for it_ in hb.items:                  # minus the current of the harmonic source at the bus
            r0_ = 3 if it_["term"] == "left" else 9
            out[r0_:r0_ + 3, k] -= net.T @ hb.injected(it_, t_first + (k - n_pre) * dt)
        for it_ in rb.items:                  # and minus the current of the rectifier load at the bus
            idx_ = np.array([m * net.nv + it_["node"] for m in range(3)])
            r0_ = 3 if it_["term"] == "left" else 9
            out[r0_:r0_ + 3, k] -= net.T @ rb._iabc(it_, net.T.T @ y[idx_])
        for key_, (o_, n_, cx_, d_, bc_) in fprobe.items():
            fcur[key_][:, k] = cx_ @ y[o_:o_ + n_] + d_ @ y[bc_]
        gfm_ = net.fault_modal() if any(net.fault_closed.values()) else None
        if gfm_ is not None:                  # current of the fault branch (resistor and arc), phase quantities
            vfm_ = y[np.array([m * net.nv + net.fault_node for m in range(3)])]
            fault_i[:, k] = net.T.T @ (gfm_ @ vfm_)
    if n_pre:                                 # linear network: prefault record = rotated steady state
        y_q = initial_state(net, pf, t_first + 0.5 * math.pi / w0)
        for j in range(n_pre):
            th = w0 * (j - n_pre) * dt
            record(j, y * math.cos(th) + y_q * math.sin(th))
    for k in range(n_steps + 1):
        if progress:
            progress("sim", (t_first + k * dt) * 1e3, scen["duration_ms"])
        record(n_pre + k, y)                          # output of the state before the events of this instant, with the matrices of the interval that ends here
        while pending and pending[0][0] == k:
            _, e = pending.pop(0)
            kind, name = _event_target(net, e["target"])
            if e.get("param"):
                p = e["param"]
                if p in ("scale", "Y"):
                    f = net.feeder(kind, name)
                    if p == "scale":
                        key_ = (kind, name)
                        user_scale[key_] = float(e["value"])
                        if key_ in zips:
                            zips[key_]["user"] = user_scale[key_]
                        f.set_scale(user_scale[key_] * (machines_zip_factor(zips[key_], True) if key_ in zips else 1.0))
                    else:
                        f.set_admittance(*e["value"])
                    refresh()
                    since_event = 0
                elif p in ("P_MW", "Q_MVar") and (kind, name) in ctrl:
                    ctrl[(kind, name)].set_pq(**{p: float(e["value"])})
                elif p == "Vref_step" and (kind, name) in ctrl:
                    ctrl[(kind, name)].Vref += float(e["value"])
                elif p == "Pref_step" and (kind, name) in ctrl:
                    ctrl[(kind, name)].Pref += float(e["value"])
                elif p == "Pm_step" and (kind, name) in ctrl:
                    ctrl[(kind, name)].Pm += float(e["value"])
                else:
                    raise ValueError(f"unsupported event parameter {p} for {e['target']}")
                continue
            closed = e["state"].lower() in ("closed", "close", "on", "true")
            if kind == "fault" and name == "resistor" and not closed and net.fault_closed["resistor"] \
                    and net.fault_cond["resistor"] and scen["fault"]["resistor"].get("interrupt", "instant") == "current_zero":
                # a breaker or the fault path interrupts each phase at its next current zero
                net.fault_legs = set(int(q) for q in np.flatnonzero(np.diag(g_unit)))
                net.fault_open_t = t
                i_leg_prev = leg_currents(y)
                continue
            if kind == "fault":
                if name == "resistor":
                    net.fault_legs, net.fault_open_t = None, None
                net.fault_closed[name] = closed
                vabs_, _ = branch_vi(y, name)
                net.fault_cond[name] = net.branch[name].on_switch(closed, t, vabs_)
                if name == "arc" and net.arc is not None and net.fault_cond["arc"]:
                    net.arc.ignite(t)
                    net.arc_bin = net._arc_bin(net.arc.g)
            else:
                net.switch_state[(kind, name)] = closed
            refresh()
            since_event = 0
        if k == n_steps:
            break
        use = rd if (rd is not None and since_event < startup_steps) else gl
        v_start = {it_["term"]: net.T.T @ y[it_["bidx"]] for it_ in rb.items}
        for it_ in rb.items:
            rect_hold[it_["term"]] = rb._iabc(it_, v_start[it_["term"]])
        if nonlin:
            for b_ in nonlin:
                b_.t = t + 0.25 * dt
                b_.substep(y, 0.5 * dt)
            y = use.step(y, t, src_fn)
            for b_ in nonlin[::-1]:
                b_.t = t + 0.75 * dt
                b_.substep(y, 0.5 * dt)
        else:
            y = use.step(y, t, src_fn)
        for it_ in rb.items:
            v_end = net.T.T @ y[it_["bidx"]]
            vm_ = 0.5 * (v_start[it_["term"]] + v_end)
            rb._dc_step(it_, float(vm_.max() - vm_.min()), dt)
            it_["t_log"].append(t + dt); it_["i_log"].append(rect_hold[it_["term"]]); it_["vc_log"].append(it_["vc"])
        for it_ in hb.items:
            it_["t_log"].append(t); it_["i_log"].append(hb.injected(it_, t))
        t += dt
        since_event += 1
        fchanged = False
        if net.fault_legs is not None:                   # interruption at current zeros in progress
            i_now = leg_currents(y)
            gone = {q for q in net.fault_legs if i_leg_prev[q] * i_now[q] <= 0.0}
            if t - net.fault_open_t > scen["fault"]["resistor"].get("max_wait_ms", 100.0) * 1e-3:
                gone = set(net.fault_legs)               # no zero within the wait (DC offset): open by force
            if gone:
                net.fault_legs -= gone
                net.branch["resistor"].log.append((t, "interrupt " + "".join("ABC"[q] for q in sorted(gone))))
                if not np.any(fsim.fault_conductance_abc(scen["fault"]["type"], 1.0, net.fault_legs)):
                    net.fault_legs, net.fault_open_t = None, None
                    net.fault_closed["resistor"] = False
                    vabs_, _ = branch_vi(y, "resistor")
                    net.fault_cond["resistor"] = net.branch["resistor"].on_switch(False, t, vabs_)
                fchanged = True
                i_now = leg_currents(y) if net.fault_legs is not None else None
            i_leg_prev = i_now
        for nm_ in ("resistor", "arc"):
            if not (net.fault_closed[nm_] and scen["fault"][nm_].get("use")):
                continue
            vabs_, i_ = branch_vi(y, nm_)
            off_ = False
            if nm_ == "arc" and net.fault_cond["arc"] and net.arc is not None:
                g_ = net.arc.step(i_, t - dt, dt)
                off_ = g_ < net.arc.g_min
                arc_log.append((t, g_, i_))
                b_ = net._arc_bin(g_)
                if b_ != net.arc_bin:
                    net.arc_bin = b_
                    fchanged = True
            if net.branch[nm_].update(t, vabs_, i_ if net.fault_cond[nm_] else 0.0, off_):
                net.fault_cond[nm_] = net.branch[nm_].conducting
                if nm_ == "arc" and net.fault_cond["arc"] and net.arc is not None:
                    net.arc.ignite(t)
                    net.arc_bin = net._arc_bin(net.arc.g)
                fchanged = True
        if fchanged:
            if len(cache) > 600:
                cache.clear()
            refresh()
            since_event = 0
        kk = k + 1
        changed = False
        if kk % ctl_every == 0:
            for key, c in ctrl.items():
                i1, vt, _, _, _ = net.measure(key, y, t)
                c.blocked = not net.switch_state[key]
                o = c.update(t, i1, vt)
                net.dyn[key] = to_dyn(key, c, o, t)
                ctl_log[key]["t"].append(t)
                ctl_log[key]["rows"].append(c.log())
        if hyst and kk % hyst_every == 0:
            for key, h in hyst.items():
                f = net.fd[key]
                o = net.off[key]
                im = y[o + f.idx["i1"].start:o + f.idx["i1"].stop] - f.K.T @ y[o + f.idx["i2"].start:o + f.idx["i2"].stop]
                L = h["core"].update(im)
                nb = h["core"].binned(L)
                if kk % (hyst_every * 4) == 0:
                    h["log"]["t"].append(t); h["log"]["L"].append(L.copy()); h["log"]["H"].append(h["core"].H.copy())
                    h["log"]["B"].append(MU0_ * (h["core"].H + h["core"].M))
                if nb != h["bins"]:
                    h["bins"] = nb
                    f.set_lm(h["core"].lm_matrix(nb))
                    changed = True
        for key, z in zips.items():
            if kk % z["n"] == 0:
                f = net.fd[key]
                v = machines.SQ23 * abs(machines.zmod(y[net.bus_cols(key[0])])) / z["v0"]
                z["vf"] += (v - z["vf"]) * min(1.0, z["n"] * dt / z["tau"])
                nbin = int(round(math.log(max(machines_zip_factor(z), 1e-6)) / math.log(1.02)))
                if nbin != z["bin"]:
                    z["bin"] = nbin
                    f.set_scale(z["user"] * machines_zip_factor(z, binned=True))
                    changed = True
        if changed:
            refresh()
            since_event = 0
    logs = {f"{k[0]}.{k[1]}": {"t": np.array(v["t"]), **{n: np.array([r[n] for r in v["rows"]]) for n in (v["rows"][0] if v["rows"] else {})}}
            for k, v in ctl_log.items()}
    hl = {f"{k[0]}.{k[1]}": {n: np.array(v["log"][n]) for n in v["log"]} for k, v in hyst.items()}
    t_axis = t_first + np.arange(-n_pre, n_steps + 1) * dt
    if t_first < -1e-12:                      # settling interval of the initial value problem: not part of the record
        k0 = int(round(-t_first / dt))
        t_axis, out, fault_i = t_axis[k0:], out[:, k0:], fault_i[:, k0:]
        fcur = {k_: v_[:, k0:] for k_, v_ in fcur.items()}
        if net.sc:
            scv, scg = scv[:, k0:], scg[:, k0:]
    modal = np.empty_like(out)
    for g in range(4):
        modal[3 * g:3 * g + 3] = net.T.T @ out[3 * g:3 * g + 3]
    return {"t": t_axis, "settle_ms": max(0.0, -t_first * 1e3), "modal": out, "abc": modal, "net": net, "pf": pf,
            "t_first": float(t_axis[0]), "t_dae": t_first, "init_mode": mode, "init_reasons": mode_reasons,
            "rect": rb, "rect_log": {it_["term"]: (np.array(it_["t_log"]), np.array(it_["i_log"]), np.array(it_["vc_log"])) for it_ in rb.items}, "y_final": y, "ctl": logs, "hyst": hl, "n_matrices": len(cache), "bank": bank, "scbank": scb, "sc_vc": scv, "sc_closed": scg,
            "fault_i": fault_i, "arc": np.array(arc_log).reshape(-1, 3),
            "fault_log": {nm: list(net.branch[nm].log) for nm in ("resistor", "arc")}, "hload_log": {it_["term"]: (np.array(it_["t_log"]), np.array(it_["i_log"])) for it_ in hb.items},
            "feeder_i": {f"{k[0]}.{k[1]}": net.T.T @ v for k, v in fcur.items()}}


MU0_ = 4e-7 * math.pi


def machines_zip_factor(z, binned=False):
    """Admittance scale of a ZIP load relative to its constant impedance form at the present voltage."""
    aZ, aI, aP = z["co"]
    v = max(z["vf"], 0.3)
    f = aZ + aI / v + aP / v ** 2
    if binned:
        f = math.exp(round(math.log(max(f, 1e-6)) / math.log(1.02)) * math.log(1.02))
    return f


def faulted_phasors(cfg, net, pf, fault_type, r_fault):
    """Independent frequency domain solution of the faulted network (Norton boundaries, phase domain line)."""
    ss = pf["ss"]
    YL, JL = norton(net, "left", pf["emf"], pf.get("ibr_I"))
    YR, JR = norton(net, "right", pf["emf"], pf.get("ibr_I"))
    xf = net.xf
    Pa, Pb = ss.phi(xf), ss.phi(ss.length - xf)
    Gf = fsim.fault_conductance_abc(fault_type, r_fault)
    S = np.block([[np.eye(3), np.zeros((3, 3))], [-Gf, np.eye(3)]]).astype(complex)
    P = Pb @ S @ Pa
    P11, P12, P21, P22 = P[:3, :3], P[:3, 3:], P[3:, :3], P[3:, 3:]
    M = np.block([[-YL, np.eye(3)], [P21 + YR @ P11, P22 + YR @ P12]])
    u0 = np.linalg.solve(M, np.concatenate([JL, -JR]))
    uR = P @ u0
    return {"V_L": u0[:3], "I_L": u0[3:], "V_R": uR[:3], "I_R_into": -uR[3:]}


# ============================================================================
# Scenario files, validation, record writer
# ============================================================================
def validate_scenario(scen: dict) -> None:
    scen = expand_load_modulation(scen)
    names = {(sd, f["name"]) for sd in ("left", "right") for f in scen["sides"][sd]["feeders"]}
    if len(names) != sum(len(scen["sides"][sd]["feeders"]) for sd in ("left", "right")):
        raise ValueError("feeder names must be unique per side")
    ids = {}
    for sd in ("left", "right"):
        for f in scen["sides"][sd]["feeders"]:
            for ident in (f.get("id"), f.get("switch", {}).get("id")):
                if ident:
                    if ident in ids:
                        raise ValueError(f"identifier {ident} is used twice")
                    ids[ident] = (sd, f["name"], f.get("use", True))
    for nm in ("resistor", "arc"):
        ident = scen["fault"][nm].get("id")
        if ident:
            if ident in ids:
                raise ValueError(f"identifier {ident} is used twice")
            ids[ident] = ("fault", nm, scen["fault"][nm].get("use"))
    dur = scen["duration_ms"]
    if dur <= 0:
        raise ValueError("duration_ms must be positive")
    for e in scen["events"]:
        if not 0 <= e["t_ms"] <= dur:
            raise ValueError(f"event at {e['t_ms']} ms is outside the simulation duration {dur} ms")
        tgt = e["target"]
        if tgt in ids:
            if not ids[tgt][2]:
                raise ValueError(f"event for {tgt} but the element has use = false")
        elif tgt.startswith("fault."):
            if tgt.split(".", 1)[1] not in ("resistor", "arc"):
                raise ValueError(f"unknown fault switch {tgt}")
            if not scen["fault"][tgt.split(".", 1)[1]].get("use"):
                raise ValueError(f"event for {tgt} but the element has use = false")
        else:
            try:
                side, name = tgt.split(".", 1)
            except ValueError:
                raise ValueError(f"unknown event target {tgt}")
            if (side, name) not in names:
                raise ValueError(f"unknown event target {tgt}")
        if not e.get("param") and e.get("state") is None:
            raise ValueError(f"event {e} needs 'state' or 'param'")
    for sd in ("left", "right"):
        n_vs = 0
        for f in scen["sides"][sd]["feeders"]:
            m = merged(f)
            if m["transformer"]["use"]:
                parse_connection(m["transformer"]["connection"])
            if m.get("use", True):
                n_vs += (m["kind"] == "generator") or (m["kind"] == "ibr" and machines.ibr_family(m.get("ibr", {}).get("mode", "gfl")) == "gfm")
            lm = m.get("load_model", {})
            if m["kind"] == "load" and lm.get("mode") == "admittance" and "Y1" not in lm:
                raise ValueError("admittance load model needs Y1 (and optionally Y0)")
        if n_vs > 1:
            raise ValueError(f"at most one voltage source (generator or grid forming IBR) per side, found {n_vs} on the {sd} side")


def load_scenario(path: str, cfg: dict) -> dict:
    import json
    user = json.load(open(path))
    scen = default_scenario(cfg)
    for k, v in user.items():
        if k == "sides":
            for sd, sv in v.items():
                scen["sides"][sd]["feeders"] = sv["feeders"]
        elif k == "fault" and isinstance(v, dict):
            for kk, vv in v.items():
                if isinstance(vv, dict) and isinstance(scen["fault"].get(kk), dict):
                    scen["fault"][kk].update(vv)
                else:
                    scen["fault"][kk] = vv
        else:
            scen[k] = v
    validate_scenario(scen)
    return scen


def write_record(res: dict, cfg: dict, scen: dict, out_dir: str, fs=14000.0, bits=24, aa="causal",
                 aa_ratio=0.25, seed=1, fmt="auto", lead_ms=2.0, tag="scenario", jitter_ns=0.0, clock_ppm=0.0,
                 noise_lsb=0.0, headroom=1.2, v_fs=0.0, i_fs=0.0, acq_sides=None, devices=None):
    """Instrument transformers, acquisition chain and COMTRADE files for a scenario run. Time zero of the record
    is t = 0 of the scenario.

    devices: the <Devices> data (CT and VT per terminal, use="false" = ideal). acq_sides: optional
    {"left": acq, "right": acq} dictionaries (keys of cfg["acq"]) for an IED per terminal; the keyword values
    are used where it is missing. Returns the file prefix of the left terminal record."""
    import os
    from scipy.interpolate import CubicSpline
    from . import provenance
    from . import instruments
    dt = float(res["t"][1] - res["t"][0])
    net, pf, w = res["net"], res["pf"], cfg["omega"]
    t_first = res["t_first"]
    n_pre = int(math.ceil((t_first + lead_ms * 1e-3) / dt))
    t_pre = t_first - dt * np.arange(n_pre, 0, -1)
    sol = pf["sol"]
    term = {"VL": sol["V_L"], "IL": sol["I_L"], "VR": sol["V_R"], "IR": -sol["I_R_out"]}
    pre = np.vstack([fsim.rotate_to_abc(term[k], t_pre, w) for k in ("VL", "IL", "VR", "IR")])
    full = np.hstack([pre, res["abc"]])
    t_axis = np.concatenate([t_pre, res["t"]])
    if devices is not None:
        full = instruments.apply_terminal_instruments(full, devices, w, term, dt, float(t_axis[0]),
                                                      cfg["base_kV_ll"] * 1e3 / math.sqrt(3.0))
    shared = {"fs_hz": fs, "bits": bits, "aa_mode": aa, "aa_cutoff_ratio": aa_ratio, "format": fmt,
              "jitter_ns": jitter_ns, "clock_ppm": clock_ppm, "noise_lsb": noise_lsb, "headroom": headroom,
              "v_fs": v_fs, "i_fs": i_fs}
    os.makedirs(out_dir, exist_ok=True)
    first = None
    units, ph = ["V"] * 3 + ["A"] * 3, ["A", "B", "C"] * 2
    for k_side, (side, nm, rows_v, rows_i) in enumerate((("left", "LEFT", [0, 1, 2], [3, 4, 5]),
                                                         ("right", "RIGHT", [6, 7, 8], [9, 10, 11]))):
        q = dict(shared, **((acq_sides or {}).get(side) or {}))
        fs_s, bits_s = float(q["fs_hz"]), int(q["bits"])
        rows = rows_v + rows_i
        filt = fsim.antialias(full[rows], fs_s, 1.0 / dt, q["aa_cutoff_ratio"], q["aa_mode"])
        n_out = int(math.floor((scen["duration_ms"] * 1e-3) * fs_s))
        t_nom = np.arange(n_out) / fs_s
        rng = np.random.default_rng(seed + k_side)
        t_act = t_nom * (1.0 + q["clock_ppm"] * 1e-6) + q["jitter_ns"] * 1e-9 * rng.standard_normal(n_out)
        sampled = CubicSpline(t_axis, filt, axis=1)(np.clip(t_act, t_axis[0], t_axis[-1]))
        counts = np.zeros(sampled.shape, dtype=np.int64)
        scales = np.zeros(6)
        for sl, fixed in ((slice(0, 3), q["v_fs"]), (slice(3, 6), q["i_fs"])):
            peak = fixed if fixed > 0 else q["headroom"] * np.max(np.abs(sampled[sl]))
            c, a_ = fsim.quantize(sampled[sl], bits_s, peak, q["noise_lsb"], rng)
            counts[sl] = c
            scales[sl] = a_
        prefix = os.path.join(out_dir, f"{tag}_{int(fs_s)}Hz_{bits_s}bit")
        fsim.write_comtrade_files(f"{prefix}_{nm}", f"TERMINAL_{nm}", f"SCN_{nm}", cfg["freq"], fs_s, t_nom,
                                  ["VA", "VB", "VC", "IA", "IB", "IC"], units, ph, counts, scales, bits_s,
                                  q["format"], t_first)
        if first is None:
            first = prefix
        import json
        json.dump(scen, open(prefix + "_scenario.json", "w"), indent=1)
        provenance.write(prefix + "_provenance.json", tool="tfsim.network.write_record",
                         scenario_file=os.path.basename(prefix + "_scenario.json"),
                         solver={"dt_s": dt, "dx_km": float(net.dx1), "n_state": int(net.n_state)},
                         dataset={"fs_hz": fs_s, "bits": bits_s, "aa": q["aa_mode"], "trigger_s": t_first})
    return first


def main(argv=None):
    import argparse, json
    from .experiment import default_xml
    ap = argparse.ArgumentParser(description="Scenario simulation: generators, loads, transformers, pi equivalents, switches")
    ap.add_argument("--xml", default=None, help="line and acquisition configuration (default: bundled)")
    ap.add_argument("--scenario", default=None, help="scenario JSON (default: built in)")
    ap.add_argument("--write-default", default=None, help="write the default scenario to this file and exit")
    ap.add_argument("--out-dir", default="scenario_out")
    ap.add_argument("--solver", choices=["gl2", "gl4", "gl6", "radau"], default="radau")
    ap.add_argument("--dt-us", type=float, default=2.5)
    ap.add_argument("--dx", type=float, default=0.5)
    ap.add_argument("--fs", type=float, default=14000.0)
    ap.add_argument("--bits", type=int, default=24, choices=[16, 24])
    ap.add_argument("--startup-steps", type=int, default=6, help="Radau IIA steps after every switching event")
    a = ap.parse_args(argv)
    cfg = fsim.load_or_create_xml(a.xml or default_xml())
    if a.write_default:
        json.dump(default_scenario(cfg), open(a.write_default, "w"), indent=1)
        print("default scenario written to", a.write_default)
        return
    scen = load_scenario(a.scenario, cfg) if a.scenario else default_scenario(cfg)
    validate_scenario(scen)
    order = {"gl2": 2, "gl4": 4, "gl6": 6, "radau": 5}[a.solver]
    res = run_scenario(cfg, scen, dx=a.dx, dt=a.dt_us * 1e-6, order=order, startup_steps=0 if a.solver == "radau" else a.startup_steps)
    prefix = write_record(res, cfg, scen, a.out_dir, fs=a.fs, bits=a.bits)
    print("record written:", prefix)


if __name__ == "__main__":
    main()
