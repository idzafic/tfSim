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


def _steady_error(tmp, xml, cfg, ft, xf, rf):
    from conftest import run_sim
    z, _ = run_sim(tmp, xml, "--clear-ms", "0", total=700, fs=10000, ft=ft, xf=xf, rf=rf, dt_us=20.0)  # steady state needs a permanent fault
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
