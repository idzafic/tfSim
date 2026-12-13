"""Line constants from the tower geometry and the frequency dependent series impedance.

Conductor internal impedance: tubular conductor (ACSR approximated by an aluminium tube around the steel core),
exact Bessel function solution (Schelkunoff). At low frequency it tends to the DC resistance, at high frequency
the skin effect raises R and lowers the internal inductance.

Earth return: complex depth of penetration p = sqrt(rho / (j w mu0)).
It is a closed form approximation of Carson's integral with errors of a few percent at most.

Shield wires are removed by Kron reduction. Bundles are replaced by their geometric mean radius.
Capacitance: potential coefficients with images in a perfectly conducting earth.

The per unit length impedance Z(jw) of each mode is fitted as
    Z(jw) = R0 + jw Linf + sum_k Rk jw / (jw + pk),
with fixed poles pk and non negative Rk, R0, Linf found by non negative least squares. Each term is a resistor Rk
in parallel with an inductor Lk = Rk / pk, so the fitted line is passive by construction and the time domain
model stays a linear state space system (one extra current state per pole, per mode and per segment).
"""
import math

import numpy as np
from scipy.optimize import nnls
from scipy.special import iv

MU0 = 4e-7 * math.pi
EPS0 = 8.854187817e-12


def tube_internal_impedance(w, r_out, r_in, rho):
    """Internal impedance per metre of a tubular conductor (Ohm/m), complex. r_in = 0 gives a solid conductor."""
    w = np.atleast_1d(np.asarray(w, float))
    out = np.empty(w.shape, complex)
    rdc = rho / (math.pi * (r_out ** 2 - r_in ** 2))
    for n, wi in enumerate(w):
        if wi <= 0:
            out[n] = rdc
            continue
        m = np.sqrt(1j * wi * MU0 / rho)
        x1, x0 = m * r_out, m * r_in
        if abs(x1) < 1e-3:
            out[n] = rdc + 1j * wi * MU0 / (8 * math.pi)
            continue
        if abs(x1) > 600:                          # far in the skin effect region: surface impedance of a plane
            out[n] = rho * m / (2 * math.pi * r_out)
            continue
        if r_in <= 0:
            out[n] = rho * m / (2 * math.pi * r_out) * iv(0, x1) / iv(1, x1)
            continue
        # scaled Bessel functions avoid overflow: ive(n, x) = iv(n, x) e^-x, kve(n, x) = kv(n, x) e^x
        from scipy.special import ive, kve
        e2 = np.exp(2 * (x0 - x1))
        num = ive(0, x1) * kve(1, x0) + kve(0, x1) * ive(1, x0) * e2
        den = ive(1, x1) * kve(1, x0) - kve(1, x1) * ive(1, x0) * e2
        out[n] = rho * m / (2 * math.pi * r_out) * num / den
    return out


