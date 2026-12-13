#!/usr/bin/env python3
"""Independent checks of fault_simulator.py.

1. Newton-Raphson power flow against the closed form two source solution.
2. Faulted steady state of the PDE solution against a frequency domain solution that
   uses symmetrical components (Fortescue) and telegrapher cosh/sinh functions.
   The reference does not use the Clarke transform or the PDE code.
3. Temporal convergence order of the Gauss-Legendre integrators on the semi-discrete system.
"""

import argparse
import sys
import math
import time

import numpy as np

from . import simulator as fsim

A = np.exp(2j * np.pi / 3.0)
F = np.array([[1, 1, 1], [1, A ** 2, A], [1, A, A ** 2]], dtype=complex)  # abc = F @ 012


def closed_form_two_source(cfg, e_l, e_r):
    """Direct ABCD solution with both source phasors given (peak values)."""
    w = cfg["omega"]
    s1 = cfg["seq1"]
    z = s1["R"] + 1j * w * s1["L"]
    y = s1["G"] + 1j * w * s1["C"]
    g, zc = np.sqrt(z * y), np.sqrt(z / y)
    gl = g * cfg["length_km"]
    zgl = cfg["left_gen"]["R1"] + 1j * w * cfg["left_gen"]["L1"]
    zgr = cfg["right_gen"]["R1"] + 1j * w * cfg["right_gen"]["L1"]
    M = np.array([[1, zgl], [0, 1]]) @ np.array([[np.cosh(gl), zc * np.sinh(gl)], [np.sinh(gl) / zc, np.cosh(gl)]]) \
        @ np.array([[1, zgr], [0, 1]])
    i_r = (e_l - M[0, 0] * e_r) / M[0, 1]
    v_r = e_r + zgr * i_r
    # current into the line at x = 0
    i_end_out = i_r
    v_end = v_r
    # back to x = 0
    v0 = np.cosh(gl) * v_end + zc * np.sinh(gl) * i_end_out
    i0 = np.sinh(gl) / zc * v_end + np.cosh(gl) * i_end_out
    return v0, i0, v_end


def check_power_flow(cfg):
    print("=== 1. Newton-Raphson against closed form ===")
    pf = fsim.solve_prefault(cfg, np.linspace(0, cfg["length_km"], 11), verbose=False)
    v0, i0, v_end = closed_form_two_source(cfg, pf["E_L"][0], pf["E_R"][0])
    e1 = abs(v0 - pf["V_L"][0]) / abs(pf["V_L"][0])
    e2 = abs(i0 - pf["I_L"][0]) / abs(pf["I_L"][0])
    e3 = abs(v_end - pf["V_R"][0]) / abs(pf["V_R"][0])
    print(f"  NR iterations: {pf['nr']['iterations']}, mismatch history: " +
          ", ".join(f"{h:.1e}" for h in pf["nr"]["history"]))
    print(f"  relative difference V_left {e1:.2e}, I_left {e2:.2e}, V_right {e3:.2e}")
    return max(e1, e2, e3)


