"""Test networks for the fault locator, built from the bundled tfSim network (220 kV, 200 km line).

Each configuration switches sources and loads on and off in the tfSim XML and writes a new XML file.
The simulator is used as a library only. COMTRADE records are written by the tfSim IED model.
"""
import copy
import os
import xml.etree.ElementTree as ET
from importlib import resources

import tfsim

BASE_XML = str(resources.files("tfsim") / "data" / "tfsim_network.xml")

# name: (description, edits). Edits: element id -> attribute dict. "use" switches an element.
CONFIGS = {
    "SG-SG": ("Synchronous generators at both terminals", {
        "G1": {"use": "true"}, "G2": {"use": "true", "P_MW": "-100"}}),
    "SG": ("Synchronous generator at the left terminal, passive load at the right terminal", {
        "G1": {"use": "true"}, "G2": {"use": "false"}, "L2": {"use": "true", "P_MW": "60", "Q_MVar": "15"}}),
    "SG-IBR": ("Synchronous generator left, grid following IBR and load right", {
        "G1": {"use": "true"}, "G2": {"use": "false"},
        "I2": {"use": "true", "mode": "gfl", "P_MW": "40", "S_MVA": "60"}, "L2": {"use": "true", "P_MW": "80", "Q_MVar": "20"}}),
    "IBR": ("Grid forming IBR left, passive load right", {
        "G1": {"use": "false"}, "G2": {"use": "false"},
        "I1": {"use": "true", "mode": "gfm", "P_MW": "60", "S_MVA": "100"}, "L2": {"use": "true", "P_MW": "60", "Q_MVar": "15"}}),
    "IBR-IBR": ("Grid forming IBR left, grid following IBR and load right", {
        "G1": {"use": "false"}, "G2": {"use": "false"},
        "I1": {"use": "true", "mode": "gfm", "P_MW": "40", "S_MVA": "100"},
        "I2": {"use": "true", "mode": "gfl", "P_MW": "30", "S_MVA": "60"}, "L2": {"use": "true", "P_MW": "60", "Q_MVar": "15"}}),
    "MIX": ("Synchronous generators and IBRs at both terminals, loads", {
        "G1": {"use": "true"}, "G2": {"use": "true", "P_MW": "-40"},
        "I1": {"use": "true", "mode": "gfl", "P_MW": "40", "S_MVA": "60"},
        "I2": {"use": "true", "mode": "gfl", "P_MW": "30", "S_MVA": "60"},
        "L1": {"use": "true"}, "L2": {"use": "true"}}),
    "NL": ("SG-IBR with a six pulse rectifier load and a harmonic and interharmonic source", {
        "G1": {"use": "true"}, "G2": {"use": "false"},
        "I2": {"use": "true", "mode": "gfl", "P_MW": "40", "S_MVA": "60"}, "L2": {"use": "true", "P_MW": "60", "Q_MVar": "15"},
        "@RectifierLoad:right": {"use": "true", "P_MW": "20"},
        "@HarmonicLoad:left": {"use": "true", "I1_A_peak": "150", "ih1_hz": "175", "ih1": "0.03",
                               "ih2_hz": "315", "ih2": "0.02"}}),
}
# IBR control in all IBR cases: dual sequence control is a separate option (neg_seq)
NEG_SEQ_VARIANT = "IBR-IBR-NS"


