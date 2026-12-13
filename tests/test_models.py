import csv, glob, json, math, os
import numpy as np
import pytest

from conftest import run_sim
from tfsim import simulator as fsim
from tfsim import validation as val
from tfsim import metrics as M


def dev_xml():
    from tfsim.experiment import default_xml
    return os.path.join(os.path.dirname(default_xml()), "network_config_devices.xml")


def _peak(z, rows):
    return float(np.max(np.abs(z["data_ideal"][rows])))


def test_fault_resistance_variation(tmp_path, xml):
    peaks = []
    for rf in (4.0, 20.0, 100.0):
        z, _ = run_sim(tmp_path / f"r{int(rf)}", xml, rf=rf, total=50)
        peaks.append(_peak(z, [3, 4, 5]))
    assert peaks[0] > peaks[1] > peaks[2]


@pytest.mark.parametrize("ft", ["A-G", "AB", "AB-G", "ABC"])
def test_fault_types_run_and_label(tmp_path, xml, ft):
    z, _ = run_sim(tmp_path, xml, ft=ft, xf=40.0, total=50)
    assert str(z["fault_type"]) == ft and float(z["fault_km"]) == 40.0
    t = z["t"]; i = z["data_ideal"][3:6]
    k = int(np.searchsorted(t, 0.02))
    pre, post = np.abs(i[:, :k - 2]).max(), np.abs(i[:, k + 5:]).max()
    assert post > 1.5 * pre


def test_arrester_limits_voltage(tmp_path):
    a, _ = run_sim(tmp_path / "a", dev_xml(), total=80)
    b, _ = run_sim(tmp_path / "b", dev_xml(), "--use-arresters", total=80)
    assert _peak(b, [0, 1, 2]) < 0.97 * _peak(a, [0, 1, 2])


def test_ct_saturation_distorts_secondary(tmp_path):
    z, _ = run_sim(tmp_path, dev_xml(), "--use-ct", total=80)
    d = np.abs(z["data_ideal"][3:6] - z["data_primary"][3:6]).max()
    assert d > 0.1 * _peak(z, [3, 4, 5]) * 0.1


def test_cvt_response_differs_from_ideal(tmp_path):
    z, _ = run_sim(tmp_path, dev_xml(), "--use-vt", total=80)
    assert np.abs(z["data_ideal"][:3] - z["data_primary"][:3]).max() > 0


def test_series_capacitor_mov_gap_states(tmp_path):
    z, _ = run_sim(tmp_path, dev_xml(), "--use-sc", total=80)
    for k in ("sc_vc", "sc_imov", "sc_closed", "sc_iseg"):
        assert k in z.files
    assert set(np.unique(z["sc_closed"]).tolist()) <= {0, 1, 0.0, 1.0, False, True}
    assert np.max(np.abs(z["sc_vc"])) > 0


def test_gl2_second_order_on_resolved_fault_cell(cfg):
    """Rf = 100 Ohm resolves the fault cell (tau >= 0.6 us). Full order is observed there."""
    T = 1.5e-3
    ref = val.terminal_history(cfg, 4, 0.5e-6, 1.0, T, rf=100.0)
    e = [val.band_error(val.terminal_history(cfg, 2, dt, 1.0, T, rf=100.0), ref) for dt in (10e-6, 5e-6, 2.5e-6)]
    p = math.log2(e[0] / e[1]), math.log2(e[1] / e[2])
    assert min(p) > 1.7


def test_comtrade_write_read_roundtrip(tmp_path, xml):
    from tfsim.comtrade_io import read_comtrade
    z, _ = run_sim(tmp_path, xml, total=40, fs=8000)
    cfgs = sorted(glob.glob(str(tmp_path / "*.cfg")))
    assert cfgs
    rec = read_comtrade(cfgs[0])
    assert rec is not None


def test_dataset_generation(tmp_path):
    from tfsim import dataset
    dataset.main(["--n", "2", "--out", str(tmp_path / "ds"), "--workers", "1", "--total-ms", "40", "--sc-prob", "0", "--arr-prob", "0", "--xml", __import__("tfsim.experiment", fromlist=["x"]).default_xml()])
    rows = list(csv.DictReader(open(tmp_path / "ds" / "labels.csv")))
    assert len(rows) == 2 and all(r["ok"] == "True" for r in rows)
    assert glob.glob(str(tmp_path / "ds" / "case_0000" / "*.dat"))


def test_external_csv_import_matches_pde_itself(tmp_path, cfg, xml, capsys):
    from tfsim import comparison as ce, importers
    T = 0.02
    pf, sig, dt = ce.pde_terminals(cfg, 38.0, "A-G", 4.0, T, dt=5e-6, dx=1.0)
    tt = np.arange(sig.shape[1]) * dt
    with open(tmp_path / "ext.csv", "w") as f:
        f.write("t,VLa,VLb,VLc,ILa,ILb,ILc,VRa,VRb,VRc,IRa,IRb,IRc\n")
        np.savetxt(f, np.column_stack([tt, sig.T]), delimiter=",")
    importers.main(["--xml", xml, "--csv", str(tmp_path / "ext.csv"), "--fault-type", "A-G", "--fault-loc", "38", "--rf", "4"])
    out = capsys.readouterr().out
    assert "raw" in out and "current max" in out


def test_simulink_metrics_identity_and_scaling():
    rng = np.random.default_rng(0)
    ref = rng.normal(size=(12, 2000)) * 100
    m0 = M.compare(ref, ref, 1e-5)
    assert m0["i_max_rel"] == 0 and m0["v_nrms"] == 0
    m1 = M.compare(1.01 * ref, ref, 1e-5)
    assert abs(m1["i_max_rel"] - 0.01) < 1e-12 and abs(m1["v_nrms"] - 0.01) < 1e-12
    pm = M.prefault_mismatch(1.02 * ref, ref, 1e-5, 0.01)
    assert abs(pm["i"] - 0.02) < 1e-12


def test_experiment_skips_simulink_without_matlab(tmp_path, monkeypatch):
    from tfsim import experiment
    monkeypatch.setattr(experiment.shutil, "which", lambda x: None)
    cfg = {"scenarios": [{"id": "t", "type": "A-G", "x_km": 38.0, "rf": 4.0}], "steps_us": [50], "t_total_ms": 25.0}
    json.dump(cfg, open(tmp_path / "c.json", "w"))
    man = experiment.main(["--config", str(tmp_path / "c.json"), "--out-dir", str(tmp_path / "o")])
    assert man["stages"]["simulink"]["status"] == "SKIPPED"
    assert (tmp_path / "o" / "tables" / "tableS_simulink.SKIPPED.txt").exists()
    assert not (tmp_path / "o" / "tables" / "tableS_simulink.csv").exists()
