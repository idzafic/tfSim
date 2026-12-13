#!/usr/bin/env python3
"""Fault transient simulator for a two terminal three phase transmission line.

Processing chain
----------------
1. Newton-Raphson power flow (positive sequence, per unit) gives the pre-fault
   steady state. The line is represented by its exact hyperbolic pi equivalent.
2. The telegrapher solution (cosh/sinh) turns the terminal phasors into exact
   phasor profiles V(x), I(x) along the line.
3. The phasors are rotated by exp(j*w*dT) for every time step dT until the
   pre-fault interval (default 20 ms, one period at 50 Hz) is filled.
4. Phase quantities are mapped to the Clarke (0, alpha, beta) domain. The line
   and source matrices are converted with the same transformation.
5. A method of lines discretisation of the telegrapher PDE is integrated with
   Gauss-Legendre Runge-Kutta steps. The initial state is the rotated profile
   at the end of the pre-fault interval. The fault shunt is switched on there.
6. The measurement chain of an IED is applied: anti-alias filter, sampling
   (optional clock error), N bit quantisation (16 or 24 bit) and COMTRADE output.

Current polarity in the output records is positive INTO the protected line at
both terminals (usual relay convention).
"""

import argparse
import datetime as _dt
import math
import os
import struct
import xml.etree.ElementTree as ET

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.interpolate import CubicSpline
from scipy.signal import butter, sosfilt, sosfiltfilt

from . import instruments

# ----------------------------------------------------------------------------
# Limits of the IED model (typical values of substation IEDs)
# ----------------------------------------------------------------------------
FS_MIN_HZ = 2000.0
FS_MAX_HZ = 51000.0
ALLOWED_BITS = (16, 24)
DEFAULT_BITS = 24
DEFAULT_FAULT_RESISTANCE_OHM = 4.0
A_VEC = np.array([1.0, np.exp(-2j * np.pi / 3.0), np.exp(2j * np.pi / 3.0)])

DEFAULT_XML_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<PowerSystem>
    <!-- Base values of the per unit Newton-Raphson power flow.
         base_MVA is three phase power. base_kV_ll is the line to line voltage. -->
    <System frequency_hz="50.0" base_MVA="100.0" base_kV_ll="220.0" />

    <!-- Each source is a voltage behind a series impedance (Thevenin equivalent).
         bus_type="SLACK": V_ll_rms and angle_deg are given.
         bus_type="PV":    V_ll_rms and P_MW are given. The angle is a result of the power flow.
         P_MW is the three phase active power injected into the network. Negative means absorbed.
         Impedance: positive sequence (R1, L1) and zero sequence (R0, L0). R in Ohm, L in H.
         X1 and X0 in Ohm may be given instead of L1 and L0. -->
    <LeftGenerator bus_type="SLACK">
        <Voltage V_ll_rms="220000.0" angle_deg="10.0" />
        <Impedance R1="1.2" L1="0.035" R0="2.5" L0="0.065" />
    </LeftGenerator>
    <RightGenerator bus_type="PV">
        <Voltage V_ll_rms="218000.0" P_MW="-150.0" />
        <Impedance R1="1.5" L1="0.042" R0="3.0" L0="0.075" />
    </RightGenerator>

    <!-- Transposed line. Per kilometre values. R in Ohm/km, L in H/km, G in S/km, C in F/km.
         X (Ohm/km) may replace L and B (S/km) may replace C.
         Both sequences are required. Phase coordinate matrices are built from them:
         self = (m0 + 2 m1) / 3 and mutual = (m0 - m1) / 3. The Clarke transform diagonalises them. -->
    <TransmissionLine length_km="100.0">
        <Sequence1 R="0.035" L="0.00092" G="1.0e-7" C="12.5e-9" />
        <Sequence0 R="0.280" L="0.00310" G="1.0e-7" C="8.2e-9" />
    </TransmissionLine>

    <!-- Fault. type: A-G B-G C-G AB BC CA AB-G BC-G CA-G ABC ABC-G.
         location_km is measured from the left terminal.
         resistance_ohm is optional. Default is 4 Ohm. -->
    <Fault type="A-G" location_km="38.0" resistance_ohm="4.0" clear_ms="0" />

    <!-- IED acquisition chain (typical values of substation IEDs).
         sample_rate_hz: 2000 to 51000. 51200 Hz would be 1024 samples per cycle at 50 Hz.
         bits_per_sample: 16 or 24 (default 24). Ideal SNR is 6.02 N + 1.76 dB: 98 dB for 16 bit, 146 dB for 24 bit.
         Usual merging units and recorders use 16 or 24 bits. The quantisation error is at most half an LSB, that is 1 / 2^N of the full scale.
         aa_cutoff_ratio: anti-alias corner (4th order Butterworth) as a fraction of the sampling rate. Must be below 0.5.
         aa_mode: zerophase (no group delay), causal (real filter with group delay) or none.
         timing_jitter_rms_ns: random sampling time error. Typical GPS PPS values are 5 to 50 ns. 0 means ideal.
         clock_offset_ppm: constant sampling clock frequency error. Typical drift is up to 0.1 ppm. 0 means ideal.
         input_noise_lsb_rms: Gaussian noise added before quantisation, in LSB. 0 means ideal.
         voltage_fullscale_peak_V and current_fullscale_peak_A: converter range. 0 means automatic
         (fullscale_headroom times the largest peak found in the record, one range for all phases). -->
    <Acquisition sample_rate_hz="14000" bits_per_sample="24" aa_cutoff_ratio="0.25" aa_mode="causal"
                 timing_jitter_rms_ns="0" clock_offset_ppm="0" input_noise_lsb_rms="0"
                 voltage_fullscale_peak_V="0" current_fullscale_peak_A="0" fullscale_headroom="1.2" />
    <!-- Optional nonlinear devices. Every device has a use flag and all flags are false by default.
         The line current in the records is the current into the line AFTER the arrester (the arrester sits on the busbar side of the CT).

         HarmonicLoad: harmonic current source at a busbar (scenario engine only), terminal="left" or "right".
           I1_A_peak is the peak of the fundamental current of the load. h5, h7, h11, h13 are signed fractions of it.
           t_on_ms and ramp_ms set the switch on, phase_deg shifts the spectrum. The fundamental current is not injected.
           A harmonic source model, not a circuit model of a rectifier. See instruments.HarmonicLoadBank.
         SurgeArrester: metal oxide, phase to ground at the line terminal. i = I_ref * (|v| / V_ref)^alpha.
           V_ref_kV_peak and I_ref_A give one point of the characteristic (default 450 kV at 10 kA, about 2.5 times the peak
           phase voltage of a 220 kV system). alpha is the exponent of the steep region (typically 25 to 40).
         CurrentTransformer: Jiles-Atherton hysteresis core and a resistive burden. primary_A and secondary_A give the ratio.
           winding_ohm and burden_ohm form the secondary loop resistance. core_area_m2 and path_length_m set the size.
           Ms_Apm, a_Apm, k_Apm, c, alpha are the Jiles-Atherton parameters (grain oriented steel type values).
           remanence_pu: initial remanent flux density as a fraction of the saturation value. step_us: CT integration step.
           Reduce core_area_m2 (for example to 0.0006) and set remanence_pu (for example 0.6) to see saturation in a fault.
         VoltageTransformer: capacitor voltage transformer with C1, C2, tuning reactor Lc (0 means tuned to the system
           frequency), winding resistance Rc and an intermediate transformer with a saturable core.
           burden_VA: light burden, ferroresonance becomes possible. L0_H, knee_pu, Ls_H, q: magnetizing curve.
           fsc_use: ferroresonance suppression circuit (resistor in series with a saturable reactor), see fsc_R_ohm.
         Fault attribute clear_ms (see the Fault element) opens the fault at the first fault current zero after that time. This excites CVT ferroresonance. -->
    <Devices>
        <SurgeArrester terminal="left"  use="false" V_ref_kV_peak="450" I_ref_A="10000" alpha="30" />
        <SurgeArrester terminal="right" use="false" V_ref_kV_peak="450" I_ref_A="10000" alpha="30" />
        <CurrentTransformer terminal="left"  use="false" primary_A="1200" secondary_A="5" winding_ohm="0.3" burden_ohm="1.0"
                            core_area_m2="0.0015" path_length_m="0.5" Ms_Apm="1.6e6" a_Apm="60" k_Apm="40" c="0.2" alpha="1e-4"
                            remanence_pu="0.0" step_us="10" />
        <CurrentTransformer terminal="right" use="false" primary_A="1200" secondary_A="5" winding_ohm="0.3" burden_ohm="1.0"
                            core_area_m2="0.0015" path_length_m="0.5" Ms_Apm="1.6e6" a_Apm="60" k_Apm="40" c="0.2" alpha="1e-4"
                            remanence_pu="0.0" step_us="10" />
        <VoltageTransformer terminal="left"  use="false" C1_nF="4.4" C2_nF="40" Lc_H="0" Rc_ohm="600" burden_VA="20"
                            L0_H="2500" knee_pu="1.4" Ls_H="800" q="9" fsc_use="false" fsc_R_ohm="8000" fsc_knee_pu="1.4" fsc_Ls_H="100" />
        <VoltageTransformer terminal="right" use="false" C1_nF="4.4" C2_nF="40" Lc_H="0" Rc_ohm="600" burden_VA="20"
                            L0_H="2500" knee_pu="1.4" Ls_H="800" q="9" fsc_use="false" fsc_R_ohm="8000" fsc_knee_pu="1.4" fsc_Ls_H="100" />
    </Devices>
