"""Exact line reference by the numerical Laplace transform.

The faulted network is solved exactly in the Laplace domain and brought to the time domain with the numerical
inverse Laplace transform: a damped Fourier
series with a Hanning window. The line sections are exact (hyperbolic functions of the per km constants, modal
decomposition of the transposed line); there is no spatial grid and no time step.

Superposition: the sources are shorted and the fault branch Rf in series with -v_pre(t) closes at t = 0, where v_pre
is the prefault voltage of the faulted phase. The terminal and fault quantities of this network are the fault
components. tfsim gives the same components as the difference of a faulted and an unfaulted run (fault at 20 ms).

Case: verification/case_line_220kV.xml, two 220 kV Thevenin sources (switch node 1 nF, R_on 10 mOhm), 200 km line,
A-G fault through 4 Ohm at 38 km.

usage: python verification/nilt_line.py [--dx-km 0.5 0.25 0.125] [--dt-us 2.5] [--window-ms 40] [--fc 3500]
"""
import argparse
import json
import os
import sys
import time

import numpy as np
from scipy.signal import butter, sosfiltfilt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api, network as N, simulator as fsim  # noqa: E402


def nilt(F, T, n):
    """f(t_k), t_k = k T / n, k = 0..n-1, from F(s) evaluated on a vector of s. Damping sigma = ln(n^2) / T."""
    dw = 2 * np.pi / T
    sigma = np.log(n ** 2) / T
    k = np.arange(n)
    w = (k + 0.5) * dw
    s = sigma + 1j * w
    win = 0.5 * (1.0 + np.cos(np.pi * k / n))                      # Hanning window, half
    Fs = F(s) * win                                                 # shape (..., n)
    t = np.arange(n) * T / n
    # sum_k Fs_k exp(j w_k t) = exp(j dw t / 2) * n * ifft(Fs)
    S = n * np.fft.ifft(Fs, axis=-1) * np.exp(0.5j * dw * t)
    return t, np.exp(sigma * t) / np.pi * np.real(S) * dw


