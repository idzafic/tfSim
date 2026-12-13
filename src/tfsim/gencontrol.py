"""Synchronous machine with a subtransient model and IEEE excitation systems, power system stabilizers and governors.

Machine (per unit on the machine rating, generator convention, Sauer and Pai / Anderson and Fouad sixth order model):

  T'do  dE'q/dt  = Efd - E'q - (Xd - X'd) Id
  T'qo  dE'd/dt  = -E'd + (Xq - X'q) Iq
  T''do dE''q/dt = E'q - E''q - (X'd - X''d) Id
  T''qo dE''d/dt = E'd - E''d + (X'q - X''q) Iq
  2H    dw/dt    = Pm - Pe - D dw,      d(delta)/dt = w0 dw,      Pe = E''q Iq + E''d Id

The subtransient EMF E'' = (E''q - j E''d) exp(j (w0 t + phi0 + delta)) drives the network behind the internal impedance
of the generator element (the Impedance R1 X1 in the XML is R_a and X''d = X''q). The stator and the network transients
are therefore solved by the line integrator; the rotor and control states advance once per control sample Ts.
The model "fourth" drops the subtransient windings (X''d = X'd), "classical" is a constant EMF.

Exciters (IEEE Std 421.5-2016): SEXS (simplified), IEEET1 (= DC1A), AC1A, ST1A.
Stabilizers: PSS1A (speed input), PSS2B (speed and electrical power, ramp tracking filter).
Governors: TGOV1 (steam, reheat), IEEEG1 (multi stage steam turbine, single shaft), HYGOV (hydro with penstock), GAST (gas turbine).

Every block is discretized exactly for a held input over one sample (first order lags) and has non windup limits.
Typical data are the defaults; they follow the sample data of IEEE 421.5 Annex H and the PSS/E model library.
"""
import math

import numpy as np

SQ23 = math.sqrt(2.0 / 3.0)


def zmod(m):
    """Space vector of the modal quantities (alpha + j beta) / sqrt(2/3); the peak phasor is 2/3 of it."""
    return (m[1] + 1j * m[2]) / SQ23 if len(m) == 3 else m


# ============================================================================
# blocks
# ============================================================================
class Lag:
    """K / (1 + s T) with optional non windup limits. T = 0 is a gain."""
    def __init__(self, T, K=1.0, lo=-math.inf, hi=math.inf):
        self.T, self.K, self.lo, self.hi = float(T), float(K), lo, hi
        self.x = 0.0

    def init(self, y):
        self.x = y
        return self

    def step(self, u, Ts):
        tgt = self.K * u
        self.x = tgt if self.T <= 0 else self.x + (1.0 - math.exp(-Ts / self.T)) * (tgt - self.x)
        self.x = min(max(self.x, self.lo), self.hi)
        return self.x


class LeadLag:
    """(1 + s Ta) / (1 + s Tb). Tb = 0 (or Ta = Tb) is a gain of one."""
    def __init__(self, Ta, Tb):
        self.Ta, self.Tb = float(Ta), float(Tb)
        self.x = 0.0

    def init(self, u):
        self.x = u
        return self

    def step(self, u, Ts):
        if self.Tb <= 0 or self.Ta == self.Tb:
            return u
        r = self.Ta / self.Tb
        y = r * u + (1.0 - r) * self.x                # output from the state at the start of the sample
        self.x += (1.0 - math.exp(-Ts / self.Tb)) * (u - self.x)
        return y


class Washout:
    """s T / (1 + s T). T = 0 passes the input."""
    def __init__(self, T):
        self.T, self.x = float(T), 0.0

    def init(self, u):
        self.x = u
        return self

    def step(self, u, Ts):
        if self.T <= 0:
            return u
        y = u - self.x
        self.x += (1.0 - math.exp(-Ts / self.T)) * (u - self.x)
        return y


class Integrator:
    def __init__(self, T, lo=-math.inf, hi=math.inf):
        self.T, self.lo, self.hi, self.x = float(T), lo, hi, 0.0

    def init(self, y):
        self.x = y
        return self

    def step(self, u, Ts):
        self.x = min(max(self.x + Ts * u / self.T, self.lo), self.hi)
        return self.x


def clip(x, lo, hi):
    return min(max(x, lo), hi)


def _merge(defaults, spec):
    out = dict(defaults)
    for k, v in (spec or {}).items():
        if k in out:
            out[k] = float(v) if not isinstance(v, str) else v
        elif k not in ("type", "use"):
            raise ValueError(f"unknown parameter {k}; known: {', '.join(out)}")
    return out


