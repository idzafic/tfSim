"""Network configuration, format version 2: one XML file for the two terminal network and its default scenario.

Every element carries an identifier and side="left" or side="right". The reader converts the file into the
internal dictionaries of the scenario engine (`cfg` for the line, `scen` for the feeders, the fault and the
events). Element impedances are given in Ohm at the voltage level of the element. Transformers are given by
their rating, short circuit voltage, copper loss and magnetizing current, and by the IEC vector group with the
high voltage side first (for example YNd5).
"""
import copy
import math
import warnings
import re
import xml.etree.ElementTree as ET

import numpy as np

from . import instruments
from . import simulator as fsim

SWITCH_IDS = ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8")


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _f(a, k, d=None):
    if k in a:
        return float(a[k])
    if d is None:
        raise ValueError(f"missing attribute {k}")
    return float(d)


def _b(a, k, d=True):
    v = a.get(k)
    if v is None:
        return d
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _state(v) -> bool:
    s = str(v).strip().lower()
    if s in ("closed", "close", "on", "1", "true"):
        return True
    if s in ("open", "off", "0", "false"):
        return False
    raise ValueError(f"switch state '{v}' must be closed or open")


def iec_to_internal(group: str, end_is_lv: bool) -> str:
    """IEC vector group with the HV side first ('YNd5') to the internal code (side 1 = end element, side 2 = bus).

    IEC: the LV voltage lags the HV voltage by clock x 30 degrees. Internal: the side 2 voltage lags side 1 by
    clock x 30 degrees."""
    m = re.fullmatch(r"(YN|Y|D|Z|ZN)(yn|y|d|zn|z)(\d{1,2})", group.strip())
    if not m:
        raise ValueError(f"vector group '{group}' not understood (use for example YNd5, Dyn11, YNyn0)")
    hv, lv, c = m.group(1).upper(), m.group(2).upper(), int(m.group(3)) % 12
    if "Z" in hv or "Z" in lv:
        raise ValueError("zigzag windings are not supported yet")
    if end_is_lv:
        return f"{lv.capitalize() if lv != 'YN' else 'YN'}{hv.lower()}{(12 - c) % 12}"
    return f"{hv}{lv.lower()}{c}"


