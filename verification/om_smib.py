"""Generator and control verification against OpenIPSL (PSS/E models in Modelica, run in OpenModelica).

Case verification/case_smib.xml: G1 (6 kV, 200 MVA, GENROU with saturation, SEXS, TGOV1) feeds through its YNd5
transformer and the 200 km line into a strong 220 kV source. OpenIPSL builds the same system with its validated
PSS/E models (GENROU, SEXS, TGOV1) and a phasor network: the transformer as a series reactance, the line as the exact
equivalent pi at 50 Hz, the source as an infinite bus behind its impedance. tfsim solves the network with
electromagnetic transients; the two differ only by the network transients, which decay within a few cycles.

Disturbance: Vref step of +0.05 pu at 1 s (exciter input VOTHSG in OpenIPSL). Compared: torque Te, terminal voltage,
field voltage, speed, rotor angle and mechanical power, as deviations from the initial values.

The OpenIPSL library and the Modelica Standard Library are installed in verification/out/omlib (installPackage).

usage: python verification/om_smib.py [--duration 10] [--out verification/out/smib]
"""
import argparse
import cmath
import json
import math
import os
import subprocess
import sys
import time

import numpy as np
from scipy.optimize import fsolve

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api, network as N  # noqa: E402

IMAGE = "openmodelica/openmodelica:v1.24.4-minimal"
SB = 100e6


def network_pu(sim):
    """Phasor data of the case on 100 MVA (bus kV bases 6 and 220)."""
    cfg = sim.cfg
    w = cfg["omega"]
    sides = sim.model["scen"]["sides"]
    g1 = next(f for f in sides["left"]["feeders"] if f["name"] == "G1")
    g2 = next(f for f in sides["right"]["feeders"] if f["name"] == "G2")
    zb = 220e3 ** 2 / SB
    xf = g1["transformer"]
    xt = float(sim.model["elements"]["G1"]["spec"]["transformer"]["S_MVA"])
    el = sim.model["elements"]["G1"]
    uk = 0.12
    Zt = (N.R_ON / zb) + 1j * uk * SB / (xt * 1e6)
    s1 = cfg["seq1"]
    L = cfg["length_km"]
    z, y = s1["R"] + 1j * w * s1["L"], s1["G"] + 1j * w * s1["C"]
    zc, g = cmath.sqrt(z / y), cmath.sqrt(z * y)
    Zl = zc * cmath.sinh(g * L) / zb
    Yh = cmath.tanh(g * L / 2) / zc * zb

    def pi(d):                                         # exact equivalent pi of d km: series Z, half shunt Y (pu)
        return zc * cmath.sinh(g * d) / zb, cmath.tanh(g * d / 2) / zc * zb
    Zs = (g2["end"]["R1"] + N.R_ON + 1j * w * g2["end"]["L1"]) / zb
    return {"Zt": Zt, "Zl": Zl, "Yh": Yh, "Zs": Zs, "g1": g1, "g2": g2, "pi": pi, "L": L, "zb": zb}


def power_flow(nw, P1, V1, E2):
    """Positive sequence load flow: G1 PV at its terminal, E2 behind Zs is the reference."""
    def f(x):
        th1, v2r, v2i, v3r, v3i = x
        V = [V1 * cmath.exp(1j * th1), v2r + 1j * v2i, v3r + 1j * v3i]
        I12 = (V[0] - V[1]) / nw["Zt"]
        I23 = (V[1] - V[2]) / nw["Zl"]
        I34 = (V[2] - E2) / nw["Zs"]
        k2 = I12 - I23 - nw["Yh"] * V[1]
        k3 = I23 - I34 - nw["Yh"] * V[2]
        S1 = V[0] * np.conj(I12)
        return [S1.real - P1, k2.real, k2.imag, k3.real, k3.imag]
    x = fsolve(f, [0.3, 1, 0.1, 1, 0], xtol=1e-14)
    th1, v2r, v2i, v3r, v3i = x
    V = [V1 * cmath.exp(1j * th1), v2r + 1j * v2i, v3r + 1j * v3i]
    S1 = V[0] * np.conj((V[0] - V[1]) / nw["Zt"])
    return V, S1, max(abs(np.array(f(x))))