def network(cfg, scen, pf, fault_node):
    s1, s0 = cfg["seq1"], cfg["seq0"]
    L = cfg["length_km"]
    xf = scen["fault"]["location_km"]
    f = next(x for x in scen["sides"]["left"]["feeders"] if x["kind"] == "generator")
    e = f["end"]
    R0s = e["R1"] if e["R0"] is None else e["R0"]
    L0s = e["L1"] if e["L0"] is None else e["L0"]
    src = {0: (R0s, L0s), 1: (e["R1"], e["L1"])}
    T = fsim.clarke_matrix()
    vpre = pf["V_nodes"][:, fault_node][0]
    rf = scen["fault"]["resistor"]["R"]
    w0 = cfg["omega"]

    def modal(s, m):
        d = s0 if m == 0 else s1
        z = d["R"] + s * d["L"]
        y = d["G"] + s * d["C"]
        return np.sqrt(z / y), np.sqrt(z * y)

    def y_term(s, m):
        R, Lx = src[0 if m == 0 else 1]
        return 1.0 / (N.R_ON + 1.0 / (1.0 / (R + s * Lx) + s * N.C_STRAY))

    def F(s):
        """Fault component at the terminals: rows VL(3), IL(3), VR(3), IR(3), IF(1)."""
        out = np.zeros((13, len(s)), complex)
        ZFm, parts = [], []
        for m in range(3):
            zc, g = modal(s, m)
            yt = y_term(s, m)
            sec = []
            for l in (xf, L - xf):
                th = np.tanh(g * l)
                yin = (yt * zc + th) / (1 + yt * zc * th) / zc
                sec.append((yin, np.cosh(g * l) + zc * yt * np.sinh(g * l), yt))
            ZFm.append(1.0 / (sec[0][0] + sec[1][0]))
            parts.append(sec)
        Zaa = sum(T[m, 0] ** 2 * ZFm[m] for m in range(3))
        phi = np.angle(vpre) + w0 * 0.020
        Vp = abs(vpre) * (s * np.cos(phi) - w0 * np.sin(phi)) / (s ** 2 + w0 ** 2)
        If = Vp / (rf + Zaa)
        VFm = [-ZFm[m] * T[m, 0] * If for m in range(3)]
        for side, r0 in ((0, 0), (1, 6)):
            Vm = [VFm[m] / parts[m][side][1] for m in range(3)]
            Im = [-parts[m][side][2] * Vm[m] for m in range(3)]
            for j in range(3):
                out[r0 + j] = sum(T[m, j] * Vm[m] for m in range(3))
                out[r0 + 3 + j] = sum(T[m, j] * Im[m] for m in range(3))
        out[12] = If
        return out
    return F


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "case_line_220kV.xml"))
    ap.add_argument("--dx-km", type=float, nargs="+", default=[0.5, 0.25, 0.125])
    ap.add_argument("--dt-us", type=float, default=2.5)
    ap.add_argument("--solver", default="gl4")
    ap.add_argument("--window-ms", type=float, default=40.0)
    ap.add_argument("--fc", type=float, default=3500.0)
    ap.add_argument("--n", type=int, default=2 ** 16)
    ap.add_argument("--out", default=os.path.join(HERE, "out", "nilt"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    sim = api.Simulator(a.config)
    win = a.window_ms * 1e-3
    rows, save = [], {}
    for dx in a.dx_km:
        t0 = time.time()
        res = sim.run(trips="S7 20", duration_ms=20 + a.window_ms, dt_us=a.dt_us, solver=a.solver, dx_km=dx, verbose=False)
        base = sim.run(trips="", duration_ms=20 + a.window_ms, dt_us=a.dt_us, solver=a.solver, dx_km=dx, verbose=False)
        wall = time.time() - t0
        scen = sim.scenario(trips="S7 20", duration_ms=20 + a.window_ms)
        fn = N.ScenarioNetwork(sim.cfg, scen, dx).fault_node
        k0 = int(round(0.020 / (a.dt_us * 1e-6)))
        tt = res.t[k0:] - res.t[k0]
        tf = {"VL": (res.v_left - base.v_left)[:, k0:], "IL": (res.i_left - base.i_left)[:, k0:],
              "VR": (res.v_right - base.v_right)[:, k0:], "IR": (res.i_right - base.i_right)[:, k0:],
              "IF": res.fault_current[:1, k0:]}
        # reference on a fine grid over twice the window (the damping removes the wrap around), then onto tt
        F = network(sim.cfg, scen, res.power_flow, fn)
        tn, fn_t = nilt(F, 2 * win, a.n)
        ref = {"VL": fn_t[0:3], "IL": fn_t[3:6], "VR": fn_t[6:9], "IR": fn_t[9:12], "IF": fn_t[12:13]}
        ref = {k: np.vstack([np.interp(tt, tn, v[p]) for p in range(v.shape[0])]) for k, v in ref.items()}
        sos = butter(4, a.fc, fs=1.0 / (tt[1] - tt[0]), output="sos")
        sel = (tt > 1e-3) & (tt < win - 1e-3)
        row = {"dx_km": dx, "dt_us": a.dt_us, "solver": a.solver, "wall_tfsim_s": wall}
        for k in tf:
            pk = np.max(np.abs(ref[k]))
            x, r = tf[k], ref[k]
            xf_, rf_ = sosfiltfilt(sos, x, axis=1), sosfiltfilt(sos, r, axis=1)
            row[k] = {"rms": float(np.sqrt(np.mean((x[:, sel] - r[:, sel]) ** 2)) / pk),
                      "max": float(np.max(np.abs(x[:, sel] - r[:, sel])) / pk),
                      "rms_band": float(np.sqrt(np.mean((xf_[:, sel] - rf_[:, sel]) ** 2)) / pk),
                      "max_band": float(np.max(np.abs(xf_[:, sel] - rf_[:, sel])) / pk)}
        rows.append(row)
        print(f"dx {dx} km: " + "  ".join(f"{k} band rms {row[k]['rms_band']:.2e} max {row[k]['max_band']:.2e}" for k in tf))
        save[f"dx{dx}"] = tf
        save["ref"] = ref
        save[f"t{dx}"] = tt
    np.savez_compressed(os.path.join(a.out, "nilt_line.npz"),
                        **{f"{g}_{k}": v for g, d in save.items() if isinstance(d, dict) for k, v in d.items()},
                        **{g: v for g, v in save.items() if not isinstance(v, dict)})
    json.dump(rows, open(os.path.join(a.out, "nilt_line.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