def transformer_spec(el, kv_end: float, kv_bus: float, w: float) -> dict:
    a = el.attrib
    kv_hv, kv_lv, S = _f(a, "kV_hv"), _f(a, "kV_lv"), _f(a, "S_MVA") * 1e6
    tol = 1e-6 * max(kv_hv, 1.0)
    if abs(kv_lv - kv_end) < tol and abs(kv_hv - kv_bus) < tol:
        end_is_lv = True
    elif abs(kv_hv - kv_end) < tol and abs(kv_lv - kv_bus) < tol:
        end_is_lv = False
    else:
        raise ValueError(f"transformer {kv_hv}/{kv_lv} kV does not connect {kv_end} kV to the {kv_bus} kV bus")
    # Short circuit and no load data, positive (1) and zero (0) sequence. uk and i0 in percent of the rating,
    # losses in kW (Pcu_pct is the older form of Pcu_kW). Missing zero sequence values equal the positive ones.
    uk = _f(a, "uk_pct") / 100.0
    uk0 = _f(a, "uk0_pct", uk * 100.0) / 100.0
    pcu = _f(a, "Pcu_kW") * 1e3 / S if "Pcu_kW" in a else _f(a, "Pcu_pct", 0.0) / 100.0
    pcu0 = _f(a, "Pcu0_kW") * 1e3 / S if "Pcu0_kW" in a else pcu
    i0 = _f(a, "i0_pct", 0.0) / 100.0
    i00 = _f(a, "i0_0_pct", i0 * 100.0) / 100.0
    pfe = _f(a, "Pfe_kW", 0.0) * 1e3 / S
    pfe0 = _f(a, "Pfe0_kW", pfe * S / 1e3) * 1e3 / S
    for nm, u, p_ in (("", uk, pcu), ("0", uk0, pcu0)):
        if p_ >= u:
            raise ValueError(f"copper loss Pcu{nm} must be smaller than uk{nm} times the rating")
    x_pu, x0_pu = math.sqrt(uk ** 2 - pcu ** 2), math.sqrt(uk0 ** 2 - pcu0 ** 2)
    zb_e, zb_b = (kv_end * 1e3) ** 2 / S, (kv_bus * 1e3) ** 2 / S

    def lm_of(i_nl, p_fe):
        """Magnetizing inductance from the no load current; its loss part p_fe is carried by Rfe."""
        if i_nl <= 0:
            return 1e6
        if p_fe >= i_nl:
            raise ValueError("Pfe must be smaller than i0 times the rating")
        return (zb_e / math.sqrt(i_nl ** 2 - p_fe ** 2)) / w
    conn = iec_to_internal(a.get("connection", "YNyn0"), end_is_lv)
    spec = {"use": True, "connection": conn, "ratio": kv_bus / kv_end,
            "R1_p": 0.5 * pcu * zb_e, "L1_p": 0.5 * x_pu * zb_e / w, "R1_s": 0.5 * pcu * zb_b, "L1_s": 0.5 * x_pu * zb_b / w,
            "R0_p": 0.5 * pcu0 * zb_e, "L0_p": 0.5 * x0_pu * zb_e / w, "R0_s": 0.5 * pcu0 * zb_b, "L0_s": 0.5 * x0_pu * zb_b / w,
            "Lm1": lm_of(i0, pfe), "Lm0": lm_of(i00, pfe0),
            "Rfe1": zb_e / pfe if pfe > 0 else None, "Rfe0": zb_e / pfe0 if pfe0 > 0 else None,
            "Rn_p": 0.0, "Ln_p": 0.0, "Rn_s": 0.0, "Ln_s": 0.0,
            "S_MVA": S / 1e6, "group_iec": a.get("connection", "YNyn0")}
    if (pfe > 0) != (pfe0 > 0):
        raise ValueError("Pfe_kW and Pfe0_kW must both be positive or both zero")
    # Core hysteresis (Jiles-Atherton, machines.DEFAULT_HYST): <Hysteresis use Ms_Apm a_Apm k_Apm c alpha B_rated_T
    # bin_ratio update_us residual_B_T="0 0 0" min_L_ratio/>
    he = el.find("Hysteresis")
    if he is not None and _b(he.attrib, "use", True):
        from .machines import DEFAULT_HYST
        h = {"use": True}
        for k, v in he.attrib.items():
            if k == "use":
                continue
            if k not in DEFAULT_HYST:
                raise ValueError(f"unknown attribute '{k}' in transformer Hysteresis")
            if k == "residual_B_T":
                vals = [float(x) for x in v.replace(",", " ").split()]
                h[k] = vals * 3 if len(vals) == 1 else vals
                if len(h[k]) != 3:
                    raise ValueError("residual_B_T needs one or three values")
            else:
                h[k] = float(v)
        spec["hysteresis"] = h
    # Grounding of star windings. <Neutral side="hv|lv" type="solid|isolated|impedance|petersen" .../>
    #   solid      YN, no impedance
    #   isolated   the star point is not grounded (YN becomes Y)
    #   impedance  Rn (Ohm) and Xn (Ohm at the system frequency) or Ln (H) in series
    #   petersen   arc suppression coil tuned to the zero sequence capacitance of the galvanically connected
    #              network at this voltage: Xn = 1 / (3 w C0_total (1 + detuning_pct / 100) share), Rn = Xn / Q.
    #              detuning_pct > 0 is over compensation. share is the part of the capacitive current this coil
    #              compensates (0.5 with two equal coils). The tuning is done after the whole file is read.
    grp = a.get("connection", "YNyn0")
    m = re.fullmatch(r"(YN|Y|D)(yn|y|d)(\d{1,2})", grp.strip())
    if not m:
        raise ValueError(f"vector group '{grp}' not understood (use for example YNd5, Dyn11, YNyn0)")
    hv_w, lv_w, clk = m.group(1), m.group(2).upper(), m.group(3)
    for n in el.findall("Neutral"):
        na = n.attrib
        side = na.get("side", "hv").lower()
        if side not in ("hv", "lv"):
            raise ValueError("Neutral side must be hv or lv")
        kind = na.get("type", "impedance" if ("Rn" in na or "Xn" in na or "Ln" in na) else "solid").lower()
        wnd = hv_w if side == "hv" else lv_w
        if wnd == "D":
            raise ValueError(f"transformer {grp}: the {side} winding is a delta and has no neutral")
        if kind not in ("solid", "isolated", "impedance", "petersen"):
            raise ValueError("Neutral type must be solid, isolated, impedance or petersen")
        wnd = "Y" if kind == "isolated" else "YN"
        if side == "hv":
            hv_w = wnd
        else:
            lv_w = wnd
        on_end = (side == "lv") == end_is_lv
        suf = "_p" if on_end else "_s"
        if kind == "impedance":
            spec["Rn" + suf] = _f(na, "Rn", 0.0)
            spec["Ln" + suf] = _f(na, "Xn", 0.0) / w if "Xn" in na else _f(na, "Ln", 0.0)
        elif kind == "petersen":
            spec.setdefault("petersen", []).append({"suf": suf, "kV": kv_hv if side == "hv" else kv_lv,
                                                    "detuning_pct": _f(na, "detuning_pct", 10.0), "Q": _f(na, "Q", 50.0),
                                                    "share": _f(na, "share", 1.0)})
        spec.setdefault("grounding", {})[side] = kind
    grp = f"{hv_w}{lv_w.lower()}{clk}"
    spec["group_iec"] = grp
    spec["connection"] = iec_to_internal(grp, end_is_lv)
    return spec


