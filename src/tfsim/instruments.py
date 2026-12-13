#!/usr/bin/env python3
"""Nonlinear devices around the line: surge arresters, current transformers with
Jiles-Atherton hysteresis, and capacitor voltage transformers with a saturable core
(ferroresonance). All devices are optional and have a 'use' flag that is false by default.

Coupling to the line solver
  * Arresters act on the line (phase to ground at the terminal node). They are integrated
    by Strang splitting: half step of the nonlinear node equation, one Gauss-Legendre step of
    the linear system, half step of the nonlinear node equation.
  * CT and VT load the line only negligibly. They are applied as a one way post processing
    step to the terminal signals before the IED chain.
"""

import math

import numpy as np
from scipy.integrate import solve_ivp

MU0 = 4e-7 * math.pi

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------
ARRESTER_DEFAULTS = {"use": False, "V_ref_kV_peak": 450.0, "I_ref_A": 10000.0, "alpha": 30.0}
CT_DEFAULTS = {"use": False, "primary_A": 1200.0, "secondary_A": 5.0, "winding_ohm": 0.3, "burden_ohm": 1.0,
               "core_area_m2": 1.5e-3, "path_length_m": 0.5, "Ms_Apm": 1.6e6, "a_Apm": 60.0, "k_Apm": 40.0,
               "c": 0.2, "alpha": 1e-4, "remanence_pu": 0.0, "step_us": 10.0}
VT_DEFAULTS = {"use": False, "C1_nF": 4.4, "C2_nF": 40.0, "Lc_H": 0.0, "Rc_ohm": 600.0, "burden_VA": 20.0,
               "L0_H": 2500.0, "knee_pu": 1.4, "Ls_H": 800.0, "q": 9.0,
               "fsc_use": False, "fsc_R_ohm": 8000.0, "fsc_knee_pu": 1.40, "fsc_Ls_H": 100.0, "V_phase_rms": 0.0,
               # model="inductive": electromagnetic VT, values referred to the primary (phase to ground) side
               "model": "cvt", "Rw_ohm": 5000.0, "Lw_H": 50.0, "Lm_H": 4.0e5, "Lsat_H": 400.0, "Rfe_ohm": 8.0e8,
               "Cs_nF": 0.0, "Cg_nF": 0.0}
VT_MODELS = ("cvt", "inductive")


HLOAD_DEFAULTS = {"use": False, "I1_A_peak": 100.0, "h5": -0.20, "h7": 0.143, "h11": -0.091, "h13": 0.077,
                  "t_on_ms": 0.0, "ramp_ms": 2.0, "phase_deg": 0.0,
                  "ih1_hz": 0.0, "ih1": 0.0, "ih2_hz": 0.0, "ih2": 0.0, "ih3_hz": 0.0, "ih3": 0.0}


RECT_DEFAULTS = {"use": False, "P_MW": 20.0, "x_pu": 0.05, "r_pu": 0.005, "tau_cycles": 5.0, "init_cycles": 20.0}


SC_DEFAULTS = {"use": False, "position_km": 50.0, "degree_pct": 40.0, "C_uF": 0.0, "I_rated_A": 1000.0,
               "k_prot": 2.0, "V_ref_kV_peak": 0.0, "I_ref_A": 1000.0, "alpha": 25.0,
               "gap_use": True, "gap_V_kV_peak": 0.0, "E_max_kJ": 300.0, "gap_delay_ms": 1.0,
               "R_bypass_ohm": 0.05, "reinsert_ms": 0.0}


