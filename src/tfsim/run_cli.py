"""tfsim run: one scenario from a version 2 XML file. Values on the command line override the file."""
import argparse
import json
import os
import time

from . import api


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tfsim run", description=__doc__)
    ap.add_argument("config", nargs="?", default=None, help="network XML (version 2). Default: the bundled example")
    ap.add_argument("--fault", "--fault-type", dest="fault", help="A-G B-G C-G AB BC CA AB-G BC-G CA-G ABC ABC-G (AG, ABG ... accepted)")
    ap.add_argument("--x-km", "--fault-loc", dest="x_km", type=float, help="fault distance from the left terminal in km")
    ap.add_argument("--rf", type=float, help="fault resistance of the resistor branch (S7) in Ohm")
    ap.add_argument("--switches", help="initial switch states, for example \"S1=open,S3=closed\"")
    ap.add_argument("--trips", help="toggle list, for example \"S7 20; S7 80\" (switch and time in ms)")
    ap.add_argument("--duration-ms", type=float)
    ap.add_argument("--solver", help=", ".join(api.SOLVERS))
    ap.add_argument("--startup-solver", help="L stable method for the steps after an event (default radau5)")
    ap.add_argument("--startup-steps", type=int)
    ap.add_argument("--dt-us", type=float)
    ap.add_argument("--dx-km", type=float)
    ap.add_argument("--out-dir", default="tfsim_out")
    ap.add_argument("--tag", default="tfsim")
    ap.add_argument("--no-comtrade", action="store_true")
    ap.add_argument("--format", choices=["auto", "ascii", "binary", "binary32", "float32"], help="COMTRADE data file format")
    ap.add_argument("--progress", action="store_true",
                    help="print TFSIM_PROGRESS <fraction> <phase> <t_ms>/<duration_ms> lines (phases pf, init, sim, write)")
    ap.add_argument("--pf-only", action="store_true", help="print the power flow, write <tag>_powerflow.json and stop")
    a = ap.parse_args(argv)
    sim = api.Simulator(a.config or api.default_config())
    prog = api.ProgressPrinter() if a.progress else None
    if a.pf_only:
        if prog:
            prog("pf")
        pf = sim.power_flow(switches=a.switches, verbose=True)
        os.makedirs(a.out_dir, exist_ok=True)
        path = os.path.join(a.out_dir, a.tag + "_powerflow.json")
        json.dump(api.power_flow_summary(pf, sim.cfg), open(path, "w"), indent=1)
        print("written:", path)
        if prog:
            prog.done()
        return 0
    t0 = time.time()
    res = sim.run(fault=a.fault, x_km=a.x_km, rf=a.rf, switches=a.switches, trips=a.trips, duration_ms=a.duration_ms,
                  solver=a.solver, dt_us=a.dt_us, dx_km=a.dx_km, startup_solver=a.startup_solver,
                  startup_steps=a.startup_steps, progress=prog)
    if prog:
        dur = res.scen["duration_ms"]
        prog("write", dur, dur)
    base = res.save(a.out_dir, comtrade=not a.no_comtrade, tag=a.tag, fmt=a.format)
    lab = res.labels()
    print(f"{lab['fault_type']} at {lab['location_km']} km, R = {lab['R_ohm']} Ohm, solver {lab['solver']}, "
          f"dt = {lab['dt_us']} us, {time.time() - t0:.1f} s")
    for e in lab["events"]:
        print(f"  {e['t_ms']:8.2f} ms  {e['target']} {e['state']}")
    print("written:", base + "*")
    if prog:
        prog.done()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
