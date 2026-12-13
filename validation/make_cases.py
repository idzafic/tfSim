"""Writes the validation cases (validation/cases/*.xml) from the GUI default network (validation/gui_default.xml,
the network of "New simulation" in tfsimGUI: G1 SLACK, G2 PV at -100 MW, loads L1 and L2, IBRs off).
Each case changes the devices, the grounding and the fault. Rerun after editing: python validation/make_cases.py"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = open(os.path.join(HERE, "gui_default.xml")).read()


def sub(s, pat, rep, count=1):
    out, n = re.subn(pat, rep, s, count=count, flags=re.S)
    if n == 0:
        raise ValueError(f"pattern not found: {pat}")
    return out


def fault(s, ftype, x_km, r, trips, duration=200):
    s = sub(s, r'<Fault type="[^"]*" location_km="[^"]*"', f'<Fault type="{ftype}" location_km="{x_km}"')
    s = sub(s, r'(<Resistor id="S4" use="true") R_ohm="[^"]*"', rf'\1 R_ohm="{r}"')
    s = sub(s, r"<Trips>[^<]*</Trips>", f"<Trips>{trips}</Trips>")
    s = sub(s, r'<Simulation duration_ms="[^"]*"', f'<Simulation duration_ms="{duration}"')
    return s


def gen(s, gid, attr_pat, rep):
    return sub(s, rf'(<Generator id="{gid}".*?)' + attr_pat, r"\1" + rep)


def element_block(s, tag, ident, pat, rep):
    return sub(s, rf'(<{tag} id="{ident}".*?</{tag}>)', lambda m: re.sub(pat, rep, m.group(1), count=1, flags=re.S))


CASES = {}

# 1. the GUI default: single phase fault, cleared at current zeros
CASES["c1_gui_default_ag"] = fault(BASE, "A-G", 38, 4, "S4 20; S4 120")

# 2. both generators with fixed voltage and angle, phase to phase fault far out
s = gen(BASE, "G2", r'bus_type="PV" V_pu="1.0" angle_deg="0" P_MW="-100"', 'bus_type="SLACK" V_pu="0.98" angle_deg="-10"')
CASES["c2_two_slack_bc"] = fault(s, "BC", 150, 1, "S4 20", 120)

# 3. pi sections (cable like, with capacitance) on G1 and L2, magnetizing current 2 %, three phase to ground fault
s = element_block(BASE, "Generator", "G1", r'<Pi use="false"[^/]*/>',
                  '<Pi use="true" R1="0.35" X1="2.9" B1_uS="40" R0="2.8" X0="9.7" B0_uS="25" />')
s = element_block(s, "Load", "L2", r'<Pi use="false"[^/]*/>', '<Pi use="true" R1="0.8" X1="4.0" B1_uS="30" />')
s = element_block(s, "Load", "L1", r'i0_pct="0.5"', 'i0_pct="2"')
CASES["c3_pi_magnetizing_abcg"] = fault(s, "ABC-G", 100, 0.5, "S4 20; S4 100", 160)

# 4. generator step up transformers grounded through 40 Ohm, double phase to ground fault
s = BASE
for g in ("G1", "G2"):
    s = element_block(s, "Generator", g, r'<Neutral side="hv" Rn="0" Xn="0" />', '<Neutral side="hv" type="impedance" Rn="40" Xn="0" />')
CASES["c4_impedance_grounded_bcg"] = fault(s, "BC-G", 60, 2, "S4 20; S4 110", 160)

# 5. Petersen coils on both HV neutrals, single phase fault
s = BASE
for g in ("G1", "G2"):
    s = element_block(s, "Generator", g, r'<Neutral side="hv" Rn="0" Xn="0" />',
                      '<Neutral side="hv" type="petersen" detuning_pct="10" Q="50" share="0.5" />')
CASES["c5_petersen_ag"] = fault(s, "A-G", 60, 10, "S4 20", 200)

# 6. isolated network: delta windings on the line side (Dyn5), loads on the line delta too
s = BASE
for g in ("G1", "G2"):
    s = element_block(s, "Generator", g, r'connection="YNd5"(.*?)>\s*<Neutral side="hv" Rn="0" Xn="0" />\s*</Transformer>',
                      r'connection="Dyn5"\1/>')
CASES["c6_isolated_delta_ag"] = fault(s, "A-G", 38, 4, "S4 20", 160)

# 7. series capacitor 40 % at mid line (MOV and gap set out of reach: linear), double phase to ground fault beyond it
s = sub(BASE, r'<SeriesCompensation use="false"(.*?)k_prot="2.3"(.*?)gap_use="true"',
        r'<SeriesCompensation use="true"\1k_prot="20"\2gap_use="false"')
CASES["c7_series_cap_abg"] = fault(s, "AB-G", 150, 1, "S4 20; S4 100", 160)

# 8. ungrounded three phase fault close to the left terminal, light load on the right only
s = element_block(BASE, "Load", "L1", r'use="true"', 'use="false"')
CASES["c8_abc_near_left"] = fault(s, "ABC", 10, 1, "S4 20", 100)

if __name__ == "__main__":
    os.makedirs(os.path.join(HERE, "cases"), exist_ok=True)
    for k, v in CASES.items():
        v = v.replace('(default network of "New simulation" in tfsimGUI',
                      f'(validation case {k}, made by validation/make_cases.py from the default network of "New simulation" in tfsimGUI')
        open(os.path.join(HERE, "cases", k + ".xml"), "w").write(v)
        print("written", k)
