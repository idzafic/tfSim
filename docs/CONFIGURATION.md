# Configuration of tfSim

One XML file (format version 2) describes the network and a default scenario. The same file is used by the
command line tool, by the Python API and by the desktop application. The bundled file
`src/tfsim/data/tfsim_network.xml` explains every element in its comments. It is found with
`python -c "import tfsim; print(tfsim.default_config())"`.

Contents:

* [General rules](#general-rules)
* [Structure of the file](#structure-of-the-file)
* General settings: [System](#system), [Simulation](#simulation), [Scenario](#scenario), [Acquisition (IED)](#acquisition-ied)
* Elements: [Line](#line), [Generator](#generator), [Machine and controls](#machine-and-controls), [IBR](#ibr),
  [Load](#load), [Transformer](#transformer), [Pi section](#pi-section), [Switch](#switch), [Fault](#fault),
  [Devices](#devices)
* [Short networks (distribution)](#short-networks-distribution)
* [Bundled files](#bundled-files)

## General rules

* Every element has an `id` (G1, I1, L1, S1 ...) and `side="left"` or `side="right"`.
* `use="false"` removes an element from the network.
* All voltages are line to line rms values in kV.
* Impedances in Ω are given at the voltage level of the element (`kV_ll` of the element).
* Sequence data: index 1 is the positive sequence, 2 the negative sequence and 0 the zero sequence.
* A passive three phase element (transformer, pi section, load) has Z2 = Z1.
* Unknown attributes of devices and controllers are rejected with an error, so typing errors are found at once.
* Values of the file are defaults. The fault, the switches, the trips and the solver settings are overridden on the
  command line or in Python.

## Structure of the file

```xml
<TFSim version="2">
  <System frequency_hz="50" base_MVA="100" />
  <Simulation duration_ms="200" dt_us="2.5" dx_km="0.5" solver="radau5" ... />
  <Line id="LINE" kV_ll="220" length_km="200" model="sequence"> ... </Line>
  <Generator id="G1" side="left" ...> ... </Generator>
  <Generator id="G2" side="right" ...> ... </Generator>
  <IBR id="I1" side="left" ...> ... </IBR>
  <IBR id="I2" side="right" ...> ... </IBR>
  <Load id="L1" side="left" ...> ... </Load>
  <Load id="L2" side="right" ...> ... </Load>
  <Fault type="A-G" location_km="38"> <Resistor id="S4" .../> <Arc id="S5" .../> </Fault>
  <Scenario> <Switches S1="closed" ... /> <Trips>S4 20</Trips> </Scenario>
  <Devices> ... </Devices>
  <Acquisition sample_rate_hz="14000" bits_per_sample="24" ... />
</TFSim>
```

Each generator, IBR and load forms a chain from the element to the bus of its terminal:

```
element  ->  Transformer  ->  Pi section (optional)  ->  Switch  ->  bus (left or right)
```

## System

| Attribute | Meaning | Default |
|---|---|---|
| `frequency_hz` | system frequency | 50 |
| `base_MVA` | power base of the per unit values | 100 |

## Simulation

| Attribute | Meaning | Default |
|---|---|---|
| `duration_ms` | simulated time | 200 |
| `dt_us` | time step in µs | 2.5 |
| `dx_km` | grid step of the line in km | 0.5 |
| `solver` | integration method (see below) | radau5 |
| `startup_solver` | L-stable method for the steps after a switching event | radau5 |
| `startup_steps` | number of such steps (used when `solver` is not L-stable) | 6 |
| `control_Ts_us` | sampling time of the IBR controllers | 100 |
| `settle_ms` | settling time before t = 0 when a nonlinear network is started from the power flow | 0 |

Solvers:

| Name | Method | Order | A-stable | L-stable |
|---|---|---|---|---|
| `gl2`, `gl4`, `gl6` | Gauss-Legendre | 2, 4, 6 | yes | no |
| `radau3`, `radau5` | Radau IIA | 3, 5 | yes | yes |
| `liiia2`, `liiia4`, `liiia6` | Lobatto IIIA | 2, 4, 6 | yes | no |
| `liiib2`, `liiib4`, `liiib6` | Lobatto IIIB | 2, 4, 6 | yes | no |
| `liiic2`, `liiic4`, `liiic6` | Lobatto IIIC | 2, 4, 6 | yes | yes |

Radau IIA 5 is the default. It is A-stable and L-stable, so the numerical ringing after a switching event is
damped. Gauss-Legendre methods conserve the energy of a lossless line. They ring after a switching event unless
L-stable start-up steps are used. A step of 2.5 to 10 µs and a grid of 0.5 km are suitable for most fault studies.
For short distribution lines a smaller grid step (for example 0.1 km) is used.

The initial state is chosen automatically. A linear network is started from the power flow, rotated to the start
time, so the record starts in the steady state. A network with transformer hysteresis, square wave loads, rectifier
or harmonic loads is started from the power flow as an initial value and settled for `settle_ms`.

## Scenario

```xml
<Scenario>
  <Switches S1="closed" S2="closed" S3="closed" S4="open" S5="open" S6="closed" S7="closed" S8="closed" />
  <Trips>S4 20; S4 120</Trips>
</Scenario>
```

* `<Switches>` holds the initial state of every switch: `closed` or `open`.
* `<Trips>` is a toggle list. Each entry is a switch and a time in ms. At that time the switch changes its state.
  One switch may toggle many times: `S4 20; S4 80; S4 300`.
* Set point steps of generators are given in the same list: `G1.Vref+0.05 500; G1.Pref-0.1 800`.
* Separators `;` and `,` are accepted. `S4 20 80` (one switch, several times) is also accepted.

| Switch | Element | Switch | Element |
|---|---|---|---|
| S1 | IBR I1 (left) | S5 | fault arc branch |
| S2 | generator G1 (left) | S6 | load L2 (right) |
| S3 | load L1 (left) | S7 | generator G2 (right) |
| S4 | fault resistor branch | S8 | IBR I2 (right) |

## Acquisition (IED)

The IED model at each terminal has an anti-alias filter, an A/D converter and a COMTRADE writer.

| Attribute | Meaning | Default |
|---|---|---|
| `sample_rate_hz` | sampling rate, 2000 to 51000 Hz | 14000 |
| `bits_per_sample` | 16 or 24 bit | 24 |
| `aa_cutoff_ratio` | corner of the 4th order Butterworth filter as a fraction of the sampling rate (below 0.5) | 0.25 |
| `aa_mode` | `causal` (real filter with group delay), `zerophase` (no delay) or `none` | causal |
| `format` | `ascii`, `binary` (16 bit), `binary32`, `float32`, or `auto` (ascii for 16 bit, binary32 for 24 bit) | auto |
| `timing_jitter_rms_ns` | random sampling time error, 0 is ideal | 0 |
| `clock_offset_ppm` | constant clock frequency error, 0 is ideal | 0 |
| `input_noise_lsb_rms` | Gaussian noise before quantization in LSB | 0 |
| `voltage_fullscale_peak_V`, `current_fullscale_peak_A` | converter range, 0 is automatic | 0 |
| `fullscale_headroom` | automatic range is this factor times the largest peak | 1.2 |

`<Acquisition side="left" .../>` gives one terminal its own IED. Attributes that it does not set are taken from
the shared block.

## Line

```xml
<Line id="LINE" kV_ll="220" length_km="200" model="sequence" transposed="true" rho_earth="100">
  <Sequence1 R="0.035" L="0.00092" G="1.0e-7" C="12.5e-9" />
  <Sequence0 R="0.280" L="0.00310" G="1.0e-7" C="8.2e-9" />
</Line>
```

| Attribute | Meaning |
|---|---|
| `kV_ll` | line voltage, the voltage of both buses |
| `length_km` | length of the line |
| `model` | `sequence`, `phase` or `geometry` |
| `transposed` | `true` averages the phases (geometry model) |
| `rho_earth` | earth resistivity in Ω m (geometry model) |

**model="sequence".** `<Sequence1>` and `<Sequence0>` hold the per km values: `R` (Ω/km), `L` (H/km), `G`
(S/km), `C` (F/km). `X` and `B` are accepted instead of `L` and `C`.

**model="phase".** `<PhaseMatrices>` holds the full 3 x 3 per km matrices `R`, `L`, `G` and `C`, row by row. They
must be symmetric. This model is used for untransposed lines, for example distribution lines.

```xml
<PhaseMatrices>
  <R>0.31 0.05 0.05  0.05 0.31 0.05  0.05 0.05 0.31</R>
  <L>...</L> <G>...</G> <C>...</C>
</PhaseMatrices>
```

**model="geometry".** Conductors and shield wires are placed on the tower:

| Element | Attributes |
|---|---|
| `<Conductor phase="A">` | `x`, `y` (m, average height above ground), `r_out_mm`, `r_in_mm`, `R_dc_ohm_per_km`, `n_bundle`, `d_bundle_m` |
| `<ShieldWire>` | `x`, `y`, `r_out_mm`, `R_dc_ohm_per_km` |
| `<FrequencyDependence>` | `use`, `f_min_hz`, `f_max_hz`, `n_poles`: skin effect and frequency dependent earth return, fitted in the band and exact at the power frequency |

Shield wires are removed by Kron reduction. Bundles are replaced by their geometric mean radius.

## Generator

```xml
<Generator id="G1" side="left" use="true" kV_ll="6" S_MVA="200" bus_type="SLACK" V_pu="1.0" angle_deg="0">
  <Impedance R1="0.0036" X1="0.054" R2="0.0036" X2="0.054" R0="0.0018" X0="0.018" />
  <Neutral grounded="true" Rn="0" Xn="0" />
  <Transformer ... />
  <Pi use="false" ... />
  <Switch id="S2" />
</Generator>
```

| Attribute | Meaning |
|---|---|
| `kV_ll` | stator voltage |
| `S_MVA` | rating |
| `bus_type` | `SLACK` (voltage `V_pu` and angle `angle_deg` at the stator terminal) or `PV` (`V_pu` and `P_MW`) |
| `V_pu`, `angle_deg`, `P_MW` | power flow set points. Negative `P_MW` absorbs power (equivalent of a receiving grid) |

Several generators may be SLACK, each with its own voltage and angle.

| Child | Attributes |
|---|---|
| `<Impedance>` | `R1 X1 R2 X2 R0 X0` in Ω at `kV_ll`. The classical model needs X2 = X1 |
| `<Neutral>` | `grounded`, `Rn`, `Xn`: star point of the machine |

## Machine and controls

Without `<Machine>` and controls the generator is a constant EMF behind its impedance. With them it becomes a
dynamic machine. See `src/tfsim/data/scenarios/generators_dynamic.xml`.

**`<Machine model="genrou|sixth|fourth|classical">`**, per unit on `S_MVA`:

| Parameter | Meaning | Default |
|---|---|---|
| `H`, `D` | inertia constant (s), damping | 4.0, 0 |
| `Xd`, `Xq` | synchronous reactances | 1.8, 1.7 |
| `Xdp`, `Xqp` | transient reactances | 0.4, 0.6 |
| `Xl` | leakage reactance | 0.15 |
| `Tdo_p`, `Tqo_p` | transient open circuit time constants (s) | 8.0, 0.4 |
| `Tdo_pp`, `Tqo_pp` | subtransient open circuit time constants (s) | 0.03, 0.05 |
| `S10`, `S12` | saturation at 1.0 and 1.2 pu | 0, 0 |

`genrou` is the PSS/E round rotor model with quadratic saturation. `sixth` is the subtransient model in the
power form of the swing equation. `fourth` is the two axis transient model. `classical` is a constant EMF with the
swing equation. X''d = X''q is the `X1` of `<Impedance>`.

**`<Exciter use="true" type="...">`** (IEEE Std 421.5 parameter names):

| Type | Main parameters (defaults) |
|---|---|
| SEXS | `TA_TB` 0.1, `TB` 10, `K` 100, `TE` 0.1, `Emin` 0, `Emax` 4, `TR` 0 |
| IEEET1, DC1A | `TR` 0.02, `KA` 200, `TA` 0.02, `VRmax` 6, `VRmin` -6, `KE` 1, `TE` 0.5, `KF` 0.05, `TF` 1, `E1` 3, `SE1` 0.3, `E2` 2.25, `SE2` 0.1, `sat` quadratic |
| AC1A | `KA` 400, `TA` 0.02, `VAmax` 14.5, `VAmin` -14.5, `TE` 0.8, `KF` 0.03, `TF` 1, `KC` 0.2, `KD` 0.38, `KE` 1, `E1` 4.18, `SE1` 0.1, `E2` 3.14, `SE2` 0.03, `VRmax` 6.03, `VRmin` -5.43 |
| ST1A | `TR` 0.02, `TC` 1, `TB` 10, `KA` 200, `TA` 0.02, `VAmax` 7, `VAmin` -6.4, `VImax` 0.5, `VImin` -0.5, `VRmax` 7, `VRmin` -6.4, `KC` 0.08, `KF` 0, `TF` 1 |

`sat="quadratic"` is the PSS/E form (default). `sat="exp"` is the exponential form.

**`<PSS use="true" type="...">`**:

| Type | Main parameters (defaults) |
|---|---|
| PSS1A | `Ks` 20, `Tw` 10, `T1` 0.15, `T2` 0.03, `T3` 0, `T4` 0, `Vsmax` 0.1, `Vsmin` -0.1 |
| PSS2B | `Tw1` to `Tw4`, `T6` to `T11`, `Ks1` 20, `Ks2`, `Ks3` 1, `M` 5, `N` 1, `T1` to `T4`, `Vsmax` 0.1, `Vsmin` -0.1 |

**`<Governor use="true" type="...">`**:

| Type | Main parameters (defaults) |
|---|---|
| TGOV1 | `R` 0.05, `T1` 0.5, `Vmax` 1, `Vmin` 0, `T2` 3, `T3` 10, `Dt` 0 |
| IEEEG1 | `K` 20, `T3` 0.075, `Uo` 0.1, `Uc` -0.2, `Pmax` 1, `Pmin` 0, `T4` 0.3, `K1` 0.3, `T5` 7, `K3` 0.4, `T6` 0.6, `K5` 0.3 |
| HYGOV | `R` 0.05, `r` 0.3, `Tr` 5, `Tf` 0.05, `Tg` 0.5, `VELM` 0.2, `Gmax` 1, `Gmin` 0, `TW` 1.25, `At` 1.2, `Dturb` 0.2, `qNL` 0.08 |
| GAST | `R` 0.05, `T1` 0.4, `T2` 0.1, `T3` 3, `AT` 1, `KT` 2, `VMAX` 1, `VMIN` 0, `Dturb` 0 |

All parameters of each type are listed in `src/tfsim/gencontrol.py` (dictionaries `DEF`).

## IBR

```xml
<IBR id="I1" side="left" use="true" kV_ll="0.69" S_MVA="50" mode="gfl" P_MW="20" Q_MVar="0" V_pu="1.0">
  <DC source="battery" V_nom_V="1200" V_min_V="1100" V_max_V="1350" capacity_MWh="10" soc_pct="80" />
  <Filter R1="0.000048" X1="0.00143" />
  <Control Imax_pu="1.2" k_frt="2" />
  <Transformer kV_hv="220" kV_lv="0.69" S_MVA="50" connection="YNd11" uk_pct="8" />
  <Switch id="S1" />
</IBR>
```

| Attribute | Meaning |
|---|---|
| `kV_ll` | converter AC voltage |
| `S_MVA` | converter rating |
| `mode` | `gfl` (grid-following), `gfm` (grid-forming) or a registered plugin mode such as `vsm` |
| `P_MW`, `Q_MVar` | set point at the line bus. A grid-following IBR is a PQ source in the power flow |
| `V_pu` | voltage set point of a grid-forming IBR (PV source in the power flow) |

**`<Filter R1 X1>`**: converter filter in Ω at `kV_ll` (about 0.15 pu).

**`<DC>`**: DC side of the converter.

| Attribute | Meaning |
|---|---|
| `source` | `battery`, `dc_generator` (infinite capacity) or `pv` |
| `V_nom_V`, `V_min_V`, `V_max_V` | DC voltage of the converter and its range |
| `capacity_MWh` | battery capacity, 0 is infinite |
| `soc_pct`, `soc_min_pct` | initial state of charge (default 100) and the lower limit (default 0). Discharging stops at `soc_min_pct`, charging stops at 100 % |
| `chemistry` | free text, for example Li-ion |

**`<Control>`**: converter control. Missing values take these defaults:

| Parameter | Meaning | Default |
|---|---|---|
| `Imax_pu` | current limit | 1.2 |
| `alpha` | current loop bandwidth (rad/s) | 1000 |
| `ff` | voltage feedforward gain | 1 |
| `pll_hz` | PLL bandwidth (grid-following) | 20 |
| `tau_v_ms` | voltage measurement filter | 5 |
| `k_frt`, `v_db` | reactive current gain and dead band of the fault ride through (grid-following) | 2, 0.9 |
| `mp_pu`, `nq_pu` | frequency and voltage droops (grid-forming) | 0.01, 0.05 |
| `tau_pq_ms` | power measurement filter (grid-forming) | 20 |
| `Rv_pu` | virtual resistance of the current limiter (grid-forming) | 1 |
| `tau_meas_ms` | measurement filter of voltage and current | 0 |
| `neg_seq` | dual sequence control with negative sequence current control | false |
| `i_neg_ref_pu` | negative sequence current reference | 0 |
| `Vdc`, `S_MVA` | DC voltage and rating used by the control | from `<DC>` and the IBR |

## Load

```xml
<Load id="L1" side="left" use="true" kV_ll="20" P_MW="40" Q_MVar="10" model="admittance">
  <Transformer kV_hv="220" kV_lv="20" S_MVA="63" connection="Dyn11" uk_pct="11" />
  <Switch id="S3" />
</Load>
```

| Attribute | Meaning |
|---|---|
| `kV_ll`, `P_MW`, `Q_MVar` | load at 1 pu voltage |
| `model` | `admittance` (constant), `zip` or `square` |
| `aZ`, `aI`, `aP` | shares of constant impedance, current and power (model `zip`) |
| `period_s`, `dy_pu`, `t_start_ms` | square wave load (model `square`): admittance y0 for T/2 and y0 + dy for T/2, with period T (default 10 s) |
| `grounded` | star point of the load grounded |

Rectifier and harmonic loads are placed in `<Devices>` (see below).

## Transformer

Every generator, IBR and load may have a transformer. It connects `kV_ll` of the element to `kV_ll` of the line.

| Attribute | Meaning | Default |
|---|---|---|
| `kV_hv`, `kV_lv`, `S_MVA` | rated voltages and power | |
| `connection` | IEC vector group with the clock number: `YNd5`, `Dyn11`, `YNyn0`, `Yd1` ... | YNyn0 |
| `uk_pct`, `uk0_pct` | short circuit voltage, positive and zero sequence | uk0 = uk |
| `Pcu_kW`, `Pcu0_kW` | copper loss at rated current (`Pcu_pct` is the older form) | Pcu0 = Pcu |
| `i0_pct`, `i0_0_pct` | no load current | i0_0 = i0 |
| `Pfe_kW`, `Pfe0_kW` | core loss, a resistance in parallel with the magnetizing inductance | 0 |

The leakage is split into equal halves on both sides of the magnetizing branch. A delta winding carries the zero
sequence current of the other side.

**`<Neutral side="hv|lv" type="...">`** grounds a star winding:

| Type | Meaning |
|---|---|
| `solid` | solidly grounded |
| `isolated` | not grounded (YN becomes Y) |
| `impedance` | grounded through `Rn` (Ω) and `Xn` (Ω) or `Ln` (H) |
| `petersen` | arc suppression coil, tuned automatically to the zero sequence capacitance of the connected network. `detuning_pct` (default 10, positive is overcompensation), quality factor `Q` (default 50), `share` of the capacitive current compensated by this coil (0.5 with two equal coils) |

**`<Hysteresis use="true">`** replaces the linear magnetizing inductance by a Jiles-Atherton core per phase:
`Ms_Apm` (1.6e6), `a_Apm` (60), `k_Apm` (40), `c` (0.2), `alpha` (1e-4), `B_rated_T` (1.5), `residual_B_T`
("0 0 0", residual flux per phase for inrush studies), `bin_ratio`, `update_us`, `min_L_ratio`, `Lair_over_Lm`.

## Pi section

`<Pi use="true" R1 X1 B1_uS R0 X0 B0_uS />` is a short line or cable between the transformer and the switch.
Values in Ω and µS. B1 and B0 must be positive when the section is in use.

## Switch

`<Switch id="S2" />` names the switch of the chain. Its initial state is given in `<Scenario><Switches>`. A
switch is closed with a resistance of 10 mΩ and open with 1 nS.

## Fault

```xml
<Fault type="A-G" location_km="38">
  <Resistor id="S4" use="true" R_ohm="4" interrupt="current_zero">
    <Hysteresis ignite_kV="0" extinguish_A="0" reignite_kV="0" recovery_kV_per_ms="0" />
  </Resistor>
  <Arc id="S5" use="false" model="kizilcay" g0_S="20" g_min_S="1e-4" Ra_ohm="0" tau_s="1e-4" ...>
    <Hysteresis ignite_kV="0" extinguish_A="0" reignite_kV="20" recovery_kV_per_ms="5" />
  </Arc>
</Fault>
```

| Attribute | Meaning |
|---|---|
| `type` | A-G, B-G, C-G, AB, BC, CA, AB-G, BC-G, CA-G, ABC, ABC-G |
| `location_km` | distance from the left terminal |

The resistor branch is closed by S4 and the arc branch by S5. With both closed the branches are in parallel.

**Resistor:** `R_ohm` (fault resistance), `interrupt` (`current_zero`: each phase is cleared at its next current
zero, forced after `max_wait_ms`, default 100. `instant`: the current is chopped).

**Arc models** (`model`):

| Model | Parameters |
|---|---|
| `mayr` | `tau_s`, `P0_W` |
| `cassie` | `tau_s`, `U0_V` |
| `schwarz` | `tau_s`, `alpha`, `P0_W`, `beta` |
| `kizilcay` | `tau_s`, `u0_V_per_m`, `r0_ohm_per_m`, `l0_m`, `alpha`, `v_el_m_per_s` (long arcs in air, arc elongation) |

Common arc parameters: initial conductance `g0_S`, extinction conductance `g_min_S`, series resistance `Ra_ohm`
(for example tower footing).

**Hysteresis** (both branches): ignition above `ignite_kV` (0 is at once). Extinction at a current zero after a
half cycle below `extinguish_A` (0 is never). Re-ignition above `reignite_kV + recovery_kV_per_ms` times the
time since extinction. High impedance faults (tree contact) and intermittent arcs are modelled in this way.

## Devices

| Element | Attributes (defaults) |
|---|---|
| `<SurgeArrester side>` | `use`, `V_ref_kV_peak` (450), `I_ref_A` (10000), `alpha` (30) |
| `<SeriesCompensation>` | `use`, `position_km` (50), `degree_pct` (40, of the line X1), `C_uF` (0 = from the degree), `I_rated_A` (1000), `k_prot` (2), MOV `V_ref_kV_peak`, `I_ref_A`, `alpha` (25), bypass gap `gap_use` (true), `gap_V_kV_peak`, `E_max_kJ` (300), `gap_delay_ms` (1), `R_bypass_ohm` (0.05), `reinsert_ms` (0) |
| `<CurrentTransformer side>` | `use`, ratio `primary_A`/`secondary_A` (1200/5), `winding_ohm` (0.3), `burden_ohm` (1), `core_area_m2` (1.5e-3), `path_length_m` (0.5), Jiles-Atherton `Ms_Apm a_Apm k_Apm c alpha`, `remanence_pu` (0), `step_us` (10) |
| `<VoltageTransformer side model="cvt">` | `use`, divider `C1_nF` (4.4), `C2_nF` (40), tuning reactor `Lc_H` (0 = tuned), `Rc_ohm`, `burden_VA` (20), intermediate transformer `L0_H knee_pu Ls_H q`, ferroresonance suppression `fsc_use fsc_R_ohm fsc_knee_pu fsc_Ls_H` |
| `<VoltageTransformer side model="inductive">` | `Rw_ohm`, `Lw_H`, `Lm_H`, `Lsat_H`, `knee_pu`, `q`, `Rfe_ohm`, `burden_VA`, series capacitance `Cs_nF` and capacitance to ground `Cg_nF` (ferroresonance circuit) |
| `<RectifierLoad side>` | `use`, `P_MW` (20), `x_pu` (0.05), `r_pu` (0.005), `tau_cycles` (5), `init_cycles` (20): six pulse diode bridge with DC inductor and capacitor |
| `<HarmonicLoad side>` | `use`, `I1_A_peak` (100), signed fractions `h5 h7 h11 h13`, interharmonics `ih1_hz ih1`, `ih2_hz ih2`, `ih3_hz ih3`, `t_on_ms`, `ramp_ms`, `phase_deg` |

The instrument transformers change only the recorded signals (COMTRADE). The file `_truth.npz` keeps the primary
values.

## Short networks (distribution)

A distribution feeder is described with the same elements. Typical settings:

* `<Line kV_ll="20" length_km="20" model="phase">` with the phase matrices of an untransposed pole line.
* `dx_km="0.1"` or smaller, because the line is short.
* Generator transformer `kV_hv="20"` with `<Neutral type="isolated">`, `type="petersen"` or `type="impedance"`
  for the grounding of the substation.
* A grid-forming battery IBR and a load at the remote end.
* High impedance faults with `R_ohm` of some hundred Ω and `ignite_kV` in the resistor hysteresis.

Complete distribution files are `examples/FLOC/xml/DN-ISO.xml`, `DN-PET.xml`, `DN-RES.xml` and their HIF variants.

## Bundled files

| File | Content |
|---|---|
| `tfsim_network.xml` | base network: 220 kV, 200 km line, two generators, all options in comments |
| `scenarios/petersen.xml` | Petersen coils at the generator transformers |
| `scenarios/isolated_star.xml` | isolated star points |
| `scenarios/isolated_delta.xml` | delta windings on both sides |
| `scenarios/impedance_grounded.xml` | resistance grounding |
| `scenarios/series_compensated.xml` | series capacitor with MOV and gap |
| `scenarios/generators_dynamic.xml` | GENROU machines with exciters, stabilizers and governors |
| `network_config*.xml` | files of the earlier engine (`tfsim simulate`) |

More networks are found in `examples/demos/configs` and `examples/FLOC/xml`.