</PowerSystem>
"""


# ============================================================================
# Configuration
# ============================================================================
def load_or_create_xml(xml_path: str) -> dict:
    if not os.path.exists(xml_path):
        with open(xml_path, "w", encoding="utf-8") as f:
            f.write(DEFAULT_XML_TEMPLATE.strip() + "\n")
        print(f"[Info] Created default configuration XML at: {xml_path}")

    root = ET.parse(xml_path).getroot()

    sys_node = root.find("System")
    freq = float(sys_node.attrib["frequency_hz"])
    w = 2.0 * math.pi * freq
    base_mva = float(sys_node.attrib.get("base_MVA", 100.0))

    def parse_gen(tag: str) -> dict:
        node = root.find(tag)
        v_node = node.find("Voltage").attrib
        z_node = node.find("Impedance").attrib
        v_ll = float(v_node["V_ll_rms"])
        has_angle = "angle_deg" in v_node
        has_p = "P_MW" in v_node
        bus_type = node.attrib.get("bus_type", "SLACK" if has_angle else "PV").upper()
        if bus_type == "SLACK" and not has_angle:
            raise ValueError(f"{tag}: SLACK needs angle_deg.")
        if bus_type == "PV" and not has_p:
            raise ValueError(f"{tag}: PV needs P_MW.")
        if bus_type not in ("SLACK", "PV"):
            raise ValueError(f"{tag}: bus_type must be SLACK or PV.")
        r1 = float(z_node["R1"])
        l1 = float(z_node["L1"]) if "L1" in z_node else float(z_node["X1"]) / w
        r0 = float(z_node["R0"]) if "R0" in z_node else r1
        if "L0" in z_node:
            l0 = float(z_node["L0"])
        elif "X0" in z_node:
            l0 = float(z_node["X0"]) / w
        else:
            l0 = l1
        return {
            "bus_type": bus_type,
            "V_ll_rms": v_ll,
            "angle_rad": math.radians(float(v_node["angle_deg"])) if has_angle else 0.0,
            "P_MW": float(v_node["P_MW"]) if has_p else 0.0,
            "R1": r1, "L1": l1, "R0": r0, "L0": l0,
        }

    line_node = root.find("TransmissionLine")
    length_km = float(line_node.attrib["length_km"])

    def parse_seq(tag: str) -> dict:
        node = line_node.find(tag)
        if node is None:
            raise ValueError(f"TransmissionLine needs both Sequence1 and Sequence0 (missing {tag}).")
        s = node.attrib
        r = float(s["R"])
        l = float(s["L"]) if "L" in s else float(s["X"]) / w
        g = float(s.get("G", 1e-8))
        c = float(s["C"]) if "C" in s else float(s["B"]) / w
        return {"R": r, "L": l, "G": g, "C": c}

    phase_node = line_node.find("PhaseMatrices")
    phase_line = None
    if phase_node is not None:
        phase_line = {}
        for key in ("R", "L", "G", "C"):
            sub = phase_node.find(key)
            if sub is None:
                raise ValueError(f"PhaseMatrices needs R, L, G and C (missing {key}).")
            vals = np.array([float(v) for v in sub.text.replace(",", " ").split()])
            if vals.size != 9:
                raise ValueError(f"PhaseMatrices/{key} needs 9 numbers (row by row), got {vals.size}.")
            m = vals.reshape(3, 3)
            if not np.allclose(m, m.T, rtol=1e-9, atol=1e-18):
                raise ValueError(f"PhaseMatrices/{key} must be symmetric.")
            phase_line[key] = m
        seq1, seq0 = sequences_from_phase_matrices(phase_line)
    else:
        seq1, seq0 = parse_seq("Sequence1"), parse_seq("Sequence0")

    fault_node = root.find("Fault")
    fa = fault_node.attrib if fault_node is not None else {}
    fault = {
        "type": fa.get("type", "A-G"),
        "location_km": float(fa.get("location_km", 38.0)),
        "resistance_ohm": float(fa.get("resistance_ohm", DEFAULT_FAULT_RESISTANCE_OHM)),
        "clear_ms": float(fa.get("clear_ms", 0.0)),
    }

    acq_node = root.find("Acquisition")
    aa = acq_node.attrib if acq_node is not None else {}
    acq = {
        "fs_hz": float(aa.get("sample_rate_hz", 14000.0)),
        "bits": int(aa.get("bits_per_sample", DEFAULT_BITS)),
        "aa_cutoff_ratio": float(aa.get("aa_cutoff_ratio", 0.25)),
        "aa_mode": aa.get("aa_mode", "causal").lower(),
        "jitter_ns": float(aa.get("timing_jitter_rms_ns", 0.0)),
        "clock_ppm": float(aa.get("clock_offset_ppm", 0.0)),
        "noise_lsb": float(aa.get("input_noise_lsb_rms", 0.0)),
        "v_fs": float(aa.get("voltage_fullscale_peak_V", 0.0)),
        "i_fs": float(aa.get("current_fullscale_peak_A", 0.0)),
        "headroom": float(aa.get("fullscale_headroom", 1.2)),
    }

    return {
        "freq": freq, "omega": w,
        "base_MVA": base_mva,
        "base_kV_ll": float(sys_node.attrib["base_kV_ll"]) if "base_kV_ll" in sys_node.attrib
        else float(root.find("LeftGenerator/Voltage").attrib["V_ll_rms"]) / 1e3,
        "left_gen": parse_gen("LeftGenerator"),
        "right_gen": parse_gen("RightGenerator"),
        "length_km": length_km,
        "seq1": seq1, "seq0": seq0, "phase_line": phase_line,
        "fault": fault, "acq": acq,
        "devices": instruments.parse_devices(root),
    }


def sequences_from_phase_matrices(pl: dict) -> tuple:
    """Average sequence values of a (possibly unsymmetrical) phase matrix set.
    self = mean of the diagonal, mutual = mean of the off diagonal entries.
    Used for the positive sequence power flow stage and for the locator."""
    s1, s0 = {}, {}
    for k, m in pl.items():
        s = float(np.mean(np.diag(m)))
        mu = float(np.mean(m[np.triu_indices(3, 1)]))
        s1[k], s0[k] = s - mu, s + 2.0 * mu
    return s1, s0


def validate_acquisition(acq: dict) -> None:
    if not (FS_MIN_HZ <= acq["fs_hz"] <= FS_MAX_HZ):
        raise ValueError(f"Sampling rate must be in [{FS_MIN_HZ:.0f}, {FS_MAX_HZ:.0f}] Hz, got {acq['fs_hz']}.")
    if acq["bits"] not in ALLOWED_BITS:
        raise ValueError(f"bits_per_sample must be 16 or 24, got {acq['bits']}.")
    if not (0.0 < acq["aa_cutoff_ratio"] < 0.5):
        raise ValueError("aa_cutoff_ratio must be in (0, 0.5).")
    if acq["aa_mode"] not in ("zerophase", "causal", "none"):
        raise ValueError("aa_mode must be zerophase, causal or none.")


# ============================================================================
# Phase coordinates and Clarke domain
# ============================================================================
def clarke_matrix() -> np.ndarray:
    """Power invariant Clarke matrix, rows are the 0, alpha, beta axes. T^-1 = T^T."""
    s2 = 1.0 / math.sqrt(2.0)
    s3 = math.sqrt(3.0) / 2.0
    return math.sqrt(2.0 / 3.0) * np.array([[s2, s2, s2], [1.0, -0.5, -0.5], [0.0, s3, -s3]])


def circulant(m1: float, m0: float) -> np.ndarray:
    """Phase matrix of a transposed (balanced) three phase element from its sequence values."""
    s = (m0 + 2.0 * m1) / 3.0
    m = (m0 - m1) / 3.0
    return (s - m) * np.eye(3) + m * np.ones((3, 3))


def phase_matrices(cfg: dict) -> dict:
    """Per kilometre R, L, G, C and source R, L as 3x3 phase coordinate matrices."""
    s1, s0 = cfg["seq1"], cfg["seq0"]
    if cfg.get("phase_line") is not None:
        out = {k: np.array(cfg["phase_line"][k], dtype=float) for k in ("R", "L", "G", "C")}
    else:
        out = {k: circulant(s1[k], s0[k]) for k in ("R", "L", "G", "C")}
    for name in ("left_gen", "right_gen"):
        g = cfg[name]
        out[name] = {"R": circulant(g["R1"], g["R0"]), "L": circulant(g["L1"], g["L0"])}
    return out


def to_clarke(m_abc: np.ndarray, T: np.ndarray) -> np.ndarray:
    return T @ m_abc @ T.T


def clarke_domain_parameters(cfg: dict) -> dict:
    """Phase matrices to (0, alpha, beta) matrices. Returns also the residual coupling."""
    T = clarke_matrix()
    ph = phase_matrices(cfg)
    mod = {k: to_clarke(ph[k], T) for k in ("R", "L", "G", "C")}
    for name in ("left_gen", "right_gen"):
        mod[name] = {k: to_clarke(ph[name][k], T) for k in ("R", "L")}
    worst = 0.0
    mats = [mod[k] for k in ("R", "L", "G", "C")] + [mod[n][k] for n in ("left_gen", "right_gen") for k in ("R", "L")]
    for m in mats:
        d = np.max(np.abs(np.diag(m)))
        worst = max(worst, np.max(np.abs(m - np.diag(np.diag(m)))) / max(d, 1e-300))
    mod["coupling"] = worst
    mod["phase"] = ph
    return mod


# ============================================================================
# Newton-Raphson power flow
# ============================================================================
def build_ybus(cfg: dict) -> tuple:
    """Four bus per unit model. Bus 0: left source EMF, 1: line left terminal,
    2: line right terminal, 3: right source EMF. Returns Ybus, line data, base values."""
    w = cfg["omega"]
    v_base_ph = cfg["base_kV_ll"] * 1e3 / math.sqrt(3.0)
    z_base = (cfg["base_kV_ll"] * 1e3) ** 2 / (cfg["base_MVA"] * 1e6)

    s1 = cfg["seq1"]
    z_km = s1["R"] + 1j * w * s1["L"]
    y_km = s1["G"] + 1j * w * s1["C"]
    gamma = np.sqrt(z_km * y_km)
    zc = np.sqrt(z_km / y_km)
    gl = gamma * cfg["length_km"]

    z_series = zc * np.sinh(gl) / z_base
    y_shunt_half = np.tanh(gl / 2.0) / zc * z_base
    scp = cfg["devices"]["series"]
    two_port = None
    if scp["use"]:
        # exact ABCD cascade line - series capacitor - line, converted to an admittance two port
        x1 = float(np.clip(scp["position_km"], 0.0, cfg["length_km"]))
        sc = resolve_series_comp(cfg, np.linspace(0.0, cfg["length_km"], int(round(2 * cfg["length_km"])) + 1))
        x1 = sc["x_sc"]

        def abcd(l):
            g_ = gamma * l
            return np.array([[np.cosh(g_), zc * np.sinh(g_)], [np.sinh(g_) / zc, np.cosh(g_)]])
        M = abcd(x1) @ np.array([[1, sc["Zc"]], [0, 1]]) @ abcd(cfg["length_km"] - x1)
        Aa, Bb, Dd = M[0, 0], M[0, 1], M[1, 1]
        two_port = z_base * np.array([[Dd / Bb, -1.0 / Bb], [-1.0 / Bb, Aa / Bb]])

    zg_l = (cfg["left_gen"]["R1"] + 1j * w * cfg["left_gen"]["L1"]) / z_base
    zg_r = (cfg["right_gen"]["R1"] + 1j * w * cfg["right_gen"]["L1"]) / z_base

    Y = np.zeros((4, 4), dtype=complex)

    def branch(i, j, y):
        Y[i, i] += y
        Y[j, j] += y
        Y[i, j] -= y
        Y[j, i] -= y

    branch(0, 1, 1.0 / zg_l)
    branch(2, 3, 1.0 / zg_r)
    if two_port is None:
        branch(1, 2, 1.0 / z_series)
        Y[1, 1] += y_shunt_half
        Y[2, 2] += y_shunt_half
    else:
        Y[1:3, 1:3] += two_port
    return Y, {"gamma": gamma, "zc": zc, "zg_l": zg_l, "zg_r": zg_r}, {"v_base_ph": v_base_ph, "z_base": z_base}


def newton_raphson_power_flow(Y, bus_types, vm0, va0, s_spec, tol=1e-10, max_iter=30, verbose=True) -> dict:
    """Polar Newton-Raphson. s_spec is the specified complex injection (per unit).
    SLACK: |V| and angle fixed. PV: |V| and P fixed. PQ: P and Q fixed."""
    types = np.array(bus_types)
    pv = np.where(types == "PV")[0]
    pq = np.where(types == "PQ")[0]
    if not np.any(types == "SLACK"):
        raise ValueError("Power flow needs at least one SLACK bus.")
    pvpq = np.r_[pv, pq]
    n = len(types)
    vm, va = vm0.astype(float).copy(), va0.astype(float).copy()
    history = []
    converged = False
    for it in range(max_iter + 1):
        V = vm * np.exp(1j * va)
        I = Y @ V
        S = V * np.conj(I)
        mis = S - s_spec
        F = np.r_[mis[pvpq].real, mis[pq].imag]
        err = float(np.max(np.abs(F))) if F.size else 0.0
        history.append(err)
        if verbose:
            print(f"  NR iteration {it:2d}: max mismatch = {err:.3e} pu")
        if err < tol:
            converged = True
            break
        if it == max_iter:
            break
        diag_v = np.diag(V)
        diag_i = np.diag(I)
        diag_vn = np.diag(V / np.abs(V))
        dS_dvm = diag_v @ np.conj(Y @ diag_vn) + np.conj(diag_i) @ diag_vn
        dS_dva = 1j * diag_v @ np.conj(diag_i - Y @ diag_v)
        J11 = dS_dva[np.ix_(pvpq, pvpq)].real
        J12 = dS_dvm[np.ix_(pvpq, pq)].real
        J21 = dS_dva[np.ix_(pq, pvpq)].imag
        J22 = dS_dvm[np.ix_(pq, pq)].imag
        J = np.block([[J11, J12], [J21, J22]])
        dx = np.linalg.solve(J, -F)
        va[pvpq] += dx[: len(pvpq)]
        vm[pq] += dx[len(pvpq):]
    if not converged:
        raise RuntimeError(f"Newton-Raphson did not converge in {max_iter} iterations (mismatch {history[-1]:.3e}).")
    V = vm * np.exp(1j * va)
    return {"V": V, "S": V * np.conj(Y @ V), "iterations": len(history) - 1, "history": history}


def resolve_series_comp(cfg: dict, x_nodes: np.ndarray):
    """Series capacitor data for the grid. The capacitor sits at the centre of the segment nearest to
    position_km. Returns None if the device is off."""
    p = cfg["devices"]["series"]
    if not p["use"]:
        return None
    w = cfg["omega"]
    x_mid = 0.5 * (x_nodes[:-1] + x_nodes[1:])
    ks = int(np.argmin(np.abs(x_mid - p["position_km"])))
    x_l1 = w * cfg["seq1"]["L"] * cfg["length_km"]
    xc = p["degree_pct"] / 100.0 * x_l1
    c_f = p["C_uF"] * 1e-6 if p["C_uF"] > 0 else 1.0 / (w * xc)
    xc = 1.0 / (w * c_f)
    v_pl = p["V_ref_kV_peak"] * 1e3 if p["V_ref_kV_peak"] > 0 else p["k_prot"] * math.sqrt(2.0) * p["I_rated_A"] * xc
    v_gap = p["gap_V_kV_peak"] * 1e3 if p["gap_V_kV_peak"] > 0 else 2.5 * v_pl
    return {"ks": ks, "x_sc": float(x_mid[ks]), "C": c_f, "C_abc": np.full(3, c_f), "Xc": xc,
            "Zc": -1j / (w * c_f), "V_ref": v_pl, "V_gap": v_gap}


def source_impedance_phase(g: dict, w: float) -> np.ndarray:
    return circulant(g["R1"], g["R0"]) + 1j * w * circulant(g["L1"], g["L0"])


class PhaseLineSteadyState:
    """Exact phase domain telegrapher solution of a multiconductor line at frequency w.
    d/dx [V; I] = -M [V; I], M = [[0, Z'], [Y', 0]]. Works for unsymmetrical full matrices."""

    def __init__(self, cfg: dict):
        ph = phase_matrices(cfg)
        w = cfg["omega"]
        self.Zp = ph["R"] + 1j * w * ph["L"]
        self.Yp = ph["G"] + 1j * w * ph["C"]
        self.length = cfg["length_km"]
        Z3 = np.zeros((3, 3), dtype=complex)
        M = np.block([[Z3, self.Zp], [self.Yp, Z3]])
        self.lam, self.W = np.linalg.eig(M)
        self.Winv = np.linalg.inv(self.W)
        self.x_sc, self.S = None, None
        sc = resolve_series_comp(cfg, np.linspace(0.0, cfg["length_km"], int(round(2 * cfg["length_km"])) + 1)) \
            if cfg["devices"]["series"]["use"] else None
        if sc is not None:
            self.set_series(sc["x_sc"], sc["Zc"])

    def set_series(self, x_sc: float, zc: complex):
        """Lumped series impedance at x_sc: V+ = V- - zc I, I+ = I-."""
        self.x_sc = x_sc
        self.S = np.block([[np.eye(3), -zc * np.eye(3)], [np.zeros((3, 3)), np.eye(3)]]).astype(complex)

    def _phi0(self, x):
        return (self.W * np.exp(-self.lam * x)) @ self.Winv

    def phi(self, x: float) -> np.ndarray:
        if self.S is None or x < self.x_sc:
            return self._phi0(x)
        return self._phi0(x - self.x_sc) @ self.S @ self._phi0(self.x_sc)

    def propagate(self, u0: np.ndarray, x: np.ndarray) -> np.ndarray:
        x = np.atleast_1d(x)
        c = self.Winv @ u0
        out = self.W @ (np.exp(-np.outer(self.lam, x)) * c[:, None])
        if self.S is not None:
            after = x >= self.x_sc
            if after.any():
                c2 = self.Winv @ (self.S @ (self.W @ (np.exp(-self.lam * self.x_sc) * c)))
                out[:, after] = self.W @ (np.exp(-np.outer(self.lam, x[after] - self.x_sc)) * c2[:, None])
        return out


def three_phase_steady_state(cfg: dict, ss: PhaseLineSteadyState, e_l: np.ndarray, e_r: np.ndarray) -> dict:
    """Terminal phasors (peak, 3 phases) for given source EMF vectors."""
    w = cfg["omega"]
    Zgl = source_impedance_phase(cfg["left_gen"], w)
    Zgr = source_impedance_phase(cfg["right_gen"], w)
    P = ss.phi(ss.length)
    P11, P12, P21, P22 = P[:3, :3], P[:3, 3:], P[3:, :3], P[3:, 3:]
    Kr = P11 - Zgr @ P21
    A = (P12 - Zgr @ P22) - Kr @ Zgl
    I0 = np.linalg.solve(A, e_r - Kr @ e_l)
    V0 = e_l - Zgl @ I0
    u0 = np.concatenate([V0, I0])
    uL = P @ u0
    return {"u0": u0, "V_L": V0, "I_L": I0, "V_R": uL[:3], "I_R_out": uL[3:]}


def source_power_mw(e: np.ndarray, i_into_network: np.ndarray) -> float:
    """Three phase active power of a source with peak EMF phasors e and peak current phasors."""
    return 0.5 * float(np.real(np.sum(e * np.conj(i_into_network)))) / 1e6


def solve_prefault(cfg: dict, x_nodes: np.ndarray, verbose: bool = True) -> dict:
    """Stage A: positive sequence Newton Raphson power flow (per unit).
    Stage B: three phase steady state with the full line matrices. If a source is PV the
    angle of its EMF is refined by Newton iterations on the three phase active power.
    For a transposed line stage B reproduces stage A. Profiles are phase A..C peak phasors."""
    Y, line, base = build_ybus(cfg)
    gl, gr = cfg["left_gen"], cfg["right_gen"]
    v_ph_pu = lambda g: (g["V_ll_rms"] / math.sqrt(3.0)) / base["v_base_ph"]

    types = [gl["bus_type"], "PQ", "PQ", gr["bus_type"]]
    vm0 = np.array([v_ph_pu(gl), 1.0, 1.0, v_ph_pu(gr)])
    va0 = np.array([gl["angle_rad"] if gl["bus_type"] == "SLACK" else 0.0, 0.0, 0.0,
                    gr["angle_rad"] if gr["bus_type"] == "SLACK" else 0.0])
    s_spec = np.zeros(4, dtype=complex)
    if gl["bus_type"] == "PV":
        s_spec[0] = gl["P_MW"] / cfg["base_MVA"]
    if gr["bus_type"] == "PV":
        s_spec[3] = gr["P_MW"] / cfg["base_MVA"]

    if verbose:
        print("--- Stage A: Newton-Raphson power flow (positive sequence, per unit) ---")
    nr = newton_raphson_power_flow(Y, types, vm0, va0, s_spec, verbose=verbose)
    Vpu = nr["V"]
    k_peak = base["v_base_ph"] * math.sqrt(2.0)
    mag_l, mag_r = abs(Vpu[0]) * k_peak, abs(Vpu[3]) * k_peak
    ang_l, ang_r = float(np.angle(Vpu[0])), float(np.angle(Vpu[3]))

    # ---- Stage B: three phase steady state -------------------------------
    ss = PhaseLineSteadyState(cfg)
    emf = lambda m, a: m * np.exp(1j * a) * A_VEC
    pv_side = "left" if gl["bus_type"] == "PV" else ("right" if gr["bus_type"] == "PV" else None)

    def solve_b(delta):
        a_l = delta if pv_side == "left" else ang_l
        a_r = delta if pv_side == "right" else ang_r
        e_l, e_r = emf(mag_l, a_l), emf(mag_r, a_r)
        sol = three_phase_steady_state(cfg, ss, e_l, e_r)
        sol["e_l"], sol["e_r"] = e_l, e_r
        if pv_side == "left":
            sol["P_mw"] = source_power_mw(e_l, sol["I_L"])
        elif pv_side == "right":
            sol["P_mw"] = source_power_mw(e_r, -sol["I_R_out"])
        return sol

    delta = (ang_l if pv_side == "left" else ang_r) if pv_side else 0.0
    sol = solve_b(delta)
    it_b, mis_b = 0, 0.0
    if pv_side:
        p_spec = gl["P_MW"] if pv_side == "left" else gr["P_MW"]
        for it_b in range(0, 21):
            mis_b = sol["P_mw"] - p_spec
            if abs(mis_b) < 1e-9 * max(1.0, abs(p_spec)):
                break
            h = 1e-6
            dP = (solve_b(delta + h)["P_mw"] - solve_b(delta - h)["P_mw"]) / (2 * h)
            delta -= mis_b / dP
            sol = solve_b(delta)
        else:
            raise RuntimeError("Three phase PV angle iteration did not converge.")

    x_mid = 0.5 * (x_nodes[:-1] + x_nodes[1:])
    nodes = ss.propagate(sol["u0"], x_nodes)
    mids = ss.propagate(sol["u0"], x_mid)
    V_nodes, I_mid = nodes[:3], mids[3:]

    # Stage A currents and voltages for the consistency report
    zg_l = gl["R1"] + 1j * cfg["omega"] * gl["L1"]
    I_L_A = (Vpu[0] - Vpu[1]) * k_peak / zg_l
    gap_I = abs(sol["I_L"][0] - I_L_A) / abs(I_L_A)
    gap_V = abs(sol["V_R"][0] - Vpu[2] * k_peak) / abs(Vpu[2] * k_peak)
    a_ = np.exp(2j * np.pi / 3.0)
    f1 = np.linalg.inv(np.array([[1, 1, 1], [1, a_ ** 2, a_], [1, a_, a_ ** 2]], dtype=complex))
    seq_I = f1 @ sol["I_L"]
    unbalance = {"I2_over_I1": abs(seq_I[2]) / abs(seq_I[1]), "I0_over_I1": abs(seq_I[0]) / abs(seq_I[1])}

    res = {
        "nr": nr, "gamma": line["gamma"], "zc": line["zc"],
        "check": {"stageB_vs_A_I": gap_I, "stageB_vs_A_V": gap_V},
        "stageB_iterations": it_b, "stageB_mismatch_MW": mis_b, "unbalance": unbalance,
        "E_L": sol["e_l"], "E_R": sol["e_r"], "V_L": sol["V_L"], "V_R": sol["V_R"],
        "I_L": sol["I_L"], "I_R_out": sol["I_R_out"],
        "V_nodes": V_nodes, "I_mid": I_mid, "Ig": np.column_stack([sol["I_L"], sol["I_R_out"]]),
        "S_pu": nr["S"], "base_MVA": cfg["base_MVA"],
    }
    if verbose:
        report_power_flow(cfg, res)
    return res


def report_power_flow(cfg: dict, pf: dict) -> None:
    mva = cfg["base_MVA"]
    names = ["Left source EMF", "Line left terminal", "Line right terminal", "Right source EMF"]
    vb = cfg["base_kV_ll"]
    print(f"  Converged in {pf['nr']['iterations']} iterations.")
    for k, nm in enumerate(names):
        v = pf["nr"]["V"][k]
        sp_ = pf["S_pu"][k] * mva
        print(f"  Bus {k} {nm:20s}: |V_ll| = {abs(v) * vb:8.3f} kV, angle = {math.degrees(np.angle(v)):8.4f} deg, "
              f"P = {sp_.real:9.3f} MW, Q = {sp_.imag:9.3f} Mvar")
    kind = "unsymmetrical full matrices" if cfg.get("phase_line") is not None else "transposed (sequence data)"
    print(f"--- Stage B: three phase steady state, line given by {kind} ---")
    print(f"  PV angle iterations: {pf['stageB_iterations']}, active power mismatch {pf['stageB_mismatch_MW']:.2e} MW")
    print(f"  Stage B against stage A: dI_L/I_L = {pf['check']['stageB_vs_A_I']:.2e}, dV_R/V_R = {pf['check']['stageB_vs_A_V']:.2e}")
    print(f"  Prefault unbalance at the left terminal: I2/I1 = {pf['unbalance']['I2_over_I1'] * 100:.3f} %, "
          f"I0/I1 = {pf['unbalance']['I0_over_I1'] * 100:.3f} %")
    print(f"  Line (positive sequence): |Zc| = {abs(pf['zc']):.2f} Ohm, gamma = {pf['gamma'].real:.3e} + j{pf['gamma'].imag:.3e} 1/km")


# ============================================================================
# Fault model
# ============================================================================
def fault_conductance_abc(fault_type: str, r_fault: float, legs=None) -> np.ndarray:
    """Shunt conductance matrix (3x3, phase coordinates) of the fault.
    X-G, XY-G, ABC-G : each faulted phase to ground through r_fault.
    XY               : one r_fault between the two phases.
    ABC              : three phases to an isolated star point, r_fault in each leg.
    legs: phases (0, 1, 2) still conducting while the branch interrupts at current zeros; None is all."""
    s = fault_type.upper().replace("-", "").replace("ABD", "ABC")
    grounded = s.endswith("G")
    letters = s[:-1] if grounded else s
    idx = {"A": 0, "B": 1, "C": 2}
    if not letters or any(c not in idx for c in letters) or len(set(letters)) != len(letters):
        raise ValueError(f"Unsupported fault type '{fault_type}'.")
    ph = [idx[c] for c in letters]
    if legs is not None:
        full = len(ph)
        ph = [p for p in ph if p in legs]
        if not ph or (not grounded and (len(ph) < 2 or full == 2 and len(ph) < 2)):
            return np.zeros((3, 3))
        if not grounded and len(ph) == 2 and full == 3:     # isolated star with one leg open: two legs in series
            g = 1.0 / max(float(r_fault), 1e-4)
            return g * (np.diag([1.0 if i in ph else 0.0 for i in range(3)])
                        - np.outer([i in ph for i in range(3)], [i in ph for i in range(3)]) / 2.0)
    g = 1.0 / max(float(r_fault), 1e-4)
    G = np.zeros((3, 3))
    if len(ph) == 1:
        if not grounded:
            raise ValueError("A single phase fault must be a ground fault (A-G, B-G, C-G).")
        G[ph[0], ph[0]] = g
    elif len(ph) == 2 and not grounded:
        p, q = ph
        G[p, p] += g
        G[q, q] += g
        G[p, q] -= g
        G[q, p] -= g
    elif len(ph) == 3 and not grounded:
        G = g * (np.eye(3) - np.ones((3, 3)) / 3.0)
    else:
        for p in ph:
            G[p, p] = g
    return G


# ============================================================================
# Method of lines network in the Clarke domain
# ============================================================================
class ClarkeLineNetwork:
    """Telegrapher PDE on a staggered grid: voltages at nodes, currents at segment centres.

    State y = [V (3 x nv), I (3 x ni), Ig (3 x 2)] flattened row by row (mode major).
    Ig[:, 0] is the current from the left source into the line and Ig[:, 1] the current
    from the line into the right source. All matrices act on the (0, alpha, beta) triplet.
    Coupling between modes is kept if present, so non-transposed matrices also work.
    """

    def __init__(self, cfg: dict, x_fault_km: float, dx_target_km: float = 0.5):
        self.cfg = cfg
        self.w = cfg["omega"]
        self.l_tot = cfg["length_km"]
        self.xf = float(np.clip(x_fault_km, dx_target_km, self.l_tot - dx_target_km))
        self.n1 = max(4, int(round(self.xf / dx_target_km)))
        self.n2 = max(4, int(round((self.l_tot - self.xf) / dx_target_km)))
        self.dx1 = self.xf / self.n1
        self.dx2 = (self.l_tot - self.xf) / self.n2
        self.x_nodes = np.concatenate([np.linspace(0.0, self.xf, self.n1 + 1),
                                       np.linspace(self.xf, self.l_tot, self.n2 + 1)[1:]])
        self.nv = self.n1 + self.n2 + 1
        self.ni = self.n1 + self.n2
        self.fault_node = self.n1
        self.T = clarke_matrix()
        self.mod = clarke_domain_parameters(cfg)
        self.sc = resolve_series_comp(cfg, self.x_nodes)
        self.n_base = 3 * (self.nv + self.ni + 2)
        self.n_state = self.n_base + (3 if self.sc else 0)
        if self.sc:
            self.sc["idx"] = self.n_base + np.arange(3)
        self.A_healthy = self._assemble(None)

    # ---- assembly --------------------------------------------------------
    def _assemble(self, g_fault_modal):
        nv, ni = self.nv, self.ni
        dx_seg = np.r_[np.full(self.n1, self.dx1), np.full(self.n2, self.dx2)]
        w_node = np.zeros(nv)
        w_node[:-1] += 0.5 * dx_seg
        w_node[1:] += 0.5 * dx_seg

        k = np.arange(ni)
        B_vi = sp.csc_matrix((np.r_[-np.ones(ni), np.ones(ni)], (np.r_[k, k + 1], np.r_[k, k])), shape=(nv, ni))
        D_vi = sp.csc_matrix((np.r_[1.0 / dx_seg, -1.0 / dx_seg], (np.r_[k, k], np.r_[k, k + 1])), shape=(ni, nv))
        S_vi = sp.diags(1.0 / w_node) @ B_vi
        S_vg = sp.csc_matrix(([1.0 / w_node[0], -1.0 / w_node[-1]], ([0, nv - 1], [0, 1])), shape=(nv, 2))
        S_gL = sp.csc_matrix(([1.0], ([0], [0])), shape=(2, nv))
        S_gR = sp.csc_matrix(([1.0], ([1], [nv - 1])), shape=(2, nv))
        P0, P1 = sp.diags([1.0, 0.0]), sp.diags([0.0, 1.0])

        m = self.mod
        Cinv, Linv = np.linalg.inv(m["C"]), np.linalg.inv(m["L"])
        LgLi, LgRi = np.linalg.inv(m["left_gen"]["L"]), np.linalg.inv(m["right_gen"]["L"])
        RgL, RgR = m["left_gen"]["R"], m["right_gen"]["R"]

        def K(M3, S):
            M3 = np.where(np.abs(M3) < 1e-13 * max(np.max(np.abs(M3)), 1e-300), 0.0, M3)
            return sp.kron(sp.csr_matrix(M3), S, format="csc")

        A_VV = K(-Cinv @ m["G"], sp.eye(nv))
        if g_fault_modal is not None:
            ef = sp.csc_matrix(([1.0], ([self.fault_node], [self.fault_node])), shape=(nv, nv))
            A_VV = A_VV + K(-Cinv @ g_fault_modal / w_node[self.fault_node], ef)
        A_VI = K(Cinv, S_vi)
        A_VG = K(Cinv, S_vg)
        A_IV = K(Linv, D_vi)
        A_II = K(-Linv @ m["R"], sp.eye(ni))
        A_GV = K(-LgLi, S_gL) + K(LgRi, S_gR)
        A_GG = K(-LgLi @ RgL, P0) + K(-LgRi @ RgR, P1)
        self._LgLi, self._LgRi = LgLi, LgRi
        if self.sc is None:
            return sp.bmat([[A_VV, A_VI, A_VG], [A_IV, A_II, None], [A_GV, None, A_GG]], format="csc")
        ks = self.sc["ks"]
        col = sp.csc_matrix(([1.0 / dx_seg[ks]], ([ks], [0])), shape=(ni, 1))
        row = sp.csc_matrix(([1.0], ([0], [ks])), shape=(1, ni))
        csinv = self.T @ np.diag(1.0 / self.sc["C_abc"]) @ self.T.T
        A_IC = K(-Linv, col)
        A_CI = K(csinv, row)
        return sp.bmat([[A_VV, A_VI, A_VG, None], [A_IV, A_II, None, A_IC], [A_GV, None, A_GG, None],
                        [None, A_CI, None, None]], format="csc")

    def build_fault_matrix(self, fault_type: str, r_fault: float) -> sp.csc_matrix:
        g_abc = fault_conductance_abc(fault_type, r_fault)
        return self._assemble(to_clarke(g_abc, self.T))

    # ---- sources and states ---------------------------------------------
    def set_sources(self, e_left_peak: np.ndarray, e_right_peak: np.ndarray):
        """Peak EMF phasors of the three phases (any amplitude and phase, not only balanced)."""
        self.e_left, self.e_right = np.asarray(e_left_peak, dtype=complex), np.asarray(e_right_peak, dtype=complex)

    def source_vector(self, t: float) -> np.ndarray:
        rot = np.exp(1j * self.w * t)
        eL = self.T @ np.real(self.e_left * rot)
        eR = self.T @ np.real(self.e_right * rot)
        ig = np.column_stack([self._LgLi @ eL, -self._LgRi @ eR])
        b = np.zeros(self.n_state)
        b[3 * (self.nv + self.ni): self.n_base] = ig.ravel()
        return b

    def initial_state(self, pf: dict, t: float) -> np.ndarray:
        """Rotate the phasor profile to time t and map it to the Clarke domain."""
        rot = np.exp(1j * self.w * t)

        def modal(ph):
            return self.T @ np.real(ph * rot)

        parts = [modal(pf["V_nodes"]).ravel(), modal(pf["I_mid"]).ravel(), modal(pf["Ig"]).ravel()]
        if self.sc:
            ic = pf["I_mid"][:, self.sc["ks"]]
            parts.append(modal((ic * self.sc["Zc"]).reshape(3)))      # Vc = Zc I with Zc = 1/(j w C)
        return np.concatenate(parts)

    def terminals_modal(self, y: np.ndarray) -> np.ndarray:
        """V_left, I_left (into line), V_right, I_right (into line), each a (0, alpha, beta) triplet."""
        nv, ni = self.nv, self.ni
        V = y[: 3 * nv].reshape(3, nv)
        Ig = y[3 * (nv + ni): 3 * (nv + ni) + 6].reshape(3, 2)
        return np.concatenate([V[:, 0], Ig[:, 0], V[:, -1], -Ig[:, 1]])

    def terminals_modal_series(self, Y: np.ndarray) -> np.ndarray:
        """Vectorised version for a history array of shape (n, n_state). Returns (12, n)."""
        nv, ni = self.nv, self.ni
        base = 3 * (nv + ni)
        out = np.empty((12, Y.shape[0]))
        for m in range(3):
            out[m] = Y[:, m * nv]
            out[3 + m] = Y[:, base + 2 * m]
            out[6 + m] = Y[:, m * nv + nv - 1]
            out[9 + m] = -Y[:, base + 2 * m + 1]
        return out

    def modal_to_abc(self, terms: np.ndarray) -> np.ndarray:
        """(12, n) modal terminal data to (12, n) phase data."""
        out = np.empty_like(terms)
        for g in range(4):
            out[3 * g: 3 * g + 3] = self.T.T @ terms[3 * g: 3 * g + 3]
        return out


# ============================================================================
# Gauss-Legendre Runge-Kutta time integration
# ============================================================================
def irk_tableau(method):
    """Butcher tableau (c, A, b) of an implicit Runge Kutta method.
    Integers: 2, 4, 6 Gauss Legendre with 1, 2, 3 stages. 3 and 5 Radau IIA with 2 and 3 stages.
    Strings (case insensitive): GL2, GL4, GL6, RADAU3, RADAU5 and the Lobatto methods LIIIA2, LIIIB2, LIIIC2 (two stages, order 2)
    and LIIIA4, LIIIB4, LIIIC4 (three stages, order 4), LIIIA6, LIIIB6, LIIIC6 (four stages, order 6)."""
    if isinstance(method, (int, np.integer)):
        method = {2: "GL2", 4: "GL4", 6: "GL6", 3: "RADAU3", 5: "RADAU5"}.get(int(method))
        if method is None:
            raise ValueError("Order must be 2, 4, 6 (Gauss-Legendre) or 3, 5 (Radau IIA).")
    m = str(method).upper().replace(" ", "").replace("_", "")
    s3, s6, s15 = math.sqrt(3.0), math.sqrt(6.0), math.sqrt(15.0)
    if m == "GL2":
        c, a = [0.5], [[0.5]]
    elif m == "GL4":
        c = [0.5 - s3 / 6.0, 0.5 + s3 / 6.0]
        a = [[0.25, 0.25 - s3 / 6.0], [0.25 + s3 / 6.0, 0.25]]
    elif m == "GL6":
        c = [0.5 - s15 / 10.0, 0.5, 0.5 + s15 / 10.0]
        a = [[5 / 36, 2 / 9 - s15 / 15, 5 / 36 - s15 / 30], [5 / 36 + s15 / 24, 2 / 9, 5 / 36 - s15 / 24], [5 / 36 + s15 / 30, 2 / 9 + s15 / 15, 5 / 36]]
    elif m == "RADAU3":
        c, a = [1 / 3, 1.0], [[5 / 12, -1 / 12], [3 / 4, 1 / 4]]
    elif m == "RADAU5":
        c = [(4.0 - s6) / 10.0, (4.0 + s6) / 10.0, 1.0]
        a = [[(88 - 7 * s6) / 360, (296 - 169 * s6) / 1800, (-2 + 3 * s6) / 225],
             [(296 + 169 * s6) / 1800, (88 + 7 * s6) / 360, (-2 - 3 * s6) / 225],
             [(16 - s6) / 36, (16 + s6) / 36, 1 / 9]]
    elif m == "LIIIA2":
        c, a = [0.0, 1.0], [[0, 0], [0.5, 0.5]]
    elif m == "LIIIB2":
        c, a = [0.0, 1.0], [[0.5, 0], [0.5, 0]]
    elif m == "LIIIC2":
        c, a = [0.0, 1.0], [[0.5, -0.5], [0.5, 0.5]]
    elif m == "LIIIA4":
        c, a = [0.0, 0.5, 1.0], [[0, 0, 0], [5 / 24, 1 / 3, -1 / 24], [1 / 6, 2 / 3, 1 / 6]]
    elif m == "LIIIB4":
        c, a = [0.0, 0.5, 1.0], [[1 / 6, -1 / 6, 0], [1 / 6, 1 / 3, 0], [1 / 6, 5 / 6, 0]]
    elif m == "LIIIC4":
        c, a = [0.0, 0.5, 1.0], [[1 / 6, -1 / 3, 1 / 6], [1 / 6, 5 / 12, -1 / 12], [1 / 6, 2 / 3, 1 / 6]]
    elif m in ("LIIIA6", "LIIIB6", "LIIIC6"):
        c, a, b = lobatto_tableau(4, m[4])
        return c, a, b
    else:
        raise ValueError(f"Unknown method {method!r}")
    c, a = np.array(c, float), np.array(a, float)
    if m.startswith("RADAU"):
        b = a[-1].copy()
    elif m.startswith("LIII"):
        b = np.array([0.5, 0.5]) if m.endswith("2") else np.array([1 / 6, 2 / 3, 1 / 6])
    else:
        b = {"GL2": [1.0], "GL4": [0.5, 0.5], "GL6": [5 / 18, 8 / 18, 5 / 18]}[m]
        b = np.array(b, float)
    return c, a, b


def lobatto_tableau(s: int, family: str):
    """Lobatto III tableau with s stages (order 2s - 2) built from its defining conditions.
    A: collocation, a_ij = integral of the Lagrange basis l_j from 0 to c_i.
    C: a_i1 = b_1, a_sj = b_j and the simplifying condition C(s - 1).
    B: adjoint of A, b_i a_ij + b_j aA_ji = b_i b_j."""
    family = family.upper()
    r5 = math.sqrt(5.0)
    c = {2: [0.0, 1.0], 3: [0.0, 0.5, 1.0], 4: [0.0, (5 - r5) / 10, (5 + r5) / 10, 1.0]}[s]
    c = np.array(c)
    V = np.vander(c, s, increasing=True)                       # V[i, k] = c_i^k
    b = np.linalg.solve(V.T, 1.0 / np.arange(1, s + 1))       # sum_j b_j c_j^k = 1/(k+1)
    # collocation (IIIA): sum_j a_ij c_j^k = c_i^(k+1)/(k+1), k = 0..s-1
    rhs = np.array([[ci ** (k + 1) / (k + 1) for k in range(s)] for ci in c])
    aA = np.linalg.solve(V.T, rhs.T).T
    if family == "A":
        return c, aA, b
    if family == "B":
        aB = np.array([[b[j] - b[j] * aA[j, i] / b[i] for j in range(s)] for i in range(s)])
        return c, aB, b
    if family == "C":
        aC = np.zeros((s, s))
        for i in range(s):
            aC[i, 0] = b[0]
            M = V[1:, : s - 1].T                                # rows k = 0..s-2, columns j = 1..s-1
            r = np.array([c[i] ** (k + 1) / (k + 1) - b[0] * c[0] ** k for k in range(s - 1)])
            aC[i, 1:] = np.linalg.solve(M, r)
        return c, aC, b
    raise ValueError("family must be A, B or C")


class GaussLegendreTimeIntegrator:
    """Implicit Runge Kutta integrator for dy/dt = A y + b(t) with a constant matrix. The class name is kept for compatibility.
    The stage matrix is factorized once. `order` is an integer or a method name, see irk_tableau."""
    def __init__(self, A: sp.csc_matrix, dt: float, order=4):
        self.A, self.dt, self.dim = A, dt, A.shape[0]
        I = sp.eye(self.dim, format="csc")
        self.c, a, self.b = irk_tableau(order)
        self.s = len(self.c)
        blocks = [[(I if i == j else None) - dt * a[i, j] * A if i == j else -dt * a[i, j] * A
                   for j in range(self.s)] for i in range(self.s)]
        self.lu = spla.splu(sp.bmat(blocks, format="csc"))

    def step(self, y: np.ndarray, t: float, b_func) -> np.ndarray:
        Ay = self.A @ y
        rhs = np.concatenate([Ay + b_func(t + ci * self.dt) for ci in self.c])
        k_all = self.lu.solve(rhs)
        y_next = y.copy()
        for i in range(self.s):
            y_next += self.dt * self.b[i] * k_all[i * self.dim:(i + 1) * self.dim]
        return y_next


# ============================================================================
# Measurement chain: anti-alias filter, sampling, quantiser
# ============================================================================
def rotate_to_abc(phasors_abc: np.ndarray, t: np.ndarray, w: float) -> np.ndarray:
    """Rotate the three phase peak phasors by exp(j w t) for every time in t.
    Returns the instantaneous (3, n) phase values."""
    return np.real(np.outer(phasors_abc, np.exp(1j * w * t)))


def antialias(x: np.ndarray, fs_out: float, fs_int: float, cutoff_ratio: float, mode: str) -> np.ndarray:
    if mode == "none":
        return x
    sos = butter(4, cutoff_ratio * fs_out / (0.5 * fs_int), btype="low", output="sos")
    return sosfiltfilt(sos, x, axis=1) if mode == "zerophase" else sosfilt(sos, x, axis=1)


def sample_record(x: np.ndarray, t_axis: np.ndarray, n_out: int, fs: float, k_over: int, j0: int,
                  jitter_s: float, clock_ppm: float, rng: np.random.Generator) -> np.ndarray:
    """Pick n_out samples at t_n = n / fs. j0 is the index of t = 0 in t_axis.
    With timing errors the signal is evaluated between grid points by a cubic spline."""
    if jitter_s == 0.0 and clock_ppm == 0.0:
        return x[:, j0: j0 + n_out * k_over: k_over]
    t_nom = np.arange(n_out) / fs
    t_act = t_nom * (1.0 + clock_ppm * 1e-6) + jitter_s * rng.standard_normal(n_out)
    return CubicSpline(t_axis, x, axis=1)(t_act)


def quantize(x: np.ndarray, bits: int, fs_peak: float, noise_lsb: float, rng: np.random.Generator):
    """Signed N bit converter. Counts span +-(2^(N-1) - 1). Returns counts and the scale a (physical per count)."""
    q_max = 2 ** (bits - 1) - 1
    a = max(fs_peak, 1e-9) / q_max
    v = x / a
    if noise_lsb > 0.0:
        v = v + noise_lsb * rng.standard_normal(x.shape)
    counts = np.clip(np.rint(v), -q_max - 1, q_max).astype(np.int64)
    return counts, a


# ============================================================================
# COMTRADE writer (C37.111-2013)
# ============================================================================
def write_comtrade_files(base_path, station_name, rec_dev_id, freq_hz, fs_hz, t_nominal_s, channel_names,
                         channel_units, phase_ids, counts, scales, bits, fmt, t_trigger_s):
    n_ch, n_samples = counts.shape
    if fmt == "auto":
        fmt = "ascii" if bits <= 16 else "binary32"
    fmt = fmt.lower()
    if fmt not in ("ascii", "binary", "binary32", "float32"):
        raise ValueError("COMTRADE format must be ascii, binary, binary32 or float32")
    if fmt == "binary" and bits > 16:
        raise ValueError("the COMTRADE BINARY format holds 16 bit samples; use binary32 or float32 for 24 bit")
    q_min, q_max = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    start = _dt.datetime.now().replace(microsecond=0)
    trig = start + _dt.timedelta(seconds=float(t_trigger_s))
    stamp = lambda d: d.strftime("%d/%m/%Y,%H:%M:%S.%f")
    # time stamps in nanoseconds, time multiplier 0.001 gives microseconds
    t_ns = np.rint(np.asarray(t_nominal_s) * 1e9).astype(np.int64)
    if fmt != "ascii" and t_ns[-1] > 2 ** 32 - 1:
        raise ValueError("Record too long for 32 bit time stamps in nanoseconds.")

    with open(f"{base_path}.cfg", "w", encoding="ascii", newline="\r\n") as f:
        f.write(f"{station_name},{rec_dev_id},2013\n")
        f.write(f"{n_ch},{n_ch}A,0D\n")
        for ch in range(n_ch):
            f.write(f"{ch + 1},{channel_names[ch]},{phase_ids[ch]},,{channel_units[ch]},"
                    f"{scales[ch]:.10e},0.0,0.0,{q_min},{q_max},1.0,1.0,P\n")
        f.write(f"{freq_hz:.2f}\n1\n{fs_hz:.2f},{n_samples}\n")
        f.write(stamp(start) + "\n" + stamp(trig) + "\n")
        f.write(fmt.upper() + "\n")
        f.write("0.001\n0,0\n0,0\n")

    if fmt == "ascii":
        with open(f"{base_path}.dat", "w", encoding="ascii", newline="\r\n") as f:
            for n in range(n_samples):
                f.write(f"{n + 1},{t_ns[n]}," + ",".join(str(int(v)) for v in counts[:, n]) + "\n")
    else:
        dtype = {"binary": "<i2", "binary32": "<i4", "float32": "<f4"}[fmt]
        rec = np.zeros(n_samples, dtype=[("n", "<u4"), ("t", "<u4"), ("d", dtype, (n_ch,))])
        rec["n"] = np.arange(1, n_samples + 1)
        rec["t"] = t_ns
        rec["d"] = counts.T.astype(dtype)
        rec.tofile(f"{base_path}.dat")
    print(f"[Saved] {base_path}.cfg & .dat ({n_samples} samples, {n_ch} channels, {bits} bit, {fmt.upper()})")


# ============================================================================
# Main simulation
# ============================================================================
def apply_instrument_transformers(full, devs, cfg, term_ph, dt, t0):
    """CT (current rows) and CVT (voltage rows) models as one way post processing of the terminal signals."""
    out = full
    w = cfg["omega"]
    for term, vrows, irows, kv, ki, gen in (("left", [0, 1, 2], [3, 4, 5], "VL", "IL", "left_gen"),
                                            ("right", [6, 7, 8], [9, 10, 11], "VR", "IR", "right_gen")):
        pc, pv = devs["ct"][term], devs["vt"][term]
        if pc["use"]:
            if out is full:
                out = full.copy()
            ct = instruments.CurrentTransformer(pc, w)
            out[irows] = ct.run(full[irows], dt, term_ph[ki], t0)
            print(f"CT {term}: ratio {pc['primary_A']:.0f}/{pc['secondary_A']:.0f}, Jiles-Atherton core, final flux density "
                  f"{np.array2string(ct.last_B, precision=2)} T, peak primary referred error "
                  f"{np.max(np.abs(out[irows] - full[irows])):.4g} A")
        if pv["use"]:
            if out is full:
                out = full.copy()
            vph = cfg[gen]["V_ll_rms"] / math.sqrt(3.0)
            vt = instruments.CapacitiveVT(pv, w, vph)
            stride = max(1, int(round(10e-6 / dt)))
            idx = np.arange(0, full.shape[1], stride)
            tc = t0 + idx * dt
            coarse = vt.run(full[vrows][:, idx], stride * dt, term_ph[kv], t0)
            tf = t0 + np.arange(full.shape[1]) * dt
            out[vrows] = np.array([np.interp(tf, tc, coarse[c]) for c in range(3)])
            print(f"CVT {term}: C1 {pv['C1_nF']:.1f} nF, C2 {pv['C2_nF']:.1f} nF, Lc {vt.Lc:.1f} H, burden {pv['burden_VA']:.0f} VA, "
                  f"FSC {'on' if pv['fsc_use'] else 'off'}, ratio k = {vt.k_out:.3f}")
    return out


def run_simulation(args):
    cfg = load_or_create_xml(args.xml)
    acq, flt = cfg["acq"], cfg["fault"]
    # Command line overrides the XML
    if args.fs is not None:
        acq["fs_hz"] = args.fs
    if args.bits is not None:
        acq["bits"] = args.bits
    if args.aa is not None:
        acq["aa_mode"] = args.aa
    if args.aa_cutoff is not None:
        acq["aa_cutoff_ratio"] = args.aa_cutoff
    if args.jitter_ns is not None:
        acq["jitter_ns"] = args.jitter_ns
    if args.clock_ppm is not None:
        acq["clock_ppm"] = args.clock_ppm
    if args.noise_lsb is not None:
        acq["noise_lsb"] = args.noise_lsb
    if args.fault_type is not None:
        flt["type"] = args.fault_type
    if args.fault_loc is not None:
        flt["location_km"] = args.fault_loc
    if args.rf is not None:
        flt["resistance_ohm"] = args.rf
    if args.clear_ms is not None:
        flt["clear_ms"] = args.clear_ms
    devs = cfg["devices"]
    for flag, kind in ((args.use_arresters, "arrester"), (args.use_ct, "ct"), (args.use_vt, "vt")):
        if flag:
            for term in ("left", "right"):
                devs[kind][term]["use"] = True
    if args.use_sc:
        devs["series"]["use"] = True
    if args.sc_pos is not None:
        devs["series"]["position_km"] = args.sc_pos
    if args.sc_degree is not None:
        devs["series"]["degree_pct"] = args.sc_degree
    if args.vt_fsc:
        for term in ("left", "right"):
            devs["vt"][term]["fsc_use"] = True
    validate_acquisition(acq)

    rng = np.random.default_rng(args.seed)
    w = cfg["omega"]
    fs = acq["fs_hz"]
    dt_out = 1.0 / fs
    net = ClarkeLineNetwork(cfg, x_fault_km=flt["location_km"], dx_target_km=args.dx)
    if net.mod["coupling"] > 1e-9:
        print(f"[Warning] Modes are coupled (relative off-diagonal {net.mod['coupling']:.2e}). Coupled solver is used.")

    # ---- time grid ---------------------------------------------------------
    k_over = max(1, int(math.ceil(dt_out / (args.dt_int_us * 1e-6))))
    dt = dt_out / k_over
    n_pre = int(round(args.prefault_ms * 1e-3 * fs))
    n_out = int(round(args.total_ms * 1e-3 * fs))
    if n_out <= n_pre:
        raise ValueError("Total duration must be greater than pre-fault duration.")
    n_lead = int(math.ceil(2e-3 * fs)) * k_over     # filter warm-up, rotated analytically at negative time
    n_tail = int(math.ceil(2e-3 * fs)) * k_over
    t_pre = n_pre * dt_out
    j_fault = n_pre * k_over                         # fine index of fault inception (t = t_pre)
    n_fine = n_out * k_over + n_tail
    t_axis = (np.arange(-n_lead, n_fine)) * dt

    print(f"--- Fault simulation: {flt['type'].upper()} at {net.xf:.3f} km of {cfg['length_km']:.1f} km, "
          f"Rf = {flt['resistance_ohm']:.3f} Ohm ---")
    print(f"Clarke domain: relative off-diagonal coupling of line and source matrices = {net.mod['coupling']:.2e}")
    print(f"Method: implicit Runge Kutta {args.order}, dt_int = {dt * 1e6:.3f} us ({k_over} per sample), dx = {args.dx} km")
    print(f"Output: {fs:.0f} Hz, {acq['bits']} bit, AA {acq['aa_mode']} (fc = {acq['aa_cutoff_ratio'] * fs:.0f} Hz), "
          f"{args.total_ms:.1f} ms total, {args.prefault_ms:.1f} ms pre-fault")

    # ---- 1. power flow and exact pre-fault profile -------------------------
    pf = solve_prefault(cfg, net.x_nodes)
    net.set_sources(pf["E_L"], pf["E_R"])

    sc_data = None
    emt_model = None
    if net.sc and getattr(args, "engine", "pde") == "emt":
        print("[Warning] The EMT reference engine does not support the series capacitor. It is ignored.")
    if getattr(args, "engine", "pde") == "emt":
        from . import emt_reference
        emt_model = emt_reference.EMTLineModel(cfg, net.xf, flt["type"], flt["resistance_ohm"], dt,
                                               pf["E_L"], pf["E_R"], t_pre)
        print(f"Engine: EMT type Bergeron reference, dt = {dt * 1e6:.2f} us, delays clamped to dt in {emt_model.n_clamped} modes")

    # ---- 2. pre-fault interval by phasor rotation, one step dT at a time ----
    term_ph = {"VL": pf["V_L"], "IL": pf["I_L"], "VR": pf["V_R"], "IR": -pf["I_R_out"]}
    if emt_model is not None:
        term_ph = emt_model.ph_term
    t_rot = t_axis[: n_lead + j_fault]
    pre = np.vstack([rotate_to_abc(term_ph[k], t_rot, w) for k in ("VL", "IL", "VR", "IR")])

    if args.self_check:
        self_check(net, pf, args, dt, j_fault)

    # ---- 3. PDE for the faulted network from the rotated state --------------
    n_pde = n_fine - j_fault
    if emt_model is not None:
        fault_part = emt_model.run(n_pde)
    else:
        A_fault = net.build_fault_matrix(flt["type"], flt["resistance_ohm"])
        gl = GaussLegendreTimeIntegrator(A_fault, dt, order=args.order)
        n_clear = int(round(flt["clear_ms"] * 1e-3 / dt)) if flt["clear_ms"] > 0 else None
        gl_clear = GaussLegendreTimeIntegrator(net.A_healthy, dt, order=args.order) if n_clear is not None else None
        g_f_abc = fault_conductance_abc(flt["type"], flt["resistance_ohm"])
        fault_idx = np.array([m * net.nv + net.fault_node for m in range(3)])
        i_f_peak, cleared_at = 0.0, None
        bank = instruments.ArresterBank(devs, net)
        scb = instruments.SeriesCapBank(devs["series"], net) if net.sc else None
        nonlin = [b for b in (bank if bank.active else None, scb) if b is not None]
        sc_closed = np.zeros((n_pde, 3), bool) if scb else None
        if scb:
            print("Series capacitor with MOV and bypass gap in service. Capacitor voltage is a PDE state. MOV by Strang splitting.")
        if bank.active and dt > 1.3e-6:
            print(f"[Note] Arresters in service with dt = {dt * 1e6:.2f} us. For quantitative arrester energy use --dt-int-us 1.25 or smaller.")
        if bank.active:
            print("Surge arresters in service: " + ", ".join(it["term"] for it in bank.items) +
                  ". Nonlinear node equation by Strang splitting with a backward Euler substep.")
        if n_clear is not None:
            print(f"Fault clearing requested at {flt['clear_ms']:.2f} ms after inception, at the next fault current zero.")
        n_start = args.startup_steps if args.startup_steps is not None else (6 if nonlin else 0)
        rd_fault = rd_clear = None
        if n_start > 0:
            rd_fault = GaussLegendreTimeIntegrator(A_fault, dt, order=5)
            rd_clear = GaussLegendreTimeIntegrator(net.A_healthy, dt, order=5)
            print(f"L stable start up: {n_start} Radau IIA steps after each switching event (inception, clearing).")
        y = net.initial_state(pf, t_pre)
        hist = np.empty((n_pde, net.n_state))
        t = t_pre
        for s in range(n_pde):
            hist[s] = y
            if scb:
                sc_closed[s] = scb.closed_now
            if n_clear is not None and cleared_at is None:
                i_f = np.max(np.abs(g_f_abc @ (net.T.T @ y[fault_idx])))
                i_f_peak = max(i_f_peak, i_f)
                # the breaker opens at the first fault current zero after the clearing time
                if s >= n_clear and i_f <= 0.005 * i_f_peak:
                    cleared_at = s
            g_now = gl_clear if cleared_at is not None else gl
            if n_start > 0:
                if s < n_start:
                    g_now = rd_fault
                elif cleared_at is not None and s - cleared_at < n_start:
                    g_now = rd_clear
            if nonlin:
                for b_ in nonlin:
                    b_.substep(y, 0.5 * dt)
                y = g_now.step(y, t, net.source_vector)
                for b_ in nonlin[::-1]:
                    b_.substep(y, 0.5 * dt)
            else:
                y = g_now.step(y, t, net.source_vector)
            t += dt
        fault_part = net.modal_to_abc(net.terminals_modal_series(hist))
        if n_clear is not None:
            if cleared_at is None:
                print("[Warning] The fault current had no zero crossing after the clearing time. The fault was not cleared.")
            else:
                print(f"Fault current interrupted at its first zero, {cleared_at * dt * 1e3:.3f} ms after inception.")
        if bank.active:
            for it in bank.items:
                idx = np.array([m * net.nv + it["node"] for m in range(3)])
                v_abc = net.T.T @ hist[:, idx].T
                i_arr = bank._i(it, v_abc)[0]
                rows = slice(3, 6) if it["term"] == "left" else slice(9, 12)
                fault_part[rows] -= i_arr                 # current into the line = source current minus arrester current
            print(bank.summary())
        if scb:
            vc_abc = net.T.T @ hist[:, net.sc["idx"]].T
            scb.items[0]["peak_v"] = float(np.max(np.abs(vc_abc)))
            print(scb.summary())
            sc_data = {"sc_vc": vc_abc, "sc_imov": scb.mov_current(vc_abc), "sc_closed": sc_closed.T,
                       "sc_iseg": net.T.T @ hist[:, 3 * net.nv + np.arange(3) * net.ni + net.sc["ks"]].T,
                       "sc_x_km": net.sc["x_sc"]}
    full = np.hstack([pre, fault_part])             # (12, n_lead + n_fine)
    full_primary = full.copy()
    full = apply_instrument_transformers(full, devs, cfg, term_ph, dt, t_axis[0])

    # ---- 4. measurement chain ---------------------------------------------
    primary_sampled = None
    if any(p["use"] for k in ("ct", "vt") for p in devs[k].values()):
        primary_sampled = sample_record(antialias(full_primary, fs, 1.0 / dt, acq["aa_cutoff_ratio"], acq["aa_mode"]),
                                        t_axis, n_out, fs, k_over, n_lead, 0.0, 0.0, np.random.default_rng(args.seed))
    filt = antialias(full, fs, 1.0 / dt, acq["aa_cutoff_ratio"], acq["aa_mode"])
    sampled = sample_record(filt, t_axis, n_out, fs, k_over, n_lead, acq["jitter_ns"] * 1e-9, acq["clock_ppm"], rng)

    v_rows = [0, 1, 2, 6, 7, 8]
    i_rows = [3, 4, 5, 9, 10, 11]
    counts = np.zeros(sampled.shape, dtype=np.int64)
    scales = np.zeros(12)

    def convert(rows, fs_cfg):
        peak = fs_cfg if fs_cfg > 0 else acq["headroom"] * np.max(np.abs(sampled[rows]))
        cnt, a = quantize(sampled[rows], acq["bits"], peak, acq["noise_lsb"], rng)
        counts[rows] = cnt
        scales[rows] = a
        return peak

    # one range for all phases of one IED
    peaks = {}
    for name, rows_v, rows_i in (("L", v_rows[:3], i_rows[:3]), ("R", v_rows[3:], i_rows[3:])):
        peaks[name] = (convert(rows_v, acq["v_fs"]), convert(rows_i, acq["i_fs"]))
    rec = counts * scales[:, None]
    err = rec - sampled
    snr = 20 * np.log10(np.sqrt(np.mean(sampled ** 2, axis=1)) / np.maximum(np.sqrt(np.mean(err ** 2, axis=1)), 1e-300))
    print(f"Converter ranges (peak): left V {peaks['L'][0]:.4g} V, I {peaks['L'][1]:.4g} A | "
          f"right V {peaks['R'][0]:.4g} V, I {peaks['R'][1]:.4g} A")
    print(f"Ideal full scale sine SNR = {6.02 * acq['bits'] + 1.76:.1f} dB. "
          f"Measured SNR on these records: {np.min(snr):.1f} to {np.max(snr):.1f} dB")

    # ---- 5. output --------------------------------------------------------
    t_nom = np.arange(n_out) / fs
    os.makedirs(args.out_dir, exist_ok=True)
    ft = flt["type"].upper().replace("-", "")
    tag_eng = (f"GL{args.order}" if isinstance(args.order, int) else str(args.order)) if args.engine == "pde" else "EMT"
    prefix = os.path.join(args.out_dir, f"fault_{ft}_{flt['location_km']:g}km_{tag_eng}_{int(fs)}Hz_{acq['bits']}bit")
    units = ["V"] * 3 + ["A"] * 3
    ph = ["A", "B", "C"] * 2
    if args.single_file:
        order = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
        names = ["VL_A", "VL_B", "VL_C", "IL_A", "IL_B", "IL_C", "VR_A", "VR_B", "VR_C", "IR_A", "IR_B", "IR_C"]
        write_comtrade_files(f"{prefix}_BOTH", "LINE_DUAL_END", f"GL{args.order}_SIM", cfg["freq"], fs, t_nom, names,
                             units * 2, ph * 2, counts[order], scales[order], acq["bits"], args.format, t_pre)
    else:
        names = ["VA", "VB", "VC", "IA", "IB", "IC"]
        for tag, rows in (("LEFT", slice(0, 6)), ("RIGHT", slice(6, 12))):
            write_comtrade_files(f"{prefix}_{tag}", f"TERMINAL_{tag}", f"GL{args.order}_{tag}", cfg["freq"], fs, t_nom,
                                 names, units, ph, counts[rows], scales[rows], acq["bits"], args.format, t_pre)
    try:
        from . import provenance
        provenance.write(f"{prefix}_provenance.json", tool="tfsim.simulator", cli_arguments={k: v for k, v in vars(args).items()},
                         config_file=args.xml, config_sha256=provenance.sha256(args.xml) if os.path.exists(args.xml) else None,
                         solver={"engine": args.engine, "gl_order": args.order, "dt_s": dt, "dx_km": args.dx,
                                 "startup_steps": getattr(args, "startup_steps", None)},
                         dataset={"fs_hz": fs, "bits": acq["bits"], "fault": dict(flt), "prefault_ms": args.prefault_ms})
    except Exception as exc:  # provenance must never break a simulation, but the failure is reported
        print(f"[Warning] provenance file not written: {exc}")
    if args.save_truth:
        np.savez(f"{prefix}_truth.npz", t=t_nom, data_ideal=sampled, data_quantised=rec, data_primary=(primary_sampled if primary_sampled is not None else sampled), fault_km=net.xf,
                 fault_type=flt["type"], rf=flt["resistance_ohm"], t_fault=t_pre,
                 **({**sc_data, "sc_t": t_pre + dt * np.arange(sc_data["sc_vc"].shape[1])} if sc_data else {}))
        print(f"[Saved] {prefix}_truth.npz")


def self_check(net, pf, args, dt, j_fault):
    """Healthy PDE from the rotated initial state against the exact phasor rotation."""
    gl = GaussLegendreTimeIntegrator(net.A_healthy, dt, order=args.order)
    y = net.initial_state(pf, 0.0)
    t = 0.0
    err = 0.0
    scale = 0.0
    for s in range(j_fault):
        y = gl.step(y, t, net.source_vector)
        t += dt
    exact = net.initial_state(pf, t)
    d = np.max(np.abs(y - exact))
    print(f"[Self check] healthy PDE after {t * 1e3:.2f} ms vs rotated exact solution: "
          f"max |dy| = {d:.3e}, relative to max |y| = {d / np.max(np.abs(exact)):.3e}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Three phase distributed line fault transient simulator (Clarke domain PDE, GL integration, IED acquisition model).")
    p.add_argument("--xml", default="network_config.xml", help="Network and acquisition XML")
    p.add_argument("--fault-type", default=None, help="A-G B-G C-G AB BC CA AB-G BC-G CA-G ABC ABC-G (default from XML)")
    p.add_argument("--fault-loc", type=float, default=None, help="Fault distance from the left terminal in km (default from XML)")
    p.add_argument("--rf", type=float, default=None, help=f"Fault resistance in Ohm, optional (default {DEFAULT_FAULT_RESISTANCE_OHM})")
    p.add_argument("--fs", type=float, default=None, help=f"Sampling rate in Hz, {FS_MIN_HZ:.0f} to {FS_MAX_HZ:.0f}")
    p.add_argument("--bits", type=int, default=None, choices=ALLOWED_BITS, help="ADC bits per sample, 16 or 24 (default 24)")
    p.add_argument("--aa", default=None, choices=["zerophase", "causal", "none"], help="Anti-alias filter mode")
    p.add_argument("--aa-cutoff", type=float, default=None, help="Anti-alias corner as a fraction of fs (below 0.5)")
    p.add_argument("--jitter-ns", type=float, default=None, help="RMS sampling time jitter in ns")
    p.add_argument("--clock-ppm", type=float, default=None, help="Sampling clock frequency offset in ppm")
    p.add_argument("--noise-lsb", type=float, default=None, help="RMS input noise before the quantiser in LSB")
    p.add_argument("--seed", type=int, default=1, help="Random seed for jitter and noise")
    p.add_argument("--order", type=lambda v: int(v) if v.isdigit() else v.upper(), default=4,
                   help="Integrator. 2, 4, 6 Gauss Legendre, 3 and 5 Radau IIA, or a name: GL2, GL4, GL6, RADAU3, RADAU5, LIIIA2, LIIIB2, LIIIC2, LIIIA4, LIIIB4, LIIIC4")
    p.add_argument("--prefault-ms", type=float, default=20.0, help="Pre-fault interval in ms, rotated analytically (default 20 ms)")
    p.add_argument("--total-ms", type=float, default=80.0, help="Total record length in ms")
    p.add_argument("--dx", type=float, default=0.5, help="Spatial cell size in km")
    p.add_argument("--dt-int-us", type=float, default=2.5, help="Target PDE time step in microseconds")
    p.add_argument("--format", default="auto", choices=["auto", "ascii", "binary32"], help="COMTRADE data format (auto: ascii for 16 bit, binary32 for 24 bit)")
    p.add_argument("--single-file", action="store_true", help="One 12 channel COMTRADE file")
    p.add_argument("--engine", choices=["pde", "emt"], default="pde",
                   help="pde: Gauss-Legendre telegrapher solver. emt: Bergeron/Dommel reference model (emt_reference.py)")
    p.add_argument("--clear-ms", type=float, default=None, help="Open the fault this many ms after inception (0 = never)")
    p.add_argument("--startup-steps", type=int, default=None,
                   help="Radau IIA (L stable) steps after each switching event. Default 0, or 6 when arresters are used")
    p.add_argument("--use-arresters", action="store_true", help="Switch on the surge arresters at both terminals")
    p.add_argument("--use-ct", action="store_true", help="Switch on the CT models (Jiles-Atherton) at both terminals")
    p.add_argument("--use-vt", action="store_true", help="Switch on the CVT models (ferroresonance) at both terminals")
    p.add_argument("--use-sc", action="store_true", help="Series capacitor with MOV and bypass gap on")
    p.add_argument("--sc-pos", type=float, default=None, help="Series capacitor position in km")
    p.add_argument("--sc-degree", type=float, default=None, help="Degree of compensation in percent")
    p.add_argument("--vt-fsc", action="store_true", help="Switch on the CVT ferroresonance suppression circuit")
    p.add_argument("--self-check", action="store_true", help="Compare healthy PDE with the rotated exact solution")
    p.add_argument("--save-truth", action="store_true", help="Save unquantised and quantised samples as .npz")
    p.add_argument("--out-dir", default="./comtrade_out", help="Output directory")
    run_simulation(p.parse_args(argv))


if __name__ == "__main__":
    main()
