"""Automatic choice of the start of the time integration, rectifier load and interharmonic emission."""
import math
import os
import re

import numpy as np
import pytest

from tfsim import api, network as N

HERE = os.path.dirname(os.path.abspath(__file__))
CASE = os.path.join(HERE, "..", "verification", "case_om_6kV.xml")


def _case(tmp_path, devices="", sim_attr=""):
    s = open(CASE).read()
    s = s.replace("<Devices>", "<Devices>\n" + devices, 1)
    if sim_attr:
        s = s.replace("<Simulation ", "<Simulation " + sim_attr + " ", 1)
    p = tmp_path / "case.xml"
    p.write_text(s)
    return api.Simulator(str(p))


KW = dict(fault="A-G", x_km=38, rf=4, trips="S4 20", duration_ms=40, dt_us=10, dx_km=2.0)


def test_linear_network_is_rotated_and_equals_full_integration(tmp_path):
    sim = _case(tmp_path)
    a = sim.run(**KW)
    b = sim.run(t_start_ms=0.0, **KW)
    assert a.raw["init_mode"] == "rotate" and a.raw["t_dae"] == pytest.approx(0.020)
    assert a.t[0] == pytest.approx(0.0) and len(a.t) == len(b.t)
    for x, y in ((a.v_left, b.v_left), (a.i_right, b.i_right), (a.fault_current, b.fault_current)):
        assert np.max(np.abs(x - y)) < 1e-5 * np.max(np.abs(y))


RECT = '<RectifierLoad side="right" use="true" P_MW="5" x_pu="0.05" tau_cycles="5" />'


def test_nonlinear_elements_select_the_initial_value_start(tmp_path):
    sim = _case(tmp_path, RECT)
    r = sim.run(**KW)
    assert r.raw["init_mode"] == "ivp" and any("rectifier" in s for s in r.raw["init_reasons"])
    assert r.raw["t_dae"] == pytest.approx(0.0)


def test_rectifier_fundamental_power_and_prefault_harmonics(tmp_path):
    sim = _case(tmp_path, RECT, 'settle_ms="200"')
    r = sim.run(**dict(KW, trips="S4 50", duration_ms=60))
    rb = r.raw["rect"].items[0]
    V = r.power_flow["sol"]["V_R"][0]
    S = 1.5 * V * np.conj(rb["I1"])
    assert 0.8 * 5e6 < S.real < 1.05 * 5e6                  # losses of the DC side and ripple
    n = int(round(0.02 / (r.t[1] - r.t[0])))
    v = r.v_right[0][:n]
    X = np.abs(np.fft.rfft(v))
    assert X[5] / X[1] > 0.005                               # 5th harmonic voltage before the fault
    seg = r.i_right[0]
    assert np.max(np.abs(seg[:n] - seg[n:2 * n])) < 0.05 * np.max(np.abs(seg[:n]))   # periodic after settling


def test_interharmonic_emission(tmp_path):
    dev = ('<HarmonicLoad side="left" use="true" I1_A_peak="100" h5="0" h7="0" h11="0" h13="0" ih1_hz="125" ih1="0.2" '
           'ramp_ms="0.01" />')
    sim = _case(tmp_path, dev)
    r = sim.run(fault="A-G", x_km=38, rf=4, trips="S4 80", duration_ms=80, dt_us=10, dx_km=2.0, settle_ms=0.0)
    assert r.raw["init_mode"] == "ivp"
    t, i = r.raw["hload_log"]["left"]
    m = t >= 0.0
    tt, ii = t[m][:4000], i[m][:4000, 0]
    X = np.abs(np.fft.rfft(ii)) * 2 / len(ii)
    f = np.fft.rfftfreq(len(ii), tt[1] - tt[0])
    assert X[np.argmin(np.abs(f - 125.0))] == pytest.approx(20.0, rel=0.02)


def test_terminal_current_excludes_harmonic_source(tmp_path):
    """KCL at the bus: current into the line = feeder currents - current drawn by the harmonic source."""
    dev = '<HarmonicLoad side="left" use="true" I1_A_peak="100" ih1_hz="125" ih1="0.2" ramp_ms="0.01" />'
    sim = _case(tmp_path, dev)
    r = sim.run(fault="A-G", x_km=38, rf=4, trips="S4 30", duration_ms=30, dt_us=10, dx_km=2.0, settle_ms=0.0)
    feed = sum(v for k, v in r.feeder_currents.items() if k.startswith("left."))
    t, i = r.raw["hload_log"]["left"]
    ih = np.vstack([np.interp(r.t, t, i[:, k]) for k in range(3)])
    m = r.t > 0.001
    err = np.max(np.abs(feed[:, m] - ih[:, m] - r.i_left[:, m]))
    assert err < 0.02 * np.max(np.abs(ih))
