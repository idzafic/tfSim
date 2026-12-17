# tfSim: Transient Fault Simulator

**tfSim** stands for **T**ransient **F**ault **Sim**ulator. It is an open electromagnetic transient (EMT)
simulator for faults on a line between two networks. It is written in Python. Records are written in the
COMTRADE format, as a real protection relay or fault recorder would write them. tfSim is made for research on
fault location, protection and monitoring in smart grids.

![Two terminal network of tfSim](docs/images/network_scheme.png)

*Figure 1. The two terminal network of tfSim. Generators G1 and G2 with AVR, governor and PSS, IBRs I1 and I2 with grid forming (GFM) or grid following (GFL) control and loads L1 and L2 are connected at both line terminals through the transformers XFMR1 to XFMR6, pi sections and the switches S1 to S6, so each transformer has the index of its switch. The loads are ZIP, Y(t), rectifier or harmonic sources. The line can be series compensated and is protected by surge arresters. The fault at x is applied by S7 (resistor) and S8 (arc). CTs, CVTs and an IED at each terminal write the COMTRADE records. The records are read for analysis or published as IEC 61850 9 2 sampled values.*

## Why tfSim

Power systems are changing fast. Renewable energy sources such as wind and photovoltaic plants are connected to
the grid through power electronic inverters. Batteries are connected in the same way. These sources are called
inverter based resources (IBR). They behave very differently from synchronous generators during a fault.

* The fault current of an IBR is limited by its control, usually to 1.1 to 1.5 times the rated current.
* The current of an IBR is shaped by its controller. A grid-following IBR follows the grid voltage with a phase
  locked loop. A grid-forming IBR builds its own voltage, like a virtual machine.
* The negative and zero sequence currents of an IBR depend on its control strategy and on its transformer.
* Phasor based protection and fault location methods were designed for synchronous generators. They can fail
  when the line is fed by IBRs.

A smart grid therefore needs new protection and fault location methods. These methods must be tested on realistic
records. Such records are produced by tfSim. Grids with synchronous generators, with IBRs, with both and with
nonlinear loads are simulated in one tool. The whole acquisition chain is modelled, from the instrument
transformers to the COMTRADE file.

## Transmission and distribution

tfSim is a transient fault simulator, not only a transmission line simulator. It supports:

* **symmetric transmission networks**: long transposed lines given by sequence data or tower geometry, and
* **symmetric and unsymmetric distribution networks with short lines**: transposed lines and untransposed lines
  given as full 3x3 phase matrices.

Both long and short lines are simulated with the same line model. A test with a 10 km, 20 kV distribution line
compares phase to ground and phase to phase faults with the exact phasor solution (`tests/test_core.py`).

* **Transmission lines.** Long lines (for example 220 kV, 50 to 300 km) are modelled with distributed parameters.
  The travelling waves are reproduced. Series compensation with MOV, surge arresters, frequency dependent line
  parameters and tower geometry are available.
* **Distribution lines.** Short lines (for example 20 kV, 2 to 20 km) are modelled in the same way. Untransposed
  overhead lines are given as full phase matrices. Isolated networks, Petersen coils (resonant grounding) and
  resistance grounding are supported. High impedance faults and intermittent arcs are typical cases.

## Main features

