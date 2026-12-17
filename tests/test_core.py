"""Regression tests. Tolerances are those of the validation study and are not loosened."""
import math, os
import numpy as np
import pytest

from tfsim import simulator as fsim
from tfsim import validation as val


def test_newton_raphson_against_closed_form(cfg):
    assert val.check_power_flow(cfg) < 1e-12


def test_nr_converges_quadratically(cfg):
    pf = fsim.solve_prefault(cfg, np.linspace(0, cfg["length_km"], 11), verbose=False)
    h = pf["nr"]["history"]
    assert h[-1] < 1e-10 and pf["nr"]["iterations"] <= 6


def test_exact_initialisation_is_stationary(sim):
    z, out = sim("--self-check", total=25)
    line = [l for l in out.splitlines() if "[Self check]" in l][0]
    rel = float(line.split("relative to max |y| =")[1])
    assert rel < 1e-6


def test_cli_version_and_help():
    from tfsim import cli
    assert cli.main(["--version"]) == 0 and cli.main(["--help"]) == 0


def _steady_error(tmp, xml, cfg, ft, xf, rf, *extra):
    from conftest import run_sim
    z, _ = run_sim(tmp, xml, "--clear-ms", "0", *extra, total=700, fs=10000, ft=ft, xf=xf, rf=rf, dt_us=20.0)  # steady state needs a permanent fault
    ref = (val.phase_domain_fault_solution(cfg, xf, ft, rf) if cfg.get("phase_line") is not None
           else val.freq_domain_fault_solution(cfg, xf, ft, rf))
    errs = []
    for g in range(4):
        for ph in range(3):
            p = val.dft_phasor(z["data_ideal"][3 * g + ph], z["t"], cfg["freq"], 4)
            errs.append(abs(p - ref[g, ph]) / np.max(np.abs(ref[g])))
    return max(errs)


@pytest.mark.parametrize("ft,xf,rf", [("A-G", 38.0, 4.0), ("AB", 62.5, 4.0), ("AB-G", 12.0, 4.0), ("ABC", 80.0, 4.0), ("A-G", 38.0, 100.0)])
def test_transposed_faulted_steady_state(tmp_path, xml, cfg, ft, xf, rf):
    # validated baseline: 3e-8 to 6e-8. Test bound 1e-6 leaves margin for platform differences only.
    assert _steady_error(tmp_path, xml, cfg, ft, xf, rf) < 1e-6


def test_fortescue_equals_phase_domain_reference(cfg):
    for ft in ("A-G", "AB", "AB-G", "ABC"):
        a = val.freq_domain_fault_solution(cfg, 40.0, ft, 4.0)
        b = val.phase_domain_fault_solution(cfg, 40.0, ft, 4.0)
        assert np.max(np.abs(a - b)) / np.max(np.abs(a)) < 1e-12


def test_unsymmetrical_line_steady_state(tmp_path):
    from tfsim.experiment import default_xml
    xml = default_xml().replace("network_config.xml", "network_config_unsymmetrical.xml")
    cfg = fsim.load_or_create_xml(xml)
    assert cfg["phase_line"] is not None
    assert _steady_error(tmp_path, xml, cfg, "A-G", 38.0, 4.0) < 1e-6


def _distribution_xml(tmp_path, xml):
    """20 kV distribution feeder of 10 km between two network equivalents, built from the default file."""
    import re
    t = open(xml, encoding="utf-8").read()
    for old, new in [('base_kV_ll="220.0"', 'base_kV_ll="20.0"'),
                     ('V_ll_rms="220000.0"', 'V_ll_rms="20000.0"'), ('V_ll_rms="218000.0" P_MW="-150.0"', 'V_ll_rms="19900.0" P_MW="-5.0"'),
                     ('R1="1.2" L1="0.035" R0="2.5" L0="0.065"', 'R1="0.10" L1="0.0030" R0="0.20" L0="0.0060"'),
                     ('R1="1.5" L1="0.042" R0="3.0" L0="0.075"', 'R1="0.12" L1="0.0036" R0="0.24" L0="0.0072"'),
                     ('length_km="100.0"', 'length_km="10.0"'),
                     ('<Sequence1 R="0.035" L="0.00092" G="1.0e-7" C="12.5e-9" />', '<Sequence1 R="0.20" L="0.00110" G="1.0e-8" C="10.0e-9" />'),
                     ('<Sequence0 R="0.280" L="0.00310" G="1.0e-7" C="8.2e-9" />', '<Sequence0 R="0.40" L="0.00350" G="1.0e-8" C="5.0e-9" />')]:
        assert t.count(old) == 1, old
        t = t.replace(old, new)
    p = os.path.join(str(tmp_path), "distribution_20kV_10km.xml")
    with open(p, "w", encoding="utf-8") as f:
        f.write(t)
    return p


@pytest.mark.parametrize("ft,xf,rf", [("A-G", 4.0, 2.0), ("BC", 7.5, 0.5)])
def test_short_distribution_line_steady_state(tmp_path, xml, ft, xf, rf):
    """Short 20 kV line of 10 km with dx = 0.1 km: faulted steady state against the exact phasor solution.
    The cells are much shorter than a step, so the default L-stable Radau IIA 5 is used. GL4 keeps the stiff cell modes."""
    p = _distribution_xml(tmp_path, xml)
    cfg = fsim.load_or_create_xml(p)
    assert cfg["length_km"] == 10.0
    assert _steady_error(tmp_path / "run", p, cfg, ft, xf, rf, "--dx", "0.1", "--order", "5") < 1e-6
