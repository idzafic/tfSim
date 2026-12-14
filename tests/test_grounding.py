"""Transformer grounding (solid, isolated, impedance, Petersen coil), delta line side windings and the arc models."""
import math
import os

import numpy as np
import pytest

from tfsim import api, arc, xmlconfig

SC = os.path.join(os.path.dirname(api.__file__), "data", "scenarios")


def _run(name, ms=300, dt=20):
    sim = api.Simulator(os.path.join(SC, name + ".xml"))
    r = sim.run(trips="S7 20", duration_ms=ms, dt_us=dt, verbose=False)
    late = r.t > r.t[-1] - 0.04
    return sim, r, float(np.max(np.abs(r.fault_current[0][late])))


def test_connection_strings():
    sim = api.Simulator(os.path.join(SC, "isolated_star.xml"))
    g1 = next(f for f in sim.model["scen"]["sides"]["left"]["feeders"] if f["name"] == "G1")
    assert g1["transformer"]["group_iec"] == "Yd5"
    sim = api.Simulator(os.path.join(SC, "isolated_delta.xml"))
    g1 = next(f for f in sim.model["scen"]["sides"]["left"]["feeders"] if f["name"] == "G1")
    assert g1["transformer"]["group_iec"] == "Dyn5"


def test_petersen_tuning():
    sim = api.Simulator(os.path.join(SC, "petersen.xml"))
    c0 = sim.cfg["seq0"]["C"] * sim.cfg["length_km"]
    w = sim.cfg["omega"]
    for p in sim.cfg["petersen"]:
        assert p["Xn_ohm"] == pytest.approx(1 / (3 * w * c0 * 1.1 * 0.5))
        assert p["I_C_A"] == pytest.approx(3 * w * c0 * 220e3 / math.sqrt(3))


def test_isolated_and_resonant_fault_currents():
    _, _, i_iso = _run("isolated_delta")
    _, _, i_star = _run("isolated_star")
    _, r, i_pet = _run("petersen")
    assert i_iso == pytest.approx(i_star, rel=1e-6)          # isolated star point and delta are the same for the line
    c0 = r.cfg["seq0"]["C"] * r.cfg["length_km"]
    i_c = 3 * r.cfg["omega"] * c0 * 220e3 / math.sqrt(3) * math.sqrt(2)
    assert 0.9 * i_c < i_iso < 1.3 * i_c                       # capacitive earth fault current of the line
    assert i_pet < 0.2 * i_iso                                 # the coils compensate most of it


def test_delta_side_has_no_neutral():
    import xml.etree.ElementTree as ET
    el = ET.fromstring('<Transformer kV_hv="220" kV_lv="6" S_MVA="200" connection="Dyn5" uk_pct="12">'
                       '<Neutral side="hv" type="solid"/></Transformer>')
    with pytest.raises(ValueError):
        xmlconfig.transformer_spec(el, 6.0, 220.0, 2 * math.pi * 50)


@pytest.mark.parametrize("model", ["mayr", "cassie", "schwarz", "kizilcay"])
def test_arc_models_stationary(model):
    a = arc.ArcModel(model, g0_S=1.0)
    for _ in range(20000):
        a.step(1000.0, 0.0, 1e-5)
    p = a.p
    if model in ("mayr", "schwarz"):
        G = 1e6 / p["P0_W"]
    elif model == "cassie":
        G = 1000.0 / p["U0_V"]
    else:
        G = 1000.0 / ((p["u0_V_per_m"] + p["r0_ohm_per_m"] * 1000.0) * p["l0_m"])
    assert a.g == pytest.approx(G, rel=1e-6)


def test_hysteresis_window():
    h = arc.BranchHysteresis(ignite_kV=10, extinguish_A=100, reignite_kV=20, recovery_kV_per_ms=1)
    assert not h.on_switch(True, 0.0, 5e3)                    # below ignition
    assert h.update(1e-4, 11e3, 0.0) and h.conducting          # ignites
    t, dt = 1e-4, 1e-4
    for k in range(400):                                       # 50 A sine: below extinguish_A
        t += dt
        if h.update(t, 0.0, 50 * math.sin(2 * math.pi * 50 * (t - 1e-4) + 0.3)):
            break
    assert not h.conducting and 0.0101 < t < 0.03
    assert h.threshold(t + 1e-3) == pytest.approx(21e3)


@pytest.mark.parametrize("i_rms", [1000.0, 3000.0, 10000.0])
def test_kizilcay_arc_against_warrington(i_rms):
    """Long arc in air: the rms resistance of the Kizilcay arc (default parameters, 2 m) driven by a 50 Hz current
    lies within a factor of two of the empirical formula of Warrington, R = 28707 l / I^1.4 (I rms in A, l in m)."""
    a = arc.ArcModel("kizilcay", g0_S=50.0)
    dt, w, l0 = 1e-5, 2 * math.pi * 50, a.p["l0_m"]
    vs, is_ = [], []
    for k in range(int(0.2 / dt)):
        i = i_rms * math.sqrt(2) * math.sin(w * k * dt)
        g = a.step(i, k * dt, dt)
        if k * dt >= 0.1:
            vs.append(i / g); is_.append(i)
    r = math.sqrt(np.mean(np.square(vs))) / math.sqrt(np.mean(np.square(is_)))
    r_w = 28707.0 * l0 / i_rms ** 1.4
    assert 0.5 * r_w < r < 2.0 * r_w