| Area | What is modelled |
|---|---|
| Line | Telegrapher equations on a staggered grid in modal coordinates. Sequence data, full phase matrices or tower geometry. Skin effect, frequency dependent earth return, shield wires. The fault is a node of the grid. |
| Network | At each line terminal (left and right): generators, IBRs and loads. Each one is connected through a transformer, an optional pi section and a switch. |
| Transformers | Any IEC vector group with the clock number (for example YNd5, Dyn11). Neutral solidly grounded, isolated, grounded through an impedance or through an automatically tuned Petersen coil. Optional Jiles-Atherton core with hysteresis and residual flux. |
| Synchronous generators | GENROU (PSS/E), sixth and fourth order models, classical model. Exciters SEXS, IEEET1/DC1A, AC1A, ST1A. Stabilizers PSS1A, PSS2B. Governors TGOV1, IEEEG1, HYGOV, GAST. |
| IBR | Grid-following (PLL, current control, current limit, reactive current support, optional dual sequence control) and grid-forming (droop, virtual resistance current limiter). A virtual synchronous machine is added as a plugin. DC side: battery with state of charge, DC generator or PV. |
| Loads | Constant admittance, ZIP, square wave (time varying), six pulse rectifier, harmonic and interharmonic current sources. |
| Fault | Resistor branch (switch S7) and arc branch (switch S8). Arc models Mayr, Cassie, Schwarz and Kizilcay with ignition, extinction and re-ignition. Interruption at current zero. All fault types from A-G to ABC-G. |
| Devices | Series capacitor with MOV and bypass gap. Surge arresters. |
| Instrument transformers | CT with a Jiles-Atherton core and remanence. Capacitive VT (CVT) and inductive VT with ferroresonance. |
| Initial state | A power flow with the exact line model gives the steady state. A linear network is started directly in the steady state, so no start-up transient is seen. A network with hysteresis or nonlinear loads is started from the power flow and settled. |
| Solvers | Implicit Runge-Kutta collocation methods: Gauss-Legendre (2, 4, 6), Radau IIA (3, 5), Lobatto IIIA, IIIB and IIIC. The default is Radau IIA of order 5 (A-stable and L-stable). |
| Records | IED model at each terminal: anti-alias filter, A/D converter with jitter, clock offset, noise and quantization. COMTRADE C37.111-2013 in ASCII, BINARY, BINARY32 or FLOAT32. |
| Use | Command line tool, Python API, desktop application with a graphical editor. |

## Screenshots of the desktop application

**1. Network with the initial switch states.** The network is drawn with its switches S1 to S8 in their states at
the start of the simulation. Closed and open switches have their own symbols.

![Network with the initial switch states](docs/images/screenshot_network.png)

**2. Energization after a switch trip.** The blue line on the timeline marks a chosen time after a switch trip.
The network is drawn as it is at that time. The energized part of each element is drawn in the normal colour.
The part that is disconnected by the trip is drawn in gray.

![Energization state after a switch trip](docs/images/screenshot_trip.png)

**3. Plot of a COMTRADE record.** Four plots are opened for every scenario: voltages at the left terminal,
currents at the left terminal, voltages at the right terminal and currents at the right terminal.

![COMTRADE record of one scenario](docs/images/screenshot_comtrade.png)

## Installation

Python 3.10 or newer is needed. numpy, scipy and matplotlib are installed together with tfSim.
The distribution is named `tfSim`. The import name and the command are `tfsim`.

**From the wheel in this repository**

```bash
pip install https://github.com/idzafic/tfSim/raw/main/wheels/tfsim-0.2.0-py3-none-any.whl
```

A downloaded wheel is installed in the same way:

```bash
pip install tfsim-0.2.0-py3-none-any.whl
```

The wheel is pure Python (`py3-none-any`). The same file is used on Windows, Linux and macOS.

**From GitHub**

```bash
pip install "git+https://github.com/idzafic/tfSim.git"
```

**From a clone, for development**

```bash
git clone https://github.com/idzafic/tfSim.git
cd tfSim
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

The installation is checked with:

```bash
tfsim --help
python -c "import tfsim; print(tfsim.__version__)"
```

## Quick start

The bundled network is run with one command. It has a 220 kV, 200 km line, two 6 kV generators with step-up
transformers and an A-G fault through 4 Ω at 38 km.

```bash
tfsim run --out-dir out
```

The fault, the switches and the timing are given on the command line. The values in the XML file are only
defaults.

```bash
tfsim run network.xml --fault BC-G --x-km 120 --rf 2 --trips "S7 20; S7 100" --duration-ms 200 --out-dir out --tag case1
```

The same run in Python:

```python
import tfsim

