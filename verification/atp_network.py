"""Independent check of the network model with ATP-EMTP.

The ATP data case is written here from the element data of the XML file (verification/case_om_6kV.xml),
with ATP's own models:
  * line: ATP constant parameter distributed line (Clarke model, -1/-2/-3 cards) from the sequence data,
    split at the fault position; R is lumped by ATP at the ends and in the middle of each section,
  * generator and YNd5 step up transformer: Thevenin equivalent seen from the 220 kV side.
      positive and negative sequence: Zt + Zg (220/6)^2, zero sequence: Zt (grounded YN, delta closes the
      zero sequence current), Zt from uk_pct and Pcu_pct. Coupled 51/52/53 branch cards.
      EMF: open circuit 220 kV voltage of the delta connected generator EMF of the tfsim power flow
      (the same input as the OpenModelica check), type 14 sources started in the steady state (TSTART < 0),
  * fault: time controlled switch at 20 ms to a resistor to ground,
  * terminal currents: measuring switches closed in the steady state.
ATP solves the steady state by its own phasor solution and integrates with the trapezoidal rule.

ATP itself is licensed through the ATP user groups and is not distributed with tfsim. Put the binary in
verification/atp/bin (Linux build, run in Docker) or run the written data case elsewhere and pass the .lis
or .pl4 output with --compare.

usage: python verification/atp_network.py [--write-only] [--dt-us 1] [--compare out.lis]
"""
import argparse
import cmath
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from tfsim import api, xmlconfig  # noqa: E402


def f6(x):
    """Number in a 6 column ATP field."""
    for fmt in ("{:.5g}", "{:.4g}", "{:.3g}", "{:.2e}", "{:.1e}"):
        s = fmt.format(x)
        if "e" not in s and "." not in s:
            s += "."
        s = s.replace("e+0", "E").replace("e-0", "E-").replace("e+", "E").replace("e-", "E-")
        if len(s) <= 6:
            return s.rjust(6)
    raise ValueError(f"{x} does not fit 6 columns")


def f10(x):
    """Number in a 10 column field with as many digits as fit."""
    for d in range(8, -1, -1):
        s = f"{x:.{d}f}"
        if len(s) <= 10 and (abs(x) >= 1e-3 or x == 0):
            return s.rjust(10)
    return f"{x:.3E}".rjust(10)


def f8(x):
    for s in (f"{x:.6g}", f"{x:.2E}"):
        if "." not in s and "E" not in s and "e" not in s:
            s += "."
        if len(s) <= 8:
            return s.rjust(8)
    raise ValueError(x)


def f12(x):
    return f"{x:.6E}".rjust(12)


def name(s):
    assert len(s) <= 6
    return s.ljust(6)


def element_data(path):
    """Generator, transformer and line data read directly from the XML file (not from the tfsim model)."""
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    f0 = float(root.find("System").get("frequency_hz", "50"))
    line = root.find("Line")
    seq = {k: {a: float(line.find(f"Sequence{k}").get(a)) for a in ("R", "L", "C")} for k in ("1", "0")}
    gens = {}
    for g in root.findall("Generator"):
        if g.get("use", "true") != "true":
            continue
        imp = g.find("Impedance")
        tr = g.find("Transformer")
        gens[g.get("side")] = {
            "id": g.get("id"), "kV": float(g.get("kV_ll")),
            "R1": float(imp.get("R1")), "X1": float(imp.get("X1")),
            "kV_hv": float(tr.get("kV_hv")), "kV_lv": float(tr.get("kV_lv")), "S": float(tr.get("S_MVA")),
            "uk": float(tr.get("uk_pct")) / 100, "pcu": float(tr.get("Pcu_pct", "0")) / 100,
            "group": tr.get("connection")}
    return f0, float(line.get("length_km")), seq, gens


def thevenin(g, f0):
    """Sequence impedances (ohm, mH) of generator plus transformer seen from the HV side."""
    zb = g["kV_hv"] ** 2 / g["S"]
    rt = g["pcu"] * zb
    xt = math.sqrt((g["uk"] * zb) ** 2 - rt ** 2)
    a2 = (g["kV_hv"] / g["kV_lv"]) ** 2
    r1, x1 = rt + g["R1"] * a2, xt + g["X1"] * a2
    w = 2 * math.pi * f0
    return {"R1": r1, "L1_mH": x1 / w * 1e3, "R0": rt, "L0_mH": xt / w * 1e3}


def hv_emf(e_lv, kV_hv, kV_lv):
    """Open circuit HV phase voltages of a YNd5 transformer fed by the LV phase EMFs e_lv (delta winding k
    across the LV terminals k-1 and k, as in the vector group definition)."""
    n = kV_hv / math.sqrt(3) / kV_lv
    return [n * (e_lv[k - 1] - e_lv[k]) for k in range(3)]