# ---------------------------------------------------------------------------------------------------------------
# control variants: tfsim XML elements and the OpenIPSL blocks with the same parameters
# ---------------------------------------------------------------------------------------------------------------
BIG = 99.0
VARIANTS = {
    "sexs_tgov1": {
        "exciter": {"type": "SEXS", "TA_TB": 0.1, "TB": 10, "K": 100, "TE": 0.1, "Emin": -10, "Emax": 10},
        "governor": {"type": "TGOV1", "R": 0.05, "T1": 0.5, "Vmax": 1.0, "Vmin": 0.0, "T2": 3.0, "T3": 10.0, "Dt": 0},
    },
    "st1a_pss2b_ieeeg1": {
        "exciter": {"type": "ST1A", "TR": 0.02, "TC": 0, "TB": 0, "TC1": 0, "TB1": 0, "KA": 200, "TA": 0.02,
                    "VAmax": 7, "VAmin": -6.4, "VImax": 0.5, "VImin": -0.5, "VRmax": 7, "VRmin": -6.4, "KC": 0.08,
                    "KF": 0, "TF": 1},
        "pss": {"type": "PSS2B", "Tw1": 2, "Tw2": 2, "T6": 0, "Tw3": 2, "Tw4": 0, "T7": 2, "Ks2": 0.25, "Ks3": 1,
                "T8": 0.5, "T9": 0.1, "M": 5, "N": 1, "Ks1": 20, "T1": 0.15, "T2": 0.03, "T3": 0.15, "T4": 0.03,
                "T10": 0, "T11": 0, "Vsmax": 0.1, "Vsmin": -0.1},
        "governor": {"type": "IEEEG1", "K": 20, "T1": 0, "T2": 0, "T3": 0.075, "Uo": 0.1, "Uc": -0.2, "Pmax": 1,
                     "Pmin": 0, "T4": 0.3, "K1": 0.3, "T5": 7, "K3": 0.4, "T6": 0.6, "K5": 0.3, "T7": 0, "K7": 0},
    },
    "ac1a_hygov": {
        "exciter": {"type": "AC1A", "TR": 0.02, "TB": 0, "TC": 0, "KA": 400, "TA": 0.02, "VAmax": 14.5, "VAmin": -14.5,
                    "TE": 0.8, "KF": 0.03, "TF": 1, "KC": 0.2, "KD": 0.38, "KE": 1, "E1": 4.18, "SE1": 0.1,
                    "E2": 3.14, "SE2": 0.03, "VRmax": 6.03, "VRmin": -5.43},
        "governor": {"type": "HYGOV", "R": 0.05, "r": 0.3, "Tr": 5, "Tf": 0.05, "Tg": 0.5, "VELM": 0.2, "Gmax": 1,
                     "Gmin": 0, "TW": 1.25, "At": 1.2, "Dturb": 0.2, "qNL": 0.08},
    },
    "ieeet1_gast": {
        "exciter": {"type": "IEEET1", "TR": 0.02, "KA": 200, "TA": 0.02, "VRmax": 6, "VRmin": -6, "KE": 1, "TE": 0.5,
                    "KF": 0.05, "TF": 1, "E1": 3.0, "SE1": 0.3, "E2": 2.25, "SE2": 0.1},
        "governor": {"type": "GAST", "R": 0.05, "T1": 0.4, "T2": 0.1, "T3": 3.0, "AT": 1.0, "KT": 2.0, "VMAX": 1.0,
                     "VMIN": 0.0, "Dturb": 0.0},
    },
}


def xml_element(tag, d):
    return f"<{tag} " + " ".join(f'{k}="{v}"' for k, v in d.items()) + " />"