def ibr_control(el, a, dc):
    """Converter data: mode, set points and the <Control> child (keys of machines.DEFAULT_IBR). The DC voltage is
    Control Vdc, else DC V_nom_V. A battery (DC source="battery", capacity_MWh > 0) has a state of charge from
    soc_pct (default 100) that stops the discharge at soc_min_pct (default 0)."""
    from .machines import DEFAULT_IBR
    out = {"mode": a.get("mode", "gfl").lower(), "P_MW": _f(a, "P_MW", 0.0), "Q_MVar": _f(a, "Q_MVar", 0.0),
           "V_pu": _f(a, "V_pu", 1.0)}
    if "S_MVA" in a:
        out["S_MVA"] = _f(a, "S_MVA")
    if dc.get("V_nom_V"):
        out["Vdc"] = float(dc["V_nom_V"])
    ce = el.find("Control")
    if ce is not None:
        for k, v in ce.attrib.items():
            if k not in DEFAULT_IBR or k in ("mode", "P_MW", "Q_MVar"):
                raise ValueError(f"{a.get('id')}: unknown attribute '{k}' in IBR Control")
            if k == "neg_seq":
                out[k] = _b(ce.attrib, k, False)
            else:
                out[k] = float(v) if v.strip() not in ("", "none", "None") else None
    if dc.get("source", "battery").lower() == "battery" and float(dc.get("capacity_MWh", 0) or 0) > 0:
        out["battery"] = {"capacity_MWh": float(dc["capacity_MWh"]), "soc_pct": float(dc.get("soc_pct", 100.0)),
                          "soc_min_pct": float(dc.get("soc_min_pct", 0.0))}
    return out


def gen_dynamics(el, S_MVA):
    """<Machine model="classical|fourth|sixth" .../>, <Exciter type=.../>, <PSS type=.../>, <Governor type=.../>.
    Without a Machine element (or with model="classical" and no controls) the EMF is constant."""
    from . import gencontrol as gc
    me = el.find("Machine")
    out = {"S_MVA": S_MVA}
    m = dict(me.attrib) if me is not None else {"model": "classical"}
    model = m.get("model", "sixth").lower()
    if model not in gc.MODELS:
        raise ValueError(f"{el.get('id')}: Machine model must be one of {', '.join(gc.MODELS)}")
    ctl = {}
    for tag, key, lib in (("Exciter", "exciter", gc.EXCITERS), ("PSS", "pss", gc.PSSES), ("Governor", "governor", gc.GOVERNORS)):
        c = el.find(tag)
        if c is not None and _b(c.attrib, "use", True):
            t = c.attrib.get("type", "").upper()
            if t not in lib:
                raise ValueError(f"{el.get('id')}: {tag} type must be one of {', '.join(lib)}")
            ctl[key] = {k: (v if k in ("type", "sat") else float(v)) for k, v in c.attrib.items() if k != "use"}
    if model == "classical" and not ctl:
        return out
    out.update(dynamic=True, engine="subtransient", machine={k: (v if k == "model" else float(v)) for k, v in m.items()
                                                               if k != "use"}, **ctl)
    out["machine"]["model"] = model
    return out


