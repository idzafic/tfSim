# tfSim: Transient Fault Simulator

**tfSim** stands for **T**ransient **F**ault **Sim**ulator. It is an electromagnetic transient simulator for
faults on a line between two networks. Symmetric transmission networks and symmetric and unsymmetric
distribution networks with short lines are supported.
Each run gives COMTRADE records of both line terminals, as a protection relay or a fault recorder would write them.

tfSim is made for research on protection and fault location in smart grids. In such grids a large part of the
power comes from renewable sources and batteries. They are connected through inverters and are called inverter
based resources (IBR). Their fault currents are limited and shaped by their controls. Grids with synchronous
generators, with grid-following and grid-forming IBRs, with both and with nonlinear loads are simulated by tfSim.

Source code, documentation, examples and validation data: <https://github.com/idzafic/tfSim>

## Installation

```bash
pip install tfsim-0.2.0-py3-none-any.whl
```

Python 3.10 or newer is needed. numpy, scipy and matplotlib are installed with the wheel. The wheel is pure
Python, so the same file is used on Windows, Linux and macOS. The import name and the command are `tfsim`.

```bash
tfsim --help
python -c "import tfsim; print(tfsim.__version__)"
```

## Command line

The bundled network (220 kV, 200 km line, two generators, A-G fault through 4 Ω at 38 km) is run with:

```bash
tfsim run --out-dir out
```

Values of the XML file are overridden on the command line:

```bash
tfsim run network.xml --fault BC-G --x-km 120 --rf 2 --trips "S4 20; S4 100" --duration-ms 200 --out-dir out --tag case1
tfsim run network.xml --pf-only          # power flow only
```

A trip list such as `S4 20; S4 100` toggles switch S4 at 20 ms and again at 100 ms. S4 is the fault resistor
switch and S5 the arc switch. S1 to S3 belong to the left terminal and S6 to S8 to the right terminal.

## Python

```python
import tfsim

xml = tfsim.default_config()                   # path of the bundled network file
sim = tfsim.Simulator(xml)
pf = sim.power_flow()                          # prefault power flow
res = sim.run(fault="A-G", x_km=38, rf=4, trips="S4 20; S4 120", duration_ms=200)
res.t                                          # time in s
res.v_left, res.i_left, res.v_right, res.i_right   # 3 x n arrays in V and A
res.fault_current                              # fault branch currents
res.save("out", tag="case1")                   # COMTRADE, labels, power flow, waveforms
```

Every argument of `run()` is optional. Missing values are taken from the XML file. A batch of faults is
simulated in a plain loop:

```python
for x in (20, 60, 100, 140, 180):
    for ft in ("A-G", "BC", "BC-G", "ABC"):
        res = sim.run(fault=ft, x_km=x, rf=2, trips="S4 40", duration_ms=80)
        res.save("dataset", tag=f"{ft}_{x}km")
```

## Bundled network files

| File | Content |
|---|---|
| `tfsim/data/tfsim_network.xml` | base network, every option is explained in its comments |
| `tfsim/data/scenarios/petersen.xml` | Petersen coils at both generator transformers |
| `tfsim/data/scenarios/isolated_star.xml`, `isolated_delta.xml` | isolated networks |
| `tfsim/data/scenarios/impedance_grounded.xml` | resistance grounding |
| `tfsim/data/scenarios/series_compensated.xml` | series capacitor with MOV and gap |
| `tfsim/data/scenarios/generators_dynamic.xml` | GENROU machines with exciters, stabilizers and governors |

## Models

Distributed parameter line (sequence data, phase matrices or tower geometry, optional frequency dependence),
transformers of any vector group with neutral grounding and hysteresis, synchronous machines with IEEE
controllers, grid-following and grid-forming IBRs with battery, DC generator or PV sources, ZIP, time varying,
rectifier and harmonic loads, series compensation with MOV, surge arresters, resistive faults and dynamic arcs,
CTs and VTs with saturation, and an IED with anti-alias filter and A/D converter. The default solver is Radau IIA
of order 5. tfSim was validated against OpenModelica, OpenIPSL, DPsim and exact line solutions.

## Licence

GNU General Public License version 3 or later.
