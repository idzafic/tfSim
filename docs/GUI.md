# tfSimGUI: desktop application

tfSimGUI is the desktop application of tfSim. The network and the switching scenario are edited without touching
the XML file. tfSim is run from the application, and the COMTRADE records of both line terminals are plotted.

The application is written in C++ with the **natID** framework: <https://github.com/idzafic/natID>. natID is a
cross platform GUI framework (natGUI for windows, controls and drawing, natPlot for plots). Native controls are
used on each platform. The same source code is built for Windows, Linux (x64 and ARM) and macOS (ARM and Intel).
The sources are in `gui/`. The build is described in [gui/README.md](../gui/README.md).

## The window

![Network with the initial switch states](images/screenshot_network.png)

| Area | What is shown |
|---|---|
| **Network** (left, top) | The two terminal network drawn with symbols: generators G1 and G2 with AVR, PSS and governor blocks, IBRs I1 and I2 with their DC sources, loads L1 and L2, transformers, pi sections, switches S1 to S8, the line, the fault branch (resistor and arc), the series capacitor, the surge arresters, the CT, VT and IED at each line end. After a run the power flow is written on the network. |
| **Timeline** (left, bottom) | The scenario: one lane per switch over the simulation time. |
| **Properties** (right) | The values of the selected element. With nothing selected the general settings are shown. |
| **Tabs** | Every network and every plot has its own tab. Several configurations are open at the same time. |
| **Status bar** | The current action and a progress bar while tfSim runs. |

## Files and commands

| Command | Key | What it does |
|---|---|---|
| New simulation | ⌘N / Ctrl+N | A new tab with the default network is opened |
| Open | ⌘O / Ctrl+O | A tfSim network XML is opened in a new tab. Several files can be given on the command line |
| Save, Save as | ⌘S / Ctrl+S | The network of the current tab is saved |
| Close tab | ⌘W / Ctrl+W | The current tab is closed |
| Solve | ⌘R / Ctrl+R | The network is saved, tfSim is run (power flow and time simulation) and the plots are opened |
| Power flow | ⌘P / Ctrl+P | Only the power flow is run (under a second) and written on the network |

Only values are edited. Comments and the layout of the XML file are kept. Only the changed values are rewritten.

## Editing elements

* An element is **clicked** to show its properties on the right. Every value is changed there.
* Each part of a chain is selected on its own: switch, transformer, generator, AVR, PSS, governor, IBR, DC source
  and load. Grouped values, such as the transformer neutral or the pi section, are created in the XML when one of
  them is changed for the first time.
* A click on **empty space** shows the general settings: solver and start-up solver, duration, time step, grid
  step, fault type and location, fault resistance, acquisition (sample rate, bits, format), and the Python
  interpreter and the tfSim folder used by Solve.
* The CT, the VT and the IED at each line end are clicked to set the instrument transformer models (linear or
  Jiles-Atherton CT, ideal VT or CVT) and the anti-alias filter and A/D converter. An IED has its own settings when
  "Own settings" is selected. Otherwise the shared acquisition settings are used.
* The model of a controller is chosen from a list. Its own parameters are then shown. A dotted block is not in use.

## Toggling switches visually

Switch states are changed directly on the drawing.

* A **double click on a switch** flips its initial state between closed and open. Closed and open switches are
  drawn with their own symbols.
* A switch has an *in use* checkbox. It acts on the element connected by the switch. For S4 and S5 that is the
  fault resistor or the arc branch.
* Generators, IBRs, loads and the fault branches are switched in and out only by their switches. An element is
  kept out of the whole run when its switch is left open and has no trips.

## Energization state at a chosen time

The network always shows the switch states at one moment. That moment is written at the top left of the drawing
(for example "Network at t = 20 ms"). It is chosen on the time scale of the timeline: the scale is clicked and held,
and a blue line marks the chosen time. The network is updated while the line is dragged.

![Energization state after a switch trip](images/screenshot_trip.png)

The colours are computed for that moment:

* A group (a switch with everything behind it: transformer, source or load, or a fault branch) is drawn in the
  normal colour when its switch is closed. It is drawn in 50 % gray when its switch is open or when it is not in
  service.
* The buses, the line and the fault model are drawn in the normal colour when at least one generator or IBR switch
  is closed. Otherwise they are drawn in gray.
* Gray always means de-energized.

So the effect of every trip is seen at once. When the blue line is moved past the trip of a generator switch, the
generator, its transformer and its pi section turn gray.

## Creating a scenario

A scenario is the initial state of every switch and a list of **trips**. A trip is a switch name and a time in ms.
At that time the switch changes its state.

1. The simulation length is set in the general settings (**Duration (ms)**). The timeline covers this time.
2. The initial state of each switch is set by a double click on the switch.
3. The trips are added and **Solve** is pressed.

Trips are entered in three ways. They always stay in sync.

* **Exact times in the switch properties.** The switch is selected and the times are typed in **Toggle times
  (ms)**, for example `20; 80; 120.5`. With S4 initially open, the fault is applied at 20 ms, cleared at 80 ms and
  applied again at 120.5 ms.
* **The whole list as text.** The box under the timeline holds every trip, for example
  `S4 20; S4 80; S1 40; S5 100; S5 160`.
* **The timeline, with the mouse.** A click in a lane adds a trip. A trip is dragged to move it. A right click
  deletes it. A filled bar means closed and a dotted outline means open. Fault switches are red and the others green.

Long simulations are navigated with the zoom buttons (+, −, Fit), the range scroller under the lanes, the mouse
wheel and a pinch on the touchpad. Small arrows at the edge of a lane show trips outside the visible window.

## Solving and plots

**Solve** saves the file and runs tfSim in the background. The phase (power flow, initialization, simulation,
writing COMTRADE) and the progress are shown in the status bar. A trip later than the duration is reported before
the run.

When tfSim is finished:

* The **power flow** is written on the network: voltage and angle of each source (for example `1.0000 pu ∠ −10.00°`),
  P and Q into each bus and both bus voltages. After an edit these values turn gray until the next run.
* **Four plot tabs** are opened for the scenario: *name* LEFT u, *name* LEFT i, *name* RIGHT u and *name* RIGHT i.
  They show the three phase voltages (kV) and the three phase currents (kA) recorded by the IED at each line end.
  The plots are read from the COMTRADE files. Solving again updates the same four tabs.

![COMTRADE plots of one scenario](images/screenshot_comtrade.png)

The files are written to `tfsim_out/<name>/` next to the network file. If tfSim fails, the end of its output is
shown.

## Python used by the application

Solve needs a Python 3 with numpy and scipy. tfSim is run from the source folder `src/` of the repository, or from
an installed wheel when the tfSim folder is left empty. The interpreter and the folder are set in the general
settings and are remembered. The command run by Solve is:

```bash
PYTHONPATH=<tfsim src> <python> -m tfsim.cli run <network.xml> --out-dir <folder>/tfsim_out/<name> --tag <name> --progress
```

## Examples

`gui/examples/` holds the bundled scenarios: `network.xml`, `petersen.xml`, `series_compensated.xml`,
`impedance_grounded.xml`, `isolated_delta.xml`, `isolated_star.xml` and `generators_dynamic.xml`. The
demonstration networks in `examples/demos/configs` and the configurations in `examples/FLOC/xml` are opened in the
same way.