class Saturation:
    """Exciter saturation SE(E) through (E1, SE1) and (E2, SE2); SE1 = 0 or SE2 = 0 disables it.
    form "quadratic": PSS/E scaled quadratic B (E - A)^2 / E (as OpenIPSL NonElectrical.Functions.SE);
    form "exp": A exp(B E), the exponential fit of IEEE 421.5 annex C."""
    def __init__(self, E1, SE1, E2, SE2, form="quadratic"):
        self.form, self.on = form, SE1 > 0 and SE2 > 0
        if form not in ("quadratic", "exp"):
            raise ValueError(f"saturation form {form}: use quadratic or exp")
        if self.on and form == "exp":
            self.B = math.log(SE2 / SE1) / (E2 - E1)
            self.A = SE1 * math.exp(-self.B * E1)
        elif self.on:
            a = math.sqrt(SE1 * E1 / (SE2 * E2))
            self.A = E2 - (E1 - E2) / (a - 1.0)
            self.B = SE2 * E2 * (a - 1.0) ** 2 / (E1 - E2) ** 2

    def __call__(self, E):
        if not self.on:
            return 0.0
        if self.form == "exp":
            return self.A * math.exp(self.B * E)
        return self.B * (E - self.A) ** 2 / E if E > self.A else 0.0


# ============================================================================
# excitation systems. Interface: init(Efd0, Vt0, Ifd0) -> Vref; step(Vt, Vs, Ifd, Ts) -> Efd
# ============================================================================
class SEXS:
    DEF = {"TA_TB": 0.1, "TB": 10.0, "K": 100.0, "TE": 0.1, "Emin": 0.0, "Emax": 4.0, "TR": 0.0}

    def __init__(self, spec):
        p = self.p = _merge(self.DEF, spec)
        self.tr = Lag(p["TR"])
        self.ll = LeadLag(p["TA_TB"] * p["TB"], p["TB"])
        self.ex = Lag(p["TE"], p["K"], p["Emin"], p["Emax"])

    def init(self, Efd, Vt, Ifd):
        p = self.p
        if not p["Emin"] <= Efd <= p["Emax"]:
            raise ValueError(f"SEXS: initial Efd {Efd:.3f} pu outside Emin..Emax")
        self.tr.init(Vt)
        e = Efd / p["K"]
        self.ll.init(e)
        self.ex.init(Efd)
        self.Vref = Vt + e
        return self.Vref

    def step(self, Vt, Vs, Ifd, Ts):
        vc = self.tr.step(Vt, Ts)
        return self.ex.step(self.ll.step(self.Vref - vc + Vs, Ts), Ts)


class IEEET1:
    """IEEE type 1 / DC1A: amplifier, separately excited DC exciter with saturation, rate feedback."""
    DEF = {"TR": 0.02, "KA": 200.0, "TA": 0.02, "VRmax": 6.0, "VRmin": -6.0, "KE": 1.0, "TE": 0.5,
           "KF": 0.05, "TF": 1.0, "E1": 3.0, "SE1": 0.3, "E2": 2.25, "SE2": 0.1, "sat": "quadratic"}

    def __init__(self, spec):
        p = self.p = _merge(self.DEF, spec)
        self.se = Saturation(p["E1"], p["SE1"], p["E2"], p["SE2"], p["sat"])
        self.tr = Lag(p["TR"])
        self.amp = Lag(p["TA"], p["KA"], p["VRmin"], p["VRmax"])
        self.fb = Washout(p["TF"])

    def init(self, Efd, Vt, Ifd):
        p = self.p
        self.Efd = Efd
        vr = (p["KE"] + self.se(Efd)) * Efd
        if not p["VRmin"] <= vr <= p["VRmax"]:
            raise ValueError(f"IEEET1: initial VR {vr:.3f} pu outside the limits")
        self.tr.init(Vt)
        self.amp.init(vr)
        self.fb.init(Efd)
        self.Vref = Vt + vr / p["KA"]
        return self.Vref

    def step(self, Vt, Vs, Ifd, Ts):
        p = self.p
        vc = self.tr.step(Vt, Ts)
        vf = p["KF"] / p["TF"] * self.fb.step(self.Efd, Ts) if p["TF"] > 0 else 0.0   # s KF / (1 + s TF) Efd
        vr = self.amp.step(self.Vref - vc + Vs - vf, Ts)
        self.Efd += Ts * (vr - (p["KE"] + self.se(self.Efd)) * self.Efd) / p["TE"]
        return self.Efd


