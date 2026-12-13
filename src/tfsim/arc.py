"""Fault branch dynamics: arc models and ignition / extinction hysteresis.

Both fault branches (the resistor behind S4 and the arc behind S5) have a conduction state on top of the switch
state. A branch conducts only when its switch is closed and the branch is ignited. The hysteresis is the gap
between the two thresholds:

  ignition    the branch starts to conduct when the voltage across it exceeds ignite_kV (peak, instantaneous).
              ignite_kV = 0 means it conducts as soon as the switch closes.
  extinction  a conducting branch stops at a current zero when the current stayed below extinguish_A over
              the half cycle before the zero (window_ms, 10 ms by default). extinguish_A = 0 means it never stops by itself.
              An arc also stops when its conductance falls below g_min_S.
  re-ignition after extinction the branch strikes again when the voltage exceeds reignite_kV +
              recovery_kV_per_ms * (time since extinction), the dielectric recovery of the gap.

Arc models (conductance g in S, branch resistance Ra + 1/g):

  mayr      dg/dt = (i^2 / P0 - g) / tau                      Mayr model
  cassie    d(g^2)/dt = 2 / tau * ((i / U0)^2 - g^2)          Cassie model
  schwarz   dg/dt = (i^2 / P - g) / tau, tau = tau0 g^alpha, P = P0 g^beta      Schwarz model
  kizilcay  dg/dt = (G - g) / tau, G = |i| / ((u0 + r0 |i|) l), tau = tau0 (l / l0)^alpha,
            l(t) = l0 + v_el (t - t_ign)                     Kizilcay model, long arcs in air

Over one step the current is held at its value at the start of the step and the equations are solved exactly,
which is stable for any step. The network uses a binned conductance (bin_ratio, 5 % by default), so the system
matrix is factorized only when the arc moves to another bin.
"""
import math
from collections import deque

ARC_DEFAULTS = {
    "mayr": {"tau_s": 5e-4, "P0_W": 1.0e6},
    "cassie": {"tau_s": 5e-4, "U0_V": 3000.0},
    "schwarz": {"tau_s": 5e-4, "alpha": 0.0, "P0_W": 1.0e6, "beta": 0.0},
    "kizilcay": {"tau_s": 1e-4, "u0_V_per_m": 900.0, "r0_ohm_per_m": 0.04, "l0_m": 2.0, "alpha": 0.0, "v_el_m_per_s": 0.0},
}
HYST_DEFAULTS = {"ignite_kV": 0.0, "extinguish_A": 0.0, "reignite_kV": None, "recovery_kV_per_ms": 0.0, "window_ms": 10.0}


class ArcModel:
    def __init__(self, model="mayr", g0_S=20.0, g_min_S=1e-6, Ra_ohm=0.0, **p):
        model = model.lower()
        if model not in ARC_DEFAULTS:
            raise ValueError(f"arc model must be one of {', '.join(ARC_DEFAULTS)}")
        self.model = model
        self.p = dict(ARC_DEFAULTS[model])
        for k, v in p.items():
            if k in self.p and v is not None:
                self.p[k] = float(v)
        self.g0, self.g_min, self.Ra = float(g0_S), float(g_min_S), float(Ra_ohm)
        self.g, self.t_ign = self.g0, 0.0

    def ignite(self, t):
        self.g, self.t_ign = self.g0, t

    def resistance(self):
        return self.Ra + 1.0 / self.g

    def step(self, i, t, dt):
        """Advance the conductance over one step with the branch current i (A) held. Returns g."""
        p, g, ia = self.p, self.g, abs(i)
        if self.model == "mayr":
            G, tau = i * i / p["P0_W"], p["tau_s"]
        elif self.model == "schwarz":
            tau = p["tau_s"] * g ** p["alpha"]
            G = i * i / (p["P0_W"] * g ** p["beta"])
        elif self.model == "cassie":
            G2 = (ia / p["U0_V"]) ** 2
            g2 = G2 + (g * g - G2) * math.exp(-2.0 * dt / p["tau_s"])
            self.g = max(math.sqrt(max(g2, 0.0)), 1e-12)
            return self.g
        else:
            l = p["l0_m"] + p["v_el_m_per_s"] * max(t - self.t_ign, 0.0)
            G = ia / ((p["u0_V_per_m"] + p["r0_ohm_per_m"] * ia) * l)
            tau = p["tau_s"] * (l / p["l0_m"]) ** p["alpha"]
        self.g = max(G + (g - G) * math.exp(-dt / tau), 1e-12)
        return self.g

    def length_m(self, t):
        if self.model != "kizilcay":
            return None
        return self.p["l0_m"] + self.p["v_el_m_per_s"] * max(t - self.t_ign, 0.0)


