"""Fault branch interruption at current zeros, leg masks, exciter saturation forms."""
import math
import os

import numpy as np
import pytest

from tfsim import gencontrol as gc
from tfsim import simulator as fsim

HERE = os.path.dirname(os.path.abspath(__file__))
SMIB = os.path.join(HERE, "..", "verification", "case_smib.xml")


def test_leg_masks():
    g = fsim.fault_conductance_abc("ABC-G", 2.0, {0, 2})
    assert np.allclose(g, np.diag([0.5, 0, 0.5]))
    assert not np.any(fsim.fault_conductance_abc("AB", 2.0, {0}))
    star = fsim.fault_conductance_abc("ABC", 2.0, {1, 2})         # two legs of the isolated star: 4 Ohm in series
    v = np.array([0.0, 1.0, 0.0])
    assert np.allclose(star @ v, [0, 0.25, -0.25])
    assert np.allclose(fsim.fault_conductance_abc("ABC-G", 2.0, None), fsim.fault_conductance_abc("ABC-G", 2.0))


def test_saturation_forms():
    q = gc.Saturation(1.0, 0.1, 1.2, 0.4, "quadratic")
    assert q(1.0) == pytest.approx(0.1) and q(1.2) == pytest.approx(0.4)
    assert q(1.0) == pytest.approx(gc.se_quadratic(1.0, 0.1, 0.4))
    e = gc.Saturation(3.0, 0.3, 2.25, 0.1, "exp")
    assert e(3.0) == pytest.approx(0.3) and e(2.25) == pytest.approx(0.1)
    with pytest.raises(ValueError):
        gc.Saturation(1, 0.1, 1.2, 0.4, "cubic")


def test_interrupt_at_current_zero():
    from tfsim import api
    sim = api.Simulator(SMIB)
    r = sim.run(fault="ABC-G", x_km=100, rf=1, trips="S7 20; S7 70", duration_ms=110, dt_us=50, t_start_ms=0)
    log = r.raw["fault_log"]["resistor"]
    ev = [e for t, e in log if e.startswith("interrupt")]
    assert "".join(sorted("".join(x.split()[1] for x in ev))) == "ABC"
    t_int = [t for t, e in log if e.startswith("interrupt")]
    assert 0.070 <= t_int[0] and t_int[-1] <= 0.070 + 0.1
    a = r.raw["abc"]
    t = r.raw["t"]
    after = a[0:3, t > t_int[-1]]
    assert np.max(np.abs(after)) < 3.0 * 220e3 * math.sqrt(2 / 3)   # no chopping overvoltage