def fex(In):
    """Rectifier regulation characteristic of IEEE 421.5."""
    if In <= 0:
        return 1.0
    if In <= 0.433:
        return 1.0 - 0.577 * In
    if In < 0.75:
        return math.sqrt(max(0.75 - In * In, 0.0))
    if In <= 1.0:
        return 1.732 * (1.0 - In)
    return 0.0


class AC1A:
    """Alternator with non controlled rectifiers (IEEE 421.5 AC1A)."""
    DEF = {"TR": 0.0, "TB": 0.0, "TC": 0.0, "KA": 400.0, "TA": 0.02, "VAmax": 14.5, "VAmin": -14.5, "TE": 0.8,
           "KF": 0.03, "TF": 1.0, "KC": 0.2, "KD": 0.38, "KE": 1.0, "E1": 4.18, "SE1": 0.1, "E2": 3.14, "SE2": 0.03,
           "VRmax": 6.03, "VRmin": -5.43, "sat": "quadratic"}

    def __init__(self, spec):
        p = self.p = _merge(self.DEF, spec)
        self.se = Saturation(p["E1"], p["SE1"], p["E2"], p["SE2"], p["sat"])
        self.tr = Lag(p["TR"])
        self.ll = LeadLag(p["TC"], p["TB"])
        self.amp = Lag(p["TA"], p["KA"], p["VAmin"], p["VAmax"])
        self.fb = Washout(p["TF"])

    def _vfe(self, VE, Ifd):
        p = self.p
        return p["KD"] * Ifd + p["KE"] * VE + self.se(VE) * VE

    def init(self, Efd, Vt, Ifd):
        p = self.p
        VE = Efd                                       # solve Efd = VE FEX(KC Ifd / VE)
        for _ in range(100):
            f = VE * fex(p["KC"] * Ifd / max(VE, 1e-6)) - Efd
            h = 1e-7 * max(VE, 1.0)
            d = ((VE + h) * fex(p["KC"] * Ifd / (VE + h)) - Efd - f) / h
            VE -= f / d
            if abs(f) < 1e-12:
                break
        self.VE = VE
        vfe = self._vfe(VE, Ifd)
        if not p["VRmin"] <= vfe <= p["VRmax"]:
            raise ValueError(f"AC1A: initial VR {vfe:.3f} pu outside the limits")
        self.tr.init(Vt)
        self.ll.init(vfe / p["KA"])
        self.amp.init(vfe)
        self.fb.init(vfe)
        self.Vref = Vt + vfe / p["KA"]
        return self.Vref

    def step(self, Vt, Vs, Ifd, Ts):
        p = self.p
        vc = self.tr.step(Vt, Ts)
        vfe = self._vfe(self.VE, Ifd)
        vf = p["KF"] * self.fb.step(vfe, Ts) / p["TF"] if p["TF"] > 0 else 0.0
        va = self.amp.step(self.ll.step(self.Vref - vc + Vs - vf, Ts), Ts)
        vr = clip(va, p["VRmin"], p["VRmax"])
        self.VE = max(self.VE + Ts * (vr - vfe) / p["TE"], 0.0)
        return self.VE * fex(p["KC"] * Ifd / max(self.VE, 1e-6))


class ST1A:
    """Potential source controlled rectifier exciter (IEEE 421.5 ST1A), transient gain reduction TC/TB."""
    DEF = {"TR": 0.02, "TC": 1.0, "TB": 10.0, "TC1": 0.0, "TB1": 0.0, "KA": 200.0, "TA": 0.02, "VAmax": 7.0,
           "VAmin": -6.4, "VImax": 0.5, "VImin": -0.5, "VRmax": 7.0, "VRmin": -6.4, "KC": 0.08, "KF": 0.0, "TF": 1.0}

    def __init__(self, spec):
        p = self.p = _merge(self.DEF, spec)
        self.tr = Lag(p["TR"])
        self.ll1, self.ll2 = LeadLag(p["TC"], p["TB"]), LeadLag(p["TC1"], p["TB1"])
        self.amp = Lag(p["TA"], p["KA"], p["VAmin"], p["VAmax"])
        self.fb = Washout(p["TF"])

    def init(self, Efd, Vt, Ifd):
        p = self.p
        lo, hi = Vt * p["VRmin"], Vt * p["VRmax"] - p["KC"] * Ifd
        if not lo <= Efd <= hi:
            raise ValueError(f"ST1A: initial Efd {Efd:.3f} pu outside {lo:.3f}..{hi:.3f}")
        e = Efd / p["KA"]
        self.tr.init(Vt)
        self.ll1.init(e); self.ll2.init(e)
        self.amp.init(Efd)
        self.fb.init(Efd)
        self.Vref = Vt + e
        self.Efd = Efd
        return self.Vref

    def step(self, Vt, Vs, Ifd, Ts):
        p = self.p
        vc = self.tr.step(Vt, Ts)
        vf = p["KF"] * self.fb.step(self.Efd, Ts) / p["TF"] if p["KF"] > 0 else 0.0
        vi = clip(self.Vref - vc + Vs - vf, p["VImin"], p["VImax"])
        va = self.amp.step(self.ll2.step(self.ll1.step(vi, Ts), Ts), Ts)
        self.Efd = clip(va, Vt * p["VRmin"], Vt * p["VRmax"] - p["KC"] * Ifd)
        return self.Efd


