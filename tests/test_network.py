"""Tests of the scenario engine (generators, loads, transformers, pi equivalents, switches, arc, Radau IIA)."""
import copy, math
import numpy as np
import pytest
from scipy.signal import butter, sosfiltfilt

from tfsim import simulator as fsim
from tfsim import network as N
from tfsim import comparison as ce


def dft(x, t, f, nper):
    m = t >= t[-1] - nper / f
    return 2 * np.mean(x[m] * np.exp(-2j * np.pi * f * t[m]))


def load_scn(name="load1", closed=True, P=60.0, Q=20.0, conn="Dyn11"):
    return {"name": name, "kind": "load", "end": {"P_MW": P, "Q_MVar": Q, "V_kV_ll": 220.0, "grounded": True},
            "transformer": {"use": True, "connection": conn, "ratio": 1.0, "L1_p": 0.01, "L1_s": 0.01, "Lm1": 2e3, "Lm0": 2e3},
            "pi": {"use": True, "R1": 0.1, "L1": 2e-3, "C1": 5e-8}, "switch": {"use": True, "closed": closed}}


def test_feeders_disabled_reproduces_legacy_engine(cfg):
    """Without transformer, pi and switch the scenario engine equals the original simulator (rel diff < 1e-12)."""
    sc = N.default_scenario(cfg, with_transformer_pi=False); sc["duration_ms"] = 26.0
    r = N.run_scenario(cfg, sc, dx=0.5, dt=2.5e-6, order=4, startup_steps=0, verbose=False)
    _, sig, _ = ce.pde_terminals(cfg, 38.0, "A-G", 4.0, 0.026, dt=2.5e-6, dx=0.5, order=4)
    n = min(r["abc"].shape[1], sig.shape[1])
    assert np.abs(r["abc"][:, :n] - sig[:, :n]).max() / np.abs(sig[:, :n]).max() < 1e-12


def test_feeder_two_port_equals_hand_built_ladder(cfg):
    """Transformer T model, pi and switch against an independently written ABCD cascade (positive sequence)."""
    w = cfg["omega"]; sc = N.default_scenario(cfg)
    f = sc["sides"]["left"]["feeders"][0]; X, P, E = f["transformer"], f["pi"], f["end"]
    net = N.ScenarioNetwork(cfg, sc, 0.5)
    ph = N.feeder_phasor(net.feeders["left"][0], net, "left")
    p = N.A_VEC
    y21 = (N.to_abc(ph["G"], net.T) @ p)[0]; y22 = (N.to_abc(ph["Y"], net.T) @ p)[0]
    ser = lambda Z: np.array([[1, Z], [0, 1]], complex)
    sh = lambda Y: np.array([[1, 0], [Y, 1]], complex)
    M = (ser(E["R1"] + 1j * w * E["L1"] + X["R1_p"] + 1j * w * X["L1_p"]) @ sh(1 / (1j * w * X["Lm1"]))
         @ ser(X["R1_s"] + 1j * w * X["L1_s"]) @ sh(1j * w * P["C1"] / 2) @ ser(P["R1"] + 1j * w * P["L1"])
         @ sh(1j * w * P["C1"] / 2) @ ser(N.R_ON))
    assert abs(y21 - 1 / M[0, 1]) / abs(1 / M[0, 1]) < 1e-10
    assert abs(y22 + M[0, 0] / M[0, 1]) / abs(M[0, 0] / M[0, 1]) < 1e-8


def test_prefault_is_stationary(cfg):
    sc = N.default_scenario(cfg); sc["duration_ms"] = 30.0
    sc["events"] = [{"t_ms": 10.0, "target": "left.gen", "state": "closed"}]     # event that changes nothing
    r = N.run_scenario(cfg, sc, dx=0.5, dt=2.5e-6, order=4, startup_steps=0, verbose=False)
    ex = N.initial_state(r["net"], r["pf"], r["t"][-1])
    assert np.abs(r["y_final"] - ex).max() / np.abs(ex).max() < 1e-6      # measured 1.9e-8


