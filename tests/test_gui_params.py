"""Every element parameter that the GUI writes changes the model: transformer sequence data, losses and hysteresis,
IBR control and battery, CT, VT (CVT and inductive) and the per terminal IED."""
import os
import re

import numpy as np
import pytest

from tfsim import api, network as N, xmlconfig

BASE = open(api.default_config()).read()
A = np.exp(2j * np.pi / 3)
FS = np.array([[1, 1, 1], [1, A, A * A], [1, A * A, A]]) / 3


def g1_transformer(xml, extra="", conn=None, child=""):
    """Add attributes (and a child element) to the transformer of generator G1."""
    m = re.search(r'(<Generator id="G1".*?<Transformer )([^>]*?)(>)', xml, re.S)
    attrs = m.group(2)
    for k, v in re.findall(r'(\w+)="([^"]*)"', extra):
        if re.search(rf'\b{k}="', attrs):
            attrs = re.sub(rf'\b{k}="[^"]*"', f'{k}="{v}"', attrs)
        else:
            attrs += f' {k}="{v}"'
    if conn:
        attrs = re.sub(r'connection="[^"]*"', f'connection="{conn}"', attrs)
    return xml[:m.start(2)] + attrs + m.group(3) + child + xml[m.end(3):]


def sim_of(tmp_path, xml, name="n.xml"):
    p = tmp_path / name
    p.write_text(xml)
    return api.Simulator(str(p))


def left_norton_seq(sim):
    scen = sim.scenario()
    pf = sim.power_flow(verbose=False)
    net = N.ScenarioNetwork(sim.cfg, scen, 2.0)
    Y, _ = N.norton(net, "left", pf["emf"], pf.get("ibr_I"))
    return np.diag(FS @ Y @ np.linalg.inv(FS))          # zero, positive, negative sequence admittance


@pytest.mark.parametrize("extra,conn,seq", [
    ('uk_pct="14"', None, 1), ('uk0_pct="9"', None, 0), ('Pcu_kW="2000"', None, 1), ('Pcu0_kW="2000"', None, 0),
    ('i0_pct="20"', "YNyn0", 1), ('i0_0_pct="20"', "YNyn0", 0), ('Pfe_kW="300"', None, 1),
    ('Pfe_kW="300" Pfe0_kW="150"', "YNyn0", 0)])
def test_transformer_parameters_change_the_network(tmp_path, extra, conn, seq):
    ref = left_norton_seq(sim_of(tmp_path, g1_transformer(BASE, "", conn), "a.xml"))
    if "Pfe0_kW" in extra:
        ref = left_norton_seq(sim_of(tmp_path, g1_transformer(BASE, 'Pfe_kW="300"', conn), "a.xml"))
    new = left_norton_seq(sim_of(tmp_path, g1_transformer(BASE, extra, conn), "b.xml"))
    rel = np.abs(new - ref) / np.abs(ref)
    assert rel[seq] > 1e-6, (extra, rel)
    if extra.startswith(("uk0", "Pcu0", "i0_0")) or "Pfe0" in extra:
        assert rel[1] < 1e-12, (extra, rel)               # a zero sequence value leaves the positive sequence alone


def test_transformer_zero_sequence_from_uk0(tmp_path):
    """YNd5 seen from the YN side: zero sequence impedance is uk0 (both leakage halves)."""
    sim = sim_of(tmp_path, g1_transformer(BASE, 'uk0_pct="8" Pcu0_kW="0.001"'))
    xf = sim.model["elements"]["G1"]["spec"]["transformer"]
    w = sim.cfg["omega"]
    zb = 220e3 ** 2 / 200e6
    x0 = w * (xf["L0_s"] + xf["L0_p"] * xf["ratio"] ** 2)
    assert abs(x0 / zb - 0.08) < 1e-6


def test_pfe_loss_and_steady_state(tmp_path):
    """Core loss: the no load loss equals Pfe, and the run with the extra state stays periodic."""
    sim = sim_of(tmp_path, g1_transformer(BASE, 'Pfe_kW="400"'))
    xf = sim.model["elements"]["G1"]["spec"]["transformer"]
    assert abs((220e3 / xf["ratio"]) ** 2 / xf["Rfe1"] - 400e3) < 1e-6 * 400e3
    res = sim.run(trips="", duration_ms=40, dt_us=10, dx_km=4)
    n = int(round(0.02 / 10e-6))
    i = res.i_left
    assert np.max(np.abs(i[:, -n:] - i[:, -2 * n:-n])) < 2e-3 * np.max(np.abs(i))


def test_transformer_hysteresis_child(tmp_path):
    child = '<Hysteresis use="true" B_rated_T="1.6" residual_B_T="0.8 -0.4 -0.4"/>'
    sim = sim_of(tmp_path, g1_transformer(BASE, 'i0_pct="1"', child=child))
    h = sim.model["elements"]["G1"]["spec"]["transformer"]["hysteresis"]
    assert h["use"] and h["B_rated_T"] == 1.6 and h["residual_B_T"] == [0.8, -0.4, -0.4]
    a = sim.run(trips="", duration_ms=30, dt_us=10, dx_km=4)
    b = sim_of(tmp_path, g1_transformer(BASE, 'i0_pct="1"'), "b.xml").run(trips="", duration_ms=30, dt_us=10, dx_km=4)
    assert a.raw["hyst"] and np.max(np.abs(a.i_left - b.i_left)) > 1e-3 * np.max(np.abs(b.i_left))