sim = tfsim.Simulator("network.xml")
res = sim.run(fault="BC-G", x_km=120, rf=2, trips="S7 20; S7 100", duration_ms=200)
res.v_left, res.i_left, res.v_right, res.i_right    # 3 x n arrays in V and A
res.save("out", tag="case1")                        # COMTRADE, labels, power flow, waveforms
```

Each run writes these files:

| File | Content |
|---|---|
| `<tag>_<fs>Hz_<bits>bit_LEFT.cfg/.dat` and `..._RIGHT.cfg/.dat` | COMTRADE records of the two line terminals |
| `<tag>_truth.npz` | simulated waveforms before the acquisition chain (terminal voltages and currents, fault current) |
| `<tag>_labels.json` | fault type, location, resistance, events, solver |
| `<tag>_powerflow.json` | prefault power flow: bus voltages and, per source, voltage, angle, P, Q and internal EMF |
| `<tag>_..._provenance.json`, `<tag>_..._scenario.json` | all settings of the run, for reproducibility |

## Documentation

| Document | Content |
|---|---|
| [docs/USAGE.md](docs/USAGE.md) | Detailed instructions: command line, Python API, batch runs, extending the code, plugins, installing the wheel, tests |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | All configuration options: general settings and every element |
| [docs/GUI.md](docs/GUI.md) | Desktop application tfSimGUI (built on natID): editing, switch toggling, scenarios, plots |
| [docs/VALIDATION.md](docs/VALIDATION.md) | Verification and validation against OpenModelica, OpenIPSL, DPsim, ATP-EMTP and exact solutions, with tables |
| [examples/README.md](examples/README.md) | Demonstration cases with output files, and the fault record data set |
| [gui/README.md](gui/README.md) | Building the desktop application from source |

## Examples

* [examples/demos](examples/demos) holds ten demonstration networks. Each one is run on its own. The COMTRADE
  records and a plot of each run are included. Cases: CT saturation and CVT, transformer inrush, series
  compensation, high impedance fault with Petersen coils, primary and intermittent arcs, grid-forming and
  grid-following IBR, harmonics, reclosing with several trips.
* [examples/FLOC](examples/FLOC) holds 39 network configurations and one script for each of 1183 fault records
  for testing fault locators. The records cover synchronous generators, IBRs, nonlinear loads, series
  compensation, high impedance faults and distribution lines.
* The COMTRADE files of these 1183 records are kept in a separate repository, so tfSim stays small:
  **[github.com/idzafic/tfSim-COMTRADE](https://github.com/idzafic/tfSim-COMTRADE)**.
  Every record is reproduced bit for bit by its script in `examples/FLOC`.

## Desktop application

tfSimGUI is a desktop application for tfSim. It is written in C++ with the natID framework
([github.com/idzafic/natID](https://github.com/idzafic/natID)). The network is drawn with symbols. Every element
is selected and edited in a property panel. Switch states are toggled visually by a double click on the switch.
Trips are placed on a timeline with the mouse or typed as exact times. The energized part of the network is
shown for any chosen time. After a run the four COMTRADE plots of the scenario are opened. See
[docs/GUI.md](docs/GUI.md).

## Validation

tfSim was verified against independent tools and exact solutions. All data behind the tables is kept in
`verification/data` and `validation/results`, with checksums and tool versions.

| Check | Reference | Result |
|---|---|---|
| Line | Exact solution by the numerical inverse Laplace transform | second order grid convergence, error 1.4e-4 at dx 0.25 km |
| Network, eight cases | OpenModelica 1.24.4 with an independent Modelica model | terminal currents within 0.15 %, voltages within 3 % (seven of eight cases) |
| Network | DPsim (open EMT simulator) | prefault below 4e-5, currents within 0.1 % |
| DPsim reference | ATP-EMTP with the constant parameter (Bergeron) line model, step 1 µs | DPsim in EMT mode within 0.01 % |
| Generators and controls | OpenIPSL in OpenModelica | Vref step within 0.8 %, three phase fault within 0.5 to 5.3 % |
| Stiff problems | OpenModelica DASSL, IDA and GBODE | identical results for identical tableaux |
| Grounding schemes | Phasor solution | 4e-9 to 4e-6 |

The full tables are in [docs/VALIDATION.md](docs/VALIDATION.md).

## Repository layout

```
src/tfsim/        simulator package (pip module tfSim)
tests/            test suite (pytest)
gui/              desktop application tfSimGUI (C++, natID)
examples/demos/   demonstration networks with output files
examples/FLOC/    fault record data set: configurations and scripts (records in tfSim-COMTRADE)
verification/     verification scripts and archived data
validation/       OpenModelica validation cases, models and results
scripts/          build, install and test scripts
wheels/           built wheel
docs/             documentation and images
```

## Licence

tfSim is free software under the GNU General Public License version 3 or later. See [LICENSE](LICENSE).
