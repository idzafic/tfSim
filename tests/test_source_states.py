"""Generators and IBRs in service with a closed switch, in service with an open switch, or out of service
(use="false"), in every combination. Regression: tests/data_sim3.xml (GUI file, G1 behind an open switch that
closes during the run) crashed in the power flow."""
import itertools
import os
import re

import numpy as np
import pytest

from tfsim import api

HERE = os.path.dirname(os.path.abspath(__file__))
SIM3 = os.path.join(HERE, "data_sim3.xml")
SOURCES = {"G1": "S2", "G2": "S7", "I1": "S1", "I2": "S8"}


def variant(states, mode="gfl"):
    xml = open(SIM3).read()
    sw = re.search(r"<Switches ([^>]*)/>", xml)
    attrs = sw.group(1)
    for el, st in states.items():
        xml = re.sub(rf'(<(?:Generator|IBR) id="{el}"[^>]*?)use="(?:true|false)"', rf'\1use="{"false" if st == "unused" else "true"}"', xml)
        attrs = re.sub(rf'\b{SOURCES[el]}="\w+"', f'{SOURCES[el]}="{"open" if st == "open" else "closed"}"', attrs)
    xml = xml.replace(sw.group(1), attrs)
    xml = re.sub(r'(<IBR [^>]*?)mode="\w+"', rf'\1mode="{mode}"', xml)
    return xml


def make(tmp_path, xml, name):
    p = tmp_path / name
    p.write_text(xml)
    return api.Simulator(str(p))


def test_gui_file_with_open_generator_runs(tmp_path):
    sim = api.Simulator(SIM3)
    res = sim.run(dt_us=10, dx_km=4)
    assert np.all(np.isfinite(res.i_left)) and np.all(np.isfinite(res.v_right))
    t = res.t
    # G1 closes at 109 ms: before, the left feeders carry only the load; after, the current grows
    assert np.max(np.abs(res.v_left[:, t > 0.15])) < 1.6 * np.max(np.abs(res.v_left[:, t < 0.07]))
    pf = sim.power_flow(verbose=False)
    assert pf["nr"]["mismatch"] < 1e-8


@pytest.mark.parametrize("mode", ["gfl", "gfm"])
def test_all_source_state_combinations_power_flow(tmp_path, mode):
    n_ok = n_none = 0
    for k, combo in enumerate(itertools.product(("closed", "open", "unused"), repeat=4)):
        states = dict(zip(SOURCES, combo))
        sim = make(tmp_path, variant(states, mode), f"v{k}.xml")
        voltage_sources = [el for el, st in states.items() if st == "closed" and (el[0] == "G" or mode == "gfm")]
        if not voltage_sources:
            with pytest.raises(ValueError):
                sim.power_flow(verbose=False)
            n_none += 1
            continue
        pf = sim.power_flow(verbose=False)
        assert pf["nr"]["mismatch"] < 1e-8, states
        rep = {r["id"]: r for r in pf["report"]}
        for el, st in states.items():
            if st == "open":
                assert abs(rep[el]["P_bus_MW"]) < 1e-3, (states, el)       # no power through an open switch
            if st == "unused":
                assert el not in rep
        n_ok += 1
    assert n_ok > 0 and n_none > 0


@pytest.mark.parametrize("combo", [("open", "closed", "open", "closed"), ("closed", "open", "closed", "open"),
                                   ("open", "closed", "unused", "open"), ("closed", "unused", "open", "unused")])
@pytest.mark.parametrize("mode", ["gfl", "gfm"])
def test_open_sources_close_during_the_run(tmp_path, combo, mode):
    """Every open source is closed at 30 ms; the run stays bounded and the closed sources then carry current."""
    states = dict(zip(SOURCES, combo))
    sim = make(tmp_path, variant(states, mode), "r.xml")
    closing = [SOURCES[el] for el, st in states.items() if st == "open"]
    trips = "; ".join(f"{s} 30" for s in closing)
    res = sim.run(trips=trips, duration_ms=80, dt_us=10, dx_km=4)
    v = np.concatenate([res.v_left, res.v_right])
    vpk = 220e3 * np.sqrt(2 / 3)
    assert np.all(np.isfinite(v)) and np.max(np.abs(v)) < 3.0 * vpk           # switching overvoltage, bounded
    assert np.max(np.abs(v[:, res.t > 0.06])) < 1.3 * vpk                        # and settling
    for el, st in states.items():
        if st == "open":
            side = "left" if el in ("G1", "I1") else "right"
            i = res.feeder_currents[f"{side}.{el}"]
            t = res.t
            assert np.max(np.abs(i[:, t < 0.029])) < 1.0, (el, "current through the open switch")
            assert np.max(np.abs(i[:, t > 0.05])) > 10.0, (el, "no current after closing")