def freq_domain_fault_solution(cfg, x_f, fault_type, r_f):
    """Steady state phasors (peak) at both terminals for a fault at x_f, in sequence coordinates."""
    w = cfg["omega"]
    pf = fsim.solve_prefault(cfg, np.linspace(0, cfg["length_km"], 11), verbose=False)
    seqs = [cfg["seq0"], cfg["seq1"], cfg["seq1"]]
    out = {}
    for name in ("left", "right"):
        out[name] = {}
    Yn, IN = [], []
    store = []
    for k in range(3):
        s = seqs[k]
        z = s["R"] + 1j * w * s["L"]
        y = s["G"] + 1j * w * s["C"]
        g, zc = np.sqrt(z * y), np.sqrt(z / y)
        gl_, gr_ = cfg["left_gen"], cfg["right_gen"]
        zgl = (gl_["R0"] + 1j * w * gl_["L0"]) if k == 0 else (gl_["R1"] + 1j * w * gl_["L1"])
        zgr = (gr_["R0"] + 1j * w * gr_["L0"]) if k == 0 else (gr_["R1"] + 1j * w * gr_["L1"])
        el = pf["E_L"][0] if k == 1 else 0.0
        er = pf["E_R"][0] if k == 1 else 0.0
        d_l, d_r = x_f, cfg["length_km"] - x_f
        ch_l, sh_l = np.cosh(g * d_l), np.sinh(g * d_l)
        ch_r, sh_r = np.cosh(g * d_r), np.sinh(g * d_r)
        den_l = zgl * ch_l + zc * sh_l
        den_r = zgr * ch_r + zc * sh_r
        Y_l = (zgl * sh_l + zc * ch_l) / (zc * den_l)
        Y_r = (zgr * sh_r + zc * ch_r) / (zc * den_r)
        Yn.append(Y_l + Y_r)
        IN.append(el / den_l + er / den_r)
        store.append((ch_l, ch_r, den_l, den_r, zgl, zgr, el, er))
    Gabc = fsim.fault_conductance_abc(fault_type, r_f)
    Gseq = np.linalg.inv(F) @ Gabc @ F
    Vf = np.linalg.solve(np.diag(Yn) + Gseq, np.array(IN))
    term = np.zeros((4, 3), dtype=complex)  # VL, IL, VR, IR(into line) in sequence domain
    for k in range(3):
        ch_l, ch_r, den_l, den_r, zgl, zgr, el, er = store[k]
        i0 = (ch_l * el - Vf[k]) / den_l
        v0 = el - zgl * i0
        i_l = (ch_r * er - Vf[k]) / den_r
        v_l = er - zgr * i_l
        term[:, k] = [v0, i0, v_l, i_l]
    return (F @ term.T).T  # (4, 3) abc phasors


def phase_domain_fault_solution(cfg, x_f, fault_type, r_f):
    """Faulted steady state in phase coordinates with full matrices. No Clarke, no PDE, no sequences.
    Unknowns are the left terminal current I0 and the right terminal current J (in +x direction)."""
    w = cfg["omega"]
    pf = fsim.solve_prefault(cfg, np.linspace(0, cfg["length_km"], 11), verbose=False)
    ss = fsim.PhaseLineSteadyState(cfg)
    Zgl = fsim.source_impedance_phase(cfg["left_gen"], w)
    Zgr = fsim.source_impedance_phase(cfg["right_gen"], w)
    El, Er = pf["E_L"], pf["E_R"]
    P = ss.phi(x_f)
    Q = ss.phi(-(cfg["length_km"] - x_f)) if ss.S is None else P @ np.linalg.inv(ss.phi(cfg["length_km"]))
    G = fsim.fault_conductance_abc(fault_type, r_f)
    # left: Vf = P11 El + (P12 - P11 Zgl) I0, Ifl = P21 El + (P22 - P21 Zgl) I0
    Vf_l = (P[:3, :3] @ El, P[:3, 3:] - P[:3, :3] @ Zgl)
    If_l = (P[3:, :3] @ El, P[3:, 3:] - P[3:, :3] @ Zgl)
    # right: Vf = Q11 Er + (Q11 Zgr + Q12) J, Ifr = Q21 Er + (Q21 Zgr + Q22) J
    Vf_r = (Q[:3, :3] @ Er, Q[:3, :3] @ Zgr + Q[:3, 3:])
    If_r = (Q[3:, :3] @ Er, Q[3:, :3] @ Zgr + Q[3:, 3:])
    Z3 = np.zeros((3, 3))
    A = np.block([[Vf_l[1], -Vf_r[1]],
                  [If_l[1] - G @ Vf_l[1], -If_r[1]]])
    b = np.concatenate([Vf_r[0] - Vf_l[0], If_r[0] - If_l[0] + G @ Vf_l[0]])
    sol = np.linalg.solve(A, b)
    I0, J = sol[:3], sol[3:]
    V0 = El - Zgl @ I0
    VR = Er + Zgr @ J
    return np.array([V0, I0, VR, -J])