def write_config(base, var, path):
    """case_smib.xml with the variant's controls in G1."""
    import re
    s = open(base).read()
    v = VARIANTS[var]
    s = re.sub(r"\n\s*<Exciter type=\"SEXS\" [^>]*/>", "\n    " + xml_element("Exciter", v["exciter"]), s, count=1)
    s = re.sub(r"\n\s*<Governor type=\"TGOV1\" [^>]*/>", "\n    " + xml_element("Governor", v["governor"])
               + ("\n    " + xml_element("PSS", v["pss"]) if "pss" in v else ""), s, count=1)
    open(path, "w").write(s)
    return path


def mo_exciter(e):
    t = e["type"]
    if t == "SEXS":
        return (f"OpenIPSL.Electrical.Controls.PSSE.ES.SEXS exc(T_AT_B = {e['TA_TB']}, T_B = {e['TB']}, K = {e['K']}, "
                f"T_E = {e['TE']}, E_MIN = {e['Emin']}, E_MAX = {e['Emax']})", {"VOEL": 0, "VUEL": 0})
    if t == "ST1A":                                    # no field current limiter (K_LR = 0) in tfsim
        return (f"OpenIPSL.Electrical.Controls.PSSE.ES.ESST1A exc(T_R = {e['TR']}, V_IMAX = {e['VImax']}, "
                f"V_IMIN = {e['VImin']}, T_C = {e['TC']}, T_B = {e['TB']}, T_C1 = {e['TC1']}, T_B1 = {e['TB1']}, "
                f"K_A = {e['KA']}, T_A = {e['TA']}, V_AMAX = {e['VAmax']}, V_AMIN = {e['VAmin']}, V_RMAX = {e['VRmax']}, "
                f"V_RMIN = {e['VRmin']}, K_C = {e['KC']}, K_F = {e['KF']}, T_F = {e['TF']}, K_LR = 0, I_LR = {BIG})",
                {"VOEL": BIG, "VUEL": 0, "VUEL2": -BIG, "VUEL3": -BIG, "VOTHSG2": 0})
    if t == "AC1A":
        return (f"OpenIPSL.Electrical.Controls.PSSE.ES.ESAC1A exc(T_R = {e['TR']}, T_B = {e['TB']}, T_C = {e['TC']}, "
                f"K_A = {e['KA']}, T_A = {e['TA']}, V_AMAX = {e['VAmax']}, V_AMIN = {e['VAmin']}, T_E = {e['TE']}, "
                f"K_F = {e['KF']}, T_F = {e['TF']}, K_C = {e['KC']}, K_D = {e['KD']}, K_E = {e['KE']}, E_1 = {e['E1']}, "
                f"E_2 = {e['E2']}, S_EE_1 = {e['SE1']}, S_EE_2 = {e['SE2']}, V_RMAX = {e['VRmax']}, V_RMIN = {e['VRmin']})",
                {"VOEL": BIG, "VUEL": -BIG})
    if t == "IEEET1":
        return (f"OpenIPSL.Electrical.Controls.PSSE.ES.IEEET1 exc(T_R = {e['TR']}, K_A = {e['KA']}, T_A = {e['TA']}, "
                f"V_RMAX = {e['VRmax']}, V_RMIN = {e['VRmin']}, K_E = {e['KE']}, T_E = {e['TE']}, K_F = {e['KF']}, "
                f"T_F = {e['TF']}, E_1 = {e['E1']}, S_EE_1 = {e['SE1']}, E_2 = {e['E2']}, S_EE_2 = {e['SE2']})",
                {"VOEL": 0, "VUEL": 0})
    raise ValueError(t)