def tune_petersen(sides, cfg, w, verbose=False):
    """Set the neutral reactance of every Petersen coil on the line voltage level from the zero sequence
    capacitance of the line and of the pi sections on the buses."""
    c0 = cfg["seq0"]["C"] * cfg["length_km"]
    for sd in ("left", "right"):
        for f in sides[sd]["feeders"]:
            if f.get("use", True) and f.get("pi", {}).get("use"):
                c0 += f["pi"]["C0"]
    out = []
    for sd in ("left", "right"):
        for f in sides[sd]["feeders"]:
            xf = f.get("transformer", {})
            for pc in xf.get("petersen", []):
                if abs(pc["kV"] - cfg["base_kV_ll"]) > 1e-6 * pc["kV"]:
                    raise ValueError(f"{f['name']}: a Petersen coil is tuned only on the {cfg['base_kV_ll']} kV line level")
                xn = 1.0 / (3.0 * w * c0 * (1.0 + pc["detuning_pct"] / 100.0) * pc["share"])
                xf["Ln" + pc["suf"]] = xn / w
                xf["Rn" + pc["suf"]] = xn / pc["Q"]
                pc.update(Xn_ohm=xn, C0_total_F=c0, I_C_A=3 * w * c0 * cfg["base_kV_ll"] * 1e3 / math.sqrt(3))
                out.append((sd, f["name"], pc))
    return out


def pi_spec(el, w: float, ident: str = "") -> dict:
    if el is None:
        return {"use": False}
    a = el.attrib
    if not _b(a, "use", True):
        return {"use": False}
    r1, x1, b1 = _f(a, "R1"), _f(a, "X1"), _f(a, "B1_uS", 0.0) * 1e-6
    out = {"use": True, "R1": r1, "L1": x1 / w, "C1": b1 / w,
           "R0": _f(a, "R0", r1), "L0": _f(a, "X0", x1) / w, "C0": _f(a, "B0_uS", b1 * 1e6) * 1e-6 / w}
    if out["C1"] <= 0 or out["C0"] <= 0:
        # the pi section keeps its shunt capacitor voltages as states, so a zero susceptance has no model
        who = f"{ident}: " if ident else ""
        raise ValueError(f"{who}a pi equivalent in service needs B1_uS > 0 and B0_uS > 0 "
                         f"(got B1_uS={out['C1'] * w * 1e6:g}, B0_uS={out['C0'] * w * 1e6:g}); "
                         "give the shunt susceptance or set use=\"false\"")
    return out


def _chain(el, kv_end, kv_bus, w, ident, init_states):
    xf_el = el.find("Transformer")
    if xf_el is not None and _b(xf_el.attrib, "use", True):
        xf = transformer_spec(xf_el, kv_end, kv_bus, w)
    else:
        if abs(kv_end - kv_bus) > 1e-9:
            raise ValueError(f"{ident}: {kv_end} kV element on the {kv_bus} kV bus needs a transformer")
        xf = {"use": False}
    sw_el = el.find("Switch")
    sw_id = sw_el.attrib.get("id") if sw_el is not None else None
    closed = True
    if sw_el is not None and "closed" in sw_el.attrib:
        closed = _state(sw_el.attrib["closed"])
    if sw_id in init_states:
        closed = init_states[sw_id]
    return xf, pi_spec(el.find("Pi"), w, ident), {"use": sw_el is not None, "closed": closed, "id": sw_id}


# ----------------------------------------------------------------------------
# trips: "S1 40; S7 50"
# ----------------------------------------------------------------------------
def parse_trips(text) -> list:
    """'S1 40; S7 50' -> [('S1', 40.0), ('S7', 50.0)]. Separators ';' or ','. A list of pairs is returned as is."""
    if text is None:
        return []
    if not isinstance(text, str):
        return [(str(s), float(t)) for s, t in text]
    out = []
    for part in re.split(r"[;,\n]", text):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"([A-Za-z]\w*)\s*[ :=@]\s*([-+0-9.eE]+)\s*(ms)?", part)
        if m:
            out.append((m.group(1).upper(), float(m.group(2))))
            continue
        # set point change: "G1.Vref+0.05 500" (step), "I1.P_MW=30 500" (new value)
        m = re.fullmatch(r"([A-Za-z]\w*)\.(Vref|Pref|Pm|P_MW|Q_MVar|scale)\s*([-+=])\s*([0-9.eE+-]+)\s+@?\s*([-+0-9.eE]+)\s*(ms)?",
                         part)
        if not m:
            raise ValueError(f"trip '{part}' not understood, use for example 'S1 40' or 'G1.Vref+0.05 500'")
        ident, prm, op, val, t = m.group(1).upper(), m.group(2), m.group(3), float(m.group(4)), float(m.group(5))
        if prm in ("Vref", "Pref", "Pm"):
            if op == "=":
                raise ValueError(f"'{part}': {prm} takes a step, for example {ident}.{prm}+0.05")
            out.append((ident, t, prm + "_step", val if op == "+" else -val))
        else:
            if op != "=":
                raise ValueError(f"'{part}': {prm} takes a new value, for example {ident}.{prm}=30")
            out.append((ident, t, prm, val))
    return out