# ---- additional studies --------------------------------------------------------------------------------------
# Tower geometries of 220 kV lines for the line study (model="geometry", transposed, frequency dependent).
_ACSR490 = dict(r_out_mm="15.3", r_in_mm="5.2", R_dc_ohm_per_km="0.059")
_ACSR240x2 = dict(r_out_mm="10.9", r_in_mm="3.6", R_dc_ohm_per_km="0.119", n_bundle="2", d_bundle_m="0.4")
_SW = dict(r_out_mm="5.5", R_dc_ohm_per_km="3.5")
LINE_TYPES = {
    "T1": ("horizontal tower, ACSR 490/65, two shield wires",
           [("Conductor", dict(phase="A", x="-7", y="15", **_ACSR490)), ("Conductor", dict(phase="B", x="0", y="15", **_ACSR490)),
            ("Conductor", dict(phase="C", x="7", y="15", **_ACSR490)),
            ("ShieldWire", dict(x="-4", y="22", **_SW)), ("ShieldWire", dict(x="4", y="22", **_SW))]),
    "T2": ("horizontal tower, twin bundle 2 x ACSR 240/40, two shield wires",
           [("Conductor", dict(phase="A", x="-7.5", y="16", **_ACSR240x2)), ("Conductor", dict(phase="B", x="0", y="16", **_ACSR240x2)),
            ("Conductor", dict(phase="C", x="7.5", y="16", **_ACSR240x2)),
            ("ShieldWire", dict(x="-4.5", y="23", **_SW)), ("ShieldWire", dict(x="4.5", y="23", **_SW))]),
    "T3": ("triangular tower, ACSR 490/65, one shield wire",
           [("Conductor", dict(phase="A", x="-5", y="16", **_ACSR490)), ("Conductor", dict(phase="B", x="5", y="16", **_ACSR490)),
            ("Conductor", dict(phase="C", x="0", y="22", **_ACSR490)), ("ShieldWire", dict(x="0", y="28", **_SW))]),
}
LINE_LENGTHS = (50, 100, 200, 300)

_IBR_IBR = dict(CONFIGS["IBR-IBR"][1])
_SG_IBR = dict(CONFIGS["SG-IBR"][1])
_SG_SG = dict(CONFIGS["SG-SG"][1])
# CT with a small core and remanence: saturates a few milliseconds after the inception of a close in fault
CT_SAT = {"use": "true", "primary_A": "1200", "secondary_A": "5", "burden_ohm": "2", "core_area_m2": "0.0006",
          "remanence_pu": "0.6"}
EXTRA = {
    "GFM-GFL": ("Grid forming IBR left, grid following IBR right (IBR-IBR)", _IBR_IBR),
    "GFM-GFM": ("Grid forming IBRs at both ends", {**_IBR_IBR, "I2": {**_IBR_IBR["I2"], "mode": "gfm"}}),
    "NO-FRT": ("IBR-IBR, grid following IBR without reactive current injection", {**_IBR_IBR, "I2/Control": {"k_frt": "0"}}),
    "FRT-4": ("IBR-IBR, grid following IBR with reactive current gain 4", {**_IBR_IBR, "I2/Control": {"k_frt": "4"}}),
    "DSC": ("IBR-IBR, grid following IBR with dual sequence control", {**_IBR_IBR, "I2/Control": {"neg_seq": "true"}}),
    "WEAK": ("IBR-IBR, weak infeed: grid following IBR of 15 MVA", {**_IBR_IBR, "I2": {**_IBR_IBR["I2"], "P_MW": "10", "S_MVA": "15"}}),
    "CABLE": ("IBR-IBR, grid following IBR behind a 40 km 220 kV export cable",
              {**_IBR_IBR, "I2/Pi": {"use": "true", "R1": "1.2", "X1": "4.8", "B1_uS": "2262", "R0": "4.0", "X0": "2.4", "B0_uS": "2262"}}),
    "IH": ("IBR-IBR with interharmonic emission at the right terminal (90, 175 and 230 Hz)",
           {**_IBR_IBR, "@HarmonicLoad:right": {"use": "true", "I1_A_peak": "100", "ih1_hz": "90", "ih1": "0.05",
                                                 "ih2_hz": "175", "ih2": "0.04", "ih3_hz": "230", "ih3": "0.03"}}),
    "CT-SAT": ("SG-SG with saturating CTs at both ends", {**_SG_SG, "@CurrentTransformer:left": CT_SAT,
                                                          "@CurrentTransformer:right": CT_SAT}),
    "SC-0": ("SG-IBR, 40 percent series compensation at the left line end", {**_SG_IBR, "SC": {"position_km": "0"}}),
    "SC-50": ("SG-IBR, 40 percent series compensation at mid line", {**_SG_IBR, "SC": {"position_km": "100"}}),
}
# High impedance fault (tree contact): the fault resistance (400 ohm, given as rf) conducts only above 40 kV and
# goes out below 2 A, so the current is distorted and intermittent. Arcing fault: Kizilcay arc model (switch S5).
_PET = {"type": "petersen", "side": "hv", "detuning_pct": "5", "Q": "20", "share": "0.5"}
EXTRA.update({
    "HIF": ("SG-IBR, high impedance fault (tree contact): 400 ohm, ignition above 40 kV",
            {**_SG_IBR, "S4/Hysteresis": {"ignite_kV": "40", "extinguish_A": "2", "reignite_kV": "40", "recovery_kV_per_ms": "0"}}),
    "ARC": ("SG-IBR, arcing fault (Kizilcay arc model)", {**_SG_IBR, "S5": {"use": "true"}}),
    "PET": ("SG-SG, resonant grounding: Petersen coils at both generator transformers",
            {**_SG_SG, "G1/Transformer/Neutral": _PET, "G2/Transformer/Neutral": _PET}),
})
FAULT_SWITCH = {"ARC": "S5"}

