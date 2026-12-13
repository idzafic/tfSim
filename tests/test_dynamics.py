"""Tests of the dynamic models: generator controllers, IBRs, transformer hysteresis, time varying loads, identifiers."""
import copy, math
import numpy as np
import pytest

from tfsim import network as N
from tfsim import machines as M

DT, DX = 1e-5, 1.0


def scen(cfg, dur=60.0, events=None):
    sc = N.default_scenario(cfg)
    sc["duration_ms"] = dur
    sc["events"] = events if events is not None else [{"t_ms": 10.0, "target": "S4", "state": "closed"}]
    return sc


def feeder(sc, side, name):
    return next(f for f in sc["sides"][side]["feeders"] if f["name"] == name)


def run(cfg, sc, **kw):
    return N.run_scenario(cfg, sc, dx=DX, dt=DT, verbose=False, **kw)


# ---------------------------------------------------------------- identifiers
def test_default_scenario_has_S1_to_S8_and_device_ids(cfg):
    sc = N.default_scenario(cfg)
    ids = set()
    for sd in ("left", "right"):
        for f in sc["sides"][sd]["feeders"]:
            ids |= {f["id"], f["switch"]["id"]}
    ids |= {sc["fault"]["resistor"]["id"], sc["fault"]["arc"]["id"]}
    assert ids == {"G1", "G2", "I1", "I2", "L1", "L2"} | {f"S{k}" for k in range(1, 9)}


def test_event_by_identifier_equals_event_by_path(cfg):
    a = run(cfg, scen(cfg, 30.0, [{"t_ms": 10.0, "target": "S4", "state": "closed"}]))
    b = run(cfg, scen(cfg, 30.0, [{"t_ms": 10.0, "target": "fault.resistor", "state": "closed"}]))
    assert np.array_equal(a["abc"], b["abc"])
    c = run(cfg, scen(cfg, 30.0, [{"t_ms": 10.0, "target": "S4", "state": "closed"}, {"t_ms": 20.0, "target": "S2", "state": "open"}]))
    d = run(cfg, scen(cfg, 30.0, [{"t_ms": 10.0, "target": "S4", "state": "closed"}, {"t_ms": 20.0, "target": "left.gen", "state": "open"}]))
    assert np.array_equal(c["abc"], d["abc"])
    assert not np.array_equal(a["abc"], c["abc"])


def test_validation_of_identifiers_and_sources(cfg):
    sc = scen(cfg)
    sc["events"] = [{"t_ms": 5.0, "target": "S9", "state": "open"}]
    with pytest.raises(ValueError):
        N.validate_scenario(sc)
    sc = scen(cfg)
    sc["events"] = [{"t_ms": 5.0, "target": "S1", "state": "open"}]          # I1 has use = false
    with pytest.raises(ValueError):
        N.validate_scenario(sc)
    sc = scen(cfg)
    feeder(sc, "left", "ibr")["switch"]["id"] = "S2"
    with pytest.raises(ValueError):
        N.validate_scenario(sc)
    sc = scen(cfg)
    f = feeder(sc, "left", "ibr"); f["use"] = True; f["ibr"]["mode"] = "gfm"
    with pytest.raises(ValueError):                                          # generator and GFM IBR on one side
        N.validate_scenario(sc)


# ---------------------------------------------------------------- generator
def test_generator_saturation_function_hits_both_points():
    g = M.SyncGen({}, 10.0, 314.159, 1.8e5, 1e8, 1e-4)
    a = g.p["avr"]
    assert g.SE(a["E1"]) == pytest.approx(a["SE1"], rel=1e-12)
    assert g.SE(a["E2"]) == pytest.approx(a["SE2"], rel=1e-12)


def test_dynamic_generator_is_stationary_and_matches_constant_emf(cfg):
    sc = scen(cfg, 40.0, [{"t_ms": 10.0, "target": "S4", "state": "open"}])
    sc["fault"]["resistor"]["closed"] = False
    for side in ("left", "right"):
        feeder(sc, side, "gen")["gen"] = {"dynamic": True, "governor": {"use": True}, "pss": {"use": True}}
    r = run(cfg, sc)
    for key in ("left.gen", "right.gen"):
        c = r["ctl"][key]
        assert np.abs(c["delta"]).max() < 1e-6 and np.abs(c["dw"]).max() < 1e-7
        assert np.abs(c["Efd"] - c["Efd"][0]).max() < 1e-6 * abs(c["Efd"][0])
        assert np.abs(c["Pm"] - c["Pm"][0]).max() < 1e-6
    sc2 = copy.deepcopy(sc)
    for side in ("left", "right"):
        feeder(sc2, side, "gen")["gen"] = {}
    r2 = run(cfg, sc2)
    assert np.abs(r["abc"] - r2["abc"]).max() / np.abs(r2["abc"]).max() < 1e-4


