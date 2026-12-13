"""One command comparison experiment: config -> Python PDE reference -> EMT type reference (Python) ->
MATLAB/Simulink if available -> import, align, metrics -> tables A to F (CSV and LaTeX) -> figures -> manifest.

The Python Bergeron model (emt_reference.py) is NOT MATLAB/Simulink. Its tables are labelled accordingly.
When MATLAB is not found, or no exported Simulink CSV files exist, the Simulink stage is reported as
SKIPPED and no Simulink numbers are produced. Nothing is ever fabricated.
"""
import argparse, csv, glob, json, os, shutil, subprocess, sys, time, tracemalloc

import numpy as np

from . import comparison as ce
from . import emt_reference as emt
from . import metrics as M
from . import provenance
from . import simulator as fsim

SKIP_MSG = "SIMULINK STAGE SKIPPED: {why}. No Simulink results were generated."
PY_LABEL = "PYTHON BERGERON REFERENCE (emt_reference.py), NOT MATLAB/SIMULINK."

DEFAULT_CONFIG = {
    "xml": "default",
    "out_dir": "experiment_out",
    "t_total_ms": 40.0, "t_prefault_ms": 20.0, "out_dt_us": 10.0, "filter_hz": 3500.0,
    "pde": {"order": 4, "dt_us": 2.5, "dx_km": 0.5},
    "scenarios": [
        {"id": "AG38_Rf4", "type": "A-G", "x_km": 38.0, "rf": 4.0},
        {"id": "AG5_Rf4", "type": "A-G", "x_km": 5.0, "rf": 4.0},
        {"id": "AB62.5_Rf4", "type": "AB", "x_km": 62.5, "rf": 4.0},
        {"id": "AG38_Rf100", "type": "A-G", "x_km": 38.0, "rf": 100.0},
        {"id": "AG5_Rf100", "type": "A-G", "x_km": 5.0, "rf": 100.0},
    ],
    "steps_us": [100, 50, 25, 10, 5],
    "simulink": {"mode": "auto", "matlab": "matlab", "import_dir": None, "release_note": ""},
    "locator": {"enabled": False, "fs_hz": 14000},
}


def default_xml():
    from importlib import resources
    return str(resources.files("tfsim") / "data" / "network_config.xml")


def pde_run(cfg, sc, T, p):
    tracemalloc.start()
    t0 = time.perf_counter()
    pf, sig, dt = ce.pde_terminals(cfg, sc["x_km"], sc["type"], sc["rf"], T, dt=p["dt_us"] * 1e-6, dx=p["dx_km"], order=p["order"])
    el = time.perf_counter() - t0
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return pf, sig, dt, el, peak / 2**20


def emt_run(cfg, sc, pf, dt, T, t_pre):
    tracemalloc.start()
    t0 = time.perf_counter()
    m = emt.EMTLineModel(cfg, sc["x_km"], sc["type"], sc["rf"], dt, pf["E_L"], pf["E_R"], t_pre)
    o = m.run(int(round(T / dt)))
    el = time.perf_counter() - t0
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return o, m.n_clamped, el, peak / 2**20


def find_matlab(spec):
    if spec["mode"] == "off":
        return None, "disabled in the configuration"
    exe = shutil.which(spec["matlab"])
    return (exe, "") if exe else (None, f"'{spec['matlab']}' was not found on PATH")


