# Demonstration cases

Ten networks show the main models of tfSim. Each network file holds the fault, the switch states, the trips and
the simulation settings, so it is run on its own:

```bash
tfsim run configs/arc_primary.xml --out-dir out --tag arc_primary
```

The same files are opened in the desktop application.

## Files

| Path | Content |
|---|---|
| `make_configs.py` | Writes `configs/*.xml` from the network files bundled with tfSim. The changes of every case are listed there |
| `configs/<name>.xml` | Network file of each case |
| `run_demos.py` | Runs the cases and writes the output files and a figure |
| `output/<name>/` | Output of each case |

Each output folder holds:

| File | Content |
|---|---|
| `<name>_14000Hz_24bit_LEFT.cfg/.dat`, `..._RIGHT.cfg/.dat` | COMTRADE records (BINARY32, 14 kHz, 24 bit) of both line terminals. They are not kept in the repository: run `python run_demos.py` to write them |
| `<name>_labels.json` | fault type, location, resistance, events, solver |
| `<name>_powerflow.json` | prefault power flow |
| `<name>_14000Hz_24bit_provenance.json`, `..._scenario.json` | all settings of the run |
| `<name>.png` | four plots read from the COMTRADE files: voltages and currents at the left and right terminals |

The waveform file `_truth.npz` is not kept, to save space. It is written with `python run_demos.py --keep-truth`.

## Cases

| Name | Base file | Scenario | What is shown | Run time (s) |
|---|---|---|---|---|
| `ct_cvt` | tfsim_network.xml | A-G at 10 km, 0.5 Ω, S4 20 and 100 ms | Saturation of a CT with −0.7 pu remanence and the transient of a CVT at the left terminal | 13 |
| `inrush` | tfsim_network.xml | load L1 switched in by S3 at 20 ms, no fault | Inrush of the 63 MVA load transformer with a Jiles-Atherton core and residual flux. The line terminals see harmonic resonance between the inrush current and the line capacitance | 311 |
| `series_comp` | tfsim_network.xml | A-G at 102 km, 1 Ω, S4 20 and 100 ms | 40 % series capacitor at mid line with MOV and bypass gap, fault 2 km behind the capacitor | 17 |
| `hif_petersen` | petersen.xml | A-G at 100 km, 1000 Ω, S4 20 ms | High impedance fault in a network with Petersen coils. The fault current is very small | 7 |
| `arc_primary` | tfsim_network.xml | A-G at 38 km, S5 20 and 120 ms | Primary arc (Kizilcay model) with arc elongation in a solidly grounded network | 29 |
| `arc_intermittent` | isolated_star.xml | A-G at 100 km, S5 20 ms | Intermittent arc in an isolated network: extinction at a current zero and re-ignition by the recovery voltage | 48 |
| `ibr_gfm` | generators_dynamic.xml | ABC-G at 50 km, 1 Ω, S4 20 and 100 ms | Grid-forming IBR (150 MVA) alone at the left terminal. The fault current is limited by the converter | 8 |
| `ibr_gfl` | generators_dynamic.xml | A-G at 50 km, 1 Ω, S4 20 and 100 ms | Grid-following IBR (150 MVA) alone at the left terminal | 8 |
| `harmonics` | tfsim_network.xml | A-G at 100 km, 5 Ω, S4 100 ms | Harmonics and interharmonics before the fault: rectifier load, harmonic source, square wave load and a transformer core with hysteresis. The network is settled for 300 ms before t = 0 | 410 |
| `reclosing` | tfsim_network.xml | BC-G at 120 km, 2 Ω, S4 20, 80, 300 and 360 ms, S7 380 ms | Several trips: fault, clearing, unsuccessful reclosing, final clearing and trip of generator G2 | 14 |

Run times were measured on an Apple M series laptop with Radau IIA 5.

## Running

```bash
pip install https://github.com/idzafic/tfSim/raw/main/wheels/tfsim-0.2.0-py3-none-any.whl
python make_configs.py                    # only needed after changes in make_configs.py
python run_demos.py                       # all cases into output/
python run_demos.py ibr_gfm ibr_gfl       # some cases
python run_demos.py --out /tmp/demo_out   # another output folder
```

## Example output

![Reclosing with several trips](output/reclosing/reclosing.png)

![Grid-forming IBR](output/ibr_gfm/ibr_gfm.png)