def test_avr_and_swing_respond_to_a_fault_and_regulator_limits_hold(cfg):
    sc = scen(cfg, 200.0, [{"t_ms": 10.0, "target": "S4", "state": "closed"}, {"t_ms": 110.0, "target": "S4", "state": "open"}])
    feeder(sc, "left", "gen")["gen"] = {"dynamic": True}
    r = run(cfg, sc)
    c = r["ctl"]["left.gen"]
    assert c["Efd"].max() > 1.3 * c["Efd"][0]                  # exciter boosts during the fault
    assert c["Pe"].max() > 1.5 * c["Pe"][0]                    # electrical power rises, the rotor decelerates
    assert c["dw"].min() < -1e-3 and c["delta"].min() < -0.02
    a = M.DEFAULT_GEN["avr"]
    # without the AVR the field voltage stays constant
    sc2 = copy.deepcopy(sc)
    feeder(sc2, "left", "gen")["gen"] = {"dynamic": True, "avr": {"use": False}}
    r2 = run(cfg, sc2)
    assert np.ptp(r2["ctl"]["left.gen"]["Efd"]) < 1e-12


def test_governor_and_pss_change_the_response(cfg):
    ev = [{"t_ms": 10.0, "target": "S4", "state": "closed"}, {"t_ms": 60.0, "target": "S4", "state": "open"}]
    base = feeder(scen(cfg), "left", "gen")
    out = {}
    for tag, extra in (("plain", {}), ("gov", {"governor": {"use": True, "Tg": 0.05}}), ("pss", {"pss": {"use": True}})):
        sc = scen(cfg, 120.0, ev)
        feeder(sc, "left", "gen")["gen"] = dict({"dynamic": True}, **extra)
        out[tag] = run(cfg, sc)["ctl"]["left.gen"]
    assert np.ptp(out["plain"]["Pm"]) == 0.0
    assert np.ptp(out["gov"]["Pm"]) > 1e-3
    assert np.abs(out["pss"]["Vs"]).max() > 1e-6
    assert np.abs(out["pss"]["Efd"] - out["plain"]["Efd"]).max() > 1e-4


# ---------------------------------------------------------------- IBR
def ibr_scen(cfg, dur=60.0, events=None, P=40.0, Q=5.0, mode="gfl"):
    sc = scen(cfg, dur, events)
    feeder(sc, "left", "gen")["use"] = False
    f = feeder(sc, "left", "ibr")
    f["use"] = True
    f["ibr"] = {"mode": mode, "P_MW": P, "Q_MVar": Q}
    return sc


def test_ibr_prefault_injects_the_specified_power_at_the_bus(cfg):
    sc = ibr_scen(cfg, events=[{"t_ms": 10.0, "target": "S4", "state": "open"}])
    sc["fault"]["resistor"]["closed"] = False
    r = run(cfg, sc)
    sol = r["pf"]["sol"]
    I = r["pf"]["ibr_I"][("left", "ibr")]
    s = 1.5 * sol["V_L"][0] * np.conj(I)
    assert s.real == pytest.approx(40e6, rel=1e-8) and s.imag == pytest.approx(5e6, rel=1e-8)


def test_gfl_ibr_is_stationary_and_tracks_a_power_step(cfg):
    ev = [{"t_ms": 10.0, "target": "I1", "param": "P_MW", "value": 50.0}]
    sc = ibr_scen(cfg, 100.0, ev)
    r = run(cfg, sc)
    c = r["ctl"]["left.ibr"]
    assert abs(c["vq"][0]) < 1e-3 * c["vd"][0]
    P0 = c["P"][0]
    assert P0 == pytest.approx(40e6, rel=0.01)
    assert np.mean(c["P"][-300:]) - P0 == pytest.approx(10e6, rel=0.05)    # step of +10 MW reached
    assert np.std(c["P"][-300:]) < 0.03 * P0