class LineGeometry:
    """conductors: list of dicts {x, y, r_out, r_in, rho or R_dc, n_bundle, d_bundle, shield (bool)}; y is the
    average height above ground in m (tower height minus 2/3 of the sag). rho_earth in Ohm m."""

    def __init__(self, conductors, rho_earth=100.0):
        self.c = [dict(c) for c in conductors]
        self.rho_e = float(rho_earth)
        for c in self.c:
            if "rho" not in c:
                area = math.pi * (c["r_out"] ** 2 - c.get("r_in", 0.0) ** 2)
                c["rho"] = c["R_dc"] * area                     # R_dc in Ohm/m
            c.setdefault("r_in", 0.0)
            c.setdefault("n_bundle", 1)
            c.setdefault("d_bundle", 0.0)
            c.setdefault("shield", False)
        self.phase = [k for k, c in enumerate(self.c) if not c["shield"]]
        self.shield = [k for k, c in enumerate(self.c) if c["shield"]]
        if len(self.phase) != 3:
            raise ValueError("exactly three phase conductors (bundles) are needed")

    def _gmr_bundle(self, c, r):
        n, d = c["n_bundle"], c["d_bundle"]
        if n == 1:
            return r
        R = d / (2 * math.sin(math.pi / n))                      # radius of the bundle circle
        return (n * r * R ** (n - 1)) ** (1.0 / n)

    def z_matrix(self, w):
        """Phase series impedance matrix per metre at w (rad/s), shield wires Kron reduced."""
        n = len(self.c)
        Z = np.zeros((n, n), complex)
        p = np.sqrt(self.rho_e / (1j * w * MU0))
        for i, ci in enumerate(self.c):
            for j, cj in enumerate(self.c):
                if i == j:
                    zint = tube_internal_impedance(w, ci["r_out"], ci["r_in"], ci["rho"])[0] / ci["n_bundle"]
                    r_eq = self._gmr_bundle(ci, ci["r_out"])
                    Z[i, i] = zint + 1j * w * MU0 / (2 * math.pi) * np.log(2 * (ci["y"] + p) / r_eq)
                else:
                    d = math.hypot(ci["x"] - cj["x"], ci["y"] - cj["y"])
                    D = np.sqrt((ci["x"] - cj["x"]) ** 2 + (ci["y"] + cj["y"] + 2 * p) ** 2)
                    Z[i, j] = 1j * w * MU0 / (2 * math.pi) * np.log(D / d)
        return self._kron(Z)

    def p_matrix(self):
        n = len(self.c)
        P = np.zeros((n, n))
        for i, ci in enumerate(self.c):
            for j, cj in enumerate(self.c):
                if i == j:
                    req = self._gmr_bundle(ci, ci["r_out"]) if ci["n_bundle"] > 1 else ci["r_out"]
                    if ci["n_bundle"] > 1:                         # capacitive equivalent radius uses r, not GMR
                        nb, d = ci["n_bundle"], ci["d_bundle"]
                        R = d / (2 * math.sin(math.pi / nb))
                        req = (nb * ci["r_out"] * R ** (nb - 1)) ** (1.0 / nb)
                    P[i, i] = np.log(2 * ci["y"] / req)
                else:
                    d = math.hypot(ci["x"] - cj["x"], ci["y"] - cj["y"])
                    D = math.hypot(ci["x"] - cj["x"], ci["y"] + cj["y"])
                    P[i, j] = np.log(D / d)
        return self._kron(P / (2 * math.pi * EPS0))

    def c_matrix(self):
        return np.linalg.inv(self.p_matrix())

    def _kron(self, M):
        a, b = self.phase, self.shield
        if not b:
            return M[np.ix_(a, a)]
        return M[np.ix_(a, a)] - M[np.ix_(a, b)] @ np.linalg.solve(M[np.ix_(b, b)], M[np.ix_(b, a)])


def sequence_impedance(Zabc):
    """Zero and positive sequence values of a 3x3 matrix after ideal transposition (average self and mutual)."""
    s = np.mean(np.diag(Zabc))
    m = np.mean(Zabc[np.triu_indices(3, 1)])
    return s + 2 * m, s - m


def fit_series(freqs, z, n_poles=8, f_min=None, f_max=None, f_exact=None, z_exact=None):
    """Fit Z(jw) = R0 + jw Linf + sum Rk jw/(jw + pk) to samples z at freqs (Hz). Returns a dict.
    f_exact, z_exact: a point that is matched to rounding (the power frequency), so the prefault state of the
    frequency dependent line is the exact steady state."""
    freqs = np.asarray(freqs, float)
    if f_exact is not None:
        freqs = np.append(freqs, [f_exact] * 1)
        z = np.append(z, [z_exact])
    w = 2 * math.pi * freqs
    f_min = f_min or max(freqs.min(), 0.1)
    f_max = f_max or freqs.max()
    poles = 2 * math.pi * np.logspace(math.log10(f_min), math.log10(f_max), n_poles)
    cols = [np.ones_like(w, dtype=complex), 1j * w] + [1j * w / (1j * w + p) for p in poles]
    A = np.array(cols).T
    # relative weighting: every frequency counts by its relative error
    wt = 1.0 / np.abs(z)
    if f_exact is not None:
        wt[-1] *= 1e6
    Ar = np.vstack([(A * wt[:, None]).real, (A * wt[:, None]).imag])
    br = np.concatenate([(z * wt).real, (z * wt).imag])
    x, _ = nnls(Ar, br)
    fit = {"R0": x[0], "Linf": x[1], "Rk": x[2:], "pk": poles, "Lk": x[2:] / poles}
    zf = A @ x
    rel = np.abs(zf - z) / np.abs(z)
    fit["max_rel_err"] = float(np.max(rel[:-1] if f_exact is not None else rel))
    fit["exact_err"] = float(rel[-1]) if f_exact is not None else None
    return fit