def dft_phasor(x, t, f, n_periods):
    """Peak phasor of x(t) = Re(P exp(j w t)) over the last n_periods whole periods."""
    fs = 1.0 / (t[1] - t[0])
    n = int(round(n_periods * fs / f))
    xs, ts = x[-n:], t[-n:]
    return 2.0 / n * np.sum(xs * np.exp(-2j * np.pi * f * ts))


def check_steady_state(cfg, args):
    print("=== 2. Faulted steady state against Fortescue frequency domain solution ===")
    import subprocess
    worst = 0.0
    for ft, xf, rf in (("A-G", 38.0, 4.0), ("AB", 62.5, 4.0), ("AB-G", 12.0, 4.0), ("ABC", 80.0, 4.0)):
        cmd = [sys.executable, "-m", "tfsim.simulator", "--xml", args.xml, "--fault-type", ft, "--fault-loc", str(xf),
               "--rf", str(rf), "--fs", "10000", "--dt-int-us", "20", "--total-ms", "700", "--out-dir",
               args.out, "--save-truth", "--format", "ascii"]
        t0 = time.time()
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(res.stderr)
            raise SystemExit(1)
        name = f"{args.out}/fault_{ft.replace('-', '')}_{xf:g}km_GL4_10000Hz_24bit_truth.npz"
        d = np.load(name)
        ref = phase_domain_fault_solution(cfg, xf, ft, rf) if cfg.get("phase_line") is not None else freq_domain_fault_solution(cfg, xf, ft, rf)
        if cfg.get("phase_line") is None:
            ref2 = phase_domain_fault_solution(cfg, xf, ft, rf)
            print(f"    phase domain reference vs Fortescue reference: {np.max(np.abs(ref2 - ref)) / np.max(np.abs(ref)):.1e}")
        t = d["t"]
        data = d["data_ideal"]
        errs = []
        for g in range(4):
            for ph in range(3):
                p = dft_phasor(data[3 * g + ph], t, cfg["freq"], 4)
                errs.append(abs(p - ref[g, ph]) / np.max(np.abs(ref[g])))
        e = max(errs)
        worst = max(worst, e)
        print(f"  {ft:5s} at {xf:5.1f} km: max phasor error relative to the largest phasor of its group = {e:.2e} "
              f"(|I_L| ref = {np.max(np.abs(ref[1])):.0f} A, {time.time() - t0:.0f} s)")
    return worst


def terminal_history(cfg, order, dt, dx, T, rf=4.0, fc=3500.0, t_pre=0.02, out_dt=10e-6):
    """Faulted PDE (A-G, 38 km) for T seconds after inception. Returns band-limited modal terminal
    signals sampled every out_dt (zero phase 4th order Butterworth at fc, as in the AA stage)."""
    from scipy.signal import butter, sosfiltfilt
    net = fsim.ClarkeLineNetwork(cfg, 38.0, dx)
    pf = fsim.solve_prefault(cfg, net.x_nodes, verbose=False)
    net.set_sources(pf["E_L"], pf["E_R"])
    gl = fsim.GaussLegendreTimeIntegrator(net.build_fault_matrix("A-G", rf), dt, order)
    y = net.initial_state(pf, t_pre)
    n = int(round(T / dt))
    hist = np.empty((n, 12))
    t = t_pre
    for k in range(n):
        hist[k] = net.terminals_modal(y)
        y = gl.step(y, t, net.source_vector)
        t += dt
    sos = butter(4, fc / (0.5 / dt), output="sos")
    filt = sosfiltfilt(sos, hist, axis=0)
    return filt[:: int(round(out_dt / dt))]


def band_error(a, b, out_dt=10e-6):
    """Relative error over the interior (0.5 ms removed at both ends), voltages and currents separately."""
    n = a.shape[0]
    i0, i1 = int(0.5e-3 / out_dt), n - int(0.5e-3 / out_dt)
    d = a[i0:i1] - b[i0:i1]
    v_rows, i_rows = [0, 1, 2, 6, 7, 8], [3, 4, 5, 9, 10, 11]
    ev = np.max(np.abs(d[:, v_rows])) / np.max(np.abs(b[i0:i1][:, v_rows]))
    ei = np.max(np.abs(d[:, i_rows])) / np.max(np.abs(b[i0:i1][:, i_rows]))
    return max(ev, ei)


