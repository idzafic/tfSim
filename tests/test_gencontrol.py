"""Sixth order machine, IEEE exciters, stabilizers and governors."""
import math
import os

import numpy as np
import pytest

from tfsim import api, gencontrol as gc, xmlconfig

SC = os.path.join(os.path.dirname(api.__file__), "data", "scenarios", "generators_dynamic.xml")


@pytest.mark.parametrize("name", list(gc.EXCITERS))
def test_exciter_steady_state(name):
    ex = gc.EXCITERS[name]({})
    Efd0, Vt, Ifd = 1.8, 1.0, 1.9
    vref = ex.init(Efd0, Vt, Ifd)
    for _ in range(20000):
        efd = ex.step(Vt, 0.0, Ifd, 1e-4)
    assert efd == pytest.approx(Efd0, rel=1e-6)
    ex.Vref = vref + 0.02                     # a higher reference raises the field voltage
    for _ in range(2000):
        efd = ex.step(Vt, 0.0, Ifd, 1e-4)
    assert efd > Efd0


@pytest.mark.parametrize("name", list(gc.GOVERNORS))
def test_governor_steady_state_and_droop(name):
    g = gc.GOVERNORS[name]({})
    g.init(0.5)
    for _ in range(5000):
        pm = g.step(0.0, 0.5, 1e-3)
    assert pm == pytest.approx(0.5, abs=1e-6)
    for _ in range(60000):                    # 60 s at 0.2 percent under frequency: more power
        pm = g.step(-0.002, 0.5, 1e-3)
    assert pm > 0.52


@pytest.mark.parametrize("name", list(gc.PSSES))
def test_pss_zero_in_steady_state(name):
    p = gc.PSSES[name]({}, 4.0)
    p.init(0.7)
    for _ in range(1000):
        vs = p.step(0.0, 0.7, 1e-3)
    assert abs(vs) < 1e-12


def test_trip_syntax_setpoints():
    tr = xmlconfig.parse_trips("S4 20; G1.Vref+0.05 500; G2.Pref-0.1 600; I1.P_MW=30 700")
    assert tr[1] == ("G1", 500.0, "Vref_step", 0.05)
    assert tr[2] == ("G2", 600.0, "Pref_step", -0.1)
    assert tr[3] == ("I1", 700.0, "P_MW", 30.0)
    with pytest.raises(ValueError):
        xmlconfig.parse_trips("G1.Vref=1.0 500")


def test_machine_stationary_and_vref_step():
    sim = api.Simulator(SC)
    r = sim.run(trips="G1.Vref+0.05 200", duration_ms=1500, dt_us=100, t_start_ms=0, verbose=False)
    g1, g2 = r.raw["ctl"]["left.G1"], r.raw["ctl"]["right.G2"]
    pre = g1["t"] < 0.2
    for g in (g1, g2):
        for n in ("Efd", "Pe", "vt", "dw"):
            assert np.ptp(g[n][pre]) < 1e-6        # the network steady state is exact to about 1e-8
    assert g1["vt"][-1] > g1["vt"][0] + 0.01            # the step raises the terminal voltage
    assert g1["Efd"].max() > g1["Efd"][0]
