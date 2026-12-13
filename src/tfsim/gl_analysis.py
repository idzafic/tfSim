#!/usr/bin/env python3
"""Numerical checks of the Gauss-Legendre theory.

1. Energy: lossless periodic staggered grid, quadratic invariant, GL2/4/6 against backward Euler.
2. Phase error: travelling sine on the same grid against the predicted space-time error.
3. Stability function: |R(iy)| = 1 and R(-inf) = (-1)^s from the Pade form.
"""
import math
import numpy as np
import scipy.sparse as sp
from . import simulator as fsim

L, C = 1.0e-3, 1.0e-8          # per km, only the product and ratio matter
NU = 1.0 / math.sqrt(L * C)    # km/s


def periodic_grid(n, dx):
    """State [v (n nodes); i (n centres)], C dv/dt = -(i_j - i_{j-1})/dx, L di/dt = -(v_{j+1}-v_j)/dx."""
    I = sp.eye(n, format="csc")
    S = sp.diags([np.ones(n), -np.ones(n - 1), -1.0], [0, -1, n - 1], shape=(n, n), format="csc")  # (S i)_j = i_j - i_{j-1}
    D = (S / dx).tocsc()
    A = sp.bmat([[None, -D / C], [-(D.T) / L, None]], format="csc")  # note: D.T i gives i_j - i_{j+1}... sign handled below
    # build explicitly to avoid sign confusion
    Dm = sp.diags([-np.ones(n), np.ones(n - 1), 1.0], [0, 1, -(n - 1)], shape=(n, n), format="csc") / dx  # (Dm v)_j = v_{j+1}-v_j
    Dn = sp.diags([np.ones(n), -np.ones(n - 1), -1.0], [0, -1, n - 1], shape=(n, n), format="csc") / dx   # (Dn i)_j = i_j - i_{j-1}
    return sp.bmat([[None, -Dn / C], [-Dm / L, None]], format="csc")


def energy(y, n, dx):
    return 0.5 * dx * (C * np.sum(y[:n] ** 2) + L * np.sum(y[n:] ** 2))


def backward_euler_step(A, dt):
    I = sp.eye(A.shape[0], format="csc")
    lu = sp.linalg.splu((I - dt * A).tocsc())
    return lambda y: lu.solve(y)


def check_energy(courant=1.5, steps=2000, n=400, dx=0.5):
    import scipy.sparse.linalg  # noqa
    sp.linalg = scipy.sparse.linalg
    dt = courant * dx / NU
    A = periodic_grid(n, dx)
    x = np.arange(n) * dx
    y0 = np.concatenate([np.exp(-((x - 100) / 8.0) ** 2), np.exp(-((x + 0.25 * dx - 100) / 8.0) ** 2) / math.sqrt(L / C)])
    e0 = energy(y0, n, dx)
    res = {}
    for name in ("GL2", "GL4", "GL6", "BE"):
        y = y0.copy()
        if name == "BE":
            step = backward_euler_step(A, dt)
        else:
            gl = fsim.GaussLegendreTimeIntegrator(A, dt, int(name[2]))
            step = lambda yy, gl=gl: gl.step(yy, 0.0, lambda t: 0.0)
        for _ in range(steps):
            y = step(y)
        res[name] = energy(y, n, dx) / e0
    return res


def pade_R(s, z):
    """Diagonal Pade approximant of exp(z) of order (s, s)."""
    from math import factorial
    num = sum(factorial(2 * s - k) * factorial(s) / (factorial(2 * s) * factorial(k) * factorial(s - k)) * z ** k for k in range(s + 1))
    den = sum(factorial(2 * s - k) * factorial(s) / (factorial(2 * s) * factorial(k) * factorial(s - k)) * (-z) ** k for k in range(s + 1))
    return num / den


def check_stability_function():
    out = {}
    for s in (1, 2, 3):
        y = np.logspace(-2, 4, 50)
        out[s] = (float(np.max(np.abs(np.abs(pade_R(s, 1j * y)) - 1))), float(pade_R(s, -1e8).real))
    return out


def check_phase(order, bdx, courant, n=240, dx=0.5):
    """Relative phase velocity error of a travelling sine with wavenumber beta (beta dx = bdx)."""
    import scipy.sparse.linalg  # noqa
    beta = bdx / dx
    wl = 2 * math.pi / beta
    nper = max(1, int(round(n * dx / wl)))
    beta = 2 * math.pi * nper / (n * dx)             # fit whole wavelengths on the ring
    dt = courant * dx / NU
    A = periodic_grid(n, dx)
    x = np.arange(n) * dx
    xc = x + 0.5 * dx
    y = np.concatenate([np.sin(beta * x), np.sin(beta * xc) / math.sqrt(L / C)])
    gl = fsim.GaussLegendreTimeIntegrator(A, dt, order)
    steps = int(round(20 * 2 * math.pi / (beta * NU * dt)))
    for _ in range(steps):
        y = gl.step(y, 0.0, lambda t: 0.0)
    t = steps * dt
    # phase of the voltage mode by projection
    c1 = np.sum(y[:n] * np.cos(beta * x)) * 2 / n
    s1 = np.sum(y[:n] * np.sin(beta * x)) * 2 / n
    phase = math.atan2(-c1, s1)                       # wave sin(beta x - phi) has c1 = -sin(phi), s1 = cos(phi)
    expected = beta * NU * t
    lag = (phase - expected + math.pi) % (2 * math.pi) - math.pi    # small deviation from the exact phase
    nu_total = lag / expected                         # relative phase velocity error
    bd = beta * dx
    th = bd * courant
    cs = {2: 12.0, 4: 720.0, 6: 100800.0}[order]
    pred = -(bd ** 2) / 24.0 - th ** (2 * (order // 2)) / cs
    return nu_total, pred


if __name__ == "__main__":
    print("Stability function: max | |R(iy)| - 1 | and R(-inf) for s = 1, 2, 3")
    for s, (a, b) in check_stability_function().items():
        print(f"  s={s}: {a:.1e}, R(-1e8) = {b:+.3e}")
    print("Energy ratio E(T)/E(0) after 2000 steps, periodic lossless grid, dx = 0.5 km")
    for cr in (1.5, 10.0):
        r = check_energy(cr)
        print(f"  Courant {cr:4.1f}: " + ", ".join(f"{k} {v:.10f}" for k, v in r.items()))
    print("Relative phase velocity error, measured and predicted by -(b dx)^2/24 - (w dT)^(2s)/c_s")
    for order in (2, 4, 6):
        for bdx, cr in ((0.3, 1.5), (0.3, 6.0), (0.6, 3.0)):
            m, p = check_phase(order, bdx, cr)
            print(f"  GL{order}: beta dx = {bdx}, Courant {cr}: measured {m:+.3e}, predicted {p:+.3e}")
