import glob, os, subprocess, sys, time
import numpy as np
import pytest

from tfsim import simulator as fsim


@pytest.fixture(scope="session")
def xml(tmp_path_factory):
    from tfsim.experiment import default_xml
    return default_xml()


@pytest.fixture(scope="session")
def cfg(xml):
    return fsim.load_or_create_xml(xml)


def run_sim(tmp, xml, *extra, total=50, fs=8000, ft="A-G", xf=38.0, rf=4.0, order=4, dt_us=5.0):
    cmd = [sys.executable, "-m", "tfsim.simulator", "--xml", xml, "--fault-type", ft, "--fault-loc", str(xf), "--rf", str(rf),
           "--fs", str(fs), "--bits", "24", "--total-ms", str(total), "--order", str(order), "--dt-int-us", str(dt_us),
           "--out-dir", str(tmp), "--save-truth", *extra]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    z = np.load(glob.glob(os.path.join(str(tmp), "*_truth.npz"))[0])
    return z, r.stdout


@pytest.fixture
def sim(tmp_path, xml):
    def _f(*extra, **kw):
        return run_sim(tmp_path, xml, *extra, **kw)
    _f.tmp = tmp_path
    return _f


def pytest_sessionfinish(session, exitstatus):
    """Write test_report.csv next to the working directory when TFSIM_TEST_REPORT is set."""
    path = os.environ.get("TFSIM_TEST_REPORT")
    rep = getattr(session.config, "_tfsim_rows", None)
    if path and rep is not None:
        import csv
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["test", "platform", "python", "criterion", "result", "runtime_s"])
            w.writerows(rep)


def pytest_runtest_logreport(report):
    pass


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    import platform
    out = yield
    r = out.get_result()
    if r.when == "call":
        rows = item.config.__dict__.setdefault("_tfsim_rows", [])
        doc = (item.function.__doc__ or "").strip().splitlines()
        rows.append([item.nodeid, platform.platform(), platform.python_version(), doc[0] if doc else "see assertion in test source",
                     "PASS" if r.passed else "FAIL", f"{r.duration:.2f}"])