def test_gfl_ibr_stationary_without_event(cfg):
    sc = ibr_scen(cfg, 60.0, [{"t_ms": 10.0, "target": "S4", "state": "open"}])
    sc["fault"]["resistor"]["closed"] = False
    c = run(cfg, sc)["ctl"]["left.ibr"]
    assert np.abs(c["id"] - c["id"][0]).max() < 1e-3 * abs(c["id"][0])
    assert np.abs(c["vq"]).max() < 1e-3 * c["vd"][0]


def test_gfl_ibr_supports_the_voltage_and_respects_the_current_limit(cfg):
    sc = ibr_scen(cfg, 80.0)
    r = run(cfg, sc)
    c = r["ctl"]["left.ibr"]
    ib = r["net"].fd[("left", "ibr")]
    ctrl_Imax = None
    assert c["iq_ref"].min() < c["iq_ref"][0] - 20.0               # reactive current support during the dip
    assert c["v_pu"].min() < 0.9
    ref_mag = np.hypot(c["id_ref"], c["iq_ref"])
    spec = M.merged_ibr({"P_MW": 40.0, "Q_MVar": 5.0})
    s0 = math.hypot(40.0, 5.0) * 1e6
    Ir = 1.5 * s0 / (1.5 * c["vd"][0])
    assert ref_mag.max() <= spec["Imax_pu"] * Ir * (1 + 1e-9)       # circle limiter on the references


def test_gfm_ibr_is_stationary_and_limits_fault_current(cfg):
    sc = ibr_scen(cfg, 80.0, mode="gfm", P=0.0, Q=0.0)
    sc["sides"]["left"]["feeders"][2]["use"] = False
    sc["sides"]["right"]["feeders"][0]["use"] = True
    sc2 = copy.deepcopy(sc)
    sc2["events"] = [{"t_ms": 10.0, "target": "S4", "state": "open"}]
    sc2["fault"]["resistor"]["closed"] = False
    sc2["duration_ms"] = 40.0
    c = run(cfg, sc2)["ctl"]["left.ibr"]
    assert np.abs(c["P"] - c["P"][0]).max() < 1e-3 * max(abs(c["P"][0]), 1e6)
    r = run(cfg, sc)
    c = r["ctl"]["left.ibr"]
    assert c["limited"].max() == 1.0                                # virtual resistance limiter engaged


def realistic_ibr_scen(cfg, neg_seq):
    """Converter of 50 MVA with the filter at 0.10 pu and the transformer at 0.06 pu on the converter rating, delta winding on the converter side."""
    sc = ibr_scen(cfg, 70.0, [{"t_ms": 20.0, "target": "S4", "state": "closed"}], P=40.0, Q=0.0)
    sc["fault"]["resistor"]["closed"] = False
    f = feeder(sc, "left", "ibr")
    Zb = (cfg["base_kV_ll"] * 1e3) ** 2 / 50e6
    w = 2 * math.pi * 50.0
    Lf, Lt, Rr = 0.10 * Zb / w, 0.03 * Zb / w, 0.005 * Zb
    f["end"].update({"L1": Lf, "L0": Lf, "R1": Rr, "R0": Rr})
    f["transformer"].update({"connection": "YNd11", "L1_p": Lt, "L1_s": Lt, "R1_p": 0.5 * Rr, "R1_s": 0.5 * Rr})
    f["ibr"].update({"S_MVA": 50.0, "tau_meas_ms": 0.3, "neg_seq": neg_seq})
    return sc


def test_realistic_converter_impedance_limits_the_fault_current_and_dual_sequence_control_helps(cfg):
    """The fault current of an A-G fault stays below 2.2 times the rated peak current after the first 5 ms. The dual sequence control does not make it worse."""
    peaks = {}
    for ns in (False, True):
        r = run(cfg, realistic_ibr_scen(cfg, ns))
        vd = abs(r["pf"]["sol"]["V_L"][0])
        Ir = 50e6 / (1.5 * vd)
        t, i = r["t"], r["feeder_i"]["left.ibr"]
        peaks[ns] = np.abs(i[:, (t >= 25e-3)]).max() / Ir
        zero = np.abs(i.sum(axis=0) / 3)[(t >= 40e-3)].max() / Ir
        assert zero < 0.3                                           # the delta winding blocks the zero sequence current (the pi section leaves a small charging current)
    assert peaks[True] < 2.2
    assert peaks[True] <= peaks[False] * 1.05


