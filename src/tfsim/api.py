"""Python interface of the simulator (version 2 configuration).

    from tfsim import Simulator
    sim = Simulator("network.xml")
    res = sim.run(fault="AG", x_km=38, rf=5, trips="S4 20; S4 80", solver="radau5", duration_ms=150)
    res.save("out")                       # COMTRADE records and a NumPy file with the ground truth

Every argument of run() is optional. Missing values come from the XML file.
"""
import copy
import json
import os

import numpy as np

from . import network as N
from . import powerflow
from . import xmlconfig

SOLVERS = {"gl2": "GL2", "gl4": "GL4", "gl6": "GL6", "radau3": "RADAU3", "radau5": "RADAU5",
           "liiia2": "LIIIA2", "liiia4": "LIIIA4", "liiib2": "LIIIB2", "liiib4": "LIIIB4", "liiic2": "LIIIC2", "liiic4": "LIIIC4",
           "liiia6": "LIIIA6", "liiib6": "LIIIB6", "liiic6": "LIIIC6"}
FAULT_TYPES = ("A-G", "B-G", "C-G", "AB", "BC", "CA", "AB-G", "BC-G", "CA-G", "ABC", "ABC-G")


def normalize_fault_type(ft: str) -> str:
    s = ft.strip().upper().replace("_", "-").replace(" ", "")
    if s in FAULT_TYPES:
        return s
    alias = {"AG": "A-G", "BG": "B-G", "CG": "C-G", "ABG": "AB-G", "BCG": "BC-G", "CAG": "CA-G", "ACG": "CA-G",
             "AC": "CA", "ABCG": "ABC-G", "3PH": "ABC", "3PHG": "ABC-G", "BA": "AB", "CB": "BC"}
    if s.replace("-", "") in alias:
        return alias[s.replace("-", "")]
    raise ValueError(f"fault type {ft} not known, use one of {', '.join(FAULT_TYPES)}")


def solver_name(s) -> str:
    k = str(s).lower().replace("-", "").replace("_", "")
    if k not in SOLVERS:
        raise ValueError(f"solver {s} not known, use one of {', '.join(SOLVERS)}")
    return SOLVERS[k]


def power_flow_summary(pf: dict, cfg: dict) -> dict:
    """Prefault power flow for reports and the GUI: line bus voltages and, per feeder, the power into its bus;
    sources add the terminal voltage (V_term_pu, V_term_angle_deg), P_term_MW, Q_term_MVar and the EMF."""
    return {"mismatch_pu": float(pf["nr"]["mismatch"]), "V_bus_pu": pf["V_bus_pu"],
            "base_kV_ll": cfg["base_kV_ll"], "base_MVA": cfg["base_MVA"],
            "feeders": [{k: (float(v) if isinstance(v, (int, float, np.floating)) else v) for k, v in r.items()}
                        for r in pf["report"]]}


class ProgressPrinter:
    """Machine readable progress on stdout: TFSIM_PROGRESS <fraction> <phase> <t_ms>/<duration_ms>.
    pf and init take the first 5 %, the simulation 5 to 95 %, writing the files the rest. Simulation lines come at
    most every 1 % of the run or every 0.25 s, whichever is less frequent."""
    SPAN = {"pf": (0.0, 0.02), "init": (0.02, 0.05), "sim": (0.05, 0.95), "write": (0.95, 1.0)}

    def __init__(self, stream=None):
        import sys
        import time
        self.out = stream or sys.stdout
        self.clock = time.monotonic
        self.last_t, self.last_f = -1e9, -1.0

    def __call__(self, phase, t_ms=0.0, duration_ms=0.0):
        a, b = self.SPAN.get(phase, (1.0, 1.0))
        x = min(max(t_ms / duration_ms, 0.0), 1.0) if duration_ms else 0.0
        frac = a if phase == "write" else a + (b - a) * x
        now = self.clock()
        if phase == "sim" and x < 1.0 and (frac - self.last_f < 0.01 * (self.SPAN["sim"][1] - self.SPAN["sim"][0])
                                            or now - self.last_t < 0.25):
            return
        self.last_t, self.last_f = now, frac
        self.out.write(f"TFSIM_PROGRESS {frac:.4f} {phase} {t_ms:.1f}/{duration_ms:.1f}\n")
        self.out.flush()

    def done(self):
        self.out.write("TFSIM_PROGRESS 1.0000 done\n")
        self.out.flush()