EXCITERS = {"SEXS": SEXS, "IEEET1": IEEET1, "DC1A": IEEET1, "AC1A": AC1A, "ST1A": ST1A}


# ============================================================================
# stabilizers. Interface: init(); step(dw, Pe, Ts) -> Vs
# ============================================================================
class PSS1A:
    DEF = {"Ks": 20.0, "Tw": 10.0, "T1": 0.15, "T2": 0.03, "T3": 0.0, "T4": 0.0, "Vsmax": 0.1, "Vsmin": -0.1}

    def __init__(self, spec, H):
        p = self.p = _merge(self.DEF, spec)
        self.w = Washout(p["Tw"])
        self.l1, self.l2 = LeadLag(p["T1"], p["T2"]), LeadLag(p["T3"], p["T4"])

    def init(self, Pe0):
        self.w.init(0.0); self.l1.init(0.0); self.l2.init(0.0)

    def step(self, dw, Pe, Ts):
        p = self.p
        return clip(p["Ks"] * self.l2.step(self.l1.step(self.w.step(dw, Ts), Ts), Ts), p["Vsmin"], p["Vsmax"])


class PSS2B:
    """Dual input stabilizer: speed and electrical power through washouts, ramp tracking filter, three lead lags.
    Ks2 = 0 gives Ks2 = T7 / (2 H), the usual integral of accelerating power setting."""
    DEF = {"Tw1": 2.0, "Tw2": 2.0, "T6": 0.0, "Tw3": 2.0, "Tw4": 0.0, "T7": 2.0, "Ks2": 0.0, "Ks3": 1.0,
           "T8": 0.5, "T9": 0.1, "M": 5, "N": 1, "Ks1": 20.0, "T1": 0.15, "T2": 0.03, "T3": 0.15, "T4": 0.03,
           "T10": 0.0, "T11": 0.0, "Vsmax": 0.1, "Vsmin": -0.1}

    def __init__(self, spec, H):
        p = self.p = _merge(self.DEF, spec)
        if p["Ks2"] == 0.0:
            p["Ks2"] = p["T7"] / (2.0 * H)
        self.w1, self.w2, self.t6 = Washout(p["Tw1"]), Washout(p["Tw2"]), Lag(p["T6"])
        self.w3, self.w4, self.t7 = Washout(p["Tw3"]), Washout(p["Tw4"]), Lag(p["T7"], p["Ks2"])
        self.rtf = [[Lag(p["T9"]) for _ in range(int(p["M"]))] for _ in range(int(p["N"]))]
        self.ll = [LeadLag(p["T1"], p["T2"]), LeadLag(p["T3"], p["T4"]), LeadLag(p["T10"], p["T11"])]
        self.T8 = p["T8"]

    def init(self, Pe0):
        self.w1.init(0.0); self.w2.init(0.0)
        self.w3.init(Pe0); self.w4.init(0.0)
        self.t6.init(0.0); self.t7.init(0.0)
        for chain in self.rtf:
            for b in chain:
                b.init(0.0)
        for b in self.ll:
            b.init(0.0)
        self.u_prev = 0.0

    def step(self, dw, Pe, Ts):
        p = self.p
        s1 = self.t6.step(self.w2.step(self.w1.step(dw, Ts), Ts), Ts)
        s2 = self.t7.step(self.w4.step(self.w3.step(Pe, Ts), Ts), Ts)
        x = s1 + p["Ks3"] * s2
        for chain in self.rtf:                         # ramp tracking filter ((1 + s T8) / (1 + s T9)^M)^N
            u_last = x
            for b in chain:
                u_last = x
                x = b.step(x, Ts)
            if self.T8 > 0 and chain and chain[-1].T > 0:  # lead: x + T8 dx/dt, dx/dt of the last lag
                x = x + self.T8 * (u_last - x) / chain[-1].T
        y = x - s2
        for b in self.ll:
            y = b.step(y, Ts)
        return clip(p["Ks1"] * y, p["Vsmin"], p["Vsmax"])