# ---- distribution network: 20 kV untransposed overhead line, 20 km, substation (grid equivalent behind a
# 20/6 kV transformer whose 20 kV star point sets the grounding) at S, grid forming battery storage and load at R.
_ACSR95 = dict(r_out_mm="6.8", r_in_mm="2.1", R_dc_ohm_per_km="0.306")
DIST_LINE = [("Conductor", dict(phase="A", x="-1.2", y="10", **_ACSR95)), ("Conductor", dict(phase="B", x="0", y="10.8", **_ACSR95)),
             ("Conductor", dict(phase="C", x="1.2", y="10", **_ACSR95))]
DIST_KM = 20
DIST_GROUNDING = {"ISO": {"type": "isolated"}, "PET": {"type": "petersen", "detuning_pct": "5", "Q": "20", "share": "1"},
                  "RES": {"type": "impedance", "Rn": "40", "Xn": "0"}}
DIST_HIF = {"ignite_kV": "6", "extinguish_A": "1", "reignite_kV": "6", "recovery_kV_per_ms": "0"}


def _dist_edits(g, hif=False):
    e = {"DLINE": {"length_km": str(DIST_KM)},
         "G1": {"use": "true", "S_MVA": "40"},
         "G1/Impedance": {"R1": "0.018", "X1": "0.27", "R2": "0.018", "X2": "0.27", "R0": "0.009", "X0": "0.09"},
         "G1/Transformer": {"kV_hv": "20", "kV_lv": "6", "S_MVA": "40", "connection": "YNd5", "uk_pct": "10"},
         "G1/Transformer/Neutral": {"side": "hv", **DIST_GROUNDING[g]},
         # other feeders of the substation: 4.6 uF per phase to ground (capacitive earth fault current 50 A)
         "G1/Pi": {"use": "true", "R1": "0.01", "X1": "0.05", "B1_uS": "1445", "R0": "0.01", "X0": "0.05", "B0_uS": "1445"},
         "G2": {"use": "false"},
         "I2": {"use": "true", "mode": "gfm", "P_MW": "4", "S_MVA": "6"},
         "I2/Transformer": {"kV_hv": "20", "connection": "Dyn11", "S_MVA": "6", "uk_pct": "6"},
         "L2": {"use": "true", "kV_ll": "0.4", "P_MW": "6", "Q_MVar": "1.5"},
         "L2/Transformer": {"kV_hv": "20", "kV_lv": "0.4", "S_MVA": "10", "connection": "Dyn11", "uk_pct": "6"}}
    for off in ("G2", "I1", "L1"):                 # unused elements still need a transformer to the 20 kV bus
        e[f"{off}/Transformer"] = {"kV_hv": "20"}
    if hif:
        e["S4/Hysteresis"] = DIST_HIF
    return e