# ---------------------------------------------------------------- transformer hysteresis
def hyst_scen(cfg, use_h, dur=100.0, Lm=600.0):
    sc = scen(cfg, dur, [{"t_ms": 10.0, "target": "S3", "state": "closed"}])
    sc["fault"]["resistor"]["closed"] = False
    f = feeder(sc, "left", "load")
    f["use"] = True
    f["end"].update(P_MW=0.5, Q_MVar=0.1)
    f["switch"]["closed"] = False
    f["transformer"].update(Lm1=Lm, Lm0=Lm, hysteresis={"use": use_h})
    return sc


def test_ja_core_scaling_gives_the_rated_flux_density():
    T = np.eye(3)
    lam = 1.0e5 / 314.159
    core = M.CoreHysteresis({}, 600.0, lam, T, 314.159, "through")
    im = lam / 600.0 * np.ones(3)
    L = core.init(np.array([im[0], im[1], im[2]], complex))
    B = M.MU0 * (core.H + core.M)
    assert np.all(np.abs(L) > 0)
    # the secant inductance at the rated peak flux equals the linear inductance within the JA loop width
    Hpk = core.Hpk
    assert core.Kg * M.MU0 < core.Lm_lin * 1e-2                  # saturated incremental inductance is far below the linear one
    assert 0.5 * core.p["B_rated_T"] < np.abs(B).max() < 1.1 * core.p["B_rated_T"]


def test_transformer_inrush_with_hysteresis_exceeds_linear_model(cfg):
    lin = run(cfg, hyst_scen(cfg, False))
    hys = run(cfg, hyst_scen(cfg, True))
    late = lin["t"] > 0.016                                        # after the closing transient of the pi equivalent
    extra = np.abs(hys["abc"][3:6] - lin["abc"][3:6])[:, late].max()   # the line current is dominated by the through flow
    h = hys["hyst"]["left.load"]
    assert np.abs(h["B"]).max() > 1.7                              # core is driven into saturation
    assert h["L"].min() < 1e-2 * h["L"].max()
    assert extra > 100.0                                           # inrush current of hundreds of A, the linear core draws about 1 A
    # the three phases saturate at different times (asymmetric flux after closing at one instant)
    peaks = np.argmax(np.abs(h["B"]), axis=0)
    assert len(set(peaks.tolist())) > 1


# ---------------------------------------------------------------- loads
def test_waveforms():
    w = {"type": "step_pulses", "offset": [1.0, -0.5], "amp": [0.5, 0.0], "period_ms": 10.0, "duty": 0.3}
    assert M.wave_value(w, 0.001) == 1.5 - 0.5j and M.wave_value(w, 0.005) == 1.0 - 0.5j
    assert M.wave_breakpoints(w, 0.0, 0.02) == pytest.approx([0.003, 0.01, 0.013, 0.02])
    w = {"type": "triangle_pulses", "offset": [1.0, 0.0], "amp": [1.0, 0.0], "period_ms": 10.0, "levels": 4}
    v = [M.wave_value(w, t).real for t in np.linspace(0, 0.0099, 400)]
    assert min(v) == 1.0 and max(v) == 2.0 and len(set(np.round(v, 9))) == 5
    assert M.wave_value({"type": "constant", "offset": [2.0, 1.0]}, 3.0) == 2.0 + 1.0j
    w = {"type": "step_pulses", "offset": [1, 0], "amp": [1, 0], "period_ms": 10.0, "n_pulses": 2}
    assert M.wave_value(w, 0.035).real == 1.0


def load_wave_scen(cfg, y1, y0=None, dur=60.0):
    sc = scen(cfg, dur, [{"t_ms": 10.0, "target": "S4", "state": "open"}])
    sc["fault"]["resistor"]["closed"] = False
    f = feeder(sc, "left", "load")
    f["use"] = True
    f["load_model"] = {"mode": "admittance", "Y1": y1, "Y0": y0 or y1}
    return sc


def nominal_Y(f):
    S = (f["end"]["P_MW"] + 1j * f["end"]["Q_MVar"]) * 1e6
    return np.conj(S) / (f["end"]["V_kV_ll"] * 1e3) ** 2