def trips_to_events(trips, initial: dict, unused=()) -> list:
    """Toggle list to events with explicit states. initial maps switch id to the initial state (True = closed).
    Trips of switches in unused (their element has use="false") are dropped with a warning."""
    state = dict(initial)
    events = []
    for item in sorted(trips, key=lambda p: p[1]):
        if len(item) == 4:                       # set point change
            ident, t, prm, val = item
            events.append({"t_ms": float(t), "target": ident, "param": prm, "value": val})
            continue
        sw, t = item
        if sw not in state:
            if sw in unused:
                warnings.warn(f"trip of switch {sw} at {t} ms ignored: its element is not in use (use=\"false\")")
                continue
            raise ValueError(f"trip of unknown switch {sw}")
        state[sw] = not state[sw]
        events.append({"t_ms": float(t), "target": sw, "state": "closed" if state[sw] else "open"})
    return events


# ----------------------------------------------------------------------------
# reader
# ----------------------------------------------------------------------------
def read(path: str) -> dict:
    """Parse a version 2 file. Returns {'cfg', 'scen', 'model'}; model keeps the original element data."""
    root = ET.parse(path).getroot()
    if root.tag != "TFSim":
        raise ValueError(f"{path}: root element must be TFSim (version 2 format)")
    sysa = root.find("System").attrib
    freq = _f(sysa, "frequency_hz", 50.0)
    w = 2 * math.pi * freq
    base_mva = _f(sysa, "base_MVA", 100.0)
    sim = dict(root.find("Simulation").attrib) if root.find("Simulation") is not None else {}

    # ---- line
    ln = root.find("Line")
    la = ln.attrib
    kv_line = _f(la, "kV_ll")
    model = la.get("model", "sequence").lower()

    def seq(tag):
        s = ln.find(tag).attrib
        return {"R": _f(s, "R"), "L": _f(s, "L") if "L" in s else _f(s, "X") / w, "G": _f(s, "G", 1e-8),
                "C": _f(s, "C") if "C" in s else _f(s, "B") / w}

    phase_line = None
    fdline = None
    if model == "phase":
        pm = ln.find("PhaseMatrices")
        phase_line = {}
        for k in ("R", "L", "G", "C"):
            vals = np.array([float(v) for v in pm.find(k).text.replace(",", " ").split()])
            if vals.size != 9:
                raise ValueError(f"PhaseMatrices/{k} needs 9 numbers")
            m = vals.reshape(3, 3)
            if not np.allclose(m, m.T, rtol=1e-9, atol=1e-18):
                raise ValueError(f"PhaseMatrices/{k} must be symmetric")
            phase_line[k] = m
        seq1, seq0 = fsim.sequences_from_phase_matrices(phase_line)
    elif model == "sequence":
        seq1, seq0 = seq("Sequence1"), seq("Sequence0")
    elif model == "geometry":
        from . import linegeom
        conds = []
        for c in ln.findall("Conductor") + ln.findall("ShieldWire"):
            ca = c.attrib
            conds.append({"x": _f(ca, "x"), "y": _f(ca, "y"), "r_out": _f(ca, "r_out_mm") / 1e3,
                          "r_in": _f(ca, "r_in_mm", 0.0) / 1e3, "R_dc": _f(ca, "R_dc_ohm_per_km") / 1e3,
                          "n_bundle": int(_f(ca, "n_bundle", 1)), "d_bundle": _f(ca, "d_bundle_m", 0.0),
                          "shield": c.tag == "ShieldWire"})
        geom = linegeom.LineGeometry(conds, _f(la, "rho_earth", 100.0))
        fde = ln.find("FrequencyDependence")
        fda = fde.attrib if fde is not None else {"use": "false"}
        transposed = _b(la, "transposed", True)
        part, info = linegeom.fd_line_model(geom, freq, transposed, int(_f(fda, "n_poles", 10)), _f(fda, "f_min_hz", 20.0),
                                            _f(fda, "f_max_hz", 1e5), _f(la, "G_S_per_km", 0.0))
        phase_line = part["phase_line"]
        seq1, seq0 = part["seq1"], part["seq0"]
        if _b(fda, "use", False):
            fdline = part["fdline"]
            fdline["info"] = info
        if transposed:
            phase_line = None                       # circulant: the sequence values describe it exactly
    else:
        raise ValueError("Line model must be sequence, phase or geometry")

    # ---- scenario defaults
    sc = root.find("Scenario")
    init_states = {}
    trips_text = None
    if sc is not None:
        sw = sc.find("Switches")
        if sw is not None:
            init_states = {k.upper(): _state(v) for k, v in sw.attrib.items()}
        tr = sc.find("Trips")
        trips_text = tr.text if tr is not None else None

    # ---- feeders
    sides = {"left": {"feeders": []}, "right": {"feeders": []}}
    elems = {}
    seen = set()

    def add(spec, el):
        side = el.attrib.get("side", "").lower()
        if side not in ("left", "right"):
            raise ValueError(f"{spec['id']}: side must be left or right")
        for ident in (spec["id"], spec["switch"].get("id")):
            if ident:
                if ident in seen:
                    raise ValueError(f"identifier {ident} is used twice")
                seen.add(ident)
        sides[side]["feeders"].append(spec)
        elems[spec["id"]] = {"side": side, "tag": el.tag, "attrib": dict(el.attrib), "spec": spec}

    for el in root.findall("Generator"):
        a = el.attrib
        ident = a["id"]
        kv = _f(a, "kV_ll")
        z = el.find("Impedance").attrib
        r1, x1 = _f(z, "R1"), _f(z, "X1")
        r2, x2 = _f(z, "R2", r1), _f(z, "X2", x1)
        nt = el.find("Neutral")
        na = nt.attrib if nt is not None else {}
        xf, pi, swt = _chain(el, kv, kv_line, w, ident, init_states)
        bus_type = a.get("bus_type", "PV").upper()
        spec = {"name": ident, "id": ident, "kind": "generator", "use": _b(a, "use", True),
                "end": {"R1": r1, "L1": x1 / w, "R0": _f(z, "R0", r1), "L0": _f(z, "X0", x1) / w,
                        "grounded": _b(na, "grounded", True), "Rn": _f(na, "Rn", 0.0), "Ln": _f(na, "Xn", 0.0) / w},
                "Z2": (r2, x2), "kV_end": kv, "S_MVA": _f(a, "S_MVA", base_mva),
                "pf": {"type": bus_type, "V_pu": _f(a, "V_pu", 1.0), "angle_deg": _f(a, "angle_deg", 0.0),
                       "P_MW": _f(a, "P_MW", 0.0) if bus_type == "PV" else None},
                "gen": gen_dynamics(el, _f(a, "S_MVA", base_mva)), "transformer": xf, "pi": pi, "switch": swt}
        add(spec, el)
    for el in root.findall("IBR"):
        a = el.attrib
        ident = a["id"]
        kv = _f(a, "kV_ll")
        fa = el.find("Filter").attrib
        xf, pi, swt = _chain(el, kv, kv_line, w, ident, init_states)
        dc = dict(el.find("DC").attrib) if el.find("DC") is not None else {}
        spec = {"name": ident, "id": ident, "kind": "ibr", "use": _b(a, "use", True),
                "end": {"R1": _f(fa, "R1"), "L1": _f(fa, "X1") / w, "R0": _f(fa, "R1"), "L0": _f(fa, "X1") / w,
                        "grounded": True, "Rn": 0.0, "Ln": 0.0},
                "kV_end": kv, "S_MVA": _f(a, "S_MVA", base_mva), "dc": dc,
                "ibr": ibr_control(el, a, dc),
                "pf": {"type": "PQ" if a.get("mode", "gfl").lower() == "gfl" else "PV",
                       "V_pu": _f(a, "V_pu", 1.0), "P_MW": _f(a, "P_MW", 0.0), "Q_MVar": _f(a, "Q_MVar", 0.0)},
                "transformer": xf, "pi": pi, "switch": swt}
        add(spec, el)
    modulation = []
    for el in root.findall("Load"):
        a = el.attrib
        ident = a["id"]
        kv = _f(a, "kV_ll")
        xf, pi, swt = _chain(el, kv, kv_line, w, ident, init_states)
        mdl = a.get("model", "admittance").lower()
        lm = {"mode": "zip", "aZ": 1.0, "aI": 0.0, "aP": 0.0}
        if mdl == "zip":
            lm.update(aZ=_f(a, "aZ", 1.0), aI=_f(a, "aI", 0.0), aP=_f(a, "aP", 0.0))
        elif mdl == "square":
            T = _f(a, "period_s", 10.0)
            modulation.append({"target": ident, "y_offset": 1.0, "amplitude": _f(a, "dy_pu", 0.5),
                               "freq_Hz": 1.0 / T, "t_start_ms": _f(a, "t_start_ms", 0.0)})
        elif mdl != "admittance":
            raise ValueError(f"{ident}: load model must be admittance, square or zip")
        spec = {"name": ident, "id": ident, "kind": "load", "use": _b(a, "use", True),
                "end": {"P_MW": _f(a, "P_MW"), "Q_MVar": _f(a, "Q_MVar", 0.0), "V_kV_ll": kv, "R0": None, "L0": None,
                        "grounded": _b(a, "grounded", True), "Rn": 0.0, "Ln": 0.0, "R1": 0.0, "L1": 0.0},
                "kV_end": kv, "load_model": lm, "transformer": xf, "pi": pi, "switch": swt}
        add(spec, el)

    # ---- fault
    fe = root.find("Fault")
    fa = fe.attrib
    rr = fe.find("Resistor").attrib if fe.find("Resistor") is not None else {"use": "false"}
    ar = fe.find("Arc").attrib if fe.find("Arc") is not None else {"use": "false"}
    r_id, a_id = rr.get("id", "S7"), ar.get("id", "S8")
    def hyst(el):
        """Ignition and extinction thresholds: attributes of the branch or of a Hysteresis child."""
        src = dict(el.attrib) if el is not None else {}
        h = el.find("Hysteresis") if el is not None else None
        if h is not None:
            src.update(h.attrib)
        out = {}
        for k in ("ignite_kV", "extinguish_A", "reignite_kV", "recovery_kV_per_ms", "window_ms"):
            if k in src:
                out[k] = float(src[k])
        return out

    from . import arc as arcmod
    model = ar.get("model", "mayr").lower()
    if model not in arcmod.ARC_DEFAULTS:
        raise ValueError(f"Fault/Arc: model must be one of {', '.join(arcmod.ARC_DEFAULTS)}")
    arc = {"use": _b(ar, "use", False), "closed": init_states.get(a_id, False), "id": a_id, "model": model,
           "g0": _f(ar, "g0_S", 20.0), "g_min_S": _f(ar, "g_min_S", 1e-6), "Ra": _f(ar, "Ra_ohm", 0.0),
           "bin_ratio": _f(ar, "bin_ratio", 1.05), "hysteresis": hyst(fe.find("Arc"))}
    for k in arcmod.ARC_DEFAULTS[model]:
        if k in ar:
            arc[k] = _f(ar, k)
    if "theta_s" in ar and "tau_s" not in ar:
        arc["tau_s"] = _f(ar, "theta_s")
    fault = {"type": fa.get("type", "A-G").upper(), "location_km": _f(fa, "location_km"),
             "resistor": {"use": _b(rr, "use", True), "R": _f(rr, "R_ohm", 4.0), "closed": init_states.get(r_id, False), "id": r_id,
                          "hysteresis": hyst(fe.find("Resistor")),
                          "interrupt": (rr.get("interrupt", "current_zero") if rr is not None else "current_zero").lower(),
                          "max_wait_ms": _f(rr, "max_wait_ms", 100.0)},
             "arc": arc}

    # ---- devices: version 2 uses side=, the device reader expects terminal=
    dev = root.find("Devices")
    if dev is not None:
        dev = copy.deepcopy(dev)
        for el in dev:
            if "side" in el.attrib:
                el.attrib["terminal"] = el.attrib.pop("side")
        holder = ET.Element("R")
        holder.append(dev)
        devices = instruments.parse_devices(holder)
    else:
        devices = instruments.parse_devices(ET.Element("R"))

    # ---- IED: a shared <Acquisition> (no side) and optional <Acquisition side="left|right"> per terminal
    acq_els = root.findall("Acquisition")
    shared_els = [e for e in acq_els if "side" not in e.attrib]
    if len(shared_els) > 1:
        raise ValueError("only one <Acquisition> without side is allowed")

    def acq_from(aa, base=None):
        b = base or {}

        def g(name, key, dflt):
            return _f(aa, name, b.get(key, dflt))
        return {"fs_hz": g("sample_rate_hz", "fs_hz", 14000.0),
                "bits": int(aa.get("bits_per_sample", b.get("bits", 24))),
                "aa_cutoff_ratio": g("aa_cutoff_ratio", "aa_cutoff_ratio", 0.25),
                "aa_mode": aa.get("aa_mode", b.get("aa_mode", "causal")).lower(),
                "format": aa.get("format", b.get("format", "auto")).lower(),
                "jitter_ns": g("timing_jitter_rms_ns", "jitter_ns", 0.0),
                "clock_ppm": g("clock_offset_ppm", "clock_ppm", 0.0),
                "noise_lsb": g("input_noise_lsb_rms", "noise_lsb", 0.0),
                "v_fs": g("voltage_fullscale_peak_V", "v_fs", 0.0), "i_fs": g("current_fullscale_peak_A", "i_fs", 0.0),
                "headroom": g("fullscale_headroom", "headroom", 1.2)}
    acq = acq_from(shared_els[0].attrib if shared_els else {})
    fsim.validate_acquisition(acq)
    acq_sides = {}
    for e in acq_els:
        sd = e.attrib.get("side")
        if sd is None:
            continue
        sd = sd.strip().lower()
        if sd not in ("left", "right"):
            raise ValueError('<Acquisition side> must be "left" or "right"')
        if sd in acq_sides:
            raise ValueError(f"two <Acquisition side=\"{sd}\"> blocks")
        if e.attrib.get("use", "true").strip().lower() in ("0", "false", "no", "off"):
            continue
        acq_sides[sd] = acq_from({k: v for k, v in e.attrib.items() if k not in ("side", "use")}, acq)
        fsim.validate_acquisition(acq_sides[sd])

    dummy = {"bus_type": "SLACK", "V_ll_rms": kv_line * 1e3, "angle_rad": 0.0, "P_MW": 0.0,
             "R1": 1.0, "L1": 0.01, "R0": 1.0, "L0": 0.01}
    cfg = {"freq": freq, "omega": w, "base_MVA": base_mva, "base_kV_ll": kv_line,
           "left_gen": dict(dummy), "right_gen": dict(dummy),   # not used by the feeder engine, kept for shared code
           "length_km": _f(la, "length_km"), "seq1": seq1, "seq0": seq0, "phase_line": phase_line,
           "fault": {"type": fault["type"], "location_km": fault["location_km"], "resistance_ohm": fault["resistor"]["R"],
                     "clear_ms": 0.0},
           "acq": acq, "acq_sides": acq_sides, "devices": devices, "fdline": fdline}
    petersen = tune_petersen(sides, cfg, w)
    cfg["petersen"] = [{"side": sd, "element": nm, **{k: v for k, v in pc.items() if k != "suf"}} for sd, nm, pc in petersen]
    scen = {"duration_ms": _f(sim, "duration_ms", 200.0), "control": {"Ts_us": _f(sim, "control_Ts_us", 100.0)},
            "fault": fault, "events": [], "sides": sides, "load_modulation": modulation, "format": 2}
    simopt = {"dt_us": _f(sim, "dt_us", 2.5), "dx_km": _f(sim, "dx_km", 0.5), "solver": sim.get("solver", "radau5"),
              "startup_solver": sim.get("startup_solver", "radau5"), "startup_steps": int(sim.get("startup_steps", 6)),
              "settle_ms": _f(sim, "settle_ms", 0.0)}
    return {"cfg": cfg, "scen": scen, "sim": simopt, "trips": parse_trips(trips_text), "init_states": init_states,
            "elements": elems}