PSSES = {"PSS1A": PSS1A, "PSS2B": PSS2B}


# ============================================================================
# governors and turbines. Interface: init(Pm0) ; step(dw, Pe, Ts) -> Pm ; attribute Pref
# ============================================================================
class TGOV1:
    DEF = {"R": 0.05, "T1": 0.5, "Vmax": 1.0, "Vmin": 0.0, "T2": 3.0, "T3": 10.0, "Dt": 0.0}

    def __init__(self, spec, mbase_ratio=1.0):
        p = self.p = _merge(self.DEF, spec)
        self.valve = Lag(p["T1"], 1.0, p["Vmin"], p["Vmax"])
        self.rh = LeadLag(p["T2"], p["T3"])

    def init(self, Pm0):
        p = self.p
        if not p["Vmin"] <= Pm0 <= p["Vmax"]:
            raise ValueError(f"TGOV1: initial mechanical power {Pm0:.3f} pu outside Vmin..Vmax")
        self.valve.init(Pm0); self.rh.init(Pm0)
        self.Pref = Pm0
        return self

    def step(self, dw, Pe, Ts):
        p = self.p
        v = self.valve.step(self.Pref - dw / p["R"], Ts)
        return self.rh.step(v, Ts) - p["Dt"] * dw


class IEEEG1:
    """IEEE type G1 steam turbine governor (single shaft). Power fractions K1, K3, K5, K7 after the four stages."""
    DEF = {"K": 20.0, "T1": 0.0, "T2": 0.0, "T3": 0.075, "Uo": 0.1, "Uc": -0.2, "Pmax": 1.0, "Pmin": 0.0,
           "T4": 0.3, "K1": 0.3, "T5": 7.0, "K3": 0.4, "T6": 0.6, "K5": 0.3, "T7": 0.0, "K7": 0.0}

    def __init__(self, spec, mbase_ratio=1.0):
        p = self.p = _merge(self.DEF, spec)
        s = p["K1"] + p["K3"] + p["K5"] + p["K7"]
        if abs(s - 1.0) > 1e-6:
            raise ValueError(f"IEEEG1: K1 + K3 + K5 + K7 = {s} must be 1")
        self.ll = LeadLag(p["T2"], p["T1"])
        self.stages = [Lag(p[k]) for k in ("T4", "T5", "T6", "T7")]

    def init(self, Pm0):
        p = self.p
        if not p["Pmin"] <= Pm0 <= p["Pmax"]:
            raise ValueError(f"IEEEG1: initial mechanical power {Pm0:.3f} pu outside Pmin..Pmax")
        self.gv = Pm0
        self.ll.init(0.0)
        for b in self.stages:
            b.init(Pm0)
        self.Pref = Pm0
        return self

    def step(self, dw, Pe, Ts):
        p = self.p
        e = self.Pref - p["K"] * self.ll.step(dw, Ts) - self.gv
        rate = clip(e / p["T3"], p["Uc"], p["Uo"])
        self.gv = clip(self.gv + Ts * rate, p["Pmin"], p["Pmax"])
        x, pm = self.gv, 0.0
        for k, b in zip(("K1", "K3", "K5", "K7"), self.stages):
            x = b.step(x, Ts)
            pm += p[k] * x
        return pm


class HYGOV:
    """Hydro turbine with a rigid water column (PSS/E HYGOV). Governor: e = nref - dw - R c through the filter Tf,
    then the gate velocity (1 + s Tr) / (r Tr) e_f limited to VELM, integrated to the desired gate c within
    Gmin..Gmax, servo lag Tg to the gate g. Turbine: dq/dt = (1 - h) / TW, h = (q / g)^2,
    Pm = At h (q - qNL) - Dturb g dw. Pref is nref."""
    DEF = {"R": 0.05, "r": 0.3, "Tr": 5.0, "Tf": 0.05, "Tg": 0.5, "VELM": 0.2, "Gmax": 1.0, "Gmin": 0.0,
           "TW": 1.25, "At": 1.2, "Dturb": 0.2, "qNL": 0.08}

    def __init__(self, spec, mbase_ratio=1.0):
        self.p = _merge(self.DEF, spec)
        self.f = Lag(self.p["Tf"])
        self.servo = Lag(self.p["Tg"])

    def init(self, Pm0):
        p = self.p
        q = Pm0 / p["At"] + p["qNL"]                   # h = 1 at the operating point
        if not p["Gmin"] <= q <= p["Gmax"]:
            raise ValueError(f"HYGOV: initial gate {q:.3f} pu outside Gmin..Gmax")
        self.q, self.c = q, q
        self.servo.init(q)
        self.f.init(0.0)
        self.Pref = p["R"] * q
        return self

    def step(self, dw, Pe, Ts):
        p = self.p
        e = self.Pref - dw - p["R"] * self.c
        ef0 = self.f.x
        ef = self.f.step(e, Ts)
        def_dt = (e - ef0) / p["Tf"] if p["Tf"] > 0 else 0.0
        v = clip((ef + p["Tr"] * def_dt) / (p["r"] * p["Tr"]), -p["VELM"], p["VELM"])
        self.c = clip(self.c + Ts * v, p["Gmin"], p["Gmax"])
        g = self.servo.step(self.c, Ts)
        h = (self.q / max(g, 1e-6)) ** 2
        self.q += Ts * (1.0 - h) / p["TW"]
        return p["At"] * h * (self.q - p["qNL"]) - p["Dturb"] * g * dw


