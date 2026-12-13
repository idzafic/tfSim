"""Write the demonstration network files into configs/.

Every demonstration starts from a network file that is bundled with tfSim. Some attributes are changed, and the
fault, the switch states, the trips and the simulation settings are written into the file. So each file runs on its
own with the command line tool, in the Python API and in the desktop application:

    tfsim run configs/arc_primary.xml --out-dir output/arc_primary --tag arc_primary

Usage:  python make_configs.py
"""
import os
import xml.etree.ElementTree as ET
from importlib import resources

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIGS = os.path.join(HERE, "configs")


def bundled(name="tfsim_network.xml"):
    """Path of a network file in the tfSim package (tfsim/data or tfsim/data/scenarios)."""
    root = resources.files("tfsim") / "data"
    p = root / name
    return str(p if p.is_file() else root / "scenarios" / name)


def add_child(tag, attrs):
    """Edit that replaces (or adds) the child element tag with the given attributes."""
    def f(el):
        old = el.find(tag)
        if old is not None:
            el.remove(old)
        c = ET.SubElement(el, tag)
        for k, v in attrs.items():
            c.set(k, str(v))
    return f


def set_text(text):
    def f(el):
        el.text = text
    return f


def scenario_edits(fault, x_km, trips, duration_ms, dt_us, rf=None, switches=None):
    """Edits that store the run settings in the file."""
    ed = [("Fault", {"type": fault, "location_km": x_km}),
          ("Scenario/Trips", set_text(trips)),
          ("Simulation", {"duration_ms": duration_ms, "dt_us": dt_us, "solver": "radau5"})]
    if rf is not None:
        ed.append(("Fault/Resistor", {"R_ohm": rf}))
    if switches:
        ed.append(("Scenario/Switches", switches))
    return ed


I_IBR_PEAK = 50e6 / (3 ** 0.5 * 220e3) * 2 ** 0.5

