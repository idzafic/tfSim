# FLOC: fault records for testing fault locators

This folder holds the configurations and scripts of a data set of 1183 two terminal fault records. It is made for testing fault location methods in
grids with synchronous generators (SG), inverter based resources (IBR) and nonlinear loads. All records were
simulated with tfSim and written by its IED model as COMTRADE files. The records themselves are kept in a separate
repository, so tfSim stays small:

**COMTRADE records: [github.com/idzafic/tfSim-COMTRADE](https://github.com/idzafic/tfSim-COMTRADE)**

```bash
git clone https://github.com/idzafic/tfSim-COMTRADE.git
```

This folder holds the network configurations and the generating scripts. Every record is reproduced from them.
No fault location code is included.

Two kinds of lines are covered. Transmission lines of 220 kV have a length of 200 km (50 to 300 km in the set
`line`). A distribution line of 20 kV has a length of 20 km (set `dn`).

## Contents

| Path | Content |
|---|---|
| `xml/<config>.xml` | tfSim network file of each configuration (39 files) |
| `scenarios.py` | Network configurations and the tfSim calls (build XML, simulate, write COMTRADE) |
| `generate.py` | Generator of a whole set: `python generate.py main` (or `rf`, `tinc`, `ren`, `ct`, `sc`, `line`, `hif`, `dn`) |
| `cases/<set>/<config>/<record>.py` | One stand alone script per record (1183 scripts) |
| `manifest.csv` | One line per record: set, configuration, fault type, location, resistance, inception, script, files |
| `make_case_scripts.py` | Writes the per record scripts from the label files (needs the records of tfSim-COMTRADE in `comtrade/`) |

## Configurations

| Name | Sources |
|---|---|
| SG-SG | synchronous generators at both ends |
| SG | synchronous generator and a passive load |
| SG-IBR | synchronous generator, grid-following IBR and load |
| IBR | grid-forming IBR and load |
| IBR-IBR | grid-forming and grid-following IBRs |
| MIX | synchronous generators and IBRs at both ends |
| NL | SG-IBR with a six pulse rectifier load and a source of harmonics and interharmonics at 175 and 315 Hz |

The full parameters are given in `scenarios.py` and in the files in `xml/`.

## Sets

| Set | Records | Description |
|---|---|---|
| `main` | 560 | 7 configurations x faults A-G, BC, BC-G, ABC x locations 10, 55, 100, 145, 190 km x inception 40, 42.5, 45, 47.5 ms, Rf = 2 Ω |
| `rf` | 48 | SG-SG, IBR-IBR, SG-IBR x A-G, BC x 55, 145 km x Rf = 0.5, 10, 50, 100 Ω, inception 42.5 ms |
| `tinc` | 168 | SG-SG, SG-IBR, IBR-IBR, NL x A-G at 55 km and BC-G at 145 km x inception 20 to 40 ms every 1 ms, Rf = 10 Ω |
| `ren` | 96 | IBR variants at the right terminal: GFM-GFL, GFM-GFM, NO-FRT (k_frt 0), FRT-4 (k_frt 4), DSC (dual sequence control), WEAK (15 MVA), CABLE (40 km export cable), IH (interharmonics 90, 175, 230 Hz) x A-G, BC, BC-G, ABC x 30, 100, 170 km |
| `ct` | 24 | CT-SAT: SG-SG with saturating CTs (1200/5 A, core 6 cm², 60 % remanence) x A-G, BC-G, ABC x 10, 190 km x inception 40 to 47.5 ms |
| `sc` | 32 | SC-0, SC-50: SG-IBR with 40 % series compensation and MOV at the left end and at mid line x 4 fault types x 20, 60, 140, 180 km |
| `line` | 144 | LN-<T1,T2,T3>-<50,100,200,300>: SG-IBR on frequency dependent geometry lines (three tower types) x 4 fault types x 10, 50, 90 % of the length |
| `hif` | 36 | HIF: SG-IBR tree contact, 400 Ω conducting above 40 kV, out below 2 A. ARC: SG-IBR with a Kizilcay arc. PET: SG-SG with Petersen coils (5 % overcompensation) at both generator transformers |
| `dn` | 75 | DN-ISO, DN-PET, DN-RES: 20 kV untransposed 20 km pole line (ACSR 95/15, phase matrices). Substation grounding isolated, Petersen coil (50 A capacitive current) or 40 Ω. Grid-forming battery of 4 MW and a load of 6 MW at the right end. 4 fault types x 2, 6, 10, 14, 18 km. DN-*-HIF: 500 Ω HIF igniting above 6 kV, A-G at the same locations |

## Record format

* COMTRADE 2013, BINARY, 16 bit signed integers. One cfg and dat pair per terminal (`LEFT`, `RIGHT`).
* Six channels per terminal: phase voltages VA, VB, VC and phase currents IA, IB, IC into the line.
* Sampling rates of 4, 10 and 20 kHz (`_4000Hz_`, `_10000Hz_`, `_20000Hz_`).
* A causal anti-alias filter is applied before sampling. The full scale is 1.2 times the largest absolute value of
  the three voltages (or currents) of the record. White noise of 3 LSB is added.
* The noise seed is `zlib.crc32(record name) % 1000`, so every rerun gives identical files.
* The record length is the inception time plus 25 ms. The true fault data is given in the label file.

The file name holds the configuration, fault type, location, inception time, fault resistance, sampling rate and
terminal, for example `SG-IBR_BC-G_145km_42.5ms_2ohm_10000Hz_16bit_LEFT.cfg`.

## Reading a record

```python
from tfsim.comtrade_io import read_comtrade

rec = read_comtrade("tfSim-COMTRADE/comtrade/main/SG-SG/SG-SG_A-G_100km_40ms_2ohm_10000Hz_16bit_LEFT.cfg")
t_ms = rec["time_ms"]
for ch, y in zip(rec["channels"], rec["data"]):
    print(ch["name"], ch["unit"], y.max())
```

## Reproduction

```bash
pip install https://github.com/idzafic/tfSim/raw/main/wheels/tfsim-0.2.0-py3-none-any.whl
python cases/main/IBR-IBR/IBR-IBR_A-G_100km_40ms_2ohm.py out_folder
python generate.py tinc        # a whole set, into ./comtrade or into $FLOC_DATA
```

`NPROC` sets the number of parallel processes of `generate.py` (default 3). Records that exist are skipped.

The records were made with tfSim 0.2.0.dev0. In that version the terminal current of a bus with a harmonic
source was recorded without the current of that source. `scenarios.py` corrects this. The correction is skipped
automatically for tfSim 0.2.0 and newer, which contains the fix. With tfSim 0.2.0 the scripts reproduce the
published files bit for bit. This was checked for records of the sets `main` (SG-SG and NL).