class BranchHysteresis:
    """Conduction state of one fault branch. update() returns True when the state changed."""

    def __init__(self, ignite_kV=0.0, extinguish_A=0.0, reignite_kV=None, recovery_kV_per_ms=0.0, window_ms=10.0):
        self.v_ign = 1e3 * float(ignite_kV or 0.0)
        self.i_ext = float(extinguish_A or 0.0)
        self.v_re = 1e3 * float(ignite_kV if reignite_kV is None else reignite_kV)
        self.rec = 1e6 * float(recovery_kV_per_ms or 0.0)                       # V/s
        self.conducting = False
        self.t_ext = None
        self.window = 1e-3 * float(window_ms)
        self.i_last = 0.0
        self.hist = deque()                                                        # (t, |i|) over the window
        self.t_on = None
        self.log = []                                                              # (t, "ignite" | "extinguish")

    def threshold(self, t):
        if self.t_ext is None:
            return self.v_ign
        return self.v_re + self.rec * (t - self.t_ext)

    def on_switch(self, closed, t, v_abs):
        """The branch switch changed. Returns the new conduction state."""
        self.t_ext = None
        self.conducting = bool(closed) and v_abs >= self.v_ign
        self._start(t) if self.conducting else None
        return self.conducting

    def _start(self, t):
        self.i_last, self.t_on = 0.0, t
        self.hist.clear()
        self.log.append((t, "ignite"))

    def _peak(self, t, ia):
        self.hist.append((t, ia))
        while self.hist and self.hist[0][0] < t - self.window:
            self.hist.popleft()
        return max(x for _, x in self.hist)

    def update(self, t, v_abs, i, extra_off=False):
        if self.conducting:
            peak = self._peak(t, abs(i))
            zero = self.i_last != 0.0 and (i == 0.0 or (i > 0) != (self.i_last > 0))
            self.i_last = i
            full = t - self.t_on >= self.window                    # a whole window of current is known
            if extra_off or (zero and full and peak < self.i_ext):
                self.conducting, self.t_ext = False, t
                self.log.append((t, "extinguish"))
                return True
            return False
        if v_abs >= self.threshold(t) and (self.t_ext is not None or self.v_ign > 0.0):
            self.conducting = True
            self._start(t)
            return True
        return False


def hysteresis_from(spec):
    h = spec.get("hysteresis") or {}
    return BranchHysteresis(**{k: h.get(k, v) for k, v in HYST_DEFAULTS.items()})


def arc_from(spec):
    a = dict(spec)
    model = a.get("model", "mayr")
    keys = set(ARC_DEFAULTS.get(model.lower(), {}))
    p = {k: a[k] for k in keys if k in a}
    if model.lower() in ("mayr", "schwarz") and "theta_s" in a and "tau_s" not in a:     # version 1 name
        p["tau_s"] = a["theta_s"]
    return ArcModel(model, a.get("g0", a.get("g0_S", 20.0)), a.get("g_min_S", 1e-6), a.get("Ra", a.get("Ra_ohm", 0.0)), **p)
