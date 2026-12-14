"""Plugin interface: a converter control registered from a separate module."""
import copy
import numpy as np
import pytest
from tfsim import machines as M
from test_dynamics import ibr_scen, run


def _vsm_scen(cfg, H):
    sc = ibr_scen(cfg, 60.0, mode="vsm", P=0.0, Q=0.0)
    sc["sides"]["left"]["feeders"][2]["use"] = False
    sc["sides"]["right"]["feeders"][0]["use"] = True
    for f in sc["sides"]["left"]["feeders"]:
        if f["kind"] == "ibr":
            f["ibr"].update({"H_s": H, "D_pu": 20.0})
    sc["fault"]["resistor"]["closed"] = False
    sc["events"] = [{"t_ms": 10.0, "target": "S7", "state": "open"}]
    return sc


def test_unknown_mode_is_rejected(cfg):
    sc = ibr_scen(cfg, 20.0, mode="does_not_exist")
    with pytest.raises(ValueError):
        run(cfg, sc)


def test_registration_requires_the_interface():
    class Bad:
        pass
    with pytest.raises(ValueError):
        M.register_ibr_controller("bad", Bad, "gfm")
    with pytest.raises(ValueError):
        M.register_ibr_controller("bad", M.GFMInverter, "unknown")


def test_vsm_plugin_runs_is_stationary_and_inertia_slows_the_frequency(cfg):
    import tfsim.plugins.vsm_example  # noqa: F401  registers "vsm"
    assert M.ibr_family("vsm") == "gfm"
    res = {}
    for H in (1.0, 8.0):
        sc = _vsm_scen(cfg, H)
        r0 = run(cfg, copy.deepcopy(sc))
        c0 = r0["ctl"]["left.ibr"]
        assert np.abs(c0["P"] - c0["P"][0]).max() < 1e-3 * max(abs(c0["P"][0]), 1e6)      # stationary
        sc["events"].append({"t_ms": 20.0, "target": "left.ibr", "param": "P_MW", "value": 20.0})
        r = run(cfg, sc)
        c = r["ctl"]["left.ibr"]
        assert np.isfinite(r["abc"]).all()
        res[H] = np.abs(c["dw_pu"]).max()
    assert res[1.0] > 3.0 * res[8.0] > 0.0
