"""Dynamic models for the scenario engine: synchronous generator with AVR, governor and PSS,
inverter based resources (grid following and grid forming), transformer core hysteresis and
time varying load admittance waveforms.

Conventions
-----------
* Modal vectors are (0, alpha, beta) with the power invariant Clarke matrix of the simulator.
  A modal alpha beta pair is written as the complex number z = alpha + j beta. For a balanced
  positive sequence set with peak amplitude A the magnitude is |z| = sqrt(3/2) A.
* The peak space vector is sqrt(2/3) z. Powers are P = Re(z_v conj(z_i)) and Q = Im(z_v conj(z_i)).
* Currents are delivered by the source into the network. Q > 0 means lagging current (over excited).
* Controllers run with a sample time Ts and act through a piecewise constant source phasor.
  They do not change the system matrix. Only hysteresis and load changes rebuild matrices.

Every parameter default below is a generic placeholder chosen to make the demonstrations run.
None of them describes a specific machine, converter or steel. Users must supply their own data.
"""
import math
from collections import deque

import numpy as np

from .instruments import JilesAtherton, MU0

SQ23 = math.sqrt(2.0 / 3.0)
SQ32 = math.sqrt(1.5)


def zmod(m):
    """Complex alpha beta number from a modal vector (0, alpha, beta)."""
    return complex(m[1], m[2])


