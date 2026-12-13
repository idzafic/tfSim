"""Two generators with fixed terminal voltage and angle (both SLACK)."""
import re

import pytest

from tfsim import api


def _two_slack(tmp_path, ang2):
    s = open(api.default_config()).read()
    s = re.sub(r'(<Generator id="G2"[^>]*?)bus_type="PV" V_pu="1.0" P_MW="-100"',
               rf'\1bus_type="SLACK" V_pu="0.98" angle_deg="{ang2}"', s, count=1)
    assert 'angle_deg="%s"' % ang2 in s
    p = tmp_path / "two_slack.xml"
    p.write_text(s)
    return api.Simulator(str(p))


def test_two_slack_terminal_voltages(tmp_path):
    sim = _two_slack(tmp_path, -10)
    pf = sim.power_flow(verbose=False)
    rep = {r["id"]: r for r in pf["report"]}
    assert rep["G1"]["V_term_pu"] == pytest.approx(1.0, abs=1e-9)
    assert rep["G2"]["V_term_pu"] == pytest.approx(0.98, abs=1e-9)
    assert rep["G1"]["V_term_angle_deg"] == pytest.approx(0.0, abs=1e-7)
    assert rep["G2"]["V_term_angle_deg"] == pytest.approx(-10.0, abs=1e-7)
    assert rep["G1"]["P_term_MW"] > 0 > rep["G2"]["P_term_MW"]      # power flows towards the lagging source


def test_two_slack_runs_stationary(tmp_path):
    sim = _two_slack(tmp_path, -10)
    r = sim.run(trips="", duration_ms=40, t_start_ms=0)
    assert r.raw["t"][-1] == pytest.approx(0.04, abs=1e-6)


def test_cli_writes_powerflow_json(tmp_path):
    import json
    from tfsim import cli
    cli.main(["run", "--pf-only", "--out-dir", str(tmp_path), "--tag", "x"])
    d = json.load(open(tmp_path / "x_powerflow.json"))
    g = {f["id"]: f for f in d["feeders"]}
    assert g["G1"]["V_term_pu"] == pytest.approx(1.0) and "V_term_angle_deg" in g["G2"]
    assert d["mismatch_pu"] < 1e-8


def test_progress_lines():
    import io
    from tfsim import api
    buf = io.StringIO()
    p = api.ProgressPrinter(buf)
    p.clock = iter(range(0, 10000)).__next__          # one second per call: only the 1 % rule thins the lines
    p("pf", 0, 200); p("init", 0, 200)
    for k in range(2001):
        p("sim", k * 0.1, 200)
    p("write", 200, 200); p.done()
    lines = buf.getvalue().splitlines()
    assert lines[0] == "TFSIM_PROGRESS 0.0000 pf 0.0/200.0" and lines[-1] == "TFSIM_PROGRESS 1.0000 done"
    assert lines[-2].startswith("TFSIM_PROGRESS 0.9500 write")
    sims = [float(x.split()[1]) for x in lines if " sim " in x]
    assert 80 <= len(sims) <= 102 and all(b > a for a, b in zip(sims, sims[1:]))