def mo_governor(g, Pm0):
    t = g["type"]
    if t == "TGOV1":
        return (f"OpenIPSL.Electrical.Controls.PSSE.TG.TGOV1 gov(R = {g['R']}, D_t = {g['Dt']}, T_1 = {g['T1']}, "
                f"T_2 = {g['T2']}, T_3 = {g['T3']}, V_MAX = {g['Vmax']}, V_MIN = {g['Vmin']})", "base")
    if t == "HYGOV":
        return (f"OpenIPSL.Electrical.Controls.PSSE.TG.HYGOV gov(R = {g['R']}, r = {g['r']}, T_r = {g['Tr']}, "
                f"T_f = {g['Tf']}, T_g = {g['Tg']}, VELM = {g['VELM']}, G_MAX = {g['Gmax']}, G_MIN = {g['Gmin']}, "
                f"T_w = {g['TW']}, A_t = {g['At']}, D_turb = {g['Dturb']}, q_NL = {g['qNL']}, h0 = 1)", "base")
    if t == "GAST":
        return (f"OpenIPSL.Electrical.Controls.PSSE.TG.GAST gov(R = {g['R']}, T_1 = {g['T1']}, T_2 = {g['T2']}, "
                f"T_3 = {g['T3']}, AT = {g['AT']}, K_T = {g['KT']}, V_MAX = {g['VMAX']}, V_MIN = {g['VMIN']}, "
                f"D_turb = {g['Dturb']})", "base")
    if t == "IEEEG1":                                  # single shaft: PMECH = PMECH_HP + PMECH_LP, K2..K8 = 0
        return (f"OpenIPSL.Electrical.Controls.PSSE.TG.IEEEG1 gov(P0 = {float(Pm0)}, K = {g['K']}, T_1 = {g['T1']}, "
                f"T_2 = {g['T2']}, T_3 = {g['T3']}, U_o = {g['Uo']}, U_c = {g['Uc']}, P_MAX = {g['Pmax']}, "
                f"P_MIN = {g['Pmin']}, T_4 = {g['T4']}, K_1 = {g['K1']}, K_2 = 0, T_5 = {g['T5']}, K_3 = {g['K3']}, "
                f"K_4 = 0, T_6 = {g['T6']}, K_5 = {g['K5']}, K_6 = 0, T_7 = {g['T7']}, K_7 = {g['K7']}, K_8 = 0)", "ieeeg1")
    raise ValueError(t)


def mo_pss(p):
    # OpenIPSL's RampTrackingFilter realizes (1 + s T8) / (1 + s T9)^(M + 1) for N = 1 (one lag more than
    # IEEE 421.5), so M - 1 gives the standard filter of tfsim.
    lim = BIG
    return (f"OpenIPSL.Electrical.Controls.PSSE.PSS.PSS2B pss(T_w1 = {p['Tw1']}, T_w2 = {p['Tw2']}, T_6 = {p['T6']}, "
            f"T_w3 = {p['Tw3']}, T_w4 = {p['Tw4']}, T_7 = {p['T7']}, K_S2 = {p['Ks2']}, K_S3 = {p['Ks3']}, "
            f"T_8 = {p['T8']}, T_9 = {p['T9']}, K_S1 = {p['Ks1']}, T_1 = {p['T1']}, T_2 = {p['T2']}, T_3 = {p['T3']}, "
            f"T_4 = {p['T4']}, T_10 = {p['T10']}, T_11 = {p['T11']}, V_S1MAX = {lim}, V_S1MIN = {-lim}, "
            f"V_S2MAX = {lim}, V_S2MIN = {-lim}, V_STMAX = {p['Vsmax']}, V_STMIN = {p['Vsmin']}, "
            f"M = {int(p['M']) - 1}, N = {int(p['N'])})")