def check_convergence(cfg):
    T = 4e-3
    print("=== 3a. Temporal convergence, band-limited terminal signals (fc = 3.5 kHz), dx = 0.5 km, Rf = 4 Ohm ===")
    print("    reference: GL4, dt = 0.05 us (fault cell time constant 25 ns is resolved)")
    ref = terminal_history(cfg, 4, 0.05e-6, 0.5, T)
    rows = []
    for order in (2, 4, 6):
        prev = None
        for dt in (10e-6, 5e-6, 2.5e-6, 1.25e-6):
            e = band_error(terminal_history(cfg, order, dt, 0.5, T), ref)
            p = "" if prev is None else f"{math.log2(prev / e):.2f}"
            print(f"  GL{order}: dt = {dt * 1e6:5.2f} us, error = {e:.3e}, observed order = {p}", flush=True)
            rows.append(("t", order, dt, e))
            prev = e
    T = 3e-3
    print("=== 3b. Spatial convergence, GL6, dt = 0.5 us, Rf = 100 Ohm, reference dx = 0.125 km ===")
    ref = terminal_history(cfg, 6, 0.5e-6, 0.125, T, rf=100.0)
    prev = None
    for dx in (2.0, 1.0, 0.5, 0.25):
        e = band_error(terminal_history(cfg, 6, 0.5e-6, dx, T, rf=100.0), ref)
        p = "" if prev is None else f"{math.log2(prev / e):.2f}"
        print(f"  dx = {dx:5.3f} km: error = {e:.3e}, observed order = {p}", flush=True)
        rows.append(("x", 6, dx, e))
        prev = e
    return rows


def check_series_comp(cfg, args):
    """Faulted steady state with the series capacitor in the line. The MOV stays off (high Rf), so the
    capacitor is linear. The reference is the phase domain solution with a lumped series impedance."""
    print("=== 4. Series capacitor, faulted steady state (MOV off) ===")
    import subprocess
    cfg["devices"]["series"]["use"] = True
    worst = 0.0
    for ft, xf, rf, pos in (("A-G", 38.0, 300.0, 50.0), ("AB", 80.0, 100.0, 50.0), ("A-G", 20.0, 300.0, 30.0)):
        cfg["devices"]["series"]["position_km"] = pos
        cmd = [sys.executable, "-m", "tfsim.simulator", "--xml", args.xml, "--use-sc", "--sc-pos", str(pos), "--fault-type", ft,
               "--fault-loc", str(xf), "--rf", str(rf), "--fs", "10000", "--dt-int-us", "20", "--total-ms", "700",
               "--out-dir", args.out, "--save-truth", "--format", "ascii"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(res.stderr)
            raise SystemExit(1)
        d = np.load(f"{args.out}/fault_{ft.replace('-', '')}_{xf:g}km_GL4_10000Hz_24bit_truth.npz")
        ref = phase_domain_fault_solution(cfg, xf, ft, rf)
        errs = []
        for g in range(4):
            for ph in range(3):
                p = dft_phasor(d["data_ideal"][3 * g + ph], d["t"], cfg["freq"], 4)
                errs.append(abs(p - ref[g, ph]) / np.max(np.abs(ref[g])))
        worst = max(worst, max(errs))
        print(f"  {ft:5s} at {xf:5.1f} km, capacitor at {pos:4.1f} km, Rf {rf:.0f} Ohm: max phasor error {max(errs):.2e}")
    return worst


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default="network_config.xml")
    ap.add_argument("--out", default="val_out")
    ap.add_argument("--skip", nargs="*", default=[], choices=["pf", "steady", "conv", "sc"])
    a = ap.parse_args(argv)
    c = fsim.load_or_create_xml(a.xml)
    if "pf" not in a.skip:
        check_power_flow(c)
    if "steady" not in a.skip:
        check_steady_state(c, a)
    if "conv" not in a.skip:
        check_convergence(c)
    if "sc" not in a.skip:
        c = fsim.load_or_create_xml(a.xml)
        check_series_comp(c, a)


if __name__ == "__main__":
    main()