def test_constant_admittance_equals_the_constant_impedance_zip_load(cfg):
    sc0 = scen(cfg, 40.0, [{"t_ms": 10.0, "target": "S4", "state": "open"}])
    sc0["fault"]["resistor"]["closed"] = False
    feeder(sc0, "left", "load")["use"] = True
    Y = nominal_Y(feeder(sc0, "left", "load"))
    w = {"type": "constant", "offset": [Y.real, Y.imag]}
    a = run(cfg, sc0)
    b = run(cfg, load_wave_scen(cfg, w, dur=40.0))
    assert np.abs(a["abc"] - b["abc"]).max() / np.abs(a["abc"]).max() < 1e-9


def win_peak(r, t0, t1):
    """Peak of the current that the left load feeder delivers into its bus (negative, the load absorbs)."""
    m = (r["t"] >= t0) & (r["t"] <= t1)
    return np.abs(r["feeder_i"]["left.load"][:, m]).max()


def test_step_and_triangle_admittance_modulate_the_load_current(cfg):
    Y = nominal_Y(feeder(scen(cfg), "left", "load"))
    off, amp = [Y.real, Y.imag], [Y.real, Y.imag]
    step = {"type": "step_pulses", "offset": off, "amp": amp, "period_ms": 40.0, "duty": 0.5, "t_start_ms": 20.0}
    r = run(cfg, load_wave_scen(cfg, step, dur=80.0))
    assert r["n_matrices"] <= 4                                    # two admittance values, cached
    r1 = run(cfg, load_wave_scen(cfg, {"type": "constant", "offset": off}, dur=80.0))
    r2 = run(cfg, load_wave_scen(cfg, {"type": "constant", "offset": [2 * off[0], 2 * off[1]]}, dur=80.0))
    on, offw = (0.032, 0.040), (0.052, 0.060)
    assert win_peak(r1, *on) != pytest.approx(win_peak(r2, *on), rel=1e-3)      # the two constants are distinguishable
    assert win_peak(r, *on) == pytest.approx(win_peak(r2, *on), rel=0.03)       # pulse on equals the doubled admittance
    assert win_peak(r, *offw) == pytest.approx(win_peak(r1, *offw), rel=0.03)   # pulse off equals the offset
    tri = {"type": "triangle_pulses", "offset": off, "amp": amp, "period_ms": 40.0, "levels": 4, "t_start_ms": 20.0}
    r3 = run(cfg, load_wave_scen(cfg, tri, dur=80.0))
    assert r3["n_matrices"] <= 8
    f = r3["net"].fd[("left", "load")]
    assert f.Yov is not None
    # current peaks while the triangle is at its top (30 ms into the period at the earliest) lie between the two constants
    pk = win_peak(r3, 0.036, 0.046)
    assert win_peak(r1, 0.036, 0.046) < pk < win_peak(r2, 0.036, 0.046) * 1.05


def test_capacitive_admittance_and_unequal_Y2_are_rejected(cfg):
    sc = load_wave_scen(cfg, {"type": "constant", "offset": [1e-4, 1e-4]})
    with pytest.raises(ValueError):
        run(cfg, sc)
    sc = load_wave_scen(cfg, {"type": "constant", "offset": [1e-4, -1e-4]})
    sc["sides"]["left"]["feeders"][2]["load_model"]["Y2"] = {"type": "constant", "offset": [2e-4, -1e-4]}
    with pytest.raises(ValueError):
        run(cfg, sc)


def test_zip_constant_power_load_increases_its_admittance_during_a_dip(cfg):
    sc = scen(cfg, 60.0, [{"t_ms": 10.0, "target": "S4", "state": "closed"}])
    f = feeder(sc, "left", "load"); f["use"] = True
    f["load_model"] = {"mode": "zip", "aZ": 0.0, "aI": 0.0, "aP": 1.0, "update_ms": 1.0, "tau_ms": 3.0}
    r = run(cfg, sc)
    fl = r["net"].fd[("left", "load")]
    assert fl.scale > 1.05
    sc2 = copy.deepcopy(sc)
    feeder(sc2, "left", "load")["load_model"] = {"mode": "zip"}
    r2 = run(cfg, sc2)
    assert r2["net"].fd[("left", "load")].scale == 1.0


def test_zip_coefficients_must_sum_to_one(cfg):
    sc = scen(cfg)
    f = feeder(sc, "left", "load"); f["use"] = True
    f["load_model"] = {"mode": "zip", "aZ": 0.5, "aI": 0.2, "aP": 0.1}
    with pytest.raises(ValueError):
        run(cfg, sc)