def modelica(nw, V, S1, E2, m, var, Pm0, step_t, step_v, fault):
    """fault: None or (x_km, R_pu, t1, t2) for a three phase fault on the line."""
    mm = {k: float(v) for k, v in m.items() if k != "model"}
    v = VARIANTS[var]
    exc, gates = mo_exciter(v["exciter"])
    gov, gkind = mo_governor(v["governor"], Pm0)
    x = fault[0] if fault else nw["L"] / 2
    Za, Ya = nw["pi"](x)
    Zb, Yb = nw["pi"](nw["L"] - x)
    VF = V[1] + (V[2] - V[1]) * x / nw["L"]           # start value only
    decl = [
        f"inner OpenIPSL.Electrical.SystemBase SysData(S_b = {SB}, fn = 50)",
        f"OpenIPSL.Electrical.Buses.Bus B1(V_b = 6e3, v_0 = {abs(V[0])}, angle_0 = {cmath.phase(V[0])})",
        f"OpenIPSL.Electrical.Buses.Bus B2(V_b = 220e3, v_0 = {abs(V[1])}, angle_0 = {cmath.phase(V[1])})",
        f"OpenIPSL.Electrical.Buses.Bus BF(V_b = 220e3, v_0 = {abs(VF)}, angle_0 = {cmath.phase(VF)})",
        f"OpenIPSL.Electrical.Buses.Bus B3(V_b = 220e3, v_0 = {abs(V[2])}, angle_0 = {cmath.phase(V[2])})",
        f"OpenIPSL.Electrical.Machines.PSSE.GENROU gen(V_b = 6e3, M_b = {nw['g1']['S_MVA'] * 1e6}, P_0 = {S1.real * SB}, "
        f"Q_0 = {S1.imag * SB}, v_0 = {abs(V[0])}, angle_0 = {cmath.phase(V[0])}, Tpd0 = {mm['Tdo_p']}, "
        f"Tppd0 = {mm['Tdo_pp']}, Tpq0 = {mm['Tqo_p']}, Tppq0 = {mm['Tqo_pp']}, H = {mm['H']}, D = {mm['D']}, "
        f"Xd = {mm['Xd']}, Xq = {mm['Xq']}, Xpd = {mm['Xdp']}, Xpq = {mm['Xqp']}, Xppd = {mm['Xpp']}, "
        f"Xppq = {mm['Xpp']}, Xl = {mm['Xl']}, S10 = {mm['S10']}, S12 = {mm['S12']}, R_a = {mm['Ra']})",
        exc, gov,
        f"OpenIPSL.Electrical.Branches.PwLine tr(R = {nw['Zt'].real}, X = {nw['Zt'].imag}, G = 0, B = 0)",
        f"OpenIPSL.Electrical.Branches.PwLine lna(R = {Za.real}, X = {Za.imag}, G = {Ya.real}, B = {Ya.imag})",
        f"OpenIPSL.Electrical.Branches.PwLine lnb(R = {Zb.real}, X = {Zb.imag}, G = {Yb.real}, B = {Yb.imag})",
        f"OpenIPSL.Electrical.Branches.PwLine src(R = {nw['Zs'].real}, X = {nw['Zs'].imag}, G = 0, B = 0)",
        f"OpenIPSL.Electrical.Buses.InfiniteBus inf(V_b = 220e3, v_0 = {abs(E2)}, angle_0 = 0)",
        f"Modelica.Blocks.Sources.Step vstep(height = {step_v}, startTime = {step_t})",
    ]
    conn = ["connect(gen.p, B1.p)", "connect(B1.p, tr.p)", "connect(tr.n, B2.p)", "connect(B2.p, lna.p)",
            "connect(lna.n, BF.p)", "connect(BF.p, lnb.p)", "connect(lnb.n, B3.p)", "connect(B3.p, src.p)",
            "connect(src.n, inf.p)", "connect(exc.EFD, gen.EFD)", "connect(gen.EFD0, exc.EFD0)",
            "connect(gen.ETERM, exc.ECOMP)", "connect(gen.XADIFD, exc.XADIFD)"]
    if v["exciter"]["type"] == "ST1A":
        conn.append("connect(gen.ETERM, exc.VT)")
    for k, val in gates.items():
        decl.append(f"Modelica.Blocks.Sources.Constant c{k}(k = {val})")
        conn.append(f"connect(c{k}.y, exc.{k})")
    if "pss" in v:
        decl += [mo_pss(v["pss"]), "Modelica.Blocks.Math.Add vs"]
        conn += ["connect(gen.SPEED, pss.V_S1)", "connect(gen.PELEC, pss.V_S2)", "connect(pss.VOTHSG, vs.u1)",
                 "connect(vstep.y, vs.u2)", "connect(vs.y, exc.VOTHSG)"]
    else:
        conn.append("connect(vstep.y, exc.VOTHSG)")
    if gkind == "base":
        conn += ["connect(gov.PMECH, gen.PMECH)", "connect(gen.SPEED, gov.SPEED)", "connect(gen.PMECH0, gov.PMECH0)"]
    else:
        decl.append("Modelica.Blocks.Math.Add pm")
        conn += ["connect(gen.SPEED, gov.SPEED_HP)", "connect(gov.PMECH_HP, pm.u1)", "connect(gov.PMECH_LP, pm.u2)",
                 "connect(pm.y, gen.PMECH)"]
    if fault:
        decl.append(f"OpenIPSL.Electrical.Events.PwFault flt(R = {fault[1]}, X = 0, t1 = {fault[2]}, t2 = {fault[3]})")
        conn.append("connect(flt.p, BF.p)")
    return ("model SMIB\n" + "".join(f"  {d};\n" for d in decl) + "equation\n" + "".join(f"  {c};\n" for c in conn)
            + "end SMIB;\n")


