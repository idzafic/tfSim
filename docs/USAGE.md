# Using tfSim

tfSim (Transient Fault Simulation) is used in three ways:

1. With the pip module `tfSim`, from the command line or from Python. Nothing has to be built.
2. By executing or extending the Python sources of this repository.
3. With the desktop application tfSimGUI (see [GUI.md](GUI.md)).

All three use the same network file. Its format is described in [CONFIGURATION.md](CONFIGURATION.md).

Contents:

* [Installing the wheel](#installing-the-wheel)
* [Command line](#command-line)
* [Python API](#python-api)
* [Batch runs and data sets](#batch-runs-and-data-sets)
* [Reading the output](#reading-the-output)
* [Running from the sources](#running-from-the-sources)
* [Extending tfSim](#extending-tfsim)
* [Building the wheel](#building-the-wheel)
* [Tests](#tests)

## Installing the wheel

The wheel is a single file, `tfsim-<version>-py3-none-any.whl`. It is pure Python. The same file is used on Windows,
Linux and macOS (Intel and ARM). Python 3.10 or newer is needed. numpy, scipy and matplotlib are installed with it.

A virtual environment is recommended:

```bash
python3 -m venv tfsim-env
source tfsim-env/bin/activate            # Windows: tfsim-env\Scripts\activate
pip install --upgrade pip
```

The wheel is then installed from the repository, from a local file or from GitHub:

```bash
pip install https://github.com/idzafic/tfSim/raw/main/wheels/tfsim-0.2.0-py3-none-any.whl
pip install ./wheels/tfsim-0.2.0-py3-none-any.whl
pip install "git+https://github.com/idzafic/tfSim.git"
```

The script `scripts/install_wheel.sh` creates a virtual environment and installs the newest wheel of `dist/` or
`wheels/` into it:

```bash
scripts/install_wheel.sh                                  # newest wheel, into .venv
scripts/install_wheel.sh wheels/tfsim-0.2.0-py3-none-any.whl ~/tfsim-env
```

The installation is checked with:

```bash
tfsim --help
python -c "import tfsim; print(tfsim.__version__, tfsim.default_config())"
```

An older version is removed with `pip uninstall tfSim`. An update is installed with `pip install --upgrade <wheel>`.

## Command line

After the installation the command `tfsim` is available. `python -m tfsim.cli` is the same command. The main
subcommand is `run`.

```bash
tfsim run [network.xml] [options]
```

Without a file the bundled network is used. Every value on the command line overrides the value in the file.

| Option | Meaning | Example |
|---|---|---|
| `--fault` | fault type: A-G, B-G, C-G, AB, BC, CA, AB-G, BC-G, CA-G, ABC, ABC-G (AG, BCG ... are also accepted) | `--fault BC-G` |
| `--x-km` | fault distance from the left terminal in km | `--x-km 120` |
| `--rf` | resistance of the fault resistor branch (S4) in Ω | `--rf 2` |
| `--switches` | initial switch states | `--switches "S1=open,S3=closed"` |
| `--trips` | toggle list: switch and time in ms | `--trips "S4 20; S4 80"` |
| `--duration-ms` | simulated time in ms | `--duration-ms 200` |
| `--solver` | integration method: gl2, gl4, gl6, radau3, radau5, liiia2, liiia4, liiia6, liiib2, liiib4, liiib6, liiic2, liiic4, liiic6 | `--solver radau5` |
| `--startup-solver`, `--startup-steps` | L-stable steps after every switching event (used when the solver is not L-stable) | `--startup-steps 6` |
| `--dt-us` | time step in µs | `--dt-us 5` |
| `--dx-km` | grid step of the line in km | `--dx-km 0.5` |
| `--out-dir`, `--tag` | output folder and the prefix of the file names | `--out-dir out --tag case1` |
| `--format` | COMTRADE data format: auto, ascii, binary, binary32, float32 | `--format binary` |
| `--no-comtrade` | no COMTRADE files are written | |
| `--pf-only` | only the power flow is computed and written | |
| `--progress` | machine readable progress lines `TFSIM_PROGRESS <fraction> <phase> <t_ms>/<duration_ms>` | |

Examples:

```bash
# bundled network, default fault
tfsim run --out-dir out

# power flow only
tfsim run network.xml --pf-only

# BC-G fault at 120 km through 2 Ω, cleared after 80 ms
tfsim run network.xml --fault BC-G --x-km 120 --rf 2 --trips "S4 20; S4 100" --duration-ms 200 --out-dir out --tag bcg120

# fault, clearing, unsuccessful reclosing, final clearing, trip of generator G2
tfsim run network.xml --trips "S4 20; S4 80; S4 300; S4 360; S7 380" --duration-ms 450 --out-dir out --tag reclose

# arc fault instead of the resistor
tfsim run network.xml --trips "S5 20; S5 120" --out-dir out --tag arc

# left IBR out of service from the start, connected at 50 ms
tfsim run network.xml --switches "S1=open" --trips "S1 50; S4 100" --out-dir out
```

### Trip list

A trip toggles a switch: a closed switch is opened and an open switch is closed. One switch may toggle many
times. The switches of the network are:

| Switch | Element | Switch | Element |
|---|---|---|---|
| S1 | IBR at the left terminal (I1) | S5 | fault arc branch |
| S2 | generator at the left terminal (G1) | S6 | load at the right terminal (L2) |
| S3 | load at the left terminal (L1) | S7 | generator at the right terminal (G2) |
| S4 | fault resistor branch | S8 | IBR at the right terminal (I2) |

Set point steps of generators are given in the same list, for example `G1.Vref+0.05 500; G1.Pref-0.1 800`.
A trip of a switch whose element is not in use is ignored with a warning.

### Other subcommands

| Command | Purpose |
|---|---|
| `tfsim simulate` | earlier single fault engine (kept for compatibility) |
| `tfsim scenario` | scenario engine with a JSON scenario file |
| `tfsim dataset` | labelled data set of fault records with the earlier engine |
| `tfsim validate` | built in numerical checks |
| `tfsim experiment`, `tfsim import-csv` | comparison with external CSV data (EMTP, Simulink) |

`tfsim <command> --help` lists the options of each command.

## Python API

```python
import tfsim

sim = tfsim.Simulator("network.xml")    # or tfsim.Simulator(tfsim.default_config())
```

### Power flow

```python
pf = sim.power_flow()                     # printed and returned
pf = sim.power_flow(switches="S1=open", verbose=False)
```

### One run

```python
res = sim.run(fault="A-G", x_km=38, rf=4, trips="S4 20; S4 120", duration_ms=200)
```

All arguments are optional. Missing values are taken from the XML file.

| Argument | Meaning |
|---|---|
| `fault`, `x_km`, `rf` | fault type, location in km, resistance in Ω |
| `switches` | initial states, as text `"S1=open,S3=closed"` or as a dictionary `{"S1": "open"}` |
| `trips` | toggle list as text `"S4 20; S4 80"` |
| `duration_ms` | simulated time |
| `solver`, `dt_us`, `dx_km` | integration method, time step, grid step |
| `startup_solver`, `startup_steps` | L-stable steps after each event |
| `t_start_ms` | `"auto"` (default) selects a rotated steady state start for a linear network and an initial value start with settling for a nonlinear one |
| `settle_ms` | settling time before t = 0 for the initial value start |
| `progress` | callback `f(phase, t_ms, duration_ms)` |
| `verbose` | prints the progress of the solver |

### Result

| Attribute or method | Content |
|---|---|
| `res.t` | time in s |
| `res.v_left`, `res.i_left` | 3 x n arrays: phase voltages (V) and currents into the line (A) at the left terminal |
| `res.v_right`, `res.i_right` | the same at the right terminal |
| `res.fault_current` | currents of the fault branch |
| `res.feeder_currents` | dictionary of the currents of every feeder, for example `res.feeder_currents["left.L1"]` |
| `res.power_flow` | prefault power flow |
| `res.labels()` | fault type, location, resistance, events, solver and line data |
| `res.power_flow_summary()` | power flow as a dictionary |
| `res.raw` | all internal records, for example controller states `res.raw["ctl"]["left.G1"]` |
| `res.save(out_dir, tag="case", comtrade=True, fmt=None)` | writes the COMTRADE records, `_truth.npz`, `_labels.json` and `_powerflow.json` |

### Example: plot of a terminal current

```python
import matplotlib.pyplot as plt
import tfsim

sim = tfsim.Simulator(tfsim.default_config())
res = sim.run(fault="BC", x_km=150, rf=1, trips="S4 20", duration_ms=100)
for k, ph in enumerate("ABC"):
    plt.plot(res.t * 1e3, res.i_left[k] / 1e3, label=f"I{ph}")
plt.xlabel("time (ms)"); plt.ylabel("current (kA)"); plt.legend(); plt.show()
```

### Example: changing the network in Python

The network file is plain XML. It is changed with `xml.etree.ElementTree` before the run. Comments are kept
when the parser is created with `insert_comments=True`.

```python
import xml.etree.ElementTree as ET
import tfsim

parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
tree = ET.parse(tfsim.default_config(), parser=parser)
root = tree.getroot()
root.find("Line").set("length_km", "120")
root.find("IBR[@id='I1']").set("use", "true")
root.find("IBR[@id='I1']").set("mode", "gfm")
tree.write("my_network.xml", encoding="UTF-8", xml_declaration=True)

res = tfsim.Simulator("my_network.xml").run(fault="A-G", x_km=60, trips="S4 20")
```

The demonstration script `examples/demos/make_configs.py` uses this method for ten networks.

## Batch runs and data sets

A data set is a plain loop. Every combination is written with its own tag.

```python
import itertools
import tfsim

sim = tfsim.Simulator("network.xml")
for ft, x, rf in itertools.product(("A-G", "BC", "BC-G", "ABC"), (20, 60, 100, 140, 180), (0.5, 5, 50)):
    tag = f"{ft}_{x}km_{rf}ohm"
    res = sim.run(fault=ft, x_km=x, rf=rf, trips="S4 40", duration_ms=80)
    res.save("dataset", tag=tag)
```

Runs are independent. They are spread over the cores with `multiprocessing.Pool`. A complete example with
parallel processes, fixed noise seeds and a manifest is `examples/FLOC/generate.py`.

## Reading the output

```python
import json
import numpy as np
from tfsim.comtrade_io import read_comtrade

rec = read_comtrade("out/case1_14000Hz_24bit_LEFT.cfg")   # ASCII, BINARY, BINARY32 or FLOAT32
t_ms = rec["time_ms"]                                       # time in ms
names = [ch["name"] for ch in rec["channels"]]              # VA VB VC IA IB IC
values = rec["data"]                                        # scaled values, one row per channel

truth = np.load("out/case1_truth.npz")                      # t, v_left, i_left, v_right, i_right, fault_current
labels = json.load(open("out/case1_labels.json"))
```

The COMTRADE files are also opened by any COMTRADE viewer and by the desktop application.

## Running from the sources

No installation is needed to run the sources of a clone. Only numpy, scipy and matplotlib are needed.

```bash
git clone https://github.com/idzafic/tfSim.git
cd tfSim
pip install numpy scipy matplotlib
PYTHONPATH=src python -m tfsim.cli run --out-dir out          # Windows: set PYTHONPATH=src
```

In Python:

```python
import sys
sys.path.insert(0, "path/to/tfSim/src")
import tfsim
```

An editable installation (`pip install -e ".[dev]"`) makes every change of the sources active at once.

### Source layout

| Module | Content |
|---|---|
| `api.py` | `Simulator` and `Result`, the public interface |
| `cli.py`, `run_cli.py` | command line tool |
| `xmlconfig.py` | reader of the network file (format version 2) |
| `network.py` | network assembly, feeders, switches, events, time loop, record writer |
| `powerflow.py` | power flow with the exact line model, initial state |
| `simulator.py` | line grid, modal transformation, Runge-Kutta tableaux, IED and COMTRADE writer |
| `machines.py` | IBR controls (grid-following, grid-forming), transformer hysteresis, controller registry |
| `gencontrol.py` | synchronous machine models, exciters, stabilizers, governors |
| `arc.py` | arc models and fault branch hysteresis |
| `instruments.py` | CT, CVT, inductive VT, arresters, series capacitor, rectifier and harmonic loads |
| `linegeom.py` | line parameters from tower geometry, frequency dependence |
| `comtrade_io.py` | COMTRADE reader |
| `plugins/` | example plugin (virtual synchronous machine) |
| `data/` | bundled network files |

## Extending tfSim

### A new converter control as a plugin

A new IBR control is added without changes of the core. A class is registered under a new mode name. The file
`src/tfsim/plugins/vsm_example.py` adds a virtual synchronous machine as mode `vsm`:

```python
from tfsim import machines

class VSMInverter(machines.GFMInverter):
    def init(self, t0, E0, i_mod, v_mod):
        z0 = super().init(t0, E0, i_mod, v_mod)
        self.H = float(self.p.get("H_s", 3.0))
        self.D = float(self.p.get("D_pu", 20.0))
        self.dw_pu = 0.0
        self.mp = 0.0
        return z0

    def update(self, t, i_mod, v_mod):
        z = super().update(t, i_mod, v_mod)
        self.th += self.Ts * self.w0 * self.dw_pu
        self.dw_pu += self.Ts / (2 * self.H) * ((self.P_ref - self.Pf) / self.S_va - self.D * self.dw_pu)
        return z

machines.register_ibr_controller("vsm", VSMInverter, "gfm")
machines.DEFAULT_IBR.setdefault("H_s", 3.0)    # new keys are allowed in <Control> after this
machines.DEFAULT_IBR.setdefault("D_pu", 20.0)
```

The XML reader accepts only the keys of `machines.DEFAULT_IBR` in `<Control>`. A plugin therefore adds its own
parameters to that dictionary, as shown in the last two lines. The plugin is imported before the run. The new mode is then used in the network file:

```python
import tfsim
import tfsim.plugins.vsm_example        # registers mode "vsm"

res = tfsim.Simulator("network_with_vsm.xml").run()
```

```xml
<IBR id="I1" side="left" mode="vsm" ...>
  <Control H_s="3" D_pu="20" />
</IBR>
```

The family (`"gfl"` or `"gfm"`) tells the power flow how the converter is treated: as a PQ source (grid-following)
or as a voltage source (grid-forming).

### New generator controls

Exciters, stabilizers and governors are classes in `gencontrol.py` with a dictionary `DEF` of default parameters
and the methods `init` and `step`. A new class is added to the dictionaries `EXCITERS`, `PSSES` or `GOVERNORS`.
It is then selected by its name in the `type` attribute of `<Exciter>`, `<PSS>` or `<Governor>`.

### Post processing and own algorithms

The result arrays are plain numpy arrays. Own algorithms (protection functions, fault locators, phasor
estimators, machine learning) are applied to `res.v_left`, `res.i_left` and the other arrays, or to the
COMTRADE records. The records include the anti-alias filter and the A/D converter, so the algorithm sees what a
real device would see.

## Building the wheel

The wheel is built with the scripts in `scripts/`. A virtual environment with `build` is created in a build
folder. The sources are copied there first, so no build files are written into the repository.

macOS and Linux:

```bash
scripts/build_wheel.sh
```

Windows:

```bat
scripts\build_wheel.bat
```

The folders are chosen with environment variables:

| Variable | Meaning | Default |
|---|---|---|
| `BUILD_DIR` | build virtual environment and temporary files | `<repo>/build` |
| `DIST_DIR` | wheel and source archive | `<repo>/dist` |
| `PYTHON` | Python used for the build | `python3` (Windows: `python`) |
| `COPY_TO_WHEELS` | `1` copies the wheel to `wheels/` | `0` |

Example with the build on a RAM disk:

```bash
BUILD_DIR=/Volumes/RAMDisk/tfSim DIST_DIR=/Volumes/RAMDisk/tfSim/dist COPY_TO_WHEELS=1 scripts/build_wheel.sh
```

Two files are produced: `tfsim-<version>-py3-none-any.whl` and `tfsim-<version>.tar.gz`. The version is read from
`src/tfsim/__init__.py`. The description shown by pip and PyPI is `README_wheel.md`. The bundled network files
in `src/tfsim/data` are included in the wheel.

The wheel is also built directly with `pip wheel . -w dist` or `python -m build`.

## Tests

```bash
scripts/run_tests.sh              # creates a test environment and runs pytest on src/
scripts/run_tests.sh -k powerflow # only the tests whose names match
```

Or in a development installation:

```bash
pip install -e ".[dev]"
pytest
```

The suite has 155 tests. It runs in about four minutes on a current laptop.