def eval_fit(fit, w):
    w = np.atleast_1d(w)
    jw = 1j * w
    return fit["R0"] + jw * fit["Linf"] + sum(R * jw / (jw + p) for R, p in zip(fit["Rk"], fit["pk"]))


def example_220kv_tower():
    """Single circuit 220 kV horizontal tower: ACSR 490/65 (r = 15.3 mm, steel core r = 5.2 mm, R_dc = 0.059 Ohm/km),
    one conductor per phase, phase spacing 7 m, average height 15 m, two shield wires (steel, r = 5.5 mm,
    R_dc = 3.5 Ohm/km) at 22 m and +/- 4 m. Illustrative values of a common design, not a specific line."""
    ph = dict(r_out=0.0153, r_in=0.0052, R_dc=0.059e-3, y=15.0)
    sh = dict(r_out=0.0055, r_in=0.0, R_dc=3.5e-3, y=22.0, shield=True)
    return LineGeometry([dict(ph, x=-7.0), dict(ph, x=0.0), dict(ph, x=7.0), dict(sh, x=-4.0), dict(sh, x=4.0)], 100.0)


def fd_line_model(geom, f0=50.0, transposed=True, n_poles=8, f_min=1.0, f_max=1e5, G_per_km=0.0):
    """Frequency dependent line data for the solver, per km. Returns (cfg_part, info).
    cfg_part has phase_line (R, L, G, C at f0, exact), seq1, seq0 and fdline (modal R0, Linf, poles, Rk)."""
    from .simulator import clarke_matrix
    T = clarke_matrix()
    freqs = np.logspace(math.log10(f_min), math.log10(f_max), 100)

    def zph(f):
        Z = geom.z_matrix(2 * math.pi * f) * 1e3
        if transposed:
            z0, z1 = sequence_impedance(Z)
            Z = (z0 + 2 * z1) / 3 * np.eye(3) + (z0 - z1) / 3 * (np.ones((3, 3)) - np.eye(3))
        return Z

    Zm = np.array([T @ zph(f) @ T.T for f in freqs])
    Zm0 = T @ zph(f0) @ T.T
    w0 = 2 * math.pi * f0
    fits = [fit_series(freqs, Zm[:, m, m], n_poles, f_min, f_max, f0, Zm0[m, m]) for m in range(3)]
    pk = fits[0]["pk"]
    R0 = np.real(Zm0).copy()                       # off diagonal coupling (untransposed) kept constant
    Linf = np.imag(Zm0) / w0
    for m in range(3):
        R0[m, m], Linf[m, m] = fits[m]["R0"], fits[m]["Linf"]
    Rk = [np.array([fits[m]["Rk"][q] for m in range(3)]) for q in range(len(pk))]
    Zfit0 = R0 + 1j * w0 * Linf + sum(np.diag(r) * (1j * w0 / (1j * w0 + p)) for r, p in zip(Rk, pk))
    Reff, Leff = T.T @ Zfit0.real @ T, T.T @ (Zfit0.imag / w0) @ T
    C = geom.c_matrix() * 1e3
    if transposed:
        c0, c1 = sequence_impedance(C)
        C = (c0 + 2 * c1) / 3 * np.eye(3) + (c0 - c1) / 3 * (np.ones((3, 3)) - np.eye(3))
    C = 0.5 * (C + C.T).real
    G = G_per_km * np.eye(3)
    phase = {"R": 0.5 * (Reff + Reff.T), "L": 0.5 * (Leff + Leff.T), "G": G, "C": C}
    s1, s0 = {}, {}
    for k, M in phase.items():
        a, b = sequence_impedance(M)
        s0[k], s1[k] = float(np.real(a)), float(np.real(b))
    keep = [q for q in range(len(pk)) if np.any(Rk[q] > 0)]
    fd = {"pk": [float(pk[q]) for q in keep], "Rk": [Rk[q] for q in keep], "R0": R0, "Linf": Linf}
    info = {"fit_err": [f["max_rel_err"] for f in fits], "exact_err": [f["exact_err"] for f in fits], "n_poles": len(keep)}
    return {"phase_line": phase, "seq1": s1, "seq0": s0, "fdline": fd}, info