@pytest.mark.parametrize("conn,pet", [("YNyn0", False), ("Dd0", False), ("Dyn11", True)])
def test_faulted_steady_state_by_connection(cfg, conn, pet):
    """Time domain DFT against the independent Norton phasor solution. Limited by dt = 20 us and a 4 cycle window."""
    sc = N.default_scenario(cfg)
    for sd in ("left", "right"):
        x = sc["sides"][sd]["feeders"][0]["transformer"]
        x["connection"] = conn; x["L0_p"] = x["L1_p"]; x["L0_s"] = x["L1_s"]
        if pet:
            C0 = cfg["seq0"]["C"] * cfg["length_km"] + 2 * sc["sides"][sd]["feeders"][0]["pi"]["C0"]
            x["Ln_s"] = (1 / (cfg["omega"] ** 2 * C0)) * 2 / 3.0
    sc["duration_ms"] = 420.0
    r = N.run_scenario(cfg, sc, dx=0.5, dt=20e-6, order=4, startup_steps=6, verbose=False)
    ref = N.faulted_phasors(cfg, r["net"], r["pf"], "A-G", 4.0)
    errs = [abs(dft(r["abc"][3 * g + ph], r["t"], 50.0, 4) - ref[k][ph]) / np.abs(ref[k]).max()
            for g, k in enumerate(("V_L", "I_L", "V_R", "I_R_into")) for ph in range(3)]
    assert max(errs) < 2e-3                                              # measured 2.5e-4 to 5.8e-4
    if conn == "Dd0":                                                    # capacitive only: no zero sequence path
        assert abs(ref["I_L"].sum() / 3) < 0.01 * abs(ref["I_L"][0])
    if pet:                                                              # tuned coil reduces the fault current
        sc2 = copy.deepcopy(sc)
        for sd in ("left", "right"):
            sc2["sides"][sd]["feeders"][0]["transformer"]["Ln_s"] = 0.0
        net2 = N.ScenarioNetwork(cfg, sc2, 0.5)
        ref2 = N.faulted_phasors(cfg, net2, N.prefault(cfg, net2), "A-G", 4.0)
        assert abs(ref["I_L"][0]) < 0.5 * abs(ref2["I_L"][0])


def test_switch_event_opens_generator_feeder(cfg):
    sc = N.default_scenario(cfg); sc["duration_ms"] = 60.0
    sc["events"] = [{"t_ms": 20.0, "target": "left.gen", "state": "open"}]
    r = N.run_scenario(cfg, sc, dx=0.5, dt=5e-6, order=4, startup_steps=6, verbose=False)
    i = r["abc"][3:6]
    i_before = np.abs(r["pf"]["sol"]["I_L"]).max()          # peak phasor of the prefault current
    assert i_before > 100.0 and np.abs(i[:, -200:]).max() < 0.01 * i_before


def test_arc_branch_runs_and_has_finite_resistance(cfg):
    sc = N.default_scenario(cfg); sc["duration_ms"] = 50.0
    sc["fault"]["resistor"]["closed"] = False
    sc["fault"]["arc"] = {"use": True, "closed": False, "Ra": 0.5, "P0_W": 2e6, "theta_s": 5e-4, "g0": 20.0}
    sc["events"] = [{"t_ms": 20.0, "target": "fault.arc", "state": "closed"}]
    r = N.run_scenario(cfg, sc, dx=0.5, dt=5e-6, order=4, startup_steps=6, verbose=False)
    assert 0.5 < r["net"].arc_resistance() < 100.0 and np.abs(r["abc"][3:6]).max() > 1000.0


def test_load_power_ramp_without_switching(cfg):
    sc = N.default_scenario(cfg); sc["duration_ms"] = 80.0
    sc["sides"]["right"]["feeders"].append(load_scn())
    sc["events"] = [{"t_ms": 10.0, "target": "right.load1", "param": "scale", "value": 1.5, "ramp_ms": 10.0, "from": 1.0},
                    {"t_ms": 60.0, "target": "fault.resistor", "state": "closed"}]
    sc["fault"]["resistor"]["R"] = 1e6          # practically open, keeps the run on the healthy network
    r = N.run_scenario(cfg, sc, dx=0.5, dt=5e-6, order=5, startup_steps=0, verbose=False)
    net = r["net"]; f = net.feeder("right", "load1"); o = net.off[("right", "load1")]
    assert abs(f.scale - 1.5) < 1e-12


def test_scenario_validation_rejects_bad_input(cfg):
    sc = N.default_scenario(cfg)
    bad = copy.deepcopy(sc); bad["events"] = [{"t_ms": 500.0, "target": "left.gen", "state": "open"}]
    with pytest.raises(ValueError):
        N.validate_scenario(bad)
    bad = copy.deepcopy(sc); bad["events"] = [{"t_ms": 5.0, "target": "left.nothing", "state": "open"}]
    with pytest.raises(ValueError):
        N.validate_scenario(bad)
    with pytest.raises(ValueError):
        N.parse_connection("Xz5")


def test_transformer_connection_classes():
    assert N.parse_connection("YNyn0")["zero"] == "through"
    assert N.parse_connection("Dyn11")["zero"] == "shunt_sec" and N.parse_connection("Dyn11")["clock"] == 11
    assert N.parse_connection("YNd1")["zero"] == "blocked" and N.parse_connection("Dd0")["zero"] == "blocked"