class GAST:
    """Gas turbine (GAST): fuel valve, fuel system, load limit through the exhaust temperature path."""
    DEF = {"R": 0.05, "T1": 0.4, "T2": 0.1, "T3": 3.0, "AT": 1.0, "KT": 2.0, "VMAX": 1.0, "VMIN": 0.0, "Dturb": 0.0}

    def __init__(self, spec, mbase_ratio=1.0):
        p = self.p = _merge(self.DEF, spec)
        self.valve = Lag(p["T1"], 1.0, p["VMIN"], p["VMAX"])
        self.fuel = Lag(p["T2"])
        self.temp = Lag(p["T3"])

    def init(self, Pm0):
        p = self.p
        if not p["VMIN"] <= Pm0 <= min(p["VMAX"], p["AT"]):
            raise ValueError(f"GAST: initial mechanical power {Pm0:.3f} pu outside the limits")
        self.valve.init(Pm0); self.fuel.init(Pm0); self.temp.init(Pm0)
        self.Pref = Pm0
        return self

    def step(self, dw, Pe, Ts):
        p = self.p
        lim = p["AT"] + p["KT"] * (p["AT"] - self.temp.x)
        v = self.valve.step(min(self.Pref - dw / p["R"], lim), Ts)
        pm = self.fuel.step(v, Ts)
        self.temp.step(pm, Ts)
        return pm - p["Dturb"] * dw


GOVERNORS = {"TGOV1": TGOV1, "IEEEG1": IEEEG1, "HYGOV": HYGOV, "GAST": GAST}


# ============================================================================
# machine
# ============================================================================
DEFAULT_MACHINE = {"model": "genrou", "H": 4.0, "D": 0.0, "Xd": 1.8, "Xq": 1.7, "Xdp": 0.4, "Xqp": 0.6, "Xl": 0.15,
                   "Tdo_p": 8.0, "Tqo_p": 0.4, "Tdo_pp": 0.03, "Tqo_pp": 0.05, "S10": 0.0, "S12": 0.0}
MODELS = ("classical", "fourth", "sixth", "genrou")


def se_quadratic(u, S10, S12):
    """PSS/E scaled quadratic saturation SE(u) = B (u - A)^2 / u through S(1.0) = S10 and S(1.2) = S12."""
    if S10 <= 0.0 or S12 <= 0.0 or u <= 0.0:
        return 0.0
    E1, E2 = 1.0, 1.2                                    # as OpenIPSL SE(u, S10, S12, 1, 1.2)
    a = math.sqrt(S10 * E1 / (S12 * E2))
    A = E2 - (E1 - E2) / (a - 1.0)
    B = S12 * E2 * (a - 1.0) ** 2 / (E1 - E2) ** 2
    return B * (u - A) ** 2 / u if u > A else 0.0