def data_case(path, sim, pf, x_km, rf, t_fault, dt, tmax):
    f0, L, seq, gens = element_data(path)
    out = ["BEGIN NEW DATA CASE",
           "C tfsim verification: A-G fault, written by verification/atp_network.py",
           "C  deltaT    Tmax    Xopt    Copt",
           f"{f8(dt)}{f8(tmax)}{'0.':>8}{'0.':>8}",
           f"{1:8d}{1:8d}{0:8d}{0:8d}{1:8d}{0:8d}{0:8d}{1:8d}{0:8d}",
           "C ---- branches"]
    ph = "ABC"
    for side, bus in (("left", "BL"), ("right", "BR")):
        g = gens[side]
        z = thevenin(g, f0)
        for k, card in enumerate(("51", "52", "53")):
            b1, b2 = name(f"E{bus}{ph[k]}"), name(f"S{bus}{ph[k]}")
            if k == 0:
                out.append(f"{card}{b1}{b2}{'':12}{f6(z['R0'])}{f12(z['L0_mH'])}")
            elif k == 1:
                out.append(f"{card}{b1}{b2}{'':12}{f6(z['R1'])}{f12(z['L1_mH'])}")
            else:
                out.append(f"{card}{b1}{b2}")
    # line sections: left terminal to the fault node and fault node to the right terminal
    for (a, b, length) in (("BL", "FN", x_km), ("FN", "BR", L - x_km)):
        for k, card in enumerate(("-1", "-2", "-3")):
            b1, b2 = name(f"{a}{ph[k]}"), name(f"{b}{ph[k]}")
            if k < 2:
                s = seq["0" if k == 0 else "1"]
                out.append(f"{card}{b1}{b2}{'':12}{f6(s['R'])}{f6(s['L'] * 1e3)}{f6(s['C'] * 1e6)}{f6(length)}"
                           f"{0:2d}{0:2d}")
            else:
                out.append(f"{card}{b1}{b2}")
    out.append(f"  {name('FR')}{'':18}{f6(rf)}{'':47}1")
    out += ["BLANK BRANCH", "C ---- switches: measuring switches at the terminals, fault switch"]
    for bus in ("BL", "BR"):
        for p in ph:
            out.append(f"  {name(f'S{bus}{p}')}{name(f'{bus}{p}')}{f10(-1.0)}{f10(1.0e3)}{'':45}1")
    out.append(f"  {name('FNA')}{name('FR')}{f10(t_fault)}{f10(1.0e3)}{'':45}1")
    out += ["BLANK SWITCH", "C ---- sources: EMF behind the Thevenin equivalents, steady state start"]
    for side, bus in (("left", "BL"), ("right", "BR")):
        g = gens[side]
        e_lv = pf["emf"][(side, g["id"])]
        e_hv = hv_emf(e_lv, g["kV_hv"], g["kV_lv"])
        for k in range(3):
            amp, ang = abs(e_hv[k]), math.degrees(cmath.phase(e_hv[k]))
            out.append(f"14{name(f'E{bus}{ph[k]}')}  {f10(amp)}{f10(f0)}{f10(ang)}{f10(0.0)}{f10(0.0)}"
                       f"{f10(-1.0)}{f10(1.0e3)}")
    out += ["BLANK SOURCE",
            "  " + "".join(name(f"{b}{p}") for b in ("BL", "BR") for p in ph) + name("FNA"),
            "BLANK OUTPUT", "BLANK PLOT", "BEGIN NEW DATA CASE", "BLANK"]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "case_om_6kV.xml"))
    ap.add_argument("--x-km", type=float, default=38.0)
    ap.add_argument("--rf", type=float, default=4.0)
    ap.add_argument("--dt-us", type=float, default=1.0)
    ap.add_argument("--window-ms", type=float, default=60.0)
    ap.add_argument("--out", default=os.path.join(HERE, "out", "atp"))
    ap.add_argument("--write-only", action="store_true")
    a = ap.parse_args(argv)
    sim = api.Simulator(a.config)
    pf = sim.power_flow(verbose=False)
    os.makedirs(a.out, exist_ok=True)
    deck = data_case(a.config, sim, pf, a.x_km, a.rf, 0.020, a.dt_us * 1e-6, a.window_ms * 1e-3)
    p = os.path.join(a.out, "tfsim_ag.atp")
    open(p, "w").write(deck)
    print(deck)
    print("written", p)


if __name__ == "__main__":
    main()