def test_radau_handles_stiff_switch_closing(cfg):
    """Closing a load feeder switch is stiff (R_on times small capacitances). GL4 without startup fails, Radau IIA does not."""
    def sc():
        s = N.default_scenario(cfg); s["duration_ms"] = 16.0
        s["sides"]["right"]["feeders"].append(load_scn(closed=False))
        s["events"] = [{"t_ms": 10.0, "target": "right.load1", "state": "closed"}]
        return s
    def band(r, k):
        dt = r["t"][1] - r["t"][0]
        return sosfiltfilt(butter(4, 3500 / (0.5 / dt), output="sos"), r["abc"], axis=1)[:, ::k]
    ref = band(N.run_scenario(cfg, sc(), 0.5, 1e-6, 5, 0, False), 10)
    def err(order, start):
        b = band(N.run_scenario(cfg, sc(), 0.5, 5e-6, order, start, False), 2)
        m = min(b.shape[1], ref.shape[1]); rows = [3, 4, 5, 9, 10, 11]
        return np.abs(b[rows, 50:m - 50] - ref[rows, 50:m - 50]).max() / np.abs(ref[rows, 50:m - 50]).max()
    e_gl, e_rd = err(4, 0), err(5, 0)
    assert e_rd < 1e-2 and e_gl > 10 * e_rd


def _hl_spectrum(x, t, f0, h, nper=2):
    m = t >= t[-1] - nper / f0
    return 2 * np.mean(x[m] * np.exp(-2j * np.pi * h * f0 * t[m]))


def test_harmonic_load_injects_prescribed_spectrum_with_correct_sequences(cfg):
    """Injected current spectrum equals the prescribed one, 5th is negative and 7th positive sequence."""
    sc = N.default_scenario(cfg); sc["duration_ms"] = 60.0
    sc["fault"]["resistor"]["closed"] = False; sc["events"] = []
    cfg2 = copy.deepcopy(cfg)
    cfg2["devices"]["hload"]["left"] = {"use": True, "I1_A_peak": 100.0, "h5": -0.20, "h7": 0.143, "h11": -0.091,
                                        "h13": 0.077, "t_on_ms": 0.0, "ramp_ms": 2.0, "phase_deg": 0.0}
    r = N.run_scenario(cfg2, sc, dx=0.5, dt=5e-6, order=4, startup_steps=0, verbose=False, t_start_ms=0.0)
    assert r["hload_log"], "run_scenario must return the harmonic log"
    t_l, i_l = r["hload_log"]["left"]
    f0 = cfg["omega"] / (2 * math.pi)
    a = np.exp(2j * math.pi / 3)
    for h, frac, seq in ((5, 0.20, "neg"), (7, 0.143, "pos"), (11, 0.091, "neg"), (13, 0.077, "pos")):
        ph = np.array([_hl_spectrum(i_l[:, k], t_l, f0, h) for k in range(3)])
        pos = abs(ph[0] + a * ph[1] + a * a * ph[2]) / 3
        neg = abs(ph[0] + a * a * ph[1] + a * ph[2]) / 3
        assert abs(max(pos, neg) - 100.0 * frac) < 0.01 * 100.0 * frac
        assert (pos > 20 * neg) if seq == "pos" else (neg > 20 * pos)


def test_harmonic_load_distorts_bus_voltage_and_line_current(cfg):
    sc = N.default_scenario(cfg); sc["duration_ms"] = 60.0
    sc["fault"]["resistor"]["closed"] = False; sc["events"] = []
    base = N.run_scenario(cfg, sc, dx=0.5, dt=5e-6, order=4, startup_steps=0, verbose=False, t_start_ms=0.0)
    cfg2 = copy.deepcopy(cfg)
    cfg2["devices"]["hload"]["left"] = {"use": True, "I1_A_peak": 100.0, "h5": -0.20, "h7": 0.143, "h11": -0.091,
                                        "h13": 0.077, "t_on_ms": 0.0, "ramp_ms": 2.0, "phase_deg": 0.0}
    r = N.run_scenario(cfg2, sc, dx=0.5, dt=5e-6, order=4, startup_steps=0, verbose=False, t_start_ms=0.0)
    f0 = cfg["omega"] / (2 * math.pi)
    v0, v1 = abs(_hl_spectrum(base["abc"][0], base["t"], f0, 5)), abs(_hl_spectrum(r["abc"][0], r["t"], f0, 5))
    i0, i1 = abs(_hl_spectrum(base["abc"][3], base["t"], f0, 5)), abs(_hl_spectrum(r["abc"][3], r["t"], f0, 5))
    assert v1 > 20 * max(v0, 1.0) and i1 > 20 * max(i0, 0.01)
    assert np.isfinite(r["abc"]).all()
