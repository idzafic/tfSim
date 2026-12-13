"""Example plugin: virtual synchronous machine (VSM) converter control, registered as mode "vsm".

PURPOSE: shows how a new converter control is added WITHOUT editing the core. The file registers a class with
machines.register_ibr_controller. It re uses the grid forming voltage source and the virtual resistance current
limiter of GFMInverter and replaces the power frequency droop by a swing equation

    2 H d(dw_pu)/dt = (P_ref - P_f) / S - D dw_pu,      w = w0 (1 + dw_pu).

H_s (seconds) and D (per unit) are read from the ibr settings. The defaults are illustrative placeholders, not
values of a real device. The model is not validated against measurements or any commercial implementation.
The frequency state is advanced with forward Euler, which is stable for Ts << 2 H / D.
"""
from .. import machines


class VSMInverter(machines.GFMInverter):
    def init(self, t0, E0, i_mod, v_mod):
        z0 = super().init(t0, E0, i_mod, v_mod)
        self.H = float(self.p.get("H_s", 3.0))
        self.D = float(self.p.get("D_pu", 20.0))
        self.dw_pu = 0.0
        self.mp = 0.0                         # the droop term of the parent is replaced by the swing equation
        return z0

    def update(self, t, i_mod, v_mod):
        z = super().update(t, i_mod, v_mod)   # filters, voltage amplitude, current limiter, advances the angle by w0 Ts
        Ts = self.Ts
        self.th += Ts * self.w0 * self.dw_pu
        self.dw_pu += Ts / (2.0 * self.H) * ((self.P_ref - self.Pf) / self.S_va - self.D * self.dw_pu)
        self.last["w"] = self.w0 * (1.0 + self.dw_pu)
        self.last["dw_pu"] = self.dw_pu
        return z


machines.register_ibr_controller("vsm", VSMInverter, "gfm")