def unused_switches(scen: dict) -> set:
    """Switch ids of elements that are in the file but not in service (use="false")."""
    out = set()
    for sd in ("left", "right"):
        for f in scen["sides"][sd]["feeders"]:
            sw = f.get("switch", {})
            if sw.get("id") and not (f.get("use", True) and sw.get("use")):
                out.add(sw["id"])
    for nm in ("resistor", "arc"):
        b = scen["fault"][nm]
        if b.get("id") and not b.get("use"):
            out.add(b["id"])
    return out


def switch_states(scen: dict) -> dict:
    """Map of every switch id in service to its initial state (True = closed)."""
    out = {}
    for sd in ("left", "right"):
        for f in scen["sides"][sd]["feeders"]:
            sw = f.get("switch", {})
            if f.get("use", True) and sw.get("use") and sw.get("id"):
                out[sw["id"]] = bool(sw["closed"])
    for nm in ("resistor", "arc"):
        b = scen["fault"][nm]
        if b.get("use") and b.get("id"):
            out[b["id"]] = bool(b["closed"])
    return out


def set_switch_states(scen: dict, states: dict) -> None:
    for sd in ("left", "right"):
        for f in scen["sides"][sd]["feeders"]:
            sw = f.get("switch", {})
            if sw.get("id") in states:
                sw["closed"] = bool(states[sw["id"]])
    for nm in ("resistor", "arc"):
        b = scen["fault"][nm]
        if b.get("id") in states:
            b["closed"] = bool(states[b["id"]])