def run_matlab(exe, xml, conf, outdir):
    """Calls scripts/simulink_reference.m. Returns the list of CSV files it wrote."""
    sdir = os.path.join(outdir, "simulink")
    os.makedirs(sdir, exist_ok=True)
    spec = os.path.join(sdir, "request.json")
    json.dump({"xml": xml, "scenarios": conf["scenarios"], "steps_us": conf["steps_us"],
               "t_total_ms": conf["t_total_ms"], "t_prefault_ms": conf["t_prefault_ms"], "out_dir": sdir}, open(spec, "w"))
    export_params(cfg_for_matlab(xml), sdir)
    script_dir = os.path.join(os.path.dirname(__file__), "matlab")
    cmd = [exe, "-batch", f"addpath('{script_dir}'); simulink_reference('{spec}')"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    open(os.path.join(sdir, "matlab_log.txt"), "w").write(r.stdout + "\n" + r.stderr)
    if r.returncode != 0:
        raise RuntimeError("MATLAB failed, see matlab_log.txt")
    return sorted(glob.glob(os.path.join(sdir, "*.csv")))


def cfg_for_matlab(xml):
    return fsim.load_or_create_xml(xml)


def export_params(cfg, sdir):
    """Line, source and EMF data for the MATLAB script. Peak phase EMFs from the Newton Raphson stage."""
    net = fsim.ClarkeLineNetwork(cfg, cfg["length_km"] / 2, 0.5)
    pf = fsim.solve_prefault(cfg, net.x_nodes, verbose=False)
    ph = fsim.phase_matrices(cfg)

    def seq(g):
        R, L = g["R"], g["L"]
        return {"R1": float(R[0, 0] - R[0, 1]), "L1": float(L[0, 0] - L[0, 1]), "R0": float(R[0, 0] + 2 * R[0, 1]), "L0": float(L[0, 0] + 2 * L[0, 1])}

    eL, eR = np.asarray(pf["E_L"]), np.asarray(pf["E_R"])
    json.dump({"freq": cfg["freq"], "length_km": cfg["length_km"], "transposed": bool(cfg["phase_line"] is None),
               "seq1": cfg["seq1"], "seq0": cfg["seq0"], "genL": seq(ph["left_gen"]), "genR": seq(ph["right_gen"]),
               "E_L": [[float(z.real), float(z.imag)] for z in eL], "E_R": [[float(z.real), float(z.imag)] for z in eR]},
              open(os.path.join(sdir, "params.json"), "w"), indent=1)


def read_simulink_csv(path):
    d = np.loadtxt(path, delimiter=",", skiprows=1)
    meta = json.load(open(path[:-4] + ".json")) if os.path.exists(path[:-4] + ".json") else {}
    return d[:, 0], d[:, 1:].T, meta


def write_table(outdir, name, title, header, rows, label=None):
    os.makedirs(os.path.join(outdir, "tables"), exist_ok=True)
    base = os.path.join(outdir, "tables", name)
    with open(base + ".csv", "w", newline="") as f:
        w = csv.writer(f)
        if label:
            w.writerow(["# " + label])
        w.writerow(header)
        w.writerows(rows)
    cols = "l" * len(header)
    with open(base + ".tex", "w") as f:
        if label:
            f.write("% " + label + "\n")
        f.write(f"\\begin{{tabular}}{{{cols}}}\n\\hline\n" + " & ".join(h.replace("_", r"\_") for h in header) + " \\\\\n\\hline\n")
        for r in rows:
            f.write(" & ".join(str(x).replace("_", r"\_") for x in r) + " \\\\\n")
        f.write("\\hline\n\\end{tabular}\n")
    return base


def fmt(x):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.3e}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Comparison experiment of the PDE solver with EMT type models and Simulink")
    ap.add_argument("--config", default=None, help="JSON configuration (default: built in)")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--quick", action="store_true", help="two scenarios, three steps")
    a = ap.parse_args(argv)
    conf = json.loads(json.dumps(DEFAULT_CONFIG))
    if a.config:
        user = json.load(open(a.config))
        for k, v in user.items():
            conf[k] = {**conf[k], **v} if isinstance(v, dict) and isinstance(conf.get(k), dict) else v
    if a.out_dir:
        conf["out_dir"] = a.out_dir
    if a.quick:
        conf["scenarios"], conf["steps_us"] = conf["scenarios"][:2], [50, 10, 5]
    out = conf["out_dir"]
    os.makedirs(out, exist_ok=True)
    xml = default_xml() if conf["xml"] == "default" else conf["xml"]
    cfg = fsim.load_or_create_xml(xml)
    T, out_dt, fc, t_pre = conf["t_total_ms"] * 1e-3, conf["out_dt_us"] * 1e-6, conf["filter_hz"], conf["t_prefault_ms"] * 1e-3
    manifest = {"config": conf, "xml": xml, "xml_sha256": provenance.sha256(xml), "stages": {}}

    exe, why = find_matlab(conf["simulink"])
    sim_csvs = {}
    imp = conf["simulink"].get("import_dir")
    if exe:
        try:
            files = run_matlab(exe, xml, conf, out)
            manifest["stages"]["simulink"] = {"status": "executed", "matlab": exe, "files": files}
            imp = os.path.join(out, "simulink")
        except Exception as e:
            manifest["stages"]["simulink"] = {"status": "FAILED", "error": str(e)}
            print("MATLAB stage failed:", e)
    if imp and os.path.isdir(imp):
        for p in glob.glob(os.path.join(imp, "*.csv")):
            sim_csvs[os.path.basename(p)[:-4]] = p
    if sim_csvs:
        manifest["stages"].setdefault("simulink", {"status": "imported", "dir": imp, "files": sorted(sim_csvs)})
        manifest["stages"]["simulink"]["status"] = manifest["stages"]["simulink"].get("status", "imported")
    else:
        msg = SKIP_MSG.format(why=why if not exe else "MATLAB gave no CSV files")
        manifest["stages"]["simulink"] = {"status": "SKIPPED", "reason": msg}
        print(msg)

    tabA, tabB, tabC, tabD, tabE, tabF = [], [], [], [], [], []
    store = {}
    for sc in conf["scenarios"]:
        pf, pde, dtp, tp, mp = pde_run(cfg, sc, T, conf["pde"])
        ref, tt = ce.resample(pde, dtp, out_dt, T)
        # an independent finer PDE solution estimates the uncertainty of the reference itself
        _, pde2, dt2 = ce.pde_terminals(cfg, sc["x_km"], sc["type"], sc["rf"], T, dt=dtp / 2, dx=conf["pde"]["dx_km"] / 2, order=conf["pde"]["order"])
        ref2, _ = ce.resample(pde2, dt2, out_dt, T)
        unc = M.compare(ref, ref2, out_dt, fc)
        tabA.append([sc["id"], sc["type"], sc["x_km"], sc["rf"], f"{t_pre*1e3:g}", f"{T*1e3:g}", f"{conf['pde']['order']}/{conf['pde']['dt_us']}us/{conf['pde']['dx_km']}km",
                     fmt(unc["i_max_rel"]), fmt(unc["v_max_rel"])])
        tabE.append([sc["id"], "PDE GL%d" % conf["pde"]["order"], f"{conf['pde']['dt_us']}", f"{tp:.2f}", f"{mp:.1f}"])
        for st in conf["steps_us"]:
            dt = st * 1e-6
            o, ncl, te, me = emt_run(cfg, sc, pf, dt, T, t_pre)
            o_r, _ = ce.resample(o, dt, out_dt, T)
            raw = M.compare(o_r, ref, out_dt)
            flt = M.compare(o_r, ref, out_dt, fc)
            store[(sc["id"], st)] = (o_r, flt)
            tabB.append([sc["id"], st, ncl, fmt(raw["i_max_rel"]), fmt(flt["i_max_rel"]), fmt(flt["i_nrms"])] + [fmt(flt["i_max_phase_abs"][k]) for k in ("ILa", "ILb", "ILc")])
            tabC.append([sc["id"], st, ncl, fmt(raw["v_max_rel"]), fmt(flt["v_max_rel"]), fmt(flt["v_nrms"])] + [fmt(flt["v_max_phase_abs"][k]) for k in ("VLa", "VLb", "VLc")])
            tabD.append([sc["id"], st, fmt(raw["i_max_rel"]), fmt(flt["i_max_rel"]), fmt(raw["v_max_rel"]), fmt(flt["v_max_rel"])])
            tabE.append([sc["id"], "Python Bergeron", f"{st}", f"{te:.2f}", f"{me:.1f}"])
        store[(sc["id"], "ref")] = ref
        print(f"scenario {sc['id']} done", flush=True)

    # Simulink tables only from real imported data
    sim_rows = []
    for key, path in sim_csvs.items():
        t, sig, meta = read_simulink_csv(path)
        parts = key.rsplit("_", 1)
        scid, st = (parts[0], parts[1].rstrip("us")) if len(parts) == 2 else (key, "?")
        if scid not in {s["id"] for s in conf["scenarios"]}:
            continue
        ref = store[(scid, "ref")]
        x, _ = ce.resample(sig, float(t[1] - t[0]), out_dt, T)
        raw, flt = M.compare(x, ref, out_dt), M.compare(x, ref, out_dt, fc)
        pm = M.prefault_mismatch(x, ref, out_dt, 0.0) if False else {"v": float("nan"), "i": float("nan")}
        sim_rows.append([scid, st, meta.get("matlab_release", "n/a"), fmt(raw["i_max_rel"]), fmt(flt["i_max_rel"]), fmt(raw["v_max_rel"]), fmt(flt["v_max_rel"]),
                         fmt(flt["i_nrms"]), fmt(flt["v_nrms"])])
    outputs = {}
    outputs["A"] = write_table(out, "tableA_configuration", "Configuration", ["scenario", "fault", "x_km", "Rf_ohm", "prefault_ms", "total_ms", "pde_reference", "ref_uncertainty_I", "ref_uncertainty_V"], tabA)
    outputs["B"] = write_table(out, "tableB_current", "Currents", ["scenario", "step_us", "clamped_delays", "raw_max_rel", "filt_max_rel", "filt_nrms", "A_maxabs", "B_maxabs", "C_maxabs"], tabB, PY_LABEL)
    outputs["C"] = write_table(out, "tableC_voltage", "Voltages", ["scenario", "step_us", "clamped_delays", "raw_max_rel", "filt_max_rel", "filt_nrms", "A_maxabs", "B_maxabs", "C_maxabs"], tabC, PY_LABEL)
    outputs["D"] = write_table(out, "tableD_raw_vs_filtered", "Raw vs filtered", ["scenario", "step_us", "I_raw", "I_filt", "V_raw", "V_filt"], tabD, PY_LABEL)
    outputs["E"] = write_table(out, "tableE_performance", "Performance", ["scenario", "model", "step_us", "time_s", "peak_python_MiB"], tabE, "Python tracemalloc peak, single run, this machine only.")
    if sim_rows:
        outputs["S"] = write_table(out, "tableS_simulink", "Simulink vs PDE", ["scenario", "step_us", "matlab", "I_raw", "I_filt", "V_raw", "V_filt", "I_nrms", "V_nrms"], sim_rows, "Imported from Simulink CSV files. See provenance.")
    else:
        with open(os.path.join(out, "tables", "tableS_simulink.SKIPPED.txt"), "w") as f:
            f.write(SKIP_MSG.format(why=why) + "\n")

    # Table F: locator consequence (needs the simulator CLI with the EMT engine)
    if conf["locator"]["enabled"]:
        from .fault_locator import locate_fault_from_comtrade
        for sc in conf["scenarios"][:2]:
            for st in conf["steps_us"]:
                d = os.path.join(out, "loc", f"{sc['id']}_{st}")
                cmd = [sys.executable, "-m", "tfsim.simulator", "--xml", xml, "--engine", "emt", "--dt-int-us", str(st), "--fault-type", sc["type"],
                       "--fault-loc", str(sc["x_km"]), "--rf", str(sc["rf"]), "--fs", str(conf["locator"]["fs_hz"]), "--bits", "24", "--out-dir", d]
                subprocess.run(cmd, check=True, capture_output=True)
                ft = sc["type"].replace("-", "")
                base = f"{d}/fault_{ft}_{sc['x_km']:g}km_EMT_{int(conf['locator']['fs_hz'])}Hz_24bit"
                _, _, est = locate_fault_from_comtrade(xml, base + "_LEFT.cfg", base + "_RIGHT.cfg", dx=0.5, order=4, verbose=False)
                tabF.append([sc["id"], st, sc["x_km"], f"{est:.3f}", f"{est - sc['x_km']:+.3f}"])
        outputs["F"] = write_table(out, "tableF_location", "Location", ["scenario", "step_us", "true_km", "estimate_km", "error_km"], tabF, PY_LABEL + " Locator input is the Python Bergeron record.")
    else:
        with open(os.path.join(out, "tables", "tableF_location.SKIPPED.txt"), "w") as f:
            f.write("Locator stage disabled in the configuration (locator.enabled = false).\n")

    make_figures(out, conf, store, out_dt, fc, tabB, tabC)
    provenance.write(os.path.join(out, "manifest.json"), tool="tfsim.experiment", manifest=manifest, tables=outputs,
                     note=PY_LABEL + " Simulink results exist only if stages.simulink.status is executed or imported.")
    print("Manifest written to", os.path.join(out, "manifest.json"))
    return manifest


