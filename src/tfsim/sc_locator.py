#!/usr/bin/env python3
"""Two terminal synchronized phasor fault locator on the positive sequence, with and without a model of the series
capacitor. Used to show what a series capacitor with MOV does to a locator.

Variants
  ignore  : the capacitor is not in the model
  linear  : the capacitor is a lumped reactance -j Xc at its position (the MOV is assumed off)
  oracle  : the capacitor is a lumped impedance equal to the fundamental ratio Vc / I of the simulated MOV capacitor
            bank. This uses internal states that are not measurable. It is the bound for any method that
            models the bank by one equivalent impedance.
The fault position follows from equating the positive sequence fault voltage seen from the two terminals.
The search tries every position on a fine grid and then refines by golden section. The two terminal phasors are
taken from one cycle after a window start.
"""
import numpy as np
from scipy.optimize import minimize_scalar

A_ = np.exp(2j * np.pi / 3.0)
F1 = np.array([1.0, A_, A_ ** 2]) / 3.0


def dft(x, t, f, t0):
    n = int(round(1.0 / f / (t[1] - t[0])))
    k = np.searchsorted(t, t0)
    return 2.0 / n * np.sum(x[k:k + n] * np.exp(-2j * np.pi * f * t[k:k + n]))


def positive(ph):
    return F1 @ np.asarray(ph)


def _transfer(gam, zc, l):
    return np.array([[np.cosh(gam * l), -zc * np.sinh(gam * l)], [-np.sinh(gam * l) / zc, np.cosh(gam * l)]])


def fault_voltage(u0, x, gam, zc, length, x_sc=None, z_sc=0.0, from_right=False):
    """Positive sequence voltage at x for the state u0 = [V, I] at a terminal (current into the line).
    The series impedance at x_sc is passed if it lies between the terminal and x. In the direction of travel
    the capacitor drops V by z_sc I."""
    d = length - x if from_right else x
    ds = None if x_sc is None else (length - x_sc if from_right else x_sc)
    if ds is not None and d > ds:
        u = _transfer(gam, zc, ds) @ u0
        u = np.array([u[0] - z_sc * u[1], u[1]])
        return (_transfer(gam, zc, d - ds) @ u)[0]
    return (_transfer(gam, zc, d) @ u0)[0]


def locate(vl, il, vr, ir, gam, zc, length, x_sc=None, z_sc=0.0):
    """vl, il, vr, ir: positive sequence peak phasors, currents into the line at both terminals."""
    u_l, u_r = np.array([vl, il]), np.array([vr, ir])
    def cost(x):
        a = fault_voltage(u_l, x, gam, zc, length, x_sc, z_sc, False)
        b = fault_voltage(u_r, x, gam, zc, length, x_sc, z_sc, True)
        return abs(a - b) / abs(vl)
    xs = np.linspace(0.05, length - 0.05, 400)
    c = np.array([cost(x) for x in xs])
    i = int(np.argmin(c))
    lo, hi = xs[max(i - 1, 0)], xs[min(i + 1, len(xs) - 1)]
    r = minimize_scalar(cost, bounds=(lo, hi), method="bounded", options={"xatol": 1e-4})
    return float(r.x), float(r.fun)