for _g in DIST_GROUNDING:
    EXTRA[f"DN-{_g}"] = (f"20 kV distribution line, untransposed, 20 km, {_g} grounding, grid forming battery and load at R", _dist_edits(_g))
    EXTRA[f"DN-{_g}-HIF"] = (f"DN-{_g} with a high impedance fault igniting above 6 kV", _dist_edits(_g, True))
SC_BASE = {"use": "true", "degree_pct": "40", "I_rated_A": "1500", "k_prot": "2.3", "gap_use": "false", "E_max_kJ": "1e9"}


def config_edits(cfg_name: str):
    """Edits of a named configuration. LN-<type>-<km> is SG-IBR on a geometry line of that type and length."""
    if cfg_name in CONFIGS:
        return CONFIGS[cfg_name][1]
    if cfg_name in EXTRA:
        return EXTRA[cfg_name][1]
    if cfg_name.startswith("LN-"):
        _, typ, km = cfg_name.split("-")
        return {**_SG_IBR, "LINE": {"type": typ, "length_km": km}}
    raise KeyError(cfg_name)


def _set_line(root, typ, length_km, fd=True):
    ln = root.find("Line")
    for el in list(ln):
        if el.tag in ("Conductor", "ShieldWire", "FrequencyDependence"):
            ln.remove(el)
    for tag, a in LINE_TYPES[typ][1]:
        e = ET.SubElement(ln, tag)
        for k, v in a.items():
            e.set(k, v)
    e = ET.SubElement(ln, "FrequencyDependence")
    for k, v in dict(use="true" if fd else "false", f_min_hz="20", f_max_hz="1e5", n_poles="10").items():
        e.set(k, v)
    ln.set("model", "geometry")
    ln.set("length_km", str(length_km))


def build_xml(cfg_name: str, out_path: str, neg_seq: bool = False, ibr_ctrl: dict = None) -> str:
    """Write the XML file of one configuration."""
    tree = ET.parse(BASE_XML)
    root = tree.getroot()
    edits = config_edits(cfg_name)
    by_id = {el.get("id"): el for el in root.iter() if el.get("id")}
    # everything that is not named is switched off (except the line and the fault)
    for el in root:
        if el.tag in ("Generator", "IBR", "Load"):
            el.set("use", "false")
    devs = root.find("Devices")
    for key, attrs in edits.items():
        if key == "LINE":
            _set_line(root, attrs["type"], attrs["length_km"])
            continue
        if key == "DLINE":
            # untransposed pole line as full phase matrices at 50 Hz (constant parameters, earth return included)
            import math
            import numpy as np
            from tfsim import linegeom
            conds = [{"x": float(a["x"]), "y": float(a["y"]), "r_out": float(a["r_out_mm"]) / 1e3, "r_in": float(a["r_in_mm"]) / 1e3,
                      "R_dc": float(a["R_dc_ohm_per_km"]) / 1e3, "n_bundle": 1, "d_bundle": 0.0, "shield": False}
                     for _, a in DIST_LINE]
            geom = linegeom.LineGeometry(conds, 100.0)
            w = 2 * math.pi * 50.0
            Z = geom.z_matrix(w) * 1e3
            mats = {"R": Z.real, "L": Z.imag / w, "G": 1e-8 * np.eye(3), "C": geom.c_matrix().real * 1e3}
            ln = root.find("Line")
            for el in list(ln):
                if el.tag in ("Conductor", "ShieldWire", "FrequencyDependence", "PhaseMatrices"):
                    ln.remove(el)
            pm = ET.SubElement(ln, "PhaseMatrices")
            for k, m in mats.items():
                m = 0.5 * (m + m.T)
                ET.SubElement(pm, k).text = " ".join(f"{v:.10e}" for v in m.ravel())
            ln.set("model", "phase"); ln.set("transposed", "false"); ln.set("kV_ll", "20")
            ln.set("length_km", attrs["length_km"])
            continue
        if key == "SC":
            sc = devs.find("SeriesCompensation")
            for k, v in {**SC_BASE, **attrs}.items():
                sc.set(k, v)
            continue
        if "/" in key:                      # child element path, e.g. I2/Control or G1/Transformer/Neutral
            eid, *path = key.split("/")
            ch = by_id[eid]
            for child in path:
                nx = ch.find(child)
                if nx is None:
                    nx = ET.SubElement(ch, child)
                ch = nx
            for k, v in attrs.items():
                ch.set(k, v)
            continue
        if key.startswith("@"):
            tag, term = key[1:].split(":")
            el = ET.SubElement(devs, tag)
            el.set("terminal", term)
            for k, v in attrs.items():
                el.set(k, v)
            continue
        el = by_id[key]
        for k, v in attrs.items():
            if k in ("S_MVA",) and el.tag == "IBR":
                el.set(k, v)
                xf = el.find("Transformer")
                xf.set("S_MVA", v)
            else:
                el.set(k, v)
        if el.tag == "IBR" and el.get("use") == "true":
            ctl = el.find("Control")
            if ctl is None:
                ctl = ET.SubElement(el, "Control")
            if neg_seq:
                ctl.set("neg_seq", "true")
            for k, v in (ibr_ctrl or {}).items():
                ctl.set(k, str(v))
    # a generator that is the only source at a terminal is the slack
    g1 = by_id["G1"]
    if g1.get("use") != "true" and by_id["G2"].get("use") == "true":
        by_id["G2"].set("bus_type", "SLACK")
    tree.write(out_path, encoding="UTF-8", xml_declaration=True)
    return out_path