def run_om(work, mo, stop, tol=1e-8, n_out=10000):
    os.makedirs(work, exist_ok=True)
    open(os.path.join(work, "SMIB.mo"), "w").write(mo)
    mos = ('setCommandLineOptions("-d=evaluateAllParameters"); loadModel(Modelica); loadModel(OpenIPSL); getErrorString();\n'
           'loadFile("SMIB.mo"); getErrorString();\n'
           f'res := simulate(SMIB, stopTime={stop}, numberOfIntervals={n_out}, tolerance={tol}, method="dassl", '
           'outputFormat="csv", variableFilter="time|gen.Te|gen.ETERM|gen.EFD|gen.SPEED|gen.delta|gen.PMECH|gen.Q|gen.P");'
           ' getErrorString();\nprint(res.messages);\n')
    open(os.path.join(work, "run.mos"), "w").write(mos)
    lib = os.path.join(HERE, "out", "omlib")
    for f in ("SMIB_res.csv",):
        if os.path.exists(os.path.join(work, f)):
            os.remove(os.path.join(work, f))
    t0 = time.time()
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/work", "-v", f"{lib}/.openmodelica:/root/.openmodelica",
                        "-w", "/work", "-e", "HOME=/root", IMAGE, "omc", "run.mos"], capture_output=True, text=True)
    open(os.path.join(work, "omc.log"), "w").write(r.stdout + r.stderr)
    csv = os.path.join(work, "SMIB_res.csv")
    if not os.path.exists(csv):
        raise SystemExit("OpenModelica failed, see " + os.path.join(work, "omc.log"))
    import csv as _csv
    with open(csv) as fh:
        hdr = next(_csv.reader(fh))
    d = np.loadtxt(csv, delimiter=",", skiprows=1)
    return {h: d[:, j] for j, h in enumerate(hdr)}, time.time() - t0