class Result:
    def __init__(self, raw, cfg, scen, sim):
        self.raw, self.cfg, self.scen, self.sim = raw, cfg, scen, sim
        self.t = raw["t"]
        a = raw["abc"]
        self.v_left, self.i_left, self.v_right, self.i_right = a[0:3], a[3:6], a[6:9], a[9:12]
        self.fault_current = raw["fault_i"]
        self.feeder_currents = raw["feeder_i"]
        self.power_flow = raw["pf"]

    def labels(self) -> dict:
        f = self.scen["fault"]
        return {"fault_type": f["type"], "location_km": f["location_km"], "R_ohm": f["resistor"]["R"],
                "events": self.scen["events"], "solver": self.sim["solver"], "dt_us": self.sim["dt_us"],
                "dx_km": self.sim["dx_km"], "line_km": self.cfg["length_km"], "line_kV": self.cfg["base_kV_ll"]}

    def power_flow_summary(self) -> dict:
        return power_flow_summary(self.power_flow, self.cfg)

    def save(self, out_dir: str, comtrade=True, tag="tfsim", fmt=None) -> str:
        """NumPy ground truth, labels and, for both line terminals, the IED chain: anti alias filter, A/D converter
        (sampling clock, quantizer) and COMTRADE C37.111-2013 files. fmt: ascii, binary, binary32 or float32
        (default from the XML, auto = ascii for 16 bit and binary32 for 24 bit)."""
        os.makedirs(out_dir, exist_ok=True)
        base = os.path.join(out_dir, tag)
        np.savez_compressed(base + "_truth.npz", t=self.t, v_left=self.v_left, i_left=self.i_left,
                            v_right=self.v_right, i_right=self.i_right, fault_current=self.fault_current)
        json.dump(self.labels(), open(base + "_labels.json", "w"), indent=1)
        json.dump(self.power_flow_summary(), open(base + "_powerflow.json", "w"), indent=1)
        if comtrade:
            acq = self.cfg["acq"]
            N.write_record(self.raw, self.cfg, self.scen, out_dir, fs=acq["fs_hz"], bits=acq["bits"], aa=acq["aa_mode"],
                           aa_ratio=acq["aa_cutoff_ratio"], tag=tag, fmt=fmt or acq.get("format", "auto"),
                           jitter_ns=acq.get("jitter_ns", 0.0), clock_ppm=acq.get("clock_ppm", 0.0),
                           noise_lsb=acq.get("noise_lsb", 0.0), headroom=acq.get("headroom", 1.2),
                           v_fs=acq.get("v_fs", 0.0), i_fs=acq.get("i_fs", 0.0),
                           acq_sides=self.cfg.get("acq_sides"), devices=self.cfg.get("devices"))
        return base


class Simulator:
    def __init__(self, xml_path: str):
        self.path = xml_path
        self.model = xmlconfig.read(xml_path)

    @property
    def cfg(self):
        return self.model["cfg"]

    def scenario(self, fault=None, x_km=None, rf=None, switches=None, trips=None, duration_ms=None) -> dict:
        """Scenario dictionary for one run (the XML defaults with the given overrides)."""
        scen = copy.deepcopy(self.model["scen"])
        f = scen["fault"]
        if fault is not None:
            f["type"] = normalize_fault_type(fault)
        else:
            f["type"] = normalize_fault_type(f["type"])
        if x_km is not None:
            f["location_km"] = float(x_km)
        if not 0.0 < f["location_km"] < self.cfg["length_km"]:
            raise ValueError(f"fault location {f['location_km']} km is outside the line (0, {self.cfg['length_km']}) km")
        if rf is not None:
            f["resistor"]["R"] = float(rf)
        if duration_ms is not None:
            scen["duration_ms"] = float(duration_ms)
        states = xmlconfig.switch_states(scen)
        if switches:
            for k, v in (switches.items() if isinstance(switches, dict) else
                         (p.split("=") for p in str(switches).replace(";", ",").split(",") if p.strip())):
                k = k.strip().upper()
                if k not in states:
                    if k in xmlconfig.unused_switches(scen):
                        continue                      # element not in use: its switch state does not matter
                    raise ValueError(f"unknown switch {k}")
                states[k] = v if isinstance(v, bool) else xmlconfig._state(v)
            xmlconfig.set_switch_states(scen, states)
        tr = self.model["trips"] if trips is None else xmlconfig.parse_trips(trips)
        scen["events"] = xmlconfig.trips_to_events(tr, states, xmlconfig.unused_switches(scen))
        for e in scen["events"]:
            if not 0.0 <= e["t_ms"] <= scen["duration_ms"]:
                raise ValueError(f"trip at {e['t_ms']} ms is outside the duration {scen['duration_ms']} ms")
        return scen

    def power_flow(self, switches=None, verbose=True):
        scen = self.scenario(switches=switches, trips="")
        net = N.ScenarioNetwork(self.cfg, N.expand_load_modulation(scen), self.model["sim"]["dx_km"])
        return powerflow.prefault_v2(self.cfg, net, verbose=verbose)

    def run(self, fault=None, x_km=None, rf=None, switches=None, trips=None, duration_ms=None, solver=None,
            dt_us=None, dx_km=None, startup_solver=None, startup_steps=None, verbose=False, t_start_ms="auto",
            progress=None, settle_ms=None) -> Result:
        scen = self.scenario(fault, x_km, rf, switches, trips, duration_ms)
        sim = dict(self.model["sim"])
        for k, v in (("solver", solver), ("dt_us", dt_us), ("dx_km", dx_km), ("startup_solver", startup_solver),
                     ("startup_steps", startup_steps)):
            if v is not None:
                sim[k] = v
        order = solver_name(sim["solver"])
        sorder = solver_name(sim["startup_solver"])
        steps = 0 if order == sorder else int(sim["startup_steps"])
        raw = N.run_scenario(self.cfg, scen, dx=float(sim["dx_km"]), dt=float(sim["dt_us"]) * 1e-6, order=order,
                             startup_steps=steps, verbose=verbose, t_start_ms=t_start_ms,
                             prefault_fn=powerflow.prefault_v2, startup_order=sorder, progress=progress,
                             settle_ms=float(sim.get("settle_ms", 0.0) if settle_ms is None else settle_ms))
        return Result(raw, self.cfg, N.expand_load_modulation(scen), sim)


def default_config() -> str:
    from importlib import resources
    return str(resources.files("tfsim") / "data" / "tfsim_network.xml")
