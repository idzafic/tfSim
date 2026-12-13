#!/usr/bin/env python3
"""EMT-type reference model: constant parameter Bergeron line with lumped resistance (Dommel).

This is NOT the output of EMTP, ATP or Simulink. It is a Python re-implementation of the
algorithm that these programs document for their constant parameter distributed lines:

  * modal decomposition with a real, frequency independent transformation of L' and C',
  * lossless travelling wave lines with one time step history terms,
  * resistance lumped as R/4, R/2, R/4 along each line,
  * trapezoidal rule for lumped R-L sources,
  * delays that are not multiples of the time step are handled by linear interpolation,
  * a delay shorter than one step is clamped to one step.

The model supports full unsymmetrical 3x3 phase matrices. The fault is a shunt conductance
matrix at the node between two line sections.
"""

import math

import numpy as np

from . import simulator as fsim


def modal_data(Lp: np.ndarray, Cp: np.ndarray) -> dict:
    """Real modal transformation of a lossless multiconductor line (per km data)."""
    from scipy.linalg import eigh
    lam, Tv = eigh(Cp, np.linalg.inv(Lp))          # Tv^T L'^-1 Tv = I, Tv^T C' Tv = diag(lam)
    Ti = np.linalg.inv(Tv).T                        # i = Ti im, Ti = L'^-1 Tv
    zc = 1.0 / np.sqrt(lam)                         # modal surge impedance (L_m = I)
    tau_per_km = np.sqrt(lam)                       # modal delay per km
    return {"Tv": Tv, "Ti": Ti, "zc": zc, "tau_km": tau_per_km,
            "Yc": Ti @ np.diag(1.0 / zc) @ Ti.T, "Zc": Tv @ np.diag(zc) @ Tv.T}