DEMOS = {
    # Close in A-G fault, saturating CT with remanence and a capacitive VT at the left terminal.
    "ct_cvt": ("tfsim_network.xml", [
        ("Devices/CurrentTransformer[@side='left']", {"use": "true", "primary_A": "1200", "secondary_A": "5",
                                                     "burden_ohm": "4.0", "remanence_pu": "-0.7"}),
        ("Devices/VoltageTransformer[@side='left']", {"use": "true", "model": "cvt"}),
    ] + scenario_edits("A-G", 10, "S4 20; S4 100", 140, 5, rf=0.5)),
    # Energization of the 63 MVA load transformer of L1 with a Jiles-Atherton core and residual flux.
    "inrush": ("tfsim_network.xml", [
        ("Load[@id='L1']", {"use": "true", "P_MW": "2", "Q_MVar": "0.5"}),
        ("Load[@id='L1']/Transformer", add_child("Hysteresis", {"use": "true", "B_rated_T": "1.6",
                                                                "residual_B_T": "1.2 -1.2 0", "Lair_over_Lm": "0.001"})),
    ] + scenario_edits("A-G", 38, "S3 20", 300, 5, switches={"S3": "open"})),
    # 40 % series compensation at mid line with MOV and bypass gap. A-G fault 2 km behind the capacitor.
    "series_comp": ("tfsim_network.xml", [
        ("Devices/SeriesCompensation", {"use": "true", "gap_use": "true", "I_rated_A": "1000", "k_prot": "2.0",
                                        "I_ref_A": "1000", "E_max_kJ": "60", "gap_delay_ms": "1"}),
    ] + scenario_edits("A-G", 102, "S4 20; S4 100", 200, 5, rf=1)),
    # High impedance ground fault (1000 ohm) in the network with Petersen coils.
    "hif_petersen": ("petersen.xml", scenario_edits("A-G", 100, "S4 20", 400, 20, rf=1000)),
    # Primary arc (Kizilcay model) in the solidly grounded network, cleared at 120 ms.
    "arc_primary": ("tfsim_network.xml", [
        ("Fault/Arc", {"use": "true", "model": "kizilcay", "tau_s": "1e-4", "u0_V_per_m": "900",
                       "r0_ohm_per_m": "0.04", "l0_m": "2", "v_el_m_per_s": "10"}),
        ("Fault/Arc/Hysteresis", {"reignite_kV": "0", "recovery_kV_per_ms": "0"}),
    ] + scenario_edits("A-G", 38, "S5 20; S5 120", 150, 5)),
    # Intermittent arc in the isolated network: extinction at a current zero, re-ignition by the recovery voltage.
    "arc_intermittent": ("isolated_star.xml", [
        ("Fault/Arc", {"use": "true", "model": "mayr", "tau_s": "2e-4", "P0_W": "2e5", "g0_S": "0.2"}),
        ("Fault/Arc/Hysteresis", {"ignite_kV": "0", "extinguish_A": "60", "reignite_kV": "60",
                                  "recovery_kV_per_ms": "8"}),
    ] + scenario_edits("A-G", 100, "S5 20", 200, 5)),
    # Grid forming converter alone at the left terminal, three phase to ground fault at 50 km.
    "ibr_gfm": ("generators_dynamic.xml", [
        ("Generator[@id='G1']", {"use": "false"}),
        ("Generator[@id='G2']", {"bus_type": "SLACK", "angle_deg": "0"}),
        ("IBR[@id='I1']", {"use": "true", "mode": "gfm", "S_MVA": "150", "P_MW": "60"}),
    ] + scenario_edits("ABC-G", 50, "S4 20; S4 100", 250, 10, rf=1)),
    # Grid following converter alone at the left terminal, A-G fault at 50 km.
    "ibr_gfl": ("generators_dynamic.xml", [
        ("Generator[@id='G1']", {"use": "false"}),
        ("Generator[@id='G2']", {"bus_type": "SLACK", "angle_deg": "0"}),
        ("IBR[@id='I1']", {"use": "true", "mode": "gfl", "S_MVA": "150", "P_MW": "60"}),
    ] + scenario_edits("A-G", 50, "S4 20; S4 100", 250, 10, rf=1)),
    # Harmonics and interharmonics before the fault: rectifier load, harmonic emission, oscillating load and a
    # transformer core with hysteresis. The prefault state comes from the initial value start with settling.
    "harmonics": ("tfsim_network.xml", [
        ("Simulation", {"settle_ms": "300"}),
        ("IBR[@id='I1']", {"use": "true", "P_MW": "40"}),
        ("Load[@id='L2']", {"use": "true", "model": "square", "P_MW": "30", "Q_MVar": "5", "period_s": "0.08",
                            "dy_pu": "0.3"}),
        ("Load[@id='L1']", {"use": "true", "P_MW": "20", "Q_MVar": "5"}),
        ("Load[@id='L1']/Transformer", add_child("Hysteresis", {"use": "true", "B_rated_T": "1.6"})),
        ("Devices", add_child("RectifierLoad", {"side": "right", "use": "true", "P_MW": "10", "x_pu": "0.05",
                                                "tau_cycles": "5"})),
        ("Devices", add_child("HarmonicLoad", {"side": "left", "use": "true", "I1_A_peak": f"{I_IBR_PEAK:.1f}",
                                               "h5": "0.01", "h7": "0.007", "h11": "0.003", "h13": "0.002",
                                               "ih1_hz": "125", "ih1": "0.03", "ih2_hz": "375", "ih2": "0.015"})),
    ] + scenario_edits("A-G", 100, "S4 100", 140, 5, rf=5)),
    # Several trips: fault at 20 ms, clearing at 80 ms, unsuccessful reclosing at 300 ms, final clearing at 360 ms.
    # The generator G2 is tripped at 380 ms.
    "reclosing": ("tfsim_network.xml", scenario_edits("BC-G", 120, "S4 20; S4 80; S4 300; S4 360; S7 380", 450, 10, rf=2)),
}


def write(name, src, edits):
    tree = ET.parse(bundled(src), parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    root = tree.getroot()
    for path, ch in edits:
        els = root.findall(path)
        if not els:
            raise KeyError(f"{path} not found in {src}")
        for el in els:
            if callable(ch):
                ch(el)
            else:
                for k, v in ch.items():
                    el.set(k, str(v))
    os.makedirs(CONFIGS, exist_ok=True)
    dst = os.path.join(CONFIGS, name + ".xml")
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    return dst


if __name__ == "__main__":
    for name, (src, edits) in DEMOS.items():
        print(write(name, src, edits))
