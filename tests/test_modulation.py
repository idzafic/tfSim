"""Oscillating step load: y(t) = y_offset + amplitude * square(f_mod). Sidebands at 50 Hz +/- odd multiples of f_mod."""
import math
import numpy as np
import pytest
from tfsim import network as N
from test_dynamics import scen, feeder, run as _run


def _mod_scen(cfg, f_mod, amp=0.5, y0=1.0, dur=1000.0):
    sc = scen(cfg, dur, [])
    sc["fault"]["resistor"]["closed"] = False
    feeder(sc, "right", "load")["use"] = True
    sc["load_modulation"] = [{"target": "L2", "y_offset": y0, "amplitude": amp, "freq_Hz": f_mod, "t_start_ms": 0.0}]
    return sc


def test_expansion_gives_square_wave_edges(cfg):
    sc = _mod_scen(cfg, 5.0, dur=450.0)
    ex = N.expand_load_modulation(sc)
    ev = [(e["t_ms"], e["value"]) for e in ex["events"]]
    assert ev == [(0.0, 1.0), (100.0, 1.5), (200.0, 1.0), (300.0, 1.5), (400.0, 1.0)]
    assert sc["events"] == []                                  # input untouched


def test_invalid_modulation_is_rejected(cfg):
    sc = _mod_scen(cfg, 5.0)
    sc["load_modulation"][0]["freq_Hz"] = 0.0
    with pytest.raises(ValueError):
        N.validate_scenario(sc)
    sc = _mod_scen(cfg, 5.0, amp=-2.0)
    with pytest.raises(ValueError):
        N.validate_scenario(sc)


@pytest.mark.parametrize("fm", [5.0, 10.0])
def test_sidebands_follow_the_fourier_series_of_the_step(cfg, fm):
    """Load current: i = Y v [y0 + A u(t)], u = 1/2 + (2/pi) sum_odd sin(n W t)/n. The sideband current at f0 +/- n fm is
    A/(pi n) of the fundamental current Y v (the voltage reaction of the network is a small correction)."""
    sc = _mod_scen(cfg, fm, amp=0.5)
    r = _run(cfg, sc)
    t = r["t"]; f0 = cfg["omega"] / (2 * math.pi)
    i = r["feeder_i"]["right.load"][0]
    m = t >= t[-1] - 0.8                                       # 0.8 s window, whole number of 5 Hz and 10 Hz periods
    def amp(f):
        return 2 * abs(np.mean(i[m] * np.exp(-2j * np.pi * f * t[m])))
    ref = amp(f0)
    for n, tol in ((1, 0.15), (3, 0.2)):
        # fundamental current has the mean admittance y0 + A/2 = 1.25. The voltage reaction of the network makes the two
        # sidebands slightly different, so the mean of both is compared with the series
        a = 0.5 * (amp(f0 - n * fm) + amp(f0 + n * fm))
        assert a == pytest.approx(0.5 / (math.pi * n) / 1.25 * ref, rel=tol)
    assert amp(f0 + 2 * fm) < 0.1 * amp(f0 + fm)               # even multiples are absent
