# tfSimGUI

tfSimGUI is the desktop application of **tfSim** (Transient Fault Simulator). You edit the network and the
switching scenario, run tfsim, and look at the COMTRADE records from both line ends without touching the XML.
It is a C++ app built on the natID GUI framework (natGUI and natPlot, [github.com/idzafic/natID](https://github.com/idzafic/natID)). It has been built and tested on macOS.
The code has Windows and Linux paths too, but those are not tested yet.

This README has two parts:

* **Part 1, Using the application:** New, Open, Save, Solve, and how to create a scenario with several trips.
* **Part 2, Building and developing:** build, run, Python setup, output files and source layout.

---

# Part 1. Using the application

## The window

| Area | What it shows |
|---|---|
| **Network** (left, top) | The network drawn with symbols: generators G1 and G2, IBRs I1 and I2 with their DC source, loads L1 and L2, the line, the fault branch (resistor and arc), the series capacitor, the surge arresters and the IED at each line end. Energized parts are drawn in the text colour and everything else in 50 % gray (see below). After a run it also shows the power flow. |
| **Timeline** (left, bottom) | The scenario: one lane per switch, S1 to S8, over the simulation time. |
| **Properties** (right) | The values of the selected element. With nothing selected it shows the general settings. |
| **Tabs** | Every network and every plot has its own tab, so you can have several configurations open at once. |
| **Status bar** | What the app is doing, and a progress bar while tfsim runs. |

## File commands

| Command | Menu / key | Toolbar | What it does |
|---|---|---|---|
| **New simulation** | File, ⌘N | New | Opens a new tab with the default network (see below). It has no file until you save it. |
| **Open** | File, ⌘O | Open | Opens a tfsim network XML in a new tab. A file that is already open just switches to its tab. |
| **Save** | File, ⌘S | Save | Saves the network of the current tab. For a new network it asks for a file name. |
| **Save as...** | File | | Saves under a new name. The tab takes the new name. |
| **Close tab** | File, ⌘W | | Closes the current tab. |
| **Power flow** | Run, ⌘P | Power flow | Runs only the power flow (under a second) and shows it on the network. |
| **Solve** | Run, ⌘R | Solve | Saves the network, then runs tfsim (power flow and time simulation) and opens the plots. The last stage, so it comes after Power flow. |

(On Windows and Linux, use Ctrl instead of ⌘.)

Only values are edited in the app. The file keeps its comments and layout, and only the values you change
are rewritten.

### The default network (New simulation)

* G1 and G2 are connected (S2 and S5 closed). Both are SLACK sources with their own voltage and angle:
  G1 at 1.0 pu and 0°, G2 at 1.0 pu and −10°.
* Loads L1 and L2 are connected (S3 and S4 closed).
* The IBRs (S1, S6) and both fault switches (S7 resistor, S8 arc) are open, and there are no trips yet.

## Editing the network

**The network at a chosen time.** The network always shows the switch states at one moment, named at
its top left ("Network at t = 20 ms"). By default that is the start of the visible part of the timeline.
Click and hold on the time scale of the timeline (the numbers at its top) to pick another moment. A blue
marker shows it, and dragging along the scale updates the network as you go. Scrolling or zooming the
timeline goes back to the start of the visible window. Open and closed switches have their own symbols.

**What is energized.** The colours are recomputed for that time on every redraw. A group (a switch with
everything behind it: transformer, source or load, or a fault branch) whose switch is open, or that is
not in service, is drawn in 50 % gray. If its switch is closed, the whole group is drawn in the text
colour. The buses, the line and the fault model are drawn in the text colour when at least one generator
or IBR switch is closed, and in gray otherwise. Gray always means de-energized.

**IBR and its DC source.** The converter symbol has AC towards the grid and DC on the far side, because
energy flows from the DC source to the grid. Behind it is the DC source: a **battery** (type such as Li-ion,
and capacity in MWh, where 0 means infinite), a **DC generator** (infinite capacity) or a **PV** array. Choose
it in the IBR properties under DC.

* **Click** an element to see its properties on the right, then change any value there. Grouped values,
  such as the transformer, its neutral or the pi section, are created in the XML when you first change one.
* Generators, IBRs, loads and the fault branches are switched in and out only by their switches. They have no
  *In use* setting. Leave a switch open with no trips to keep its element out for the whole run. A file with
  `use="false"` on one of them is converted when it is opened: the attribute is removed, the switch starts open
  and its trips are dropped. *In use* remains only for the AVR, PSS, governor and the transformer core
  hysteresis. The series capacitor, the surge arresters, the pi sections and the line frequency dependence are
  model choices (none / installed, and so on).
  A switch has the same checkbox, which acts on the element it connects. For S7 and S8 that is the fault
  resistor or arc branch.
* **Click on empty space** for the general settings: solver and start-up solver, **Duration (ms)**, time
  step, space step, fault type and location, the fault resistance, acquisition (sample rate, bits, format),
  and the Python interpreter and tfsim folder used by Solve.
* **Double-click a switch** to flip its initial state (closed or open).

### Measurement chain: CT, VT and IED at each line end

Each line end has a current transformer (CT) in the line, a voltage transformer (VT) from the line to
ground, and an IED fed by both. Click any of them to set its properties. Missing entries in the XML
mean ideal transformers. The first change writes `<Devices><CurrentTransformer side=..>` or
`<VoltageTransformer side=..>`.

| Block | Choices and parameters |
|---|---|
| **CT** | Model **linear** (ideal ratio) or **hysteresis** (Jiles-Atherton core). Ratio, winding and burden resistance, core area and path length, remanence, and the five Jiles-Atherton parameters. |
| **VT** | Model **ideal** or **cvt**. The CVT has a C1/C2 divider and a tuning reactor, and its saturable intermediate transformer can show ferroresonance. It also has an optional ferroresonance suppression circuit. |
| **IED** | Anti alias filter (4th order Butterworth: zero phase, causal or none, corner as a fraction of fs) and A/D converter: sample rate, bits, maximum A/D range for V and A (0 = automatic), headroom, clock jitter and offset, input noise, COMTRADE format. tfsim has one acquisition block, so the left and right IED share these values. |

Wires end on the connection points defined in the symbol XML files (`<Connections>`, or the group
position for one-connection symbols), so they meet the symbols exactly.

### Parts of a source chain

Each part of a generator, IBR or load chain is selected and configured on its own. Click it on the network:

| Part | XML | What you set |
|---|---|---|
| Switch | `<Switch>` | initial state, trips |
| Transformer | `<Transformer>` | kV, S, vector group (HV winding, LV winding, clock 0..11), uk, i0, Pcu, Pfe for the positive and zero sequence (0 = same as positive), neutral grounding, core hysteresis (`<Hysteresis use ...>`, Jiles-Atherton) |
| Generator | the generator, `<Machine>` | power flow data, impedances, machine model (classical, fourth, sixth, genrou) and its parameters |
| AVR, PSS, GOV | `<Exciter>`, `<PSS>`, `<Governor>` | in use, model and the parameters of that model (gencontrol.py). These are the small blocks above the generator. A dotted block is not in use. Changing the model shows its own parameters and removes the ones it does not have, because tfsim rejects unknown parameters. |
| IBR | the IBR, `<Control>`, `<Filter>` | mode (gfl, gfm, vsm), set points, converter control |
| DC source | `<DC>` | battery, DC generator or PV, capacity, state of charge, DC voltages |
| Load | the load | admittance, square wave (oscillating) or ZIP, and their parameters |

An IED has its own `<Acquisition side=...>` block when "Own settings" is on. Otherwise it uses the shared acquisition block in the General settings.

## Creating a scenario

A scenario is the initial state of every switch plus a list of **trips** (toggles). A trip is a switch name and
a time in ms. At that time the switch changes state: closed becomes open, and open becomes closed.

| Switch | Element | Switch | Element |
|---|---|---|---|
| S1 | IBR left (I1), XFMR1 | S4 | load right (L2), XFMR4 |
| S2 | generator left (G1), XFMR2 | S5 | generator right (G2), XFMR5 |
| S3 | load left (L1), XFMR3 | S6 | IBR right (I2), XFMR6 |
| S7 | fault resistor branch | S8 | fault arc branch |

These are the indices of Figure 1 in the main README. The rows are drawn as in Figure 1: IBR on top, generator on the line row, load
at the bottom. A file that names its switches differently is renumbered when it is opened (the initial states and
the trips follow, the simulation is the same); save it to keep the new names.

The pi equivalent of a feeder (PIn, drawn as a box between the switch and the transformer) has the index of its
switch. Click it to set its series R and X and its total shunt B for sequence 1 (equal to sequence 2) and
sequence 0. A dotted box is a pi equivalent that is not in use.

Steps:

1. Set the simulation length in the general settings, **Duration (ms)**. The timeline covers exactly this time,
   and no trip can be later than it.
2. Set the initial state of each switch. Double-click it on the network, or select it and choose
   *Initial state*. Fault switches normally start open.
3. Add the trips (next section) and press **Solve**.

## Entering trips, including several on one switch

One switch can trip as many times as you need. Every time in the list toggles it again. There are three
ways to enter trips, and they always stay in sync.

**1. Exact times in the switch properties.** Select the switch, on the network or by clicking its name in
the timeline. Type the times in **Toggle times (ms)**, separated by `;` or `,`:

```
20; 80; 120.5
```

With S7 initially open, this closes the fault at 20 ms, clears it at 80 ms and closes it again at 120.5 ms.
Use this for exact values.

**2. The whole list as text.** The box under the timeline holds every trip of the scenario:

```
S7 20; S7 80; S1 40; S8 100; S8 160
```

`S7 20 80` (one switch, several times) also works. Press Enter to apply.

**3. The timeline, with the mouse.**

* **Click** in a lane to add a trip. It snaps to 1 ms, or to 0.1 ms and 0.01 ms when you are zoomed in.
* **Drag** a trip to move it. The selected trip shows its exact time.
* **Right-click** a trip to delete it.
* A filled bar means closed, and a dotted outline means open. Fault switches are red and the others green.

### Long simulations: scrolling and zooming the timeline

* **+** and **−** under the timeline zoom in and out (half or double the visible time). **Fit** shows the whole
  simulation again.
* The **range scroller** under the lanes shows the whole simulation as a track. The visible window is a gray
  rectangle whose width is proportional to the visible time. Drag the rectangle to move through time, or
  click beside it to jump there. The network follows the start of the window. A two-finger scroll or the
  mouse wheel on the timeline also scrolls, and a pinch zooms around the pointer.
* The visible window, for example `120 - 145 ms`, is shown next to the zoom buttons.
* Small arrows ◀ ▶ at the edge of a lane mean that the switch has trips outside the visible window.
* Switch names stay in place while you scroll.

## Solving and results

**Solve** saves the file and runs tfsim in the background. Solve and Power flow stay disabled until it finishes.
The status bar shows the phase (power flow, initialisation, simulation with the simulated time, writing
COMTRADE) and the progress bar fills up. Before running, the app checks the scenario. If a trip is later than the
duration, it says which one and does not run.

When tfsim is done:

* The network shows the **power flow**: the terminal voltage and angle of each source (for example
  `1.0000 pu ∠ −10.00°`), P and Q into each bus, and both bus voltages. After an edit these values turn grey
  until the next run.
* Four plot tabs open: ***name* LEFT u**, ***name* LEFT i**, ***name* RIGHT u** and ***name* RIGHT i**. They show
  the three phase voltages (kV) and the three phase currents (kA) recorded by the IED at each line end.
  Solving again updates the same four tabs.
* The files go to `tfsim_out/<name>/` next to the network file.

If tfsim fails, the app shows the end of its output.

## Examples

`examples/` has copies of the tfsim scenarios. Open several at once with ⌘O, or list them on the command line:
`network.xml` (base network), `petersen.xml`, `series_compensated.xml`, `impedance_grounded.xml`,
`isolated_delta.xml`, `isolated_star.xml` and `generators_dynamic.xml`. Each one applies an A-G fault at
20 ms (`S7 20`).

**File > Examples** lists these networks and the demo configurations (`examples/demos/configs` of the tfSim
repository). An installed app carries all of them in its resources. Their folder is read only there, so the results
of an example go to `Documents/tfSim/tfsim_out/<name>`.

**App menu > About tfSim** shows the version of the app and of the tfsim package in use, the required Python
version and packages, the interpreter in use and the result of its check.

---

# Part 2. Building and developing

## Build

The natID SDK is needed ([github.com/idzafic/natID](https://github.com/idzafic/natID)). It is installed in
`~/natID.SDK` (headers in `Common/Include`, libraries in `bin/lib`). CMake 3.18 or newer is needed.

```bash
mkdir -p <build folder> && cd <build folder>
cmake -DCMAKE_BUILD_TYPE=Release <path to tfSim>/gui
make -j8
```

The build folder is kept outside `gui/`, so the source folder holds no build files. A RAM disk is a good place
for it. On macOS, if `cmake` is not on the PATH, `/Applications/CMake.app/Contents/bin/cmake` is used. An Xcode or
Visual Studio project is generated with `-G Xcode` or `-G "Visual Studio 17 2022"`.

The output folder is set by the natID CMake scripts. The application is `tfSimGUI.app` on macOS, `tfSimGUI.exe`
on Windows and `tfSimGUI` on Linux.

## Run

```bash
<output folder>/tfSimGUI.app/Contents/MacOS/tfSimGUI \
  -devResPath=<path to tfSim>/gui \
  examples/network.xml examples/petersen.xml
```

* On macOS the app carries an rpath to `~/natID.SDK/bin/lib`, so the natID libraries are found without
  `DYLD_LIBRARY_PATH`. On Linux `LD_LIBRARY_PATH` is set. On Windows `bin\lib` is put on the `PATH`.
* From Finder, or with `open -n <output folder>/tfSimGUI.app --args -devResPath=<path to tfSim>/gui`, the app
  starts as a normal macOS app. With Makefiles or Ninja the build writes an Info.plist with the Xcode placeholders
  of `res/appIcon/AppIcon.plist` filled in, so the bundle can be opened this way.
* `-devResPath` points to this folder, where `res/` (images, symbols and translations) is read.
* Every `.xml` on the command line is opened in its own tab.

### Python

Solve needs Python 3.10 or newer with **numpy**, **scipy** and **matplotlib** (the versions of `requires-python`
and `dependencies` in `pyproject.toml`, read at build time). The app uses the first of these that exists:
`/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13`, the 3.12 framework,
`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, and on Windows `python`.
At startup it checks that interpreter. If it is missing or too old, or lacks a package, the app looks for a
suitable one (python.org 3.10 and newer, Homebrew, `/usr/bin`, `~/.venv`, conda; on Windows the `py` launcher and
`%LOCALAPPDATA%\Programs\Python`) and uses it. If there is none, it shows what to install.

An installed app runs the tfsim package that it carries in its resources (`<res>/python/tfsim`). A development
build runs tfsim from the source folder `../src` (set at build time). You can change both in the general settings
(click empty space on the network). The app remembers them.

The installable packages (macOS arm64 and x64, Linux arm64 and x64) are made by `packaging/build_packages.sh`,
see `packaging/README.md`.

The command that Solve runs is:

```bash
PYTHONPATH=<tfsim src> <python> -m tfsim.cli run <network.xml> --out-dir <folder>/tfsim_out/<name> --tag <name> --progress
```

With `--progress`, tfsim prints lines like `TFSIM_PROGRESS 0.4132 sim 24.2/60.0` (fraction, phase
`pf`/`init`/`sim`/`write`/`done`, simulated time / duration). The app reads them through a pipe to drive the
progress bar, and leaves them out of the console output it shows when a run fails. The `--progress` flag needs
tfSim 0.2.0 or newer.

The results go to `tfsim_out/<name>/` next to the network file:
`<name>_<fs>Hz_<bits>bit_LEFT.cfg/.dat`, the matching RIGHT files, and `<name>_powerflow.json`, plus the
provenance, scenario and truth files that tfsim writes. If Python fails, the app shows the end of its output.

## Source layout

```
gui/
  CMakeLists.txt, tfsimGUI.cmake   build (natGUI + natPlot)
  res/
    main.xml, DevRes.xml           images and symbols used by the app
    symbols/                       own XML symbols (switches, IBR, DC sources, arrester, series capacitor, fault,
                                   arc, IED, windings); symbols/toolbar: New, Open, Save, Solve, Power flow
    templates/new_network.xml      default network of "New simulation" (embedded at build time)
    tr/main_EN.xml, main_BA.xml    English and Bosnian strings (generated by tools/make_translations.py)
  src/
    MainWindow.h                   tabs, New / Open / Save / Save as, Solve, Power flow, plot tabs
    model/XmlDoc.*                 XML editing that keeps the text (comments and formatting) as it is
    model/NetworkModel.*           elements of the network, switches, initial states and toggle list
    model/Fields.h                 property tables: which XML attribute each property edits
    property/                      property editors (element, switch, general settings)
    view/NetworkCanvas.h           network drawing, selection, power flow labels
    view/TimelineView.h            switching timeline and text list
    view/SymbolPins.h              connection points of the symbols, read from the symbol XML files
    view/RangeScroller.h           reusable scroller for a window in a range (horizontal or vertical)
    view/ConfigView.h              one network tab: canvas, timeline and properties
    solve/PyRunner.h               runs tfsim in a worker thread
    solve/PowerFlow.h              reads <tag>_powerflow.json
    plot/Comtrade.*                COMTRADE reader (ASCII, BINARY, BINARY32, FLOAT32)
    plot/TerminalPlotView.h        voltage or current plot of one line end (one tab each)
  tools/make_translations.py       regenerates res/tr from the ids in the code
```

### Adding a property

Properties come from the tables in `src/model/Fields.h`. Each row names a label id, an optional child element
path, an XML attribute, a type and a default, for example:

```cpp
F_R("V_pu", "", "V_pu", 1),                  // real number, attribute of the element itself
F_C("type", "Transformer/Neutral", "type", "solid|isolated|impedance|petersen"),
```

If a child element is missing, the app creates it the first time you change one of its values. Add the
label to the dictionary in `tools/make_translations.py`, then run it to update `res/tr`.

### Notes

* The natGUI symbol loader on macOS does not support the `<Segments>` primitive. The symbols in `res/symbols`
  use only Line, Lines, Rect, Polyline and Polygon.
* The app only edits values. To add or remove elements, edit the XML in a text editor, then reopen it.
