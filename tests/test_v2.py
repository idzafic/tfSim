"""Version 2 configuration: XML reader, toggle list, power flow with transformer ratios, stationarity, API and CLI."""
import cmath
import math

import numpy as np
import pytest

from tfsim import api, xmlconfig


@pytest.fixture(scope="module")
def sim():
    return api.Simulator(api.default_config())


def test_trip_parser_and_toggles():
    tr = xmlconfig.parse_trips("Sw1 40; S7 50, s7 90ms")
    assert tr == [("SW1", 40.0), ("S7", 50.0), ("S7", 90.0)]
    ev = xmlconfig.trips_to_events([("S1", 40), ("S7", 50), ("S7", 90)], {"S1": True, "S7": False})
    assert [(e["target"], e["state"]) for e in ev] == [("S1", "open"), ("S7", "closed"), ("S7", "open")]
    with pytest.raises(ValueError):
        xmlconfig.trips_to_events([("S9", 1)], {"S1": True})


def test_iec_vector_group_conversion():
    # generator step up YNd5: end element (LV, delta) is side 1, the bus (HV, grounded star) side 2
    assert xmlconfig.iec_to_internal("YNd5", end_is_lv=True) == "Dyn7"
    assert xmlconfig.iec_to_internal("Dyn11", end_is_lv=True) == "YNd1"
    assert xmlconfig.iec_to_internal("YNyn0", end_is_lv=True) == "YNyn0"


def test_defaults_220kv_200km(sim):
    assert sim.cfg["base_kV_ll"] == 220.0 and sim.cfg["length_km"] == 200.0
    g1 = sim.model["elements"]["G1"]["spec"]
    assert g1["kV_end"] == 6.0 and abs(g1["transformer"]["ratio"] - 220 / 6) < 1e-12


def test_power_flow_setpoints(sim):
    pf = sim.power_flow(verbose=False)
    rep = {r["id"]: r for r in pf["report"]}
    assert pf["nr"]["mismatch"] < 1e-10
    assert abs(rep["G1"]["V_term_pu"] - 1.0) < 1e-9 and abs(rep["G2"]["V_term_pu"] - 1.0) < 1e-9
    assert abs(rep["G2"]["P_term_MW"] + 100.0) < 1e-6


def test_vector_group_phase_shift(sim):
    """YNd5: the HV voltage leads the LV voltage by 150 degrees (plus the small angle of the leakage drop)."""
    pf = sim.power_flow(verbose=False)
    f = next(x for x in sim.model["scen"]["sides"]["left"]["feeders"] if x["id"] == "G1")
    E = pf["emf"][("left", "G1")][0]
    vb = pf["sol"]["V_L"][0]
    d = math.degrees(cmath.phase(vb / E))
    assert abs(((d - 150.0 + 180) % 360) - 180) < 20.0


def test_prefault_is_stationary(sim):
    r = sim.run(trips="", duration_ms=20, dt_us=10)
    pf, w = r.power_flow, sim.cfg["omega"]
    ref = np.real(pf["sol"]["I_L"][:, None] * np.exp(1j * w * r.t))
    assert np.max(np.abs(r.i_left - ref)) / np.max(np.abs(ref)) < 1e-6


def test_runtime_override_and_cli(tmp_path, sim):
    scen = sim.scenario(fault="bcg", x_km=120, rf=2, trips="S7 20; S7 70", switches="S2=closed")
    assert scen["fault"]["type"] == "BC-G" and scen["fault"]["location_km"] == 120
    assert [e["state"] for e in scen["events"]] == ["closed", "open"]
    with pytest.raises(ValueError):
        sim.scenario(x_km=250)
    from tfsim import cli
    assert cli.main(["run", "--fault", "AG", "--x-km", "50", "--trips", "S7 10", "--duration-ms", "30", "--dt-us", "20",
                     "--out-dir", str(tmp_path), "--no-comtrade"]) == 0
    z = np.load(tmp_path / "tfsim_truth.npz")
    assert np.max(np.abs(z["fault_current"])) > 100.0


@pytest.mark.parametrize("m,order", [("LIIIA6", 6), ("LIIIB6", 6), ("LIIIC6", 6), ("GL6", 6), ("RADAU5", 5)])
def test_observed_order_high_order_methods(m, order):
    import scipy.linalg as sl
    import scipy.sparse as sp
    from tfsim.simulator import GaussLegendreTimeIntegrator as G
    A = sp.csc_matrix(np.array([[0, 1.0], [-1.0, -0.1]]))
    y0, T = np.array([1.0, 0.0]), 2.0
    ex = sl.expm(A.toarray() * T) @ y0
    errs = []
    for n in (20, 40):
        it, y = G(A, T / n, m), y0.copy()
        for k in range(n):
            y = it.step(y, k * T / n, lambda t: np.zeros(2))
        errs.append(np.linalg.norm(y - ex))
    assert abs(math.log2(errs[0] / errs[1]) - order) < 0.2


def test_lobatto_generator_reproduces_tables():
    from tfsim.simulator import irk_tableau, lobatto_tableau
    for s, o in ((2, "2"), (3, "4")):
        for fam in "ABC":
            c, a, b = lobatto_tableau(s, fam)
            c2, a2, b2 = irk_tableau("LIII" + fam + o)
            assert np.max(np.abs(a - a2)) < 1e-14 and np.max(np.abs(b - b2)) < 1e-14


@pytest.mark.parametrize("fmt,bits", [("ascii", 16), ("binary", 16), ("binary32", 24), ("float32", 24), ("ascii", 24)])
def test_comtrade_formats_both_terminals(tmp_path, sim, fmt, bits):
    """Anti alias filter, A/D and COMTRADE at both terminals; the file read back matches the filtered signal."""
    from tfsim.comtrade_io import read_comtrade
    res = sim.run(trips="S7 20", duration_ms=40, dt_us=10)
    res.cfg = dict(res.cfg, acq=dict(res.cfg["acq"], bits=bits, aa_mode="zerophase"))  # readback check without group delay
    res.save(str(tmp_path), tag="c", fmt=fmt)
    for side, v, i in (("LEFT", res.v_left, res.i_left), ("RIGHT", res.v_right, res.i_right)):
        rec = read_comtrade(str(tmp_path / f"c_14000Hz_{bits}bit_{side}"))
        assert rec["data"].shape[0] == 6 and rec["fs_hz"] == 14000.0
        t = rec["time_ms"] * 1e-3
        k = (t > 0.005) & (t < 0.015)                  # prefault part: the filter has no effect at 50 Hz
        for ch, x in ((0, v[0]), (3, i[0])):
            ref = np.interp(t[k], res.t, x)
            err = np.max(np.abs(rec["data"][ch, k] - ref)) / np.max(np.abs(x))
            assert err < (2e-3 if bits == 16 else 1e-3), (side, ch, err)


def test_defaults_radau5_and_causal_filter():
    """Defaults chosen from the solver study: Radau IIA 5 and a causal anti alias filter."""
    from tfsim import api
    s = api.Simulator(api.default_config())
    assert s.model["sim"]["solver"] == "radau5" and s.cfg["acq"]["aa_mode"] == "causal"