class SubtransientGen:
    """Interface of the network loop: init(t0, E0, i_mod, v_mod) -> EMF phasor, update(t, i_mod, v_mod) -> EMF phasor,
    log(). Attributes Vref, Pref, Pm for the step events.

    model="genrou": the PSS/E round rotor model (quadratic saturation S10, S12; leakage Xl), torque form of the swing
    equation, (Pm - D w) / (1 + w) - Te. E''q and E''d are the subtransient flux linkages psi''d and psi''q.
    model="sixth": Anderson and Fouad (Sauer and Pai) subtransient model, power form of the swing equation.
    model="fourth": two axis transient model. model="classical": constant EMF and the swing equation."""

    def __init__(self, spec, x_pp_ohm, w0, vbase_peak, s_base_va, Ts):
        m = _merge(DEFAULT_MACHINE, spec.get("machine"))
        if m["model"] not in MODELS:
            raise ValueError(f"machine model must be one of {', '.join(MODELS)}")
        self.m, self.w0, self.Ts = m, w0, Ts
        self.S = float(spec.get("S_MVA") or s_base_va / 1e6) * 1e6
        self.Vb = vbase_peak                              # phase peak
        self.Ib = self.S / (1.5 * self.Vb)
        self.Zb = self.Vb / self.Ib
        self.xpp = x_pp_ohm / self.Zb
        if m["model"] in ("fourth", "classical"):
            m["Xdp"] = m["Xqp"] = self.xpp
        if not (m["Xd"] >= m["Xdp"] >= self.xpp - 1e-9 and m["Xq"] >= m["Xqp"] >= self.xpp - 1e-9):
            raise ValueError(f"machine reactances must satisfy Xd >= X'd >= X''d and Xq >= X'q >= X''q; "
                             f"X''d = {self.xpp:.4f} pu comes from the Impedance X1")
        if m["model"] == "genrou" and not m["Xl"] < self.xpp:
            raise ValueError("GENROU needs Xl < X''d")
        ex, pss, gov = spec.get("exciter"), spec.get("pss"), spec.get("governor")
        for nm, obj, lib in (("exciter", ex, EXCITERS), ("pss", pss, PSSES), ("governor", gov, GOVERNORS)):
            if obj and obj.get("use", True) and obj["type"].upper() not in lib:
                raise ValueError(f"{nm} type must be one of {', '.join(lib)}")
        self.exc = EXCITERS[ex["type"].upper()](ex) if ex and ex.get("use", True) else None
        self.pss = PSSES[pss["type"].upper()](pss, m["H"]) if pss and pss.get("use", True) else None
        self.gov = GOVERNORS[gov["type"].upper()](gov) if gov and gov.get("use", True) else None
        if m["model"] == "genrou":
            Xdp, Xqp, Xl, X2 = m["Xdp"], m["Xqp"], m["Xl"], self.xpp
            self.K1d = (Xdp - X2) * (m["Xd"] - Xdp) / (Xdp - Xl) ** 2
            self.K1q = (Xqp - X2) * (m["Xq"] - Xqp) / (Xqp - Xl) ** 2 if Xqp > X2 else 0.0
            self.K3d, self.K4d = (X2 - Xl) / (Xdp - Xl), (Xdp - X2) / (Xdp - Xl)
            self.K3q, self.K4q = (X2 - Xl) / (Xqp - Xl), (Xqp - X2) / (Xqp - Xl)

    def _rot(self, t, i_mod):
        th = self.w0 * t + self.phi0 + self.delta
        ir = zmod(i_mod) * (2.0 / 3.0) * np.exp(-1j * th) / self.Ib
        return ir.real, -ir.imag                           # Iq, Id

    def _se(self):
        return se_quadratic(math.hypot(self.Eqpp, self.Edpp), self.m["S10"], self.m["S12"])

    def init(self, t0, E0, i_mod, v_mod):
        m = self.m
        Epp = E0 / self.Vb
        I = zmod(i_mod) * (2.0 / 3.0) * np.exp(-1j * self.w0 * t0) / self.Ib
        k = 1.0
        if m["model"] == "genrou":
            k = 1.0 + se_quadratic(abs(Epp), m["S10"], m["S12"]) * (m["Xq"] - m["Xl"]) / (m["Xd"] - m["Xl"])
        EQ = k * Epp + 1j * (m["Xq"] - self.xpp) * I        # q axis direction (with saturation for GENROU)
        self.phi0 = float(np.angle(EQ))
        self.delta = 0.0
        Ir = I * np.exp(-1j * self.phi0)
        Er = Epp * np.exp(-1j * self.phi0)
        Iq, Id = Ir.real, -Ir.imag
        self.Eqpp, self.Edpp = Er.real, -Er.imag
        if m["model"] == "genrou":
            sat = self._se()
            self.Eqp = self.Eqpp + (m["Xdp"] - self.xpp) * Id
            self.psikd = self.Eqp - (m["Xdp"] - m["Xl"]) * Id
            self.Edp = self.Edpp - (m["Xqp"] - self.xpp) * Iq
            self.psikq = self.Edp + (m["Xqp"] - m["Xl"]) * Iq
            self.Efd = self.Eqpp * (1.0 + sat) + (m["Xd"] - self.xpp) * Id
            self.Ifd = self.Efd
        else:
            self.Edp = (m["Xq"] - m["Xqp"]) * Iq
            self.Eqp = self.Eqpp + (m["Xdp"] - self.xpp) * Id
            self.Efd = self.Eqp + (m["Xd"] - m["Xdp"]) * Id
            self.Ifd = self.Efd
        self.Pe = self.Eqpp * Iq + self.Edpp * Id
        self.Pm = self.Pe
        self.dw = 0.0
        self.vt = (2.0 / 3.0) * abs(zmod(v_mod)) / self.Vb
        self.Vs = 0.0
        self.Vref = self.exc.init(self.Efd, self.vt, self.Ifd) if self.exc else None
        if self.pss:
            self.pss.init(self.Pe)
        if self.gov:
            self.gov.init(self.Pm)
            self.Pref = self.gov.Pref
        else:
            self.Pref = self.Pm
        self.t = t0
        return self.emf()

    def emf(self):
        return (self.Eqpp - 1j * self.Edpp) * self.Vb * np.exp(1j * (self.phi0 + self.delta))

    def update(self, t, i_mod, v_mod):
        m, Ts = self.m, self.Ts
        Iq, Id = self._rot(t, i_mod)
        self.Pe = self.Eqpp * Iq + self.Edpp * Id
        self.vt = (2.0 / 3.0) * abs(zmod(v_mod)) / self.Vb
        if m["model"] == "genrou":
            sat = self._se()
            self.Ifd = (self.K1d * (self.Eqp - self.psikd - (m["Xdp"] - m["Xl"]) * Id) + self.Eqp
                        + Id * (m["Xd"] - m["Xdp"]) + sat * self.Eqpp)
            xaq = (self.K1q * (self.Edp - self.psikq + (m["Xqp"] - m["Xl"]) * Iq) + self.Edp
                   - Iq * (m["Xq"] - m["Xqp"]) + sat * self.Edpp * (m["Xq"] - m["Xl"]) / (m["Xd"] - m["Xl"]))
        else:
            self.Ifd = self.Eqp + (m["Xd"] - m["Xdp"]) * Id
        self.Vs = self.pss.step(self.dw, self.Pe, Ts) if self.pss else 0.0
        if self.exc:
            self.exc.Vref = self.Vref
            self.Efd = self.exc.step(self.vt, self.Vs, self.Ifd, Ts)
        if self.gov:
            self.gov.Pref = self.Pref
            self.Pm = self.gov.step(self.dw, self.Pe, Ts)
        if m["model"] == "genrou":
            dEqp = (self.Efd - self.Ifd) / m["Tdo_p"]
            dEdp = -xaq / m["Tqo_p"]
            dkd = (self.Eqp - self.psikd - (m["Xdp"] - m["Xl"]) * Id) / m["Tdo_pp"]
            dkq = (self.Edp - self.psikq + (m["Xqp"] - m["Xl"]) * Iq) / m["Tqo_pp"]
            self.Eqp += Ts * dEqp; self.Edp += Ts * dEdp
            self.psikd += Ts * dkd; self.psikq += Ts * dkq
            self.Eqpp = self.Eqp * self.K3d + self.psikd * self.K4d
            self.Edpp = self.Edp * self.K3q + self.psikq * self.K4q
            ddw = ((self.Pm - m["D"] * self.dw) / (1.0 + self.dw) - self.Pe) / (2.0 * m["H"])
        else:
            if m["model"] != "classical":
                self.Eqp += Ts * (self.Efd - self.Eqp - (m["Xd"] - m["Xdp"]) * Id) / m["Tdo_p"]
                self.Edp += Ts * (-self.Edp + (m["Xq"] - m["Xqp"]) * Iq) / m["Tqo_p"]
                if m["model"] == "sixth":
                    self.Eqpp += Ts * (self.Eqp - self.Eqpp - (m["Xdp"] - self.xpp) * Id) / m["Tdo_pp"]
                    self.Edpp += Ts * (self.Edp - self.Edpp + (m["Xqp"] - self.xpp) * Iq) / m["Tqo_pp"]
                else:
                    self.Eqpp, self.Edpp = self.Eqp, self.Edp
            ddw = (self.Pm - self.Pe - m["D"] * self.dw) / (2.0 * m["H"])
        self.dw += Ts * ddw
        self.delta += Ts * self.w0 * self.dw
        self.t = t + Ts
        return self.emf()

    def set_pq(self, P_MW=None, Q_MVar=None):
        raise ValueError("use Pref_step or Vref_step events for a synchronous machine")

    def log(self):
        return {"Eqpp": self.Eqpp, "Edpp": self.Edpp, "Eqp": self.Eqp, "Edp": self.Edp, "delta": self.delta,
                "dw": self.dw, "Efd": self.Efd, "Pm": self.Pm, "Pe": self.Pe, "vt": self.vt, "Vs": self.Vs}