def tfsim_has_hload_fix() -> bool:
    """True if the installed tfSim already subtracts the harmonic source current (tfSim 0.2.0 or newer)."""
    import inspect
    from tfsim import network
    return "minus the current of the harmonic source at the bus" in inspect.getsource(network)


def simulate(xml_path, fault, x_km, rf, t_fault_ms=40.0, duration_ms=80.0, solver="radau5", fix_hload=None, switch="S4"):
    """Run one fault. fix_hload=None applies the harmonic load correction only for a tfSim without the fix."""
    if fix_hload is None:
        fix_hload = not tfsim_has_hload_fix()
    sim = tfsim.Simulator(xml_path)
    res = sim.run(fault=fault, x_km=x_km, rf=rf, trips=f"{switch} {t_fault_ms}", duration_ms=duration_ms,
                  solver=solver, verbose=False)
    if fix_hload:
        correct_harmonic_load(res)
    return res


def correct_harmonic_load(res):
    """tfSim 0.2.0.dev0 records the terminal current of a HarmonicLoad bus as the feeder current, without the
    current drawn by the harmonic source at the line end node (arresters and rectifiers are subtracted). The
    current that enters the line is the feeder current minus the drawn current. It is corrected here.
    Fixed in tfSim 0.2.0. simulate() detects the fix and then skips this correction, so the current is
    never subtracted twice. The published records were made with the wheel 0.2.0.dev0 and this correction."""
    import numpy as np
    log = res.raw.get("hload_log") or {}
    for term, (t_log, i_log) in log.items():
        if len(t_log) == 0:
            continue
        rows = slice(3, 6) if term == "left" else slice(9, 12)
        i_on_t = np.vstack([np.interp(res.t, t_log, i_log[:, k], left=0.0) for k in range(3)])
        res.raw["abc"][rows] -= i_on_t
    a = res.raw["abc"]
    res.v_left, res.i_left, res.v_right, res.i_right = a[0:3], a[3:6], a[6:9], a[9:12]
    return res


def write_comtrade(res, out_dir, tag, fs=10000, bits=16, noise_lsb=0.0, seed=1, fmt="binary"):
    from tfsim import network as N
    acq = res.cfg["acq"]
    return N.write_record(res.raw, res.cfg, res.scen, out_dir, fs=fs, bits=bits, aa="causal",
                          aa_ratio=acq["aa_cutoff_ratio"], tag=tag, fmt=fmt, noise_lsb=noise_lsb, seed=seed,
                          headroom=1.2, devices=res.cfg.get("devices"))