def make_figures(out, conf, store, out_dt, fc, tabB, tabC):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fd = os.path.join(out, "figures")
    os.makedirs(fd, exist_ok=True)

    def save(fig, name):
        for ext in ("pdf", "png"):
            fig.savefig(os.path.join(fd, f"{name}.{ext}"), dpi=200, bbox_inches="tight")
        plt.close(fig)

    sc0 = conf["scenarios"][0]["id"]
    steps = conf["steps_us"]
    st_show = steps[len(steps) // 2]
    ref = store[(sc0, "ref")]
    o, _ = store[(sc0, st_show)]
    t = np.arange(ref.shape[1]) * out_dt * 1e3
    n = min(len(t), o.shape[1])
    for name, rows, lab in (("fig_current_overlay", M.I_ROWS[:3], "Left terminal current (A)"), ("fig_voltage_overlay", M.V_ROWS[:3], "Left terminal voltage (V)")):
        fig, ax = plt.subplots(figsize=(6, 3))
        ax.plot(t[:n], ref[rows[0], :n], label="PDE reference, phase A")
        ax.plot(t[:n], o[rows[0], :n], "--", label=f"Python Bergeron {st_show} us (not Simulink)")
        ax.set_xlabel("t (ms)"); ax.set_ylabel(lab); ax.legend(fontsize=7); ax.grid(alpha=.3)
        save(fig, name)
    fig, ax = plt.subplots(figsize=(6, 3))
    for st in steps:
        o, _ = store[(sc0, st)]
        n = min(ref.shape[1], o.shape[1])
        err = np.max(np.abs((o[:, :n] - ref[:, :n])[M.I_ROWS]), axis=0) / np.max(np.abs(ref[M.I_ROWS]))
        ax.semilogy(t[:n], np.maximum(err, 1e-9), label=f"{st} us")
    ax.set_xlabel("t (ms)"); ax.set_ylabel("current error / peak"); ax.legend(fontsize=7); ax.grid(alpha=.3)
    save(fig, "fig_error_vs_time")
    fig, ax = plt.subplots(figsize=(6, 3))
    for sc in conf["scenarios"]:
        e = [float(r[4]) for r in tabB if r[0] == sc["id"]]
        ax.loglog([r[1] for r in tabB if r[0] == sc["id"]], e, "o-", label=sc["id"])
    ax.set_xlabel("step (us)"); ax.set_ylabel("filtered current error"); ax.legend(fontsize=6); ax.grid(alpha=.3, which="both")
    save(fig, "fig_error_vs_step")
    fig, ax = plt.subplots(figsize=(6, 3))
    for sc in conf["scenarios"][:2]:
        for k, ls in ((3, "--"), (4, "-")):
            ax.loglog([r[1] for r in tabB if r[0] == sc["id"]], [float(r[k]) for r in tabB if r[0] == sc["id"]], ls, marker="o", label=f"{sc['id']} {'raw' if k == 3 else 'filtered'}")
    ax.set_xlabel("step (us)"); ax.set_ylabel("current error"); ax.legend(fontsize=6); ax.grid(alpha=.3, which="both")
    save(fig, "fig_filtered_vs_unfiltered")
    fig, ax = plt.subplots(figsize=(6, 3))
    ax.text(0.5, 0.5, "Location error versus step: see tableF_location.csv\n(enable locator.enabled in the configuration)", ha="center", va="center")
    ax.axis("off")
    save(fig, "fig_location_error_vs_step")


if __name__ == "__main__":
    main()