def compare(c, om, t_from, out, wall):
    pairs = {"Te": (c["Pe"], om["gen.Te"]), "Vt": (c["vt"], om["gen.ETERM"]), "Efd": (c["Efd"], om["gen.EFD"]),
             "speed": (c["dw"], om["gen.SPEED"]), "delta": (c["delta"], om["gen.delta"]),
             "Pm": (c["Pm"], om["gen.PMECH"])}
    rows = dict(wall)
    save = {"t_tfsim": c["t"], "t_om": om["time"]}
    print(f"{'signal':6s} {'initial tfsim':>14s} {'initial OM':>12s} {'max change':>11s} {'max diff':>10s} {'rel':>8s} {'rms rel':>8s}")
    for k, (x, yv) in pairs.items():
        xi = np.interp(om["time"], c["t"], x - x[0])
        yd = yv - yv[0]
        sel = om["time"] > t_from
        scale = max(np.max(np.abs(yd)), 1e-12)
        diff = float(np.max(np.abs(xi[sel] - yd[sel])))
        rms = float(np.sqrt(np.mean((xi[sel] - yd[sel]) ** 2)))
        rows[k] = {"tfsim0": float(x[0]), "om0": float(yv[0]), "max_change": float(scale), "max_diff": diff,
                   "rel": diff / scale, "rms_rel": rms / scale}
        save[k + "_tfsim"], save[k + "_om"] = x, yv
        print(f"{k:6s} {x[0]:14.6f} {yv[0]:12.6f} {scale:11.3e} {diff:10.2e} {diff / scale:8.2e} {rms / scale:8.2e}")
    json.dump(rows, open(os.path.join(out, "smib.json"), "w"), indent=1)
    np.savez_compressed(os.path.join(out, "smib.npz"), **save)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "case_smib.xml"))
    ap.add_argument("--variant", default="sexs_tgov1", choices=list(VARIANTS) + ["all"])
    ap.add_argument("--duration", type=float, default=10.0)
    ap.add_argument("--step-t", type=float, default=1.0)
    ap.add_argument("--step-v", type=float, default=0.05)
    ap.add_argument("--fault", default=None, help="three phase fault 'x_km,R_ohm,t1_s,t2_s' instead of the Vref step")
    ap.add_argument("--dt-us", type=float, default=50.0)
    ap.add_argument("--out", default=os.path.join(HERE, "out", "smib"))
    a = ap.parse_args()
    variants = list(VARIANTS) if a.variant == "all" else [a.variant]
    summary = {}
    for var in variants:
        out = os.path.abspath(os.path.join(a.out, var + ("_fault" if a.fault else "")))
        os.makedirs(out, exist_ok=True)
        print(f"== {var}{' fault ' + a.fault if a.fault else ''}")
        sim = api.Simulator(write_config(a.config, var, os.path.join(out, "case.xml")))
        nw = network_pu(sim)
        pf = sim.power_flow(verbose=False)
        rep = {r["id"]: r for r in pf["report"]}
        E2 = rep["G2"]["E_pu"]
        V, S1, mis = power_flow(nw, rep["G1"]["P_term_MW"] * 1e6 / SB, rep["G1"]["V_term_pu"], E2)
        g = nw["g1"]["gen"]
        Mb = nw["g1"]["S_MVA"] * 1e6
        zb6 = 6e3 ** 2 / Mb
        m = dict(g["machine"], Xpp=sim.cfg["omega"] * nw["g1"]["end"]["L1"] / zb6, Ra=nw["g1"]["end"]["R1"] / zb6)
        Imb = abs(S1) / abs(V[0]) * SB / Mb
        Pm0 = S1.real * SB / Mb + m["Ra"] * Imb ** 2
        fault, step_v, trips, t_from = None, a.step_v, f"G1.Vref+{a.step_v} {a.step_t * 1e3}", a.step_t + 0.1
        if a.fault:
            xk, rf, t1, t2 = (float(q) for q in a.fault.split(","))
            fault, step_v = (xk, rf / nw["zb"], t1, t2), 0.0
            trips, t_from = f"S4 {t1 * 1e3}; S4 {t2 * 1e3}", t2 + 0.1
        mo = modelica(nw, V, S1, E2, m, var, Pm0, a.step_t, step_v, fault)
        om, wall_om = run_om(os.path.join(out, "om"), mo, a.duration)
        t0 = time.time()
        kw = dict(fault="ABC-G", x_km=fault[0], rf=float(a.fault.split(",")[1])) if fault else {}
        res = sim.run(trips=trips, duration_ms=a.duration * 1e3, dt_us=a.dt_us, t_start_ms=0, verbose=False, **kw)
        wall_tf = time.time() - t0
        rows = compare(res.raw["ctl"]["left.G1"], om, t_from, out,
                       {"wall_tfsim_s": wall_tf, "wall_om_s": wall_om, "Q1_phasor_MVar": S1.imag * 100,
                        "Q1_tfsim_MVar": rep["G1"]["Q_term_MVar"], "pf_mismatch": mis, "compared_from_s": t_from})
        summary[var] = {k: {"rel": v["rel"], "rms_rel": v["rms_rel"]} for k, v in rows.items() if isinstance(v, dict)}
        print(f"wall time tfsim {wall_tf:.1f} s, OpenModelica {wall_om:.1f} s (with compilation)")
    json.dump(summary, open(os.path.join(os.path.abspath(a.out), "summary" + ("_fault" if a.fault else "") + ".json"),
                            "w"), indent=1)


if __name__ == "__main__":
    main()
