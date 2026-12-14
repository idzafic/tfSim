"""Regression tests for the arrester coupling to stiff feeders, the output sample at an event and the hysteresis air flux factor."""
import copy
import numpy as np

from tfsim import network as N
from tfsim import machines as M

from test_dynamics import scen, feeder


def run(cfg, sc, dt=2e-5, **kw):
    return N.run_scenario(cfg, sc, dx=1.0, dt=dt, verbose=False, **kw)


def test_arresters_with_transformer_and_pi_are_stable(cfg):
    c = copy.deepcopy(cfg)
    for s in ("left", "right"):
        c["devices"]["arrester"][s].update(use=True, V_ref_kV_peak=260.0)
    sc = scen(c, 40.0, [{"t_ms": 20.0, "target": "S7", "state": "closed"}])
    r = run(c, sc, t_start_ms=5.0)
    assert np.abs(r["abc"][3:6]).max() < 3e4
    assert np.abs(r["abc"][0:3]).max() < 3.2e5          # the arrester clamps the terminal voltage


def test_no_current_spike_at_the_sample_of_a_closing_event(cfg):
    sc = scen(cfg, 30.0, [{"t_ms": 10.0, "target": "S3", "state": "closed"}])
    sc["fault"]["resistor"]["closed"] = False
    f = feeder(sc, "left", "load"); f["use"] = True; f["switch"]["closed"] = False
    r = run(cfg, sc)
    assert np.abs(r["feeder_i"]["left.load"]).max() < 1e4     # the artefact was 1.8e7 A


def test_air_flux_factor_raises_the_saturated_inductance():
    spec = {"use": True}
    a = M.CoreHysteresis(spec, 600.0, 1.0, np.eye(3), 2 * np.pi * 50, "through")
    b = M.CoreHysteresis(dict(spec, Lair_over_Lm=1 / 500), 600.0, 1.0, np.eye(3), 2 * np.pi * 50, "through")
    for core in (a, b):
        core.H = np.full(3, 1e6); core.M = np.full(3, core.p["Ms_Apm"]); core.d = np.ones(3)
    La, Lb = a.inductance()[0], b.inductance()[0]
    assert abs(Lb / 600.0 - 1 / 500) < 1e-3
    assert Lb > 5 * La


def test_radau_order3_prothero_robinson():
    """Radau IIA with two stages: order 3 for a non stiff problem, L stable for the Prothero Robinson problem with lam = -1e6."""
    import numpy as np
    import scipy.sparse as sp
    from tfsim.simulator import GaussLegendreTimeIntegrator

    def err(lam, y0, h, order):
        it = GaussLegendreTimeIntegrator(sp.csc_matrix(np.array([[lam]])), h, order)
        b = lambda t: np.array([-lam * np.cos(t) - np.sin(t)])
        y = np.array([y0])
        n = int(round(1.0 / h))
        for k in range(n):
            y = it.step(y, k * h, b)
        return abs(y[0] - (np.cos(1.0) + (y0 - 1.0) * np.exp(lam)))

    e1, e2 = err(-1.0, 2.0, 0.05, 3), err(-1.0, 2.0, 0.025, 3)
    assert 2.9 < np.log2(e1 / e2) < 3.1
    assert err(-1e6, 2.0, 0.1, 3) < 1e-8          # the transient is removed
    assert err(-1e6, 2.0, 0.1, 4) > 0.5           # GL4 does not damp it


def test_all_implicit_runge_kutta_methods_order_and_stability_function():
    """Observed order on a smooth linear problem and R(-inf) of the stability function for the ten implemented methods."""
    import numpy as np
    import scipy.sparse as sp
    from tfsim.simulator import GaussLegendreTimeIntegrator, irk_tableau
    A = sp.csc_matrix(np.array([[-0.5, -3.0], [3.0, -0.5]]))
    f = lambda t: np.array([np.sin(2 * t), np.cos(t)])

    def final(n, m):
        dt = 2.0 / n
        it = GaussLegendreTimeIntegrator(A, dt, m)
        y, t = np.array([1.0, 0.0]), 0.0
        for _ in range(n):
            y = it.step(y, t, f)
            t += dt
        return y
    ref = final(640, "GL6")
    expect = {"GL2": (2, -1), "GL4": (4, 1), "RADAU3": (3, 0), "RADAU5": (5, 0), "LIIIA2": (2, -1), "LIIIB2": (2, -1), "LIIIC2": (2, 0),
              "LIIIA4": (4, 1), "LIIIB4": (4, 1), "LIIIC4": (4, 0)}
    for m, (order, rinf) in expect.items():
        e1, e2 = np.linalg.norm(final(20, m) - ref), np.linalg.norm(final(40, m) - ref)
        assert abs(np.log2(e1 / e2) - order) < 0.1, m
        c, a, b = irk_tableau(m)
        z = -1e9
        R = 1 + z * b @ np.linalg.solve(np.eye(len(b)) - z * a, np.ones(len(b)))
        assert abs(R - rinf) < 1e-6, m