def ibr_on(xml, control="", dc=None):
    xml = xml.replace('<IBR id="I1" side="left" use="false"', '<IBR id="I1" side="left" use="true"')
    m = re.search(r'<IBR id="I1".*?</IBR>', xml, re.S)
    blk = m.group(0)
    if dc is not None:
        blk = re.sub(r'<DC [^>]*/>', dc, blk)
    blk = blk.replace("<Filter", control + "\n    <Filter")
    return xml[:m.start()] + blk + xml[m.end():]


def test_ibr_control_is_used(tmp_path):
    sims = [sim_of(tmp_path, ibr_on(BASE, f'<Control Imax_pu="{v}" pll_hz="15"/>'), f"i{k}.xml") for k, v in enumerate((1.1, 2.0))]
    ib = sims[0].model["elements"]["I1"]["spec"]["ibr"]
    assert ib["Imax_pu"] == 1.1 and ib["pll_hz"] == 15.0 and ib["Vdc"] == 1200.0
    peaks = []
    for s in sims:
        r = s.run(fault="ABC", x_km=20, rf=0.5, trips="S7 20", duration_ms=60, dt_us=10, dx_km=4)
        peaks.append(np.max(np.abs(r.raw["ctl"]["left.I1"]["i_pk"])))
    assert peaks[1] > 1.2 * peaks[0]
    with pytest.raises(ValueError):
        sim_of(tmp_path, ibr_on(BASE, '<Control Imax="1"/>'), "bad.xml")


def test_battery_state_of_charge(tmp_path):
    dc = '<DC source="battery" V_nom_V="1200" capacity_MWh="0.0001" soc_pct="50" soc_min_pct="20" />'
    sim = sim_of(tmp_path, ibr_on(BASE, dc=dc))
    r = sim.run(trips="", duration_ms=60, dt_us=10, dx_km=4)
    lg = r.raw["ctl"]["left.I1"]
    # 20 MW from 30 percent of 0.36 MJ: empty after about 5.4 ms, then the active current reference is zero
    assert lg["soc_pct"][0] < 50 and np.min(lg["soc_pct"]) <= 20.0 + 1e-6
    assert abs(lg["id_ref"][-1]) < 1e-6 * abs(lg["id_ref"][0])


def test_ct_vt_and_ied_per_terminal(tmp_path):
    from tfsim.comtrade_io import read_comtrade
    dev = ('<CurrentTransformer side="left" use="true" burden_ohm="20" remanence_pu="0.8"/>\n'
           '    <VoltageTransformer side="right" use="true" model="inductive" Cs_nF="0"/>\n  </Devices>')
    zp = BASE.replace('aa_mode="causal"', 'aa_mode="zerophase"')    # record compared with the ideal signal: no group delay
    xml = zp.replace("</Devices>", dev, 1).replace("</TFSim>", '  <Acquisition side="right" sample_rate_hz="4800" bits_per_sample="16"/>\n</TFSim>')
    sim = sim_of(tmp_path, xml)
    assert sim.cfg["acq_sides"]["right"]["fs_hz"] == 4800 and sim.cfg["acq_sides"]["right"]["aa_mode"] == "zerophase"
    res = sim.run(trips="S7 20", duration_ms=60, dt_us=10, dx_km=4)
    res.save(str(tmp_path / "o"), tag="c")
    files = sorted(os.listdir(tmp_path / "o"))
    assert "c_14000Hz_24bit_LEFT.cfg" in files and "c_4800Hz_16bit_RIGHT.cfg" in files
    L = read_comtrade(str(tmp_path / "o" / "c_14000Hz_24bit_LEFT"))
    t = L["time_ms"] * 1e-3
    k = (t > 0.03) & (t < 0.06)
    ideal = np.interp(t[k], res.t, res.i_left[0])
    err_ct = np.max(np.abs(L["data"][3, k] - ideal))
    # without devices the record follows the ideal signal
    sim2 = sim_of(tmp_path, zp, "plain.xml")
    r2 = sim2.run(trips="S7 20", duration_ms=60, dt_us=10, dx_km=4)
    r2.save(str(tmp_path / "p"), tag="c")
    P = read_comtrade(str(tmp_path / "p" / "c_14000Hz_24bit_LEFT"))
    err_plain = np.max(np.abs(P["data"][3, k] - np.interp(t[k], r2.t, r2.i_left[0])))
    assert err_plain < 5e-3 * np.max(np.abs(ideal)) and err_ct > 5 * err_plain          # the CT changes the record


def test_inductive_vt_ferroresonance():
    from tfsim import instruments as I
    w, V = 2 * np.pi * 50, 220e3 / np.sqrt(3)
    dt = 10e-6
    t = np.arange(0, 0.2, dt)
    ph = np.array([V * np.sqrt(2) + 0j])
    v = np.real(ph[0] * np.exp(1j * w * t))[None]
    p = dict(I.VT_DEFAULTS, use=True, model="inductive")
    out = I.InductiveVT(p, w, V).run(v, dt, ph, 0.0)
    assert np.max(np.abs(out - v)) < 0.03 * ph[0].real                 # ratio and phase at rated voltage
    vt = I.InductiveVT(dict(p, Cs_nF=2.0, Cg_nF=0.5), w, V)
    out = vt.run(v, dt, ph, 0.0)
    assert np.max(np.abs(out[0, t > 0.1])) > 1.5 * ph[0].real          # Cs - core circuit drives the core to its knee