class EMTLineModel:
    """Two line sections (source side and far side of the fault) between two R-L sources."""

    def __init__(self, cfg: dict, x_fault_km: float, fault_type: str, r_fault: float, dt: float,
                 e_left: np.ndarray, e_right: np.ndarray, t0: float):
        self.cfg, self.dt, self.t0, self.w = cfg, dt, t0, cfg["omega"]
        ph = fsim.phase_matrices(cfg)
        self.Rp, self.Lp, self.Cp = ph["R"], ph["L"], ph["C"]
        # G is ignored in the lossless travelling wave part (as in EMT programs). It is tiny here.
        self.md = modal_data(self.Lp, self.Cp)
        ell = cfg["length_km"]
        self.len = [x_fault_km, ell - x_fault_km]
        self.G = fsim.fault_conductance_abc(fault_type, r_fault)
        self.gl = {k: ph["left_gen"][k] for k in ("R", "L")}
        self.gr = {k: ph["right_gen"][k] for k in ("R", "L")}
        self.eL, self.eR = np.asarray(e_left, complex), np.asarray(e_right, complex)

        # delays in steps, clamped to one step
        self.n_clamped = 0
        self.tau = []
        for d in self.len:
            tau = 0.5 * d * self.md["tau_km"]
            if np.any(tau < dt):
                self.n_clamped += int(np.sum(tau < dt))
            self.tau.append(np.maximum(tau, dt))
        self.max_k = int(math.ceil(max(np.max(t) for t in self.tau) / dt)) + 2

        # resistances: [outer end, mid, outer end] per section
        self.Rs = [(self.Rp * d / 4.0, self.Rp * d / 2.0, self.Rp * d / 4.0) for d in self.len]
        Yc, Zc = self.md["Yc"], self.md["Zc"]
        I3 = np.eye(3)
        self.Yeq = [np.linalg.solve(I3 + Yc @ Rs[0], Yc) for Rs in self.Rs]       # outer end with R/4 (both ends of a section)
        self.Mmid = [np.linalg.inv(2 * I3 + Yc @ Rs[1]) for Rs in self.Rs]
        self.Minv_out = [np.linalg.inv(I3 + Yc @ Rs[0]) for Rs in self.Rs]
        # trapezoidal source companions
        h = dt
        self.src = {}
        for name, g in (("L", self.gl), ("R", self.gr)):
            Linv = np.linalg.inv(g["L"])
            Mg = I3 + 0.5 * h * Linv @ g["R"]
            Mgi = np.linalg.inv(Mg)
            self.src[name] = {"Linv": Linv, "Mgi": Mgi, "Yg": Mgi @ (0.5 * h * Linv), "Rg": g["R"]}
        self.Zc_nodal_inv = {}
        self._steady_state()

    # ------------------------------------------------------------------ steady state
    def _line_phi(self, d: float) -> np.ndarray:
        """Phase domain [V;I] transfer of a lossless line of length d at 50 Hz (I positive in +x)."""
        m = self.md
        th = self.w * m["tau_km"] * d
        c, s = np.cos(th), np.sin(th)
        P11 = m["Tv"] @ np.diag(c) @ m["Ti"].T
        P12 = -1j * m["Tv"] @ np.diag(m["zc"] * s) @ m["Tv"].T
        P21 = -1j * m["Ti"] @ np.diag(s / m["zc"]) @ m["Ti"].T
        P22 = m["Ti"] @ np.diag(c) @ m["Tv"].T
        return np.block([[P11, P12], [P21, P22]])

    @staticmethod
    def _series(R: np.ndarray) -> np.ndarray:
        I3, Z3 = np.eye(3), np.zeros((3, 3))
        return np.block([[I3, -R], [Z3, I3]])

    def _steady_state(self) -> None:
        """The model's own 50 Hz steady state. Returns end phasors for all 8 line ends."""
        w = self.w
        elems = []        # (kind, matrix), kind marks where an end phasor is stored
        marks = []
        for s, d in enumerate(self.len):
            Ro, Rm, _ = self.Rs[s]
            elems += [("R", self._series(Ro)), ("end", (s, 0, "a")),
                      ("L", self._line_phi(0.5 * d)), ("end", (s, 0, "b")),
                      ("R", self._series(Rm)), ("end", (s, 1, "a")),
                      ("L", self._line_phi(0.5 * d)), ("end", (s, 1, "b")),
                      ("R", self._series(Ro))]
        ZgL = self.gl["R"] + 1j * w * self.gl["L"]
        ZgR = self.gr["R"] + 1j * w * self.gr["L"]
        # total transfer from left bus to right bus
        tot = np.eye(6, dtype=complex)
        for kind, m in elems:
            if kind != "end":
                tot = m @ tot
        P11, P12, P21, P22 = tot[:3, :3], tot[:3, 3:], tot[3:, :3], tot[3:, 3:]
        Kr = P11 - ZgR @ P21
        A = (P12 - ZgR @ P22) - Kr @ ZgL
        I0 = np.linalg.solve(A, self.eR - Kr @ self.eL)
        V0 = self.eL - ZgL @ I0
        u = np.concatenate([V0, I0])
        self.ph_end = {}
        self.ph_VL, self.ph_IL = V0, I0
        for kind, m in elems:
            if kind == "end":
                # phasor at the end of the lossless line (u already includes the series R in front)
                self.ph_end[m] = u.copy()
            else:
                u = m @ u
        self.ph_VR, self.ph_IR_out = u[:3], u[3:]
        self.ph_term = {"VL": V0, "IL": I0, "VR": self.ph_VR, "IR": -self.ph_IR_out}

    # ------------------------------------------------------------------ time stepping
    def run(self, n_steps: int) -> np.ndarray:
        """Run n_steps steps after inception. Returns (12, n_steps) terminal signals
        [VL abc, IL abc, VR abc, IR abc] at t0 + n dt, n = 0..n_steps-1 (n = 0 is prefault)."""
        dt, w = self.dt, self.w
        md = self.md
        nb = self.max_k + 2                      # history offset
        N = nb + n_steps
        # stores: per section s, line l (0,1), end e (0 = a, 1 = b): modal v and i
        V = {(s, l, e): np.zeros((N, 3)) for s in (0, 1) for l in (0, 1) for e in ("a", "b")}
        Ic = {key: np.zeros((N, 3)) for key in V}
        tt = self.t0 + (np.arange(N) - nb) * dt
        rot = np.exp(1j * w * tt)
        for key, u in self.ph_end.items():
            v_ph = np.real(np.outer(rot, u[:3]))
            i_ph = np.real(np.outer(rot, u[3:])) * (1.0 if key[2] == 'a' else -1.0)   # current into the line
            V[key][:] = v_ph @ md["Ti"]               # vm = Ti^T v  ->  row form v_ph @ Ti
            Ic[key][:] = i_ph @ md["Tv"]              # im = Tv^T i
        # ends 'b' of the second half line of each section are the outer ends, stored too.
        # (They were defined in the steady state list as (s, 1, 'b'). Outer end 'a' of line 0
        #  is (s, 0, 'a').)  All eight ends are in ph_end.

        out = np.zeros((12, n_steps))
        # initial source state
        iL_g = np.real(self.ph_IL * np.exp(1j * w * self.t0))
        iR_g = np.real(-self.ph_IR_out * np.exp(1j * w * self.t0))
        vL_old = np.real(self.ph_VL * np.exp(1j * w * self.t0))
        vR_old = np.real(self.ph_VR * np.exp(1j * w * self.t0))
        eL_old = np.real(self.eL * np.exp(1j * w * self.t0))
        eR_old = np.real(self.eR * np.exp(1j * w * self.t0))
        out[:, 0] = np.concatenate([vL_old, iL_g, vR_old, iR_g])
        I3 = np.eye(3)
        Yc, Zc, Tv, Ti = md["Yc"], md["Zc"], md["Tv"], md["Ti"]
        sL, sR = self.src["L"], self.src["R"]
        for n in range(1, n_steps):
            nn = nb + n
            t = self.t0 + n * dt
            eL = np.real(self.eL * np.exp(1j * w * t))
            eR = np.real(self.eR * np.exp(1j * w * t))
            # history currents of the eight line ends (phase domain), Ih = Ti ( v_m,other/zc + i_m,other )
            Ih = {}
            for s in (0, 1):
                for l in (0, 1):
                    for e, o in (("a", "b"), ("b", "a")):
                        vm = self._fetch_at(V[(s, l, o)], nn, self.tau[s])
                        im = self._fetch_at(Ic[(s, l, o)], nn, self.tau[s])
                        Ih[(s, l, e)] = Ti @ (vm / md["zc"] + im)
            # mid junction of each section: lines (s,0,'b') and (s,1,'a')
            i_mid, v_p, v_q = {}, {}, {}
            for s in (0, 1):
                Hp, Hq = Ih[(s, 0, "b")], Ih[(s, 1, "a")]
                ip = self.Mmid[s] @ (Hq - Hp)
                i_mid[s] = ip
                v_p[s] = Zc @ (ip + Hp)
                v_q[s] = Zc @ (-ip + Hq)
            # outer ends: (s,0,'a') near the section start and (s,1,'b') near the section end
            Heq = {}
            for s in (0, 1):
                Heq[(s, 0, "a")] = self.Minv_out[s] @ Ih[(s, 0, "a")]
                Heq[(s, 1, "b")] = self.Minv_out[s] @ Ih[(s, 1, "b")]
            # sources, Norton form  i_g = Hg - Yg v
            Hg_L = sL["Mgi"] @ (iL_g + 0.5 * dt * sL["Linv"] @ (eL_old - vL_old - sL["Rg"] @ iL_g + eL))
            Hg_R = sR["Mgi"] @ (iR_g + 0.5 * dt * sR["Linv"] @ (eR_old - vR_old - sR["Rg"] @ iR_g + eR))
            # nodal equations
            vL = np.linalg.solve(sL["Yg"] + self.Yeq[0], Hg_L + Heq[(0, 0, "a")])
            vF = np.linalg.solve(self.Yeq[0] + self.Yeq[1] + self.G, Heq[(0, 1, "b")] + Heq[(1, 0, "a")])
            vR = np.linalg.solve(sR["Yg"] + self.Yeq[1], Hg_R + Heq[(1, 1, "b")])
            # line end currents and voltages
            node_of = {(0, 0, "a"): vL, (0, 1, "b"): vF, (1, 0, "a"): vF, (1, 1, "b"): vR}
            ends = {}
            for key, vn in node_of.items():
                s = key[0]
                i_e = self.Yeq[s] @ vn - Heq[key]
                v_e = vn - self.Rs[s][0] @ i_e
                ends[key] = (v_e, i_e)
            for s in (0, 1):
                ends[(s, 0, "b")] = (v_p[s], i_mid[s])
                ends[(s, 1, "a")] = (v_q[s], -i_mid[s])
            for key, (v_e, i_e) in ends.items():
                V[key][nn] = Ti.T @ v_e
                Ic[key][nn] = Tv.T @ i_e
            iL_in = ends[(0, 0, "a")][1]
            iR_in = ends[(1, 1, "b")][1]
            out[:, n] = np.concatenate([vL, iL_in, vR, iR_in])
            # advance sources
            iL_g, iR_g = Hg_L - sL["Yg"] @ vL, Hg_R - sR["Yg"] @ vR
            vL_old, vR_old, eL_old, eR_old = vL, vR, eL, eR
        return out

    def _fetch_at(self, store, nn, tau_m):
        d = tau_m / self.dt
        k = np.floor(d).astype(int)
        f = d - k
        idx = nn - k
        rows = np.arange(3)
        return (1 - f) * store[idx, rows] + f * store[idx - 1, rows]