def _clip(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


# ============================================================================
# Synchronous generator: flux decay model, swing equation, AVR DC1A, governor, PSS
# ============================================================================
DEFAULT_GEN = {
    "dynamic": False,       # False: constant EMF behind the sequence impedances. True: flux decay, swing, AVR and so on
    "S_MVA": None,          # machine rating for H and the governor, default is the system base
    "H": 4.0, "D": 0.0,     # inertia constant in s and damping in pu
    "Tdo_p": 6.0,           # d axis transient open circuit time constant in s
    "xd_ratio": 5.0,        # Xd / Xd', where Xd' is the positive sequence internal reactance of the feeder
    "avr": {"use": True, "KA": 200.0, "TA": 0.02, "TR": 0.02, "KE": 1.0, "TE": 0.5, "KF": 0.05, "TF": 1.0,
            "VRmax": 6.0, "VRmin": -6.0, "E1": 3.0, "SE1": 0.30, "E2": 2.25, "SE2": 0.10},
    "governor": {"use": False, "R": 0.05, "Tg": 0.5, "Pmax": None},   # Pmax None: 1.3 times the initial |Pm|, bounds are +-Pmax
    "pss": {"use": False, "Ks": 20.0, "Tw": 10.0, "T1": 0.15, "T2": 0.03, "T3": 0.0, "T4": 0.0, "Vsmax": 0.1, "Vsmin": -0.1},
}


def merged_gen(spec):
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_GEN.items()}
    for k, v in (spec or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


class SyncGen:
    """Salient pole effects, damper windings and stator transients are not modelled (flux decay model).
    The negative sequence impedance of the feeder equals the positive sequence one."""

    def __init__(self, spec, x_dp_ohm, w0, vbase_peak, s_base_va, Ts):
        p = merged_gen(spec)
        self.p, self.w0, self.Vb, self.Ts = p, w0, vbase_peak, Ts
        self.S = (p["S_MVA"] * 1e6) if p["S_MVA"] else s_base_va
        self.Sbase = s_base_va
        self.xdp = x_dp_ohm
        self.xd = p["xd_ratio"] * x_dp_ohm
        a = p["avr"]
        if a["use"]:
            self.B_se = math.log(a["SE2"] / a["SE1"]) / (a["E2"] - a["E1"])
            self.A_se = a["SE1"] * math.exp(-self.B_se * a["E1"])

    def SE(self, efd):
        return self.A_se * math.exp(self.B_se * efd)

    def init(self, t0, E0, i_mod, v_mod):
        """E0 is the complex phase A peak EMF phasor. The state is the steady state of the prefault solution."""
        self.phi0 = float(np.angle(E0))
        self.Eq = abs(E0)
        self.delta, self.dw = 0.0, 0.0
        th = self.w0 * t0 + self.phi0
        ip = SQ23 * zmod(i_mod) * np.exp(-1j * th)
        iq, idd = ip.real, -ip.imag
        self.Pe0 = 1.5 * self.Eq * iq
        self.Pe = self.Pe0
        self.Efd = (self.Eq + (self.xd - self.xdp) * idd) / self.Vb
        self.vt_pu = SQ23 * abs(zmod(v_mod)) / self.Vb
        a = self.p["avr"]
        if a["use"]:
            self.Vc = self.vt_pu
            self.Vr = (a["KE"] + self.SE(self.Efd)) * self.Efd
            if not a["VRmin"] <= self.Vr <= a["VRmax"]:
                raise ValueError(f"initial exciter output {self.Vr:.3f} pu is outside the regulator limits")
            self.xf = self.Efd
            self.Vref = self.Vc + self.Vr / a["KA"]
        self.Pm = self.Pe0 / self.S
        g = self.p["governor"]
        self.Pmax = g["Pmax"] if g["Pmax"] else max(1.3 * abs(self.Pm), 0.5)
        self.Pref = self.Pm
        pss = self.p["pss"]
        self.xw, self.xll, self.xll2 = 0.0, 0.0, 0.0
        self.Vs = 0.0
        self.t = t0
        return self.emf()

    def emf(self):
        return self.Eq * np.exp(1j * (self.phi0 + self.delta))

    def update(self, t, i_mod, v_mod):
        """Advance the controller states over one sample from the measurements at time t. Returns the new EMF phasor."""
        Ts, p = self.Ts, self.p
        th = self.w0 * t + self.phi0 + self.delta
        ip = SQ23 * zmod(i_mod) * np.exp(-1j * th)
        iq, idd = ip.real, -ip.imag
        Pe = 1.5 * self.Eq * iq
        self.Pe = Pe
        vt = SQ23 * abs(zmod(v_mod)) / self.Vb
        self.vt_pu = vt
        # exciter and regulator
        vs = 0.0
        pss = p["pss"]
        if pss["use"]:
            y1 = pss["Ks"] * (self.dw - self.xw)
            self.xw += Ts * (self.dw - self.xw) / pss["Tw"]
            r = pss["T1"] / pss["T2"]
            y2 = r * y1 + (1.0 - r) * self.xll
            self.xll += Ts * (y1 - self.xll) / pss["T2"]
            if pss["T4"] > 0.0:                       # optional second lead lag stage
                r2 = pss["T3"] / pss["T4"]
                y3 = r2 * y2 + (1.0 - r2) * self.xll2
                self.xll2 += Ts * (y2 - self.xll2) / pss["T4"]
                y2 = y3
            vs = _clip(y2, pss["Vsmin"], pss["Vsmax"])
        self.Vs = vs
        a = p["avr"]
        if a["use"]:
            vf = a["KF"] * (self.Efd - self.xf) / a["TF"]
            vin = self.Vref - self.Vc + vs - vf
            dVr = (a["KA"] * vin - self.Vr) / a["TA"]
            Vr_new = self.Vr + Ts * dVr
            if (Vr_new > a["VRmax"] and dVr > 0) or (Vr_new < a["VRmin"] and dVr < 0):
                Vr_new = _clip(Vr_new, a["VRmin"], a["VRmax"])
            dEfd = (self.Vr - (a["KE"] + self.SE(self.Efd)) * self.Efd) / a["TE"]
            self.xf += Ts * (self.Efd - self.xf) / a["TF"]
            self.Vc += Ts * (vt - self.Vc) / a["TR"] if a["TR"] > 0 else (vt - self.Vc)
            self.Efd += Ts * dEfd
            self.Vr = Vr_new
        # governor
        g = p["governor"]
        if g["use"]:
            tgt = _clip(self.Pref - self.dw / g["R"], -self.Pmax, self.Pmax)
            self.Pm += Ts * (tgt - self.Pm) / g["Tg"]
        # flux decay and swing
        dEq = (self.Efd * self.Vb - self.Eq - (self.xd - self.xdp) * idd) / p["Tdo_p"]
        pe_pu = Pe / self.S
        ddw = (self.Pm - pe_pu - p["D"] * self.dw) / (2.0 * p["H"])
        self.Eq += Ts * dEq
        self.dw += Ts * ddw
        self.delta += Ts * self.w0 * self.dw
        self.t = t + Ts
        return self.emf()

    def log(self):
        return {"Eq": self.Eq, "delta": self.delta, "dw": self.dw, "Efd": self.Efd, "Pm": self.Pm,
                "Pe": self.Pe / self.S, "vt": self.vt_pu, "Vs": self.Vs}


# ============================================================================
# Inverter based resources
# ============================================================================
DEFAULT_IBR = {
    "mode": "gfl",             # "gfl" grid following current controller, "gfm" grid forming droop controller
    "P_MW": 0.0, "Q_MVar": 0.0,
    "S_MVA": None,             # converter rating. Default is 1.5 times the prefault apparent power, at least 1 MVA
    "Vdc": None,               # ideal DC source in V. Default gives 50 percent voltage headroom
    "Imax_pu": 1.2,
    "alpha": 1000.0,           # current loop bandwidth in rad/s
    "ff": 1.0, "L_ctl": None,             # design inductance of the current loop in H. Default Lf plus the transformer primary leakage
    "pll_hz": 20.0, "tau_v_ms": 5.0,
    "k_frt": 2.0, "v_db": 0.9,     # reactive current gain and dead band (grid following)
    "mp_pu": 0.01, "nq_pu": 0.05,  # droop of frequency per unit power and of voltage per unit reactive power
    "tau_pq_ms": 20.0, "Rv_pu": 1.0, "tau_ff_ms": 0.0, "ki_ratio": None, "tau_meas_ms": 0.0,
    "neg_seq": False,          # dual sequence control. Sequence extraction by delayed signal cancellation, negative sequence current controlled to zero
    "i_neg_ref_pu": 0.0,       # negative sequence current reference in per unit of the rated current (d axis of the negative frame)
}


def battery_p_ref(ctl, P_meas, Ts):
    """State of charge of a battery DC source (spec "battery": capacity_MWh, soc_pct, soc_min_pct). The energy
    delivered (P_meas in W, positive = discharge) is integrated; an empty battery stops the discharge and a full
    one the charge. Returns the active power reference to use. Without a battery the reference is unchanged."""
    b = ctl.p.get("battery")
    if not b:
        return ctl.P_ref
    if not hasattr(ctl, "soc"):
        ctl.soc = b["soc_pct"]
    ctl.soc -= 100.0 * P_meas * Ts / (b["capacity_MWh"] * 3.6e9)
    if ctl.soc <= b["soc_min_pct"] and ctl.P_ref > 0.0:
        return 0.0
    if ctl.soc >= 100.0 and ctl.P_ref < 0.0:
        return 0.0
    return ctl.P_ref


def merged_ibr(spec):
    out = dict(DEFAULT_IBR)
    out.update(spec or {})
    return out


class GFLInverter:
    """Synchronous reference frame PLL, dq current control with decoupling and a one sample delay,
    circle current limiter with reactive priority, reactive current support during voltage dips.
    The DC side is an ideal source of constant voltage. The converter is an averaged model."""

    def __init__(self, spec, Rf, Lf, w0, Ts):
        self.p = merged_ibr(spec)
        self.Rf, self.Lf, self.w0, self.Ts = Rf, Lf, w0, Ts

    def init(self, t0, E0, i_mod, v_mod):
        p = self.p
        zv, zi = zmod(v_mod), zmod(i_mod)
        tm = p["tau_meas_ms"] * 1e-3
        lead0 = 1.0 + 1j * self.w0 * tm if tm > 0.0 else 1.0
        self.zvf, self.zif = zv / lead0, zi / lead0     # measurement filter states, the filtered value times the lead term equals the input
        self.th = float(np.angle(zv))
        self.xi_pll = 0.0
        zd = SQ23 * zv * np.exp(-1j * self.th)
        self.vd0 = zd.real
        w_n = 2 * math.pi * p["pll_hz"]
        self.Kp_pll = 2 * 0.707 * w_n / self.vd0
        self.Ki_pll = w_n ** 2 / self.vd0
        idq = SQ23 * zi * np.exp(-1j * self.th)
        self.id0, self.iq0 = idq.real, idq.imag
        s0 = 1.5 * self.vd0 * (self.id0 - 1j * self.iq0)
        self.S_va = (p["S_MVA"] * 1e6) if p["S_MVA"] else max(1.5 * abs(s0), 1e6)
        self.Ir = self.S_va / (1.5 * self.vd0)
        self.Imax = p["Imax_pu"] * self.Ir
        self.Vdc = p["Vdc"] if p["Vdc"] else 1.5 * math.sqrt(3.0) * self.vd0
        self.vlim = self.Vdc / math.sqrt(3.0)
        self.P_ref, self.Q_ref = s0.real, s0.imag
        if getattr(self, "blocked", False):              # started behind an open switch: the set point applies
            self.P_ref, self.Q_ref = p["P_MW"] * 1e6, p["Q_MVar"] * 1e6
        self.P_ref0, self.Q_ref0 = self.P_ref, self.Q_ref
        self.vd_f = self.vd0
        self.vff = zd
        a = p["alpha"]
        Lc = p["L_ctl"] if p["L_ctl"] else self.Lf
        self.Lc = Lc
        self.Kp, self.Ki = a * Lc, a * self.Rf
        if p["ki_ratio"]:
            self.Ki = self.Kp * p["ki_ratio"]            # integral gain as Kp times a given rate in 1/s
        ed = SQ23 * E0 * SQ32 * np.exp(-1j * self.th) if False else None
        e_peak = E0 * np.exp(1j * self.w0 * t0)          # complex peak phasor of phase A rotated to t0
        edq = e_peak * np.exp(-1j * self.th)
        self.e_prev = edq
        self.xd = edq.real - (p["ff"] * self.vd0 + self.Rf * self.id0 - self.w0 * self.Lf * self.iq0)
        self.xq = edq.imag - (p["ff"] * zd.imag + self.Rf * self.iq0 + self.w0 * self.Lf * self.id0)
        self.w_pll = self.w0
        self.t = t0
        self.last = {}
        self.neg = bool(p["neg_seq"])
        if self.neg:
            self.nq_len = int(round(0.25 * 2 * math.pi / (self.w0 * self.Ts)))
            zv_s, zi_s = SQ23 * zv, SQ23 * zi          # complex space vectors (fundamental, positive sequence at t0)
            self.bv = deque([zv_s * np.exp(-1j * self.w0 * self.Ts * k) for k in range(self.nq_len, -1, -1)], maxlen=self.nq_len + 1)
            self.bi = deque([zi_s * np.exp(-1j * self.w0 * self.Ts * k) for k in range(self.nq_len, -1, -1)], maxlen=self.nq_len + 1)
            self.xdn = self.xqn = 0.0
            self.e_prev_n = 0j
        z0 = self.z_out(self.th, self.e_prev, self.w0)
        self.th += self.w0 * self.Ts          # the first update happens one sample after t0
        return z0

    def set_pq(self, P_MW=None, Q_MVar=None):
        if P_MW is not None:
            self.P_ref = self.P_ref0 + (P_MW - self.p["P_MW"]) * 1e6
        if Q_MVar is not None:
            self.Q_ref = self.Q_ref0 + (Q_MVar - self.p["Q_MVar"]) * 1e6

    def z_out(self, th, edq, w, edq_n=0j):
        return SQ32 * (edq * np.exp(1j * th) + edq_n * np.exp(-1j * th))

    def update(self, t, i_mod, v_mod):
        p, Ts = self.p, self.Ts
        zv, zi = zmod(v_mod), zmod(i_mod)
        tm = p["tau_meas_ms"] * 1e-3
        if tm > 0.0:
            # first order measurement filter. The complex gain 1 + j w0 tm restores unity gain and zero phase at the fundamental
            kf = 1.0 - math.exp(-Ts / tm)
            self.zvf = self.zvf + kf * (zv - self.zvf)
            self.zif = self.zif + kf * (zi - self.zif)
            lead = 1.0 + 1j * self.w0 * tm
            zv, zi = self.zvf * lead, self.zif * lead
        zv, zi = SQ23 * zv, SQ23 * zi
        c = np.exp(-1j * self.th)
        if self.neg:
            # delayed signal cancellation: v+ = (v + j v(t-T/4))/2 and v- = (v - j v(t-T/4))/2
            self.bv.append(zv); self.bi.append(zi)
            vdel, idel = self.bv[0], self.bi[0]
            zv_p, zi_p = 0.5 * (zv + 1j * vdel), 0.5 * (zi + 1j * idel)
            zv_n, zi_n = 0.5 * (zv - 1j * vdel), 0.5 * (zi - 1j * idel)
            vdq_n, idq_n = zv_n * np.exp(1j * self.th), zi_n * np.exp(1j * self.th)
            zv, zi = zv_p, zi_p
        vdq, idq = zv * c, zi * c
        vd, vq, idm, iqm = vdq.real, vdq.imag, idq.real, idq.imag
        th_now, w_now = self.th, self.w_pll
        # references
        self.vd_f += Ts * (vd - self.vd_f) / (p["tau_v_ms"] * 1e-3)
        vden = max(self.vd_f, 0.3 * self.vd0)
        v_pu = self.vd_f / self.vd0
        p_ref = battery_p_ref(self, 1.5 * (vd * idm + vq * iqm), Ts)
        id_r = p_ref / (1.5 * vden)
        iq_r = -self.Q_ref / (1.5 * vden) - p["k_frt"] * max(p["v_db"] - v_pu, 0.0) * self.Ir
        iq_r = _clip(iq_r, -self.Imax, self.Imax)
        idmax = math.sqrt(max(self.Imax ** 2 - iq_r ** 2, 0.0))
        id_r = _clip(id_r, -idmax, idmax)
        blocked = getattr(self, "blocked", False)
        if blocked:
            # behind an open switch: the converter holds its internal voltage (dq) with zero current error; the
            # integrators keep the value that gives that voltage (no wind up), the PLL keeps tracking
            id_r, iq_r = idm, iqm
            self.xd = self.e_prev.real - (p["ff"] * vd + self.Rf * idm - w_now * self.Lf * iqm)
            self.xq = self.e_prev.imag - (p["ff"] * vq + self.Rf * iqm + w_now * self.Lf * idm)
        # PI with decoupling
        ex, ey = id_r - idm, iq_r - iqm
        if p["tau_ff_ms"] > 0.0:
            if abs(complex(vd, vq) - self.vff) > 0.1 * self.vd0:      # large disturbance: feedforward follows without delay
                self.vff = complex(vd, vq)
            else:
                self.vff += Ts * (complex(vd, vq) - self.vff) / (p["tau_ff_ms"] * 1e-3)
            ffd, ffq = self.vff.real, self.vff.imag
        else:
            ffd, ffq = vd, vq
        ed = p["ff"] * ffd + self.Rf * idm - w_now * self.Lf * iqm + self.Kp * ex + self.xd
        eq = p["ff"] * ffq + self.Rf * iqm + w_now * self.Lf * idm + self.Kp * ey + self.xq
        e_n = 0j
        if self.neg:
            # negative sequence frame rotates with -theta. The decoupling terms change sign
            exn = p["i_neg_ref_pu"] * self.Ir - idq_n.real
            eyn = -idq_n.imag
            edn = p["ff"] * vdq_n.real + self.Rf * idq_n.real + w_now * self.Lf * idq_n.imag + self.Kp * exn + self.xdn
            eqn = p["ff"] * vdq_n.imag + self.Rf * idq_n.imag - w_now * self.Lf * idq_n.real + self.Kp * eyn + self.xqn
            e_n = complex(edn, eqn)
        mag = math.hypot(ed, eq) + abs(e_n)
        if blocked:
            pass
        elif mag > self.vlim:
            k = self.vlim / mag
            ed, eq, e_n = ed * k, eq * k, e_n * k
        else:
            self.xd += Ts * self.Ki * ex
            self.xq += Ts * self.Ki * ey
            if self.neg:
                self.xdn += Ts * self.Ki * exn
                self.xqn += Ts * self.Ki * eyn
        e_cmd = complex(ed, eq)
        # output with one sample of delay
        z = self.z_out(th_now, self.e_prev, w_now, self.e_prev_n if self.neg else 0j)
        self.e_prev = e_cmd
        if self.neg:
            self.e_prev_n = e_n
        # PLL
        self.xi_pll += Ts * self.Ki_pll * vq
        self.w_pll = self.w0 + self.Kp_pll * vq + self.xi_pll
        self.th = (self.th + Ts * self.w_pll + math.pi) % (2 * math.pi) - math.pi
        self.t = t + Ts
        self.last = {"vd": vd, "vq": vq, "id": idm, "iq": iqm, "id_ref": id_r, "iq_ref": iq_r, "w_pll": w_now,
                     "P": 1.5 * (vd * idm + vq * iqm), "Q": 1.5 * (vq * idm - vd * iqm), "v_pu": v_pu,
                     "limited": float(mag > self.vlim), "i_pk": math.hypot(idm, iqm),
                     "i_neg": (abs(idq_n) if self.neg else 0.0)}
        if hasattr(self, "soc"):
            self.last["soc_pct"] = self.soc
        return z

    def log(self):
        return dict(self.last)


class GFMInverter:
    """Droop controlled voltage source with a virtual resistance current limiter.
    P f droop, Q V droop, first order power filters, ideal DC source."""

    def __init__(self, spec, Rf, Lf, w0, Ts):
        self.p = merged_ibr(spec)
        self.Rf, self.Lf, self.w0, self.Ts = Rf, Lf, w0, Ts

    def init(self, t0, E0, i_mod, v_mod):
        p = self.p
        zv, zi = zmod(v_mod), zmod(i_mod)
        s = zv * np.conj(zi)
        self.Pf, self.Qf = s.real, s.imag
        self.P_ref, self.Q_ref = s.real, s.imag
        if getattr(self, "blocked", False):              # started behind an open switch: the set point applies
            self.P_ref, self.Q_ref = p["P_MW"] * 1e6, p["Q_MVar"] * 1e6
        self.P_ref0, self.Q_ref0 = self.P_ref, self.Q_ref
        self.S_va = (p["S_MVA"] * 1e6) if p["S_MVA"] else max(1.5 * abs(s), 1e6)
        self.E0 = abs(E0)
        self.th = self.w0 * t0 + float(np.angle(E0))
        self.mp = p["mp_pu"] * self.w0 / self.S_va
        self.nq = p["nq_pu"] * self.E0 / self.S_va
        v_pk = SQ23 * abs(zv)
        self.Ir = self.S_va / (1.5 * max(v_pk, 1.0))
        self.Imax = p["Imax_pu"] * self.Ir
        self.Rv = p["Rv_pu"] * v_pk / self.Imax
        self.E = self.E0
        self.t = t0
        self.last = {}
        z0 = self.z_out(0.0)
        self.th += self.w0 * self.Ts
        return z0

    def set_pq(self, P_MW=None, Q_MVar=None):
        if P_MW is not None:
            self.P_ref = self.P_ref0 + (P_MW - self.p["P_MW"]) * 1e6
        if Q_MVar is not None:
            self.Q_ref = self.Q_ref0 + (Q_MVar - self.p["Q_MVar"]) * 1e6

    def z_out(self, limit_drop, th=None):
        return SQ32 * self.E * np.exp(1j * (self.th if th is None else th)) - limit_drop

    def update(self, t, i_mod, v_mod):
        p, Ts = self.p, self.Ts
        zv, zi = zmod(v_mod), zmod(i_mod)
        s = zv * np.conj(zi)
        tau = p["tau_pq_ms"] * 1e-3
        self.Pf += Ts * (s.real - self.Pf) / tau
        self.Qf += Ts * (s.imag - self.Qf) / tau
        p_ref = battery_p_ref(self, s.real, Ts)
        if getattr(self, "blocked", False):         # behind an open switch: hold frequency and voltage
            w, self.E = self.w0, self.E0
        else:
            w = self.w0 + self.mp * (p_ref - self.Pf)
            self.E = self.E0 + self.nq * (self.Q_ref - self.Qf)
        th_now = self.th
        self.th = (self.th + Ts * w + math.pi) % (2 * math.pi) - math.pi
        ipk = SQ23 * abs(zi)
        drop = 0.0
        if ipk > self.Imax:
            drop = SQ32 * self.Rv * (ipk - self.Imax) * (zi / abs(zi)) * SQ23 * 1.0
        self.t = t + Ts
        self.last = {"P": self.Pf, "Q": self.Qf, "w": w, "E": self.E, "i_pk": ipk, "limited": float(ipk > self.Imax)}
        if hasattr(self, "soc"):
            self.last["soc_pct"] = self.soc
        return self.z_out(drop, th_now)

    def log(self):
        return dict(self.last)


# ============================================================================
# Converter controller registry. A new converter control is a class with the methods init, update, set_pq and log
# (see GFMInverter). It is registered with a name and a family. The family "gfl" marks a current controlled converter
# (Norton type treatment in the network), the family "gfm" a voltage source behind the converter impedance.
# ============================================================================
IBR_REGISTRY = {"gfl": (GFLInverter, "gfl"), "gfm": (GFMInverter, "gfm")}


def register_ibr_controller(name: str, cls, family: str):
    if family not in ("gfl", "gfm"):
        raise ValueError("family must be 'gfl' or 'gfm'")
    for m in ("init", "update", "set_pq", "log"):
        if not callable(getattr(cls, m, None)):
            raise ValueError(f"controller class lacks method {m}")
    IBR_REGISTRY[name] = (cls, family)


def ibr_family(mode: str) -> str:
    if mode not in IBR_REGISTRY:
        raise ValueError(f"unknown converter mode '{mode}'. Registered: {sorted(IBR_REGISTRY)}")
    return IBR_REGISTRY[mode][1]


# ============================================================================
# Transformer core: Jiles Atherton hysteresis with a current driven incremental inductance
# ============================================================================
DEFAULT_HYST = {"use": False, "Ms_Apm": 1.6e6, "a_Apm": 60.0, "k_Apm": 40.0, "c": 0.2, "alpha": 1e-4,
                "B_rated_T": 1.5, "bin_ratio": 1.6, "update_us": 20.0, "residual_B_T": [0.0, 0.0, 0.0],
                "min_L_ratio": 1e-4, "Lair_over_Lm": None}


def merged_hyst(spec):
    out = dict(DEFAULT_HYST)
    out.update(spec or {})
    return out


class CoreHysteresis:
    """Three independent single phase cores (a bank). The magnetizing current of each phase drives the JA model.
    The incremental inductance L = Kg mu0 (1 + dM/dH) replaces the linear magnetizing inductance.
    Scaling. The secant inductance at the rated flux density equals the configured linear inductance Lm1.
    The prefault state is computed with the linear inductance. Start up of the JA state is a quasi static
    sinusoidal cycle. A small start up transient follows."""

    def __init__(self, spec, Lm_lin, lam_pk, T, w0, zero_class):
        p = merged_hyst(spec)
        self.p, self.T, self.w0, self.zero_class = p, T, w0, zero_class
        self.ja = JilesAtherton(p["Ms_Apm"], p["a_Apm"], p["k_Apm"], p["c"], p["alpha"])
        Bpk = p["B_rated_T"]
        Hpk = float(self.ja.anhysteretic_H(Bpk)[0][0])
        self.Lm_lin = Lm_lin
        self.Kg = Lm_lin * Hpk / Bpk
        self.ch = Lm_lin * Hpk / lam_pk       # H = ch * i_m
        self.Hpk = Hpk
        self.n_bins = math.log(p["bin_ratio"])
        self.Lm_lin_zero = Lm_lin
        # Air flux factor. The incremental inductance is Kg mu0 (G + dM/dH). G = 1 is the pure core. The air core inductance
        # of a real winding is larger than that of the core cross section, so G is chosen from the ratio Lair / Lm.
        self.G = 1.0
        if p["Lair_over_Lm"]:
            self.G = max(1.0, float(p["Lair_over_Lm"]) * Bpk / (MU0 * Hpk))

    def init(self, im_phasor_abc):
        """im_phasor_abc: complex peak phasors of the three phase magnetizing currents (prefault). None means de-energised."""
        p = self.p
        M = np.zeros(3); H = np.zeros(3); d = np.ones(3)
        if im_phasor_abc is not None and np.max(np.abs(im_phasor_abc)) > 0.0:
            n = 400
            for cyc in range(3):
                for s in range(n):
                    ang = 2 * math.pi * (s + 1) / n
                    Hn = self.ch * np.real(im_phasor_abc * np.exp(1j * ang))
                    dH = Hn - H
                    for _ in range(4):
                        dd = np.where(dH >= 0, 1.0, -1.0)
                        M = M + self.ja.dMdH(H, M, dd) * dH / 4.0
                        H = H + dH / 4.0
                    d = np.where(dH >= 0, 1.0, -1.0)
        res = np.array(p["residual_B_T"], float)
        if np.any(res != 0.0):
            M = res / MU0
            H = np.zeros(3)
        self.H, self.M, self.d = H, M, d
        return self.inductance()

    def inductance(self):
        slope = self.ja.dMdH(self.H, self.M, self.d)
        L = self.Kg * MU0 * (self.G + slope)
        return np.maximum(L, self.p["min_L_ratio"] * self.Lm_lin)

    def update(self, im_mod):
        im_abc = self.T.T @ im_mod
        Hn = self.ch * im_abc
        dH = Hn - self.H
        if np.any(dH != 0):
            self.d = np.where(dH > 0, 1.0, np.where(dH < 0, -1.0, self.d))
        n = int(min(400, max(4, math.ceil(np.max(np.abs(dH)) / (0.25 * self.p["a_Apm"])))))
        Ms = self.p["Ms_Apm"]
        for _ in range(n):
            self.M = np.clip(self.M + self.ja.dMdH(self.H, self.M, self.d) * dH / n, -Ms, Ms)
            self.H = self.H + dH / n
        return self.inductance()

    def binned(self, L):
        b = np.round(np.log(L) / self.n_bins).astype(int)
        return tuple(int(x) for x in b)

    def lm_matrix(self, bins):
        L = np.exp(np.array(bins) * self.n_bins)
        full = self.T @ np.diag(L) @ self.T.T
        if self.zero_class == "through":
            return full
        out = np.zeros((3, 3))
        out[0, 0] = self.Lm_lin_zero
        out[1:, 1:] = full[1:, 1:]
        return out


# ============================================================================
# Time varying load admittance
# ============================================================================
def wave_value(w, t):
    """Value of a waveform at time t in seconds. Returns a complex admittance in S per phase.
    Types: constant, step_pulses, triangle_pulses. Y = offset + amp * p(t) with p in [0, 1]."""
    off = complex(*w["offset"])
    typ = w.get("type", "constant")
    if typ == "constant":
        return off
    amp = complex(*w["amp"])
    t0, per = w.get("t_start_ms", 0.0) * 1e-3, w["period_ms"] * 1e-3
    n_max = w.get("n_pulses", None)
    if t < t0:
        return off
    k = int((t - t0) // per)
    if n_max is not None and k >= n_max:
        return off
    ph = ((t - t0) % per) / per
    if typ == "step_pulses":
        pv = 1.0 if ph < w.get("duty", 0.5) else 0.0
    elif typ == "triangle_pulses":
        rise = w.get("rise_fraction", 0.5)
        pv = ph / rise if ph < rise else (1.0 - ph) / (1.0 - rise)
        lv = w.get("levels", 8)
        pv = round(pv * lv) / lv
    else:
        raise ValueError(f"unknown waveform type {typ}")
    return off + amp * pv


def wave_breakpoints(w, t_from, t_to):
    """Times in s, after t_from and not after t_to, at which the waveform value changes.
    Step pulses use exact edges. Triangle pulses are detected on a grid of period / (16 levels)."""
    typ = w.get("type", "constant")
    if typ == "constant":
        return []
    per = w["period_ms"] * 1e-3
    t0 = w.get("t_start_ms", 0.0) * 1e-3
    if typ == "step_pulses":
        pts = []
        k = max(0, int((t_from - t0) // per) - 1)
        n_max = w.get("n_pulses", None)
        while t0 + k * per <= t_to and (n_max is None or k < n_max):
            pts += [t0 + k * per, t0 + k * per + w.get("duty", 0.5) * per]
            k += 1
        return sorted(t for t in pts if t_from < t <= t_to)
    h = per / (16.0 * w.get("levels", 8))
    n = int(math.ceil((t_to - t_from) / h))
    pts, prev = [], wave_value(w, t_from)
    for j in range(1, n + 1):
        t = min(t_from + j * h, t_to)
        v = wave_value(w, t)
        if abs(v - prev) > 1e-15:
            pts.append(t)
            prev = v
    return pts