def _flag(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def parse_devices(root) -> dict:
    """Read the optional <Devices> block. Missing block or missing entries give use=false."""
    out = {"arrester": {}, "ct": {}, "vt": {}, "hload": {}, "rect": {}}
    for term in ("left", "right"):
        out["rect"][term] = dict(RECT_DEFAULTS)
        out["hload"][term] = dict(HLOAD_DEFAULTS)
        out["arrester"][term] = dict(ARRESTER_DEFAULTS)
        out["ct"][term] = dict(CT_DEFAULTS)
        out["vt"][term] = dict(VT_DEFAULTS)
    out["series"] = dict(SC_DEFAULTS)
    node = root.find("Devices")
    if node is None:
        return out
    for el in node.findall("SeriesCompensation"):
        p = dict(SC_DEFAULTS)
        for k, v in el.attrib.items():
            if k not in SC_DEFAULTS:
                raise ValueError(f"Unknown attribute '{k}' in SeriesCompensation.")
            p[k] = _flag(v) if isinstance(SC_DEFAULTS[k], bool) else float(v)
        out["series"] = p
    for tag, key, defaults in (("SurgeArrester", "arrester", ARRESTER_DEFAULTS),
                               ("CurrentTransformer", "ct", CT_DEFAULTS),
                               ("VoltageTransformer", "vt", VT_DEFAULTS),
                               ("HarmonicLoad", "hload", HLOAD_DEFAULTS),
                               ("RectifierLoad", "rect", RECT_DEFAULTS)):
        for el in node.findall(tag):
            term = el.attrib.get("terminal", "").lower()
            if term not in ("left", "right"):
                raise ValueError(f"{tag} needs terminal=\"left\" or \"right\".")
            p = dict(defaults)
            for k, v in el.attrib.items():
                if k == "terminal":
                    continue
                if k not in defaults:
                    raise ValueError(f"Unknown attribute '{k}' in {tag}.")
                if isinstance(defaults[k], bool):
                    p[k] = _flag(v)
                elif isinstance(defaults[k], str):
                    p[k] = v.strip().lower()
                else:
                    p[k] = float(v)
            if key == "vt" and p["model"] not in VT_MODELS:
                raise ValueError(f"VoltageTransformer model must be one of {', '.join(VT_MODELS)}")
            out[key][term] = p
    return out


def any_device(devs: dict, kind: str) -> bool:
    return any(p["use"] for p in devs[kind].values())


# ----------------------------------------------------------------------------
# Surge arresters
# ----------------------------------------------------------------------------
class ArresterBank:
    """Power law MOV arresters at the terminal nodes, phase to ground.
    i(v) = I_ref sign(v) (|v|/V_ref)^alpha. Above |v| = 1.6 V_ref the characteristic is continued
    by its tangent so that Newton iterations stay finite.
    The node equation C_node dv/dt = -i_arr(v) is solved with backward Euler (L stable, monotone)."""

    R_CUT = 1.6

    def __init__(self, devs: dict, net):
        self.net = net
        self.items = []
        T = net.T
        c_abc = net.mod["phase"]["C"]
        for term in ("left", "right"):
            p = devs["arrester"][term]
            if not p["use"]:
                continue
            node = 0 if term == "left" else net.nv - 1
            dx = net.dx1 if term == "left" else net.dx2
            w_node = 0.5 * dx
            minv = np.linalg.inv(w_node * c_abc)
            self.items.append({"term": term, "node": node, "p": p, "Minv": minv,
                               "vref": p["V_ref_kV_peak"] * 1e3, "iref": p["I_ref_A"], "alpha": p["alpha"],
                               "energy": 0.0, "peak_i": 0.0, "peak_v": 0.0})
        self.T = T
        self.n_hist = 0
        self.hist = {}

    @property
    def active(self) -> bool:
        return len(self.items) > 0

    def _i(self, it, v):
        r = np.abs(v) / it["vref"]
        rc = np.minimum(r, self.R_CUT)
        a = it["alpha"]
        i = it["iref"] * rc ** a
        g = it["iref"] * a * rc ** (a - 1.0) / it["vref"]
        i = i + g * it["vref"] * (r - rc)            # tangent continuation
        return np.sign(v) * i, g

    def current_abc(self, v_abc, idx=0):
        it = self.items[idx]
        return self._i(it, v_abc)[0]

    @staticmethod
    def _meff(it, h):
        """Inverse node capacitance. When the conductance of the feeders at the node (Gf, abc, siemens) is known, the
        node equation of the substep is (C / h + Gf) dv = -i, so the arrester current is supplied through the feeders.
        This keeps the operator splitting stable when the feeders are stiff (small series resistance)."""
        Gf = it.get("Gf")
        if Gf is None:
            return it["Minv"]
        return np.linalg.inv(np.linalg.inv(it["Minv"]) + h * Gf)

    def _solve(self, it, c, kappa_h, v_start):
        """Solve v = c - kappa_h * M i(v) by damped Newton. M is the inverse node capacitance matrix."""
        Mm = self._meff(it, kappa_h)
        v = v_start.copy()
        for _ in range(80):
            i, g = self._i(it, v)
            F = v - c + kappa_h * Mm @ i
            if np.max(np.abs(F)) < 1e-9 * it["vref"]:
                break
            J = np.eye(3) + kappa_h * Mm * g[None, :]
            dv = np.linalg.solve(J, -F)
            lam, nf = 1.0, np.linalg.norm(F)
            for _ls in range(14):
                i2, _ = self._i(it, v + lam * dv)
                if np.linalg.norm(v + lam * dv - c + kappa_h * Mm @ i2) < nf:
                    break
                lam *= 0.5
            v = v + lam * dv
        return v

    def substep(self, y: np.ndarray, h: float, record: bool = False):
        """Advance the arrester node equation dv/dt = -M i(v) by h with backward Euler (L stable and monotone).
        A higher order SDIRK method was tried. Its second stage extrapolates below the clamp level for steep
        characteristics, which removes too much charge. Modifies y in place."""
        nv, T = self.net.nv, self.T
        out = []
        for it in self.items:
            idx = np.array([m * nv + it["node"] for m in range(3)])
            v0 = T.T @ y[idx]
            i0, _ = self._i(it, v0)
            if np.max(np.abs(i0)) < 1e-4 * it["iref"]:          # leakage below 0.01 percent of the reference current is neglected
                out.append(i0)
                continue
            v1 = self._solve(it, v0, h, v0)                           # backward Euler, monotone
            i1, _ = self._i(it, v1)
            for sh_ in it.get("shift", []):                 # capacitances that follow the node voltage
                y[sh_] += T @ (v1 - v0)
            y[idx] = T @ v1
            it["energy"] += h * float(v1 @ i1)
            it["peak_i"] = max(it["peak_i"], float(np.max(np.abs(i1))))
            it["peak_v"] = max(it["peak_v"], float(np.max(np.abs(v1))))
            out.append(i1)
        return out

    def summary(self) -> str:
        lines = []
        for it in self.items:
            lines.append(f"  arrester {it['term']:5s}: peak current {it['peak_i']:.4g} A, peak voltage {it['peak_v'] / 1e3:.2f} kV, "
                         f"absorbed energy {it['energy'] / 1e3:.4g} kJ")
        return "\n".join(lines)


# ----------------------------------------------------------------------------
# Harmonic current source load
# ----------------------------------------------------------------------------
class HarmonicLoadBank(ArresterBank):
    """Harmonic current source at a busbar (phase to ground, three phases, balanced).
    The fundamental current of the load is NOT injected here, it stays with the ZIP or RL load of the feeders.
    Only the harmonic currents are drawn from the node, as a prescribed spectrum

        i_k(t) = r(t) I1 sum_h f_h cos(h (w t + theta - k 2 pi / 3 + phase)),   k = 0, 1, 2 for phases A, B, C.

    I1 is the peak of the fundamental current, f_h are signed fractions of it. Up to three interharmonic
    components ih1..ih3 (fractions of I1 at the frequencies ih1_hz..ih3_hz, positive sequence) are added in the
    same way. They represent the interharmonic emission of converters of renewable sources (IEC 61000-4-7,
    IEC 61400-21), which is given in measurement reports as a list of frequencies and current fractions. The default fractions are the
    ideal six pulse bridge with a DC side that is stiff (blocks of 120 degrees, no commutation overlap).
    They are illustrative and overestimate real converters. theta is the angle of the positive sequence
    bus voltage at the first call, so the fundamental current of the bridge is in phase with the voltage.
    The factor r(t) is a raised cosine ramp from t_on_ms over ramp_ms.
    This is a harmonic source model of the type used in harmonic load flow. It is not a circuit model of a
    rectifier, it has no AC side commutation and no dependence on the bus voltage distortion.
    The node equation C dv/dt = -i_k(t) is advanced by an exact step because the current does not depend on v."""

    HARMONICS = (("h5", 5), ("h7", 7), ("h11", 11), ("h13", 13))

    def __init__(self, devs: dict, net):
        self.net, self.T, self.items, self.t = net, net.T, [], 0.0
        c_abc = net.mod["phase"]["C"]
        for term in ("left", "right"):
            p = devs.get("hload", {}).get(term)
            if not p or not p["use"]:
                continue
            node = 0 if term == "left" else net.nv - 1
            dx = net.dx1 if term == "left" else net.dx2
            self.items.append({"term": term, "node": node, "p": p, "Minv": np.linalg.inv(0.5 * dx * c_abc),
                               "theta": None, "peak_i": 0.0, "t_log": [], "i_log": []})

    def injected(self, it, t):
        p = it["p"]
        x = (t - p["t_on_ms"] * 1e-3) / max(p["ramp_ms"] * 1e-3, 1e-12)
        r = 0.0 if x <= 0 else (1.0 if x >= 1 else 0.5 * (1 - math.cos(math.pi * x)))
        base = self.net.w * t + it["theta"] + math.radians(p["phase_deg"])
        i = np.zeros(3)
        for k in range(3):
            for key, h in self.HARMONICS:
                i[k] += p[key] * math.cos(h * (base - k * 2.0 * math.pi / 3.0))
            for m in (1, 2, 3):                  # interharmonics (positive sequence), e.g. emission of converters
                f_ih, a_ih = p.get(f"ih{m}_hz", 0.0), p.get(f"ih{m}", 0.0)
                if f_ih > 0.0 and a_ih != 0.0:
                    i[k] += a_ih * math.cos(2.0 * math.pi * f_ih * t + it["theta"] + math.radians(p["phase_deg"])
                                            - k * 2.0 * math.pi / 3.0)
        return r * p["I1_A_peak"] * i

    def substep(self, y: np.ndarray, h: float, record: bool = False):
        nv, T = self.net.nv, self.T
        out = []
        for it in self.items:
            idx = np.array([m * nv + it["node"] for m in range(3)])
            v0 = T.T @ y[idx]
            if it["theta"] is None:
                m = T @ v0
                it["theta"] = math.atan2(m[2], m[1]) - self.net.w * self.t
            i = self.injected(it, self.t)
            v1 = v0 - h * (it["Minv"] @ i)
            for sh_ in it.get("shift", []):
                y[sh_] += T @ (v1 - v0)
            y[idx] = T @ v1
            it["peak_i"] = max(it["peak_i"], float(np.max(np.abs(i))))
            it["t_log"].append(self.t)
            it["i_log"].append(i)
            out.append(i)
        return out

    def summary(self) -> str:
        return "\n".join(f"  harmonic load {it['term']:5s}: peak harmonic current {it['peak_i']:.4g} A" for it in self.items)


# ----------------------------------------------------------------------------
# Series capacitor with MOV and bypass gap
# ----------------------------------------------------------------------------
class SeriesCapBank(ArresterBank):
    """MOV across the series capacitor, one per phase, with a triggered bypass gap.
    The capacitor voltage Vc is a state of the line network (three extra modal states at the end of y).
    The linear part C dVc/dt = I_seg is integrated by the Gauss-Legendre step. This class integrates
    the nonlinear part C dVc/dt = -i_mov(Vc) - g_bypass Vc by backward Euler inside a Strang split.
    The gap closes when |Vc| or the MOV energy of a phase exceeds its limit, after a delay. A closed gap is a
    small resistance, so the capacitor discharges within a few time constants. Optionally it reopens."""

    def __init__(self, sc: dict, net):
        self.net, self.T, self.t = net, net.T, 0.0
        info = net.sc
        self.p = sc
        self.idx = info["idx"]
        vref = info["V_ref"]
        self.items = [{"term": "series", "p": sc, "Minv": np.diag(1.0 / info["C_abc"]), "vref": vref,
                       "iref": sc["I_ref_A"], "alpha": sc["alpha"], "energy": 0.0, "peak_i": 0.0, "peak_v": 0.0,
                       "gb": np.zeros(3), "closed": np.zeros(3, bool), "trig": [None] * 3, "t_close": [None] * 3,
                       "E": np.zeros(3), "vgap": info["V_gap"], "Emax": sc["E_max_kJ"] * 1e3,
                       "delay": sc["gap_delay_ms"] * 1e-3, "first_close": [None] * 3}]
        self.info = info
        self.closed_now = self.items[0]["closed"]

    def _i(self, it, v):
        i, g = ArresterBank._i(self, it, v)
        return i + it["gb"] * v, g + it["gb"]

    def mov_current(self, v_abc):
        return ArresterBank._i(self, self.items[0], v_abc)[0]

    def substep(self, y, h, record=False):
        it, p = self.items[0], self.p
        v0 = self.T.T @ y[self.idx]
        self.t += h
        for m in range(3):
            if not it["closed"][m]:
                if p["gap_use"] and (abs(v0[m]) >= it["vgap"] or it["E"][m] >= it["Emax"]):
                    if it["trig"][m] is None:
                        it["trig"][m] = self.t
                    if self.t - it["trig"][m] >= it["delay"]:
                        it["closed"][m] = True
                        it["t_close"][m] = self.t
                        it["gb"][m] = 1.0 / p["R_bypass_ohm"]
                        if it["first_close"][m] is None:
                            it["first_close"][m] = self.t
            elif p["reinsert_ms"] > 0 and self.t - it["t_close"][m] >= p["reinsert_ms"] * 1e-3:
                it["closed"][m] = False
                it["gb"][m] = 0.0
                it["trig"][m] = None
                it["E"][m] = 0.0
        if not it["closed"].any() and np.max(np.abs(v0)) < 0.4 * it["vref"]:
            return
        v1 = self._solve(it, v0, h, v0)
        i_mov = ArresterBank._i(self, it, v1)[0]
        y[self.idx] = self.T @ v1
        e = h * v1 * i_mov
        it["E"] += np.where(it["closed"], 0.0, e)
        it["energy"] += float(np.sum(e))
        it["peak_i"] = max(it["peak_i"], float(np.max(np.abs(i_mov))))
        it["peak_v"] = max(it["peak_v"], float(np.max(np.abs(v1))))

    def summary(self) -> str:
        it, inf = self.items[0], self.info
        t0 = lambda a: "never" if a is None else f"{a * 1e3:.2f} ms"
        gap = ", ".join(f"{'ABC'[m]}: {t0(it['first_close'][m])}" for m in range(3))
        return (f"  series capacitor at {inf['x_sc']:.2f} km, C = {inf['C_abc'][0] * 1e6:.1f} uF (Xc = {inf['Xc']:.2f} Ohm, "
                f"{self.p['degree_pct']:.0f} percent), MOV V_ref = {inf['V_ref'] / 1e3:.1f} kV\n"
                f"  peak capacitor voltage {it['peak_v'] / 1e3:.2f} kV, peak MOV current {it['peak_i']:.4g} A, "
                f"MOV energy {it['energy'] / 1e3:.4g} kJ, gap closes after inception: {gap}")


# ----------------------------------------------------------------------------
# Jiles-Atherton hysteresis core
# ----------------------------------------------------------------------------
class JilesAtherton:
    """Jiles-Atherton model in the state form (H, M). Vectorised over channels."""

    def __init__(self, Ms, a, k, c, alpha):
        self.Ms, self.a, self.k, self.c, self.alpha = Ms, a, k, c, alpha

    def man(self, He):
        x = He / self.a
        ax = np.abs(x)
        small = ax < 1e-3
        xs = np.where(small, 1.0, x)
        coth = np.where(ax > 20.0, np.sign(x), 1.0 / np.tanh(xs))
        m = np.where(small, x / 3.0, coth - 1.0 / xs)
        sinh2 = np.sinh(np.minimum(ax, 300.0)) ** 2
        dm = np.where(small, 1.0 / 3.0, np.where(ax > 20.0, 1.0 / np.maximum(ax, 1e-9) ** 2, 1.0 / xs ** 2 - 1.0 / np.maximum(sinh2, 1e-300)))
        return self.Ms * m, self.Ms / self.a * dm

    def dMdH(self, H, M, delta):
        """Slope dM/dH for the direction delta = sign(dH/dt) (array of +-1)."""
        He = H + self.alpha * M
        Man, dMan = self.man(He)
        Mirr = (M - self.c * Man) / (1.0 - self.c)
        diff = Man - Mirr
        dMirr = np.where(delta * diff > 0.0, diff / (self.k * delta), 0.0)
        X = self.c * dMan + (1.0 - self.c) * dMirr
        den = np.maximum(1.0 - self.alpha * X, 1e-3)
        return np.maximum(X / den, 0.0)

    def anhysteretic_H(self, B):
        """H on the anhysteretic curve for a flux density B (bisection)."""
        B = np.atleast_1d(np.asarray(B, dtype=float))
        lo, hi = np.full_like(B, -1e7), np.full_like(B, 1e7)
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            M = self.man(mid + self.alpha * self.man(mid)[0])[0]
            Bm = MU0 * (mid + M)
            up = Bm < B
            lo = np.where(up, mid, lo)
            hi = np.where(up, hi, mid)
        H = 0.5 * (lo + hi)
        M = self.man(H + self.alpha * self.man(H)[0])[0]
        return H, M


def ja_loop(params: dict, h_amp: float, cycles: int = 3, n: int = 4000):
    """Quasi static B-H loop for a sinusoidal H. Returns (H, B)."""
    ja = JilesAtherton(params["Ms_Apm"], params["a_Apm"], params["k_Apm"], params["c"], params["alpha"])
    t = np.linspace(0, cycles, cycles * n + 1)
    H = h_amp * np.sin(2 * np.pi * t)
    M = np.zeros(1)
    Ms, Bs = [], []
    for k in range(1, len(H)):
        dH = H[k] - H[k - 1]
        steps = 4
        for s in range(steps):
            d = np.sign(dH) if dH != 0 else 1.0
            slope = ja.dMdH(np.array([H[k - 1] + dH * s / steps]), M, np.array([d]))
            M = M + slope * dH / steps
        Ms.append(M[0])
        Bs.append(MU0 * (H[k] + M[0]))
    return H[1:], np.array(Bs)


# ----------------------------------------------------------------------------
# Current transformer
# ----------------------------------------------------------------------------
class CurrentTransformer:
    """CT with a Jiles-Atherton core and a resistive burden.

    Secondary loop: lambda' = R_t i_s, i_s = i_p/N - H l / N_s, N = I_p,rated/I_s,rated = N_s.
    State (H, M). dH/dt = R_t (i_p/N - H l/N_s) / (N_s A dB/dH), dB/dH = mu0 (1 + dM/dH).
    The measured primary side current is N i_s."""

    def __init__(self, p: dict, omega: float):
        self.p, self.w = p, omega
        self.N = p["primary_A"] / p["secondary_A"]
        self.Rt = p["winding_ohm"] + p["burden_ohm"]
        self.A, self.l = p["core_area_m2"], p["path_length_m"]
        self.ja = JilesAtherton(p["Ms_Apm"], p["a_Apm"], p["k_Apm"], p["c"], p["alpha"])
        self.B_sat = MU0 * p["Ms_Apm"]

    def _rhs(self, state, i_in):
        H, M = state
        i_m = H * self.l / self.N
        num = self.Rt * (i_in - i_m)
        delta = np.where(num >= 0, 1.0, -1.0)
        slope = self.ja.dMdH(H, M, delta)
        dBdH = MU0 * (1.0 + slope)
        dH = num / (self.N * self.A * dBdH)
        return np.array([dH, slope * dH])

    def run(self, i_primary: np.ndarray, dt: float, phasors: np.ndarray, t0: float) -> np.ndarray:
        """i_primary: (nch, n) primary current samples at step dt. phasors: (nch,) complex peak phasors at
        t = 0 (used for a symmetrical initial flux). Returns the primary referred secondary current."""
        nch, n = i_primary.shape
        stride = max(1, int(round(self.p["step_us"] * 1e-6 / dt)))
        h = stride * dt
        idx = np.arange(0, n, stride)
        if idx[-1] != n - 1:
            idx = np.r_[idx, n - 1]
        i_in = i_primary[:, idx] / self.N
        tt = t0 + idx * dt
        # symmetrical initial flux: lambda(t0) = Re(-j R_t P/(N w) exp(j w t0))
        lam0 = np.real(-1j * self.Rt * phasors / (self.N * self.w) * np.exp(1j * self.w * t0))
        B0 = lam0 / (self.N * self.A) + self.p["remanence_pu"] * self.B_sat
        H0, M0 = self.ja.anhysteretic_H(B0)
        state = np.array([H0, M0]).reshape(2, nch)
        out = np.empty((nch, len(idx)))
        out[:, 0] = i_in[:, 0] - state[0] * self.l / self.N
        for k in range(1, len(idx)):
            hk = tt[k] - tt[k - 1]
            ia, ib = i_in[:, k - 1], i_in[:, k]
            im = 0.5 * (ia + ib)
            k1 = self._rhs(state, ia)
            k2 = self._rhs(state + 0.5 * hk * k1, im)
            k3 = self._rhs(state + 0.5 * hk * k2, im)
            k4 = self._rhs(state + hk * k3, ib)
            state = state + hk / 6.0 * (k1 + 2 * k2 + 2 * k3 + k4)
            out[:, k] = ib - state[0] * self.l / self.N
        self.last_B = MU0 * (state[0] + state[1])
        is_full = np.array([np.interp(np.arange(n) * dt + t0, tt, out[c]) for c in range(nch)])
        return is_full * self.N


# ----------------------------------------------------------------------------
# Capacitor voltage transformer with a saturable intermediate transformer
# ----------------------------------------------------------------------------
class CapacitiveVT:
    """CVT: C1 and C2 divider, tuning reactor Lc with resistance Rc, intermediate transformer
    with a saturable magnetizing branch, resistive burden and optional ferroresonance
    suppression circuit (FSC). The FSC is a resistor in series with a saturable reactor, connected
    across the secondary winding. The reactor draws almost no current at rated flux and a large
    current when the flux exceeds its knee, so the resistor then damps the oscillation.

    States per phase: v_C (voltage of C1+C2 in the Thevenin loop), i (loop current), lambda (core flux),
    lambda_f (flux of the FSC reactor).
      (C1+C2) dv_C/dt = i
      Lc di/dt        = Veq - v_C - Rc i - v_p
      dlambda/dt      = v_p = (i - i_m(lambda) - i_f(lambda_f)) / g_b
      dlambda_f/dt    = v_p - R_f i_f(lambda_f)
    with Veq = v_in C1/(C1+C2). The output referred to the line is v_p / |G|, where G is the
    linear small signal transfer at the system frequency (calibration of the ratio)."""

    def __init__(self, p: dict, omega: float, v_phase_rms: float):
        self.p, self.w = p, omega
        self.C1, self.C2 = p["C1_nF"] * 1e-9, p["C2_nF"] * 1e-9
        self.Ceq = self.C1 + self.C2
        self.Lc = p["Lc_H"] if p["Lc_H"] > 0 else 1.0 / (omega ** 2 * self.Ceq)
        self.Rc = p["Rc_ohm"]
        v_tap = v_phase_rms * self.C1 / self.Ceq
        self.v_tap_rms = v_tap
        self.gb = p["burden_VA"] / v_tap ** 2
        self.lam_nom = v_tap * math.sqrt(2.0) / omega
        self.lam_k = p["knee_pu"] * self.lam_nom
        self.L0, self.Ls, self.q = p["L0_H"], p["Ls_H"], p["q"]
        self.fsc = p["fsc_use"]
        self.Rf = p["fsc_R_ohm"]
        self.lam_fsc = p["fsc_knee_pu"] * self.lam_nom
        self.Lfs = p["fsc_Ls_H"]
        # linear small signal transfer at omega
        Zp = 1.0 / (self.gb + 1.0 / (1j * omega * self.L0))
        Z = 1.0 / (1j * omega * self.Ceq) + self.Rc + 1j * omega * self.Lc + Zp
        self.G = (self.C1 / self.Ceq) * Zp / Z
        self.k_out = 1.0 / abs(self.G)
        self._v_phase_peak = v_phase_rms * math.sqrt(2.0)
        self.calibrate()

    def calibrate(self, cycles: int = 12, dt: float = 10e-6) -> None:
        """Ratio from a nominal steady state run of the nonlinear model (fundamental amplitude)."""
        f = self.w / (2 * math.pi)
        n = int(round(cycles / f / dt))
        t = np.arange(n) * dt
        vin = self._v_phase_peak * np.cos(self.w * t)
        self.k_out = 1.0
        out = self.run(vin[None, :], dt, np.array([self._v_phase_peak + 0j]), 0.0, calibrating=True)[0]
        m = int(round(2 / f / dt))
        ts = t[-m:]
        c = 2.0 / m * np.sum(out[-m:] * np.exp(-1j * self.w * ts))
        self.k_out = self._v_phase_peak / abs(c)

    def i_m(self, lam):
        return lam / self.L0 + np.sign(lam) * (np.abs(lam) / self.lam_k) ** self.q * self.lam_k / self.Ls

    def i_f(self, lamf):
        if not self.fsc:
            return 0.0 * lamf
        return lamf / 1e5 + np.sign(lamf) * (np.abs(lamf) / self.lam_fsc) ** 9 * self.lam_fsc / self.Lfs

    def initial_state(self, v_in_phasor: complex, t0: float):
        w = self.w
        Veq = v_in_phasor * self.C1 / self.Ceq
        Zp = 1.0 / (self.gb + 1.0 / (1j * w * self.L0))
        Z = 1.0 / (1j * w * self.Ceq) + self.Rc + 1j * w * self.Lc + Zp
        I = Veq / Z
        rot = np.exp(1j * w * t0)
        vC = np.real(I / (1j * w * self.Ceq) * rot)
        i = np.real(I * rot)
        lam = np.real(Zp * I / (1j * w) * rot)
        return np.array([vC, i, lam, 0.0])

    def settle(self, phasor: complex, t0: float, cycles: int = 8, rtol=1e-7) -> np.ndarray:
        """State at t0 from a pre-roll with the healthy sinusoid, started from the linear steady state."""
        T = 2 * math.pi / self.w
        ts = np.linspace(t0 - cycles * T, t0, 200 * cycles + 1)

        def rhs(tt, y):
            v = float(np.real(phasor * np.exp(1j * self.w * tt)))
            vC, i, lam, lamf = y
            ifs = self.i_f(lamf)
            vp = (i - self.i_m(lam) - ifs) / self.gb
            return [i / self.Ceq, (v * self.C1 / self.Ceq - vC - self.Rc * i - vp) / self.Lc, vp, vp - self.Rf * ifs]

        sol = solve_ivp(rhs, (ts[0], ts[-1]), self.initial_state(phasor, ts[0]), method="LSODA", t_eval=ts,
                        rtol=rtol, atol=[1.0, 1e-6, 1e-4, 1e-4], max_step=50e-6)
        if not sol.success:
            raise RuntimeError("CVT settling failed: " + sol.message)
        return sol.y[:, -1]

    def run(self, v_in: np.ndarray, dt: float, phasors: np.ndarray, t0: float, rtol=1e-7, calibrating=False) -> np.ndarray:
        nch, n = v_in.shape
        t = t0 + np.arange(n) * dt
        out = np.empty_like(v_in)
        self.last = []
        for c in range(nch):
            vin = v_in[c]

            def rhs(tt, y):
                v = np.interp(tt, t, vin)
                vC, i, lam, lamf = y
                Veq = v * self.C1 / self.Ceq
                ifs = self.i_f(lamf)
                vp = (i - self.i_m(lam) - ifs) / self.gb
                return [i / self.Ceq, (Veq - vC - self.Rc * i - vp) / self.Lc, vp, vp - self.Rf * ifs]

            y0 = self.initial_state(phasors[c], t0) if calibrating else self.settle(phasors[c], t0)
            sol = solve_ivp(rhs, (t[0], t[-1]), y0, method="LSODA", t_eval=t, rtol=rtol,
                            atol=[1.0, 1e-6, 1e-4, 1e-4], max_step=50e-6)
            if not sol.success:
                raise RuntimeError("CVT integration failed: " + sol.message)
            vC, i, lam, lamf = sol.y
            out[c] = self.k_out * (i - self.i_m(lam) - self.i_f(lamf)) / self.gb
            self.last.append(lam)
        return out


# ----------------------------------------------------------------------------
# Inductive (electromagnetic) voltage transformer with a saturable core
# ----------------------------------------------------------------------------
class InductiveVT:
    """Electromagnetic VT, phase to ground, all values referred to the primary side.

    Primary winding Rw, Lw; magnetizing branch with the flux lambda, current
    i_m = lambda/Lm + sign(lambda) (|lambda|/lambda_k)^q lambda_k/Lsat (knee lambda_k = knee_pu x rated peak flux),
    core loss Rfe and the burden (burden_VA at the rated voltage) in parallel. Optional series capacitance Cs
    (for example the grading capacitor of an open breaker) and shunt capacitance Cg at the VT primary: the circuit
    source - Cs - (Cg || saturable core) is the classical ferroresonance circuit.
      Cs = 0:  Lw di/dt = v_in - Rw i - e
      Cs > 0:  (Cs + Cg) dv_n/dt = Cs dv_in/dt - i,  Lw di/dt = v_n - Rw i - e
               dlambda/dt = e = (i - i_m(lambda)) / (1/Rfe + g_b)
    The output is e, the secondary voltage referred to the primary. The VT does not act back on the network."""

    def __init__(self, p: dict, omega: float, v_phase_rms: float):
        self.p, self.w = p, omega
        self.Rw, self.Lw = p["Rw_ohm"], max(p["Lw_H"], 1e-6)
        self.Lm, self.Lsat, self.q = p["Lm_H"], p["Lsat_H"], p["q"]
        self.Cs, self.Cg = p["Cs_nF"] * 1e-9, p["Cg_nF"] * 1e-9
        self.gb = p["burden_VA"] / v_phase_rms ** 2 + 1.0 / p["Rfe_ohm"]
        self.lam_nom = v_phase_rms * math.sqrt(2.0) / omega
        self.lam_k = p["knee_pu"] * self.lam_nom

    def i_m(self, lam):
        return lam / self.Lm + np.sign(lam) * (np.abs(lam) / self.lam_k) ** self.q * self.lam_k / self.Lsat

    def _linear(self, phasor):
        """Linear steady state phasors (node, current, flux) for the input phasor."""
        jw = 1j * self.w
        Zm = 1.0 / (self.gb + 1.0 / (jw * self.Lm))
        Zvt = self.Rw + jw * self.Lw + Zm
        if self.Cs > 0:
            Vn = phasor * (1.0 / (jw * self.Cg + 1.0 / Zvt)) / (1.0 / (jw * self.Cs) + 1.0 / (jw * self.Cg + 1.0 / Zvt))
        else:
            Vn = phasor
        I = Vn / Zvt
        return Vn, I, Zm * I / jw

    def _rhs_factory(self, t, vin, dvin):
        def rhs(tt, y):
            vn, i, lam = y
            e = (i - self.i_m(lam)) / self.gb
            if self.Cs > 0:
                dvn = (self.Cs * np.interp(tt, t, dvin) - i) / (self.Cs + self.Cg)
            else:
                vn = np.interp(tt, t, vin)
                dvn = 0.0
            return [dvn, (vn - self.Rw * i - e) / self.Lw, e]
        return rhs

    def _state(self, phasor, t0):
        Vn, I, Lam = self._linear(phasor)
        r = np.exp(1j * self.w * t0)
        return np.real(np.array([Vn, I, Lam]) * r)

    def run(self, v_in: np.ndarray, dt: float, phasors: np.ndarray, t0: float, rtol=1e-7, cycles=8) -> np.ndarray:
        nch, n = v_in.shape
        t = t0 + np.arange(n) * dt
        T = 2 * math.pi / self.w
        out = np.empty_like(v_in)
        self.last = []
        atol = [1.0, 1e-7, 1e-3]
        for c in range(nch):
            # pre-roll with the healthy sinusoid from the linear steady state
            tp = np.linspace(t0 - cycles * T, t0, 400 * cycles + 1)
            vp = np.real(phasors[c] * np.exp(1j * self.w * tp))
            dvp = np.real(1j * self.w * phasors[c] * np.exp(1j * self.w * tp))
            sol = solve_ivp(self._rhs_factory(tp, vp, dvp), (tp[0], tp[-1]), self._state(phasors[c], tp[0]),
                            method="LSODA", rtol=rtol, atol=atol, max_step=50e-6)
            if not sol.success:
                raise RuntimeError("inductive VT settling failed: " + sol.message)
            y0 = sol.y[:, -1]
            if self.Cs <= 0:
                y0[0] = v_in[c, 0]
            dv = np.gradient(v_in[c], dt)
            sol = solve_ivp(self._rhs_factory(t, v_in[c], dv), (t[0], t[-1]), y0, method="LSODA", t_eval=t,
                            rtol=rtol, atol=atol, max_step=50e-6)
            if not sol.success:
                raise RuntimeError("inductive VT integration failed: " + sol.message)
            vn, i, lam = sol.y
            out[c] = (i - self.i_m(lam)) / self.gb
            self.last.append(lam)
        return out


def apply_terminal_instruments(full, devs, omega, term_ph, dt, t0, v_phase_rms, verbose=True):
    """CT on the current rows and VT on the voltage rows of the two terminals (rows 0-2 VL, 3-5 IL, 6-8 VR,
    9-11 IR). One way: the measured signals do not act back on the network. term_ph: peak phasors at t = 0.
    use="false" leaves the signal ideal. Returns a new array (or full itself when nothing is in use)."""
    out = full
    for term, vrows, irows, kv, ki in (("left", [0, 1, 2], [3, 4, 5], "VL", "IL"),
                                       ("right", [6, 7, 8], [9, 10, 11], "VR", "IR")):
        pc, pv = devs["ct"][term], devs["vt"][term]
        if pc["use"]:
            if out is full:
                out = full.copy()
            ct = CurrentTransformer(pc, omega)
            out[irows] = ct.run(full[irows], dt, term_ph[ki], t0)
            if verbose:
                print(f"CT {term}: {pc['primary_A']:.0f}/{pc['secondary_A']:.0f} A, Jiles-Atherton core, final B "
                      f"{np.array2string(ct.last_B, precision=2)} T, largest error {np.max(np.abs(out[irows] - full[irows])):.4g} A")
        if pv["use"]:
            if out is full:
                out = full.copy()
            vph = pv["V_phase_rms"] if pv["V_phase_rms"] > 0 else v_phase_rms
            stride = max(1, int(round(10e-6 / dt)))
            idx = np.arange(0, full.shape[1], stride)
            tc = t0 + idx * dt
            if pv["model"] == "inductive":
                vt = InductiveVT(pv, omega, vph)
            else:
                vt = CapacitiveVT(pv, omega, vph)
            coarse = vt.run(full[vrows][:, idx], stride * dt, term_ph[kv], t0)
            tf = t0 + np.arange(full.shape[1]) * dt
            out[vrows] = np.array([np.interp(tf, tc, coarse[c]) for c in range(3)])
            if verbose:
                print(f"VT {term}: {pv['model']}, largest deviation {np.max(np.abs(out[vrows] - full[vrows])):.4g} V")
    return out


# ----------------------------------------------------------------------------
# Rectifier load (nonlinear circuit model)
# ----------------------------------------------------------------------------
class RectifierLoadBank(ArresterBank):
    """Six pulse diode bridge with a DC inductor and a smoothing capacitor that feeds a resistor, connected to a
    busbar. This is the usual circuit model of rectifier loads in harmonic studies.
    Unlike HarmonicLoadBank its harmonic currents depend on the bus voltage.

    The bridge conducts from the phase with the highest voltage to the phase with the lowest one (commutation
    without overlap, the AC side reactance is lumped into the DC inductor). DC side, for i >= 0:

        L di/dt = v_max - v_min - v_c - R_s i,    C dv_c/dt = i - v_c / R.

    The diodes block when i would become negative. Sizing from the bus voltage V_ll (rms) and P_MW:
    V_d0 = 3 sqrt(2) / pi V_ll, R = V_d0^2 / P, L = x_pu R / w, R_s = r_pu R, C = tau_cycles / (f R).
    The DC equations are advanced by backward Euler over each substep for the bridge voltage at its start.
    The current i is drawn from the phase with the highest voltage and returned into the one with the lowest
    voltage. The node equation C_node dv/dt = -i_abc is advanced like HarmonicLoadBank.

    Initialization: the bridge alone is driven by the prefault bus voltage for init_cycles cycles before the
    start time. This gives its periodic state and the fundamental power that is passed to the power flow."""

    def __init__(self, devs: dict, net, kV_ll: float):
        self.net, self.T, self.items, self.t = net, net.T, [], 0.0
        c_abc = net.mod["phase"]["C"]
        w = net.w
        for term in ("left", "right"):
            p = devs.get("rect", {}).get(term)
            if not p or not p["use"]:
                continue
            node = 0 if term == "left" else net.nv - 1
            dx = net.dx1 if term == "left" else net.dx2
            vd0 = 3.0 * math.sqrt(2.0) / math.pi * kV_ll * 1e3
            R = vd0 ** 2 / (p["P_MW"] * 1e6)
            self.items.append({"term": term, "node": node, "p": p, "Minv": np.linalg.inv(0.5 * dx * c_abc),
                               "R": R, "L": p["x_pu"] * R / w, "Rs": p["r_pu"] * R,
                               "C": p["tau_cycles"] / (w / (2 * math.pi) * R),
                               "i": 0.0, "vc": 0.0, "peak_i": 0.0, "t_log": [], "i_log": [], "vc_log": []})

    @staticmethod
    def _dc_step(it, vbr, h):
        L, C, R, Rs = it["L"], it["C"], it["R"], it["Rs"]
        A = np.array([[L / h + Rs, 1.0], [-1.0, C / h + 1.0 / R]])
        b = np.array([L / h * it["i"] + vbr, C / h * it["vc"]])
        i, vc = np.linalg.solve(A, b)
        if i < 0.0:
            i, vc = 0.0, C / h * it["vc"] / (C / h + 1.0 / R)
        it["i"], it["vc"] = float(i), float(vc)

    @staticmethod
    def _iabc(it, v):
        i = np.zeros(3)
        if it["i"] > 0.0:
            i[int(np.argmax(v))] += it["i"]
            i[int(np.argmin(v))] -= it["i"]
        return i

    def initialize(self, v_bus_phasor: dict, t0: float, dt: float):
        """Periodic state against the sinusoidal bus voltages v_bus_phasor[term] (abc peak phasors) and the
        fundamental complex power drawn by each bridge (S = 1.5 V1 conj(I1), positive sequence, VA)."""
        w = self.net.w
        S = {}
        for it in self.items:
            V = v_bus_phasor[it["term"]]
            vd = 1.5 * abs(V[0]) * math.sqrt(3.0) * 3.0 / math.pi      # average bridge voltage of a stiff source
            it["vc"], it["i"] = vd, vd / it["R"]
            n_per = int(round(2 * math.pi / w / dt))
            n = int(round(it["p"]["init_cycles"])) * n_per
            ts = t0 - dt * np.arange(n, 0, -1)
            vs = np.real(np.outer(V, np.exp(1j * w * ts)))
            ia = np.empty(n)
            for k in range(n):
                self._dc_step(it, float(vs[:, k].max() - vs[:, k].min()), dt)
                ia[k] = self._iabc(it, vs[:, k])[0]
            tl, il = ts[-n_per:], ia[-n_per:]
            I1 = 2.0 / n_per * np.sum(il * np.exp(-1j * w * tl))
            S[it["term"]] = 1.5 * V[0] * np.conj(I1)
            it["I1"] = I1
        return S

    def substep(self, y: np.ndarray, h: float, record: bool = False):
        nv, T = self.net.nv, self.T
        out = []
        for it in self.items:
            idx = np.array([m * nv + it["node"] for m in range(3)])
            v0 = T.T @ y[idx]
            self._dc_step(it, float(v0.max() - v0.min()), h)
            i = self._iabc(it, v0)
            v1 = v0 - h * (self._meff(it, h) @ i)
            for sh_ in it.get("shift", []):
                y[sh_] += T @ (v1 - v0)
            y[idx] = T @ v1
            it["peak_i"] = max(it["peak_i"], float(np.max(np.abs(i))))
            it["t_log"].append(self.t)
            it["i_log"].append(i)
            it["vc_log"].append(it["vc"])
            out.append(i)
        return out

    def current_abc(self, v_abc, idx=0):
        return self._iabc(self.items[idx], v_abc)
