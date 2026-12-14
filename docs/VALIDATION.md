# Verification and validation

tfSim was compared with references that share no code with it. The references are an exact solution of the line,
OpenModelica, the OpenIPSL library, the EMT simulators DPsim and ATP-EMTP and a phasor solution. All tfSim runs are archived in this
repository with checksums, tool versions and the revision of the simulator:

* `verification/data/<date>_<case>/` holds the archived runs (`MANIFEST.json` lists files, sha256 sums and versions).
* `validation/` holds the eight OpenModelica network cases: the cases (`cases/`), the generated Modelica models
  (`models/<case>/Case.mo`), the scripts and the results (`results/<case>/summary.json` and `compare.npz`).

## Validated tools

| Tool | Version | Use |
|---|---|---|
| [OpenModelica](https://openmodelica.org) | 1.24.4 (Docker image `openmodelica/openmodelica:v1.24.4-minimal`) | independent network models, solvers DASSL, IDA, GBODE |
| [Modelica Standard Library](https://github.com/modelica/ModelicaStandardLibrary) | as installed with OpenModelica 1.24.4 | electrical components of the network models |
| [OpenIPSL](https://github.com/OpenIPSL/OpenIPSL) | master branch | PSS/E machine, exciter, stabilizer and governor models |
| [DPsim](https://github.com/sogno-platform/dpsim) | `sogno/dpsim:latest` | independent EMT simulation of the network |
| ATP-EMTP | constant parameter (Bergeron) line model, step 1 µs | check of the DPsim reference |
| Numerical inverse Laplace transform | own implementation, `verification/nilt_line.py` | exact solution of the faulted line without a spatial grid |
| Phasor solution | own implementation, `verification/grounding_check.py` | faulted steady state of the whole network |

## Common settings

The default line has 220 kV and 200 km. Its data are R1 = 0.035 Ω/km, L1 = 0.92 mH/km, C1 = 12.5 nF/km,
R0 = 0.28 Ω/km, L0 = 3.1 mH/km and C0 = 8.2 nF/km. Its surge impedance is 271 Ω. Its aerial wave speed is
2.95e5 km/s. Errors are given relative to the peak of the reference signal. A band limited error is computed
after a zero phase low pass filter at 3.5 kHz. This band is above the bandwidth of usual relays and fault recorders.

## 1. Line against the exact solution

The faulted line was solved in the Laplace domain with the exact hyperbolic two port. It was transformed to the
time domain by a numerical inverse Laplace transform. This reference has no spatial grid. An A-G fault through
4 Ω at 38 km was simulated with GL4 at Δt = 2.5 µs for several grid steps.

Table 1. Band limited rms error of the terminal voltage v_L, terminal current i_L and fault current i_f.

| Δx (km) | v_L | i_L | i_f | Time (s) |
|---|---|---|---|---|
| 1 | 1.4e-3 | 7.2e-5 | 4.5e-4 | 7.8 |
| 0.5 | 3.6e-4 | 2.9e-5 | 1.2e-4 | 12.4 |
| 0.25 | 1.4e-4 | 2.4e-5 | 4.9e-5 | 22.8 |
| 0.125 | 1.1e-4 | 2.3e-5 | 4.1e-5 | 44.6 |

The error is reduced about four times when Δx is halved from 1 to 0.25 km. The second order of the spatial scheme
is confirmed. Below 0.25 km the error is limited by the time step.

Data: `verification/data/2026-12-10_nilt_line_convergence`, `2026-12-10_nilt_line_dt1`. Script:
`verification/nilt_line.py`.

## 2. Network against OpenModelica

### 2.1 Base case

An independent model of the network was written in Modelica from the element data alone. It has its own
transformer model with three single phase cores in the YNd5 group, EMFs behind the 3 x 3 source matrices and the
same line grid. The network assembly, the transformers, the power flow, the initial state and the time integration
are therefore checked. OpenModelica started from rest with DASSL at a tolerance of 1e-8 and settled for 1 s before
the fault. tfSim started from its power flow at the same phase of the EMFs.

![tfSim against OpenModelica](images/val_om_network.png)

Table 2. tfSim against OpenModelica, A-G fault through 4 Ω at 38 km.

| Quantity | Difference |
|---|---|
| Prefault voltage, largest | 4.8e-4 |
| Prefault current, largest | 4.7e-4 |
| Terminal voltage after the fault, band rms | 7.6e-4 |
| Terminal current after the fault, band rms | 4.6e-5 |
| Fault current, band rms | 4.4e-3 |
| Wall time OpenModelica (with 1 s settling) | 588 s |

tfSim needs no settling time, because it starts from the steady state.

Data: `verification/data/2026-12-10_om_network_settle1`. Script: `verification/om_network.py`.

### 2.2 Eight network cases

Eight cases were built from the default network of the desktop application (`validation/make_cases.py`). They cover
two slack generators, pi sections with magnetizing branches, impedance grounding, Petersen coils, isolated delta
windings, series compensation and a close in three phase fault. The Modelica models are written in phase
coordinates from the element data alone, with a coupled winding transformer model for any vector group. tfSim used
GL4 with Δt = 2.5 µs and Δx = 2 km. OpenModelica used DASSL with a tolerance of 1e-8.

Table 3. Band limited rms differences after the fault, relative to the peak values (VL, IL: left terminal voltage
and current, VR, IR: right terminal, IF: fault current).

| Case | Fault | VL | IL | VR | IR | IF | Prefault max | tfSim (s) | OpenModelica (s) |
|---|---|---|---|---|---|---|---|---|---|
| c2 two slack generators | BC, 150 km, 1 Ω | 8.9e-3 | 6.9e-4 | 2.9e-2 | 1.4e-3 | 3.1e-2 | 1.2e-4 | 12 | 9231 |
| c3 pi sections, magnetizing | ABC-G, 100 km, 0.5 Ω | 8.5e-3 | 1.5e-3 | 7.3e-3 | 1.2e-3 | 3.7e-2 | 4.6e-4 | 13 | 9692 |
| c4 impedance grounded | BC-G, 60 km, 2 Ω | 1.2e-2 | 5.6e-4 | 6.5e-3 | 5.1e-4 | 7.7e-3 | 2.4e-4 | 14 | 9715 |
| c5 Petersen coils | A-G, 60 km, 10 Ω | 3.0e-3 | 5.8e-4 | 2.6e-3 | 9.5e-4 | 6.0e-3 | 6.9e-4 | 20 | 9765 |
| c6 isolated, delta | A-G, 38 km, 4 Ω | 6.5e-3 | 9.8e-4 | 4.5e-3 | 1.4e-3 | 7.6e-3 | 6.9e-4 | 16 | 9252 |
| c7 series capacitor | AB-G, 150 km, 1 Ω | 8.9e-3 | 6.9e-4 | 2.6e-2 | 1.4e-3 | 2.0e-2 | 1.6e-4 | 14 | 9763 |
| c8 three phase near left | ABC, 10 km, 1 Ω | 2.8e-4 | 1.6e-4 | 8.0e-3 | 7.9e-4 | 2.3e-2 | 2.6e-4 | 10 | 9477 |
| c1 default network | A-G, 38 km, 4 Ω | 5.3e-2 | 1.7e-2 | 4.7e-2 | 2.1e-2 | 1.4e-2 | 3.3e-3 | 12 | 3384 |

In cases c2 to c8 the terminal currents agree within 0.15 % and the terminal voltages within 3 %. The prefault
states agree within 7e-4. tfSim was 500 to 1000 times faster. In case c1 OpenModelica was settled for only 0.2 s
before the fault. Its prefault state was therefore not yet stationary, and larger differences are seen. This case
is kept for completeness.

Run the cases (Docker with the OpenModelica image is needed):

```bash
colima start                       # or any Docker
python validation/om_validate.py   # all cases, or name some: python validation/om_validate.py c5_petersen_ag
```

Data: `validation/results/<case>/summary.json` and `compare.npz`. Models: `validation/models/<case>/Case.mo`.

## 3. Network against DPsim

The base case was also built in DPsim, an open source EMT simulator. The DPsim model was written from the element
data alone. Each generator and its transformer were reduced to a three phase Thevenin equivalent seen from the
220 kV side, with the zero sequence impedance of the YNd5 transformer. The line was built as a chain of coupled pi
sections of 0.5 km in phase coordinates, because DPsim has no distributed line model in the EMT domain. DPsim
integrates with the trapezoidal rule at 1 µs. tfSim used Radau IIA 5 with 2.5 µs and a grid of 0.5 km.

![tfSim against DPsim](images/val_dpsim.png)

Table 4. tfSim against DPsim, A-G fault at 38 km. Largest prefault differences and rms differences after the fault,
relative to the peak values. Band: below 3.5 kHz.

| Signal | Prefault max | Band rms, tfSim Radau IIA 5 | Band rms, tfSim trapezoidal | Rms, tfSim Radau IIA 5 |
|---|---|---|---|---|
| Voltage, left | 9.8e-6 | 1.4e-2 | 1.4e-2 | 3.1e-2 |
| Current, left | 1.4e-6 | 1.1e-3 | 1.1e-3 | 1.2e-3 |
| Voltage, right | 3.8e-5 | 6.3e-3 | 6.2e-3 | 2.4e-2 |
| Current, right | 2.4e-6 | 7.6e-4 | 7.7e-4 | 1.1e-3 |
| Fault current | n/a | 4.2e-3 | 5.3e-4 | 9.1e-3 |

The prefault differences are below 4e-5. The power flow, the initial state and the transformer model are confirmed
by a second independent tool. After the fault the currents differ by 0.1 %. The voltage differences are
concentrated at 1.9 kHz, the quarter wave frequency of the 38 km section between the left terminal and the fault.
They are caused by the different line models (pi sections in phase coordinates against the distributed model in
modal coordinates). The fundamental components agree in both tools.

Data: `verification/data/2026-12-12_dpsim_ag`. Script: `verification/dpsim_network.py`.

### DPsim against ATP-EMTP

The DPsim reference was checked against ATP-EMTP. In ATP-EMTP the line was modelled with the constant parameter
(Bergeron) line model. A time step of 1 µs was used. DPsim was run in EMT mode. Two measures were computed. The
first is the peak deviation relative to the peak fault current. The second is the normalized rms difference. Both
are below 0.01 %. The DPsim reference used in Table 4 is therefore confirmed by a third tool.

## 4. Generators and controls against OpenIPSL

A single machine connected to an infinite bus through a transformer and the line was simulated in tfSim and with
OpenIPSL in OpenModelica. The GENROU machine was combined with four control sets. Two events were applied: a step
of the voltage reference of 0.05 pu at 1 s, and a three phase fault through 1 Ω at 100 km from 1.0 to 1.1 s.
OpenIPSL is a phasor domain library and tfSim is an EMT tool. The differences in the first cycles after the fault
therefore include network transients that are neglected by the phasor model.

![GENROU with ST1A, PSS2B and IEEEG1](images/val_smib.png)

Table 5. Rms difference in percent between tfSim and OpenIPSL, relative to the largest change of each signal.

| Controls | Vref step Δω | Efd | Vt | Pm | Fault Δω | Efd | Vt | Pm |
|---|---|---|---|---|---|---|---|---|
| SEXS, TGOV1 | 0.18 | 0.01 | 0.01 | 0.08 | 1.71 | 0.19 | 0.48 | 1.55 |
| ST1A, PSS2B, IEEEG1 | 0.42 | 0.71 | 0.21 | 0.32 | 1.45 | 5.33 | 0.48 | 3.80 |
| AC1A, HYGOV | 0.24 | 0.03 | 0.02 | 0.21 | 1.86 | 0.94 | 0.51 | 2.13 |
| IEEET1, GAST | 0.27 | 0.02 | 0.02 | 0.15 | 2.03 | 0.68 | 0.47 | 2.02 |

For the voltage reference step the differences are below 1 %. For the fault they are between 0.5 and 5.3 %. The
largest value belongs to the field voltage of the static exciter ST1A, which hits its limits during the fault.

Data: `verification/data/2026-12-11_smib_openipsl_all_controls`. Script: `verification/om_smib.py --variant all`.

## 5. Grounding schemes against a phasor solution

Faulted steady states were compared with an independent phasor solution of the whole network. The last cycle of a
400 ms run was used.

Table 6. Relative difference of the faulted steady state. A-G fault through 4 Ω at 38 km.

| Network | V_L | I_L | V_R |
|---|---|---|---|
| Impedance grounded | 2.7e-8 | 1.5e-7 | 1.7e-8 |
| Isolated star point | 3.0e-6 | 2.8e-6 | 3.5e-6 |
| Delta windings | 3.0e-6 | 2.8e-6 | 3.5e-6 |
| Petersen coil | 4.3e-9 | 2.8e-8 | 6.2e-9 |
| Series compensated | 1.5e-3 | 1.2e-3 | 1.6e-3 |

In the series compensated case the MOV conducts near the voltage peaks, while the phasor reference treats the
capacitor as linear.

Data: `verification/data/2026-12-10_grounding_steady_state`. Script: `verification/grounding_check.py`.

## 6. Solvers

### 6.1 Properties of the implemented methods

Table 7. Implemented Runge-Kutta methods (s stages, q stage order, R(∞) value of the stability function at
infinity, SA stiffly accurate).

| Method | s | Order | q | R(∞) | A-stable | L-stable | SA |
|---|---|---|---|---|---|---|---|
| GL2 | 1 | 2 | 1 | -1 | yes | no | no |
| GL4 | 2 | 4 | 2 | +1 | yes | no | no |
| GL6 | 3 | 6 | 3 | -1 | yes | no | no |
| Radau IIA 3 | 2 | 3 | 2 | 0 | yes | yes | yes |
| Radau IIA 5 | 3 | 5 | 3 | 0 | yes | yes | yes |
| Lobatto IIIA 2 | 2 | 2 | 2 | -1 | yes | no | yes |
| Lobatto IIIA 4 | 3 | 4 | 3 | +1 | yes | no | yes |
| Lobatto IIIB 2 | 2 | 2 | 0 | -1 | yes | no | no |
| Lobatto IIIB 4 | 3 | 4 | 1 | +1 | yes | no | no |
| Lobatto IIIC 2 | 2 | 2 | 1 | 0 | yes | yes | yes |
| Lobatto IIIC 4 | 3 | 4 | 2 | 0 | yes | yes | yes |

### 6.2 Prothero-Robinson problem

The integrator was applied to y' = λ(y − cos t) − sin t with λ = −1e6 and steps from 0.1 to 0.00625. For y(0) = 1 the
solution is smooth (case S). For y(0) = 2 a unit transient decays with the rate |λ| (case T).

![Stability functions and Prothero-Robinson errors](images/val_stability_pr.png)

Table 8. Absolute error at t = 1 for the step 0.1 and observed order (steps 0.025 and 0.0125).

| Method | Error S | Order S | Error T | Order T | Order, λ = −1 |
|---|---|---|---|---|---|
| GL2 | 5.7e-4 | 2.1 | 1.0e0 | 0.0 | 2.0 |
| GL4 | 1.3e-4 | 2.0 | 1.0e0 | 0.1 | 4.0 |
| GL6 | 4.8e-8 | 4.4 | 1.0e0 | 0.2 | 6.0 |
| Radau IIA 3 | 9.1e-10 | 2.0 | 9.1e-10 | 2.0 | 3.0 |
| Radau IIA 5 | 7.2e-12 | 3.0 | 7.2e-12 | 3.0 | 5.0 |
| Lobatto IIIA 2 | 7.0e-10 | 2.0 | 1.0e0 | 0.0 | 2.0 |
| Lobatto IIIA 4 | 1.8e-10 | 2.0 | 1.0e0 | 0.1 | 4.0 |
| Lobatto IIIB 2 | 2.1e3 | 2.0 | 2.1e3 | 2.0 | 2.0 |
| Lobatto IIIB 4 | 3.5e2 | 2.0 | 3.5e2 | 2.3 | 4.0 |
| Lobatto IIIC 2 | 2.8e-8 | 1.0 | 2.8e-8 | 1.0 | 2.0 |
| Lobatto IIIC 4 | 6.8e-10 | 2.0 | 6.8e-10 | 2.0 | 4.0 |

The L-stable methods give the same error in both cases, because the transient is removed in the first step. The
methods with |R(∞)| = 1 keep an error of about 1 in case T. Radau IIA 5 is the most accurate method in both cases.

### 6.3 Stiff problems against the solvers of OpenModelica

Two problems were run with the GBODE solvers of OpenModelica, which offer the same tableaux, and with DASSL and
IDA. E1 is a Gaussian pulse on a lossless line of 100 km for 20 ms. Its energy is a quadratic invariant. E2 is a
fault through 0.1 Ω behind a switch node with a time constant of 10 ps.

Table 9. E1: energy ratio after 20 ms and largest nodal error. E2: rms error of the fault current between 10 and
30 ms relative to its peak. All fixed step runs use 2.5 µs. OpenModelica times include about 2 s of compilation.

| Tool | Method | E1 energy ratio | E1 error | E2 error | E2 time (s) |
|---|---|---|---|---|---|
| tfSim | GL4 | 1.0000000000 | 6.3e-2 | 1.3e-1 | 0.5 |
| tfSim | GL4 + 6 Radau IIA 5 | 1.0000000000 | 6.3e-2 | 4.1e-5 | 0.5 |
| tfSim | GL6 | 1.0000000000 | 6.3e-4 | n/a | n/a |
| tfSim | Radau IIA 5 | 0.9916762844 | 8.3e-3 | 1.7e-5 | 0.6 |
| tfSim | Lobatto IIIC 4 | n/a | n/a | 3.3e-5 | 0.6 |
| OpenModelica | GBODE gauss2 (GL4) | 1.0000000000 | 6.3e-2 | 1.3e-1 | 17.6 |
| OpenModelica | GBODE radauIIA3 (Radau IIA 5) | 0.9916762844 | 8.3e-3 | 1.7e-5 | 28.2 |
| OpenModelica | trapezoid | 1.0000000002 | 4.3e-1 | 2.4e-1 | 2.6 |
| OpenModelica | implicit Euler | 0.0708981590 | 2.8e-1 | 2.1e-4 | 2.5 |
| OpenModelica | DASSL, tol. 1e-6 | 0.9996861391 | 4.3e-4 | 3.2e-7 | 32.1 |
| OpenModelica | DASSL, tol. 1e-8 | 0.9993633989 | 6.5e-4 | 2.0e-9 | 61.0 |
| OpenModelica | IDA, tol. 1e-6 | 0.9996749446 | 4.4e-4 | 3.2e-7 | 7.8 |
| OpenModelica | explicit Euler, RK4 | n/a | n/a | failed | n/a |

The GBODE results with the same tableaux agree with tfSim to the last printed digit. This is an independent check
of the coefficients. Methods without L-stability ring after the switching. DASSL reaches the reference accuracy at
a tolerance of 1e-8, but it needs 61 s against 0.6 s for tfSim with Radau IIA 5.

Data: `verification/data/2026-12-10_stiff_E1_E2` (see its `SUMMARY.md`). Script: `verification/om_stiff.py`.

### 6.4 Solvers on the full network

![Solver comparison on the network](images/val_solvers.png)

Table 10. Band limited rms error of the terminal currents and of the fault current, error of the first cycle IBR
current peak and run time for 100 ms. A-G fault through 0.5 Ω at 38 km from 20 to 80 ms. Reference: Radau IIA 5 at
0.25 µs.

| Method | Terminal, 2.5 µs | Fault, 2.5 µs | Time (s) | Terminal, 10 µs | Fault, 10 µs | IBR peak (%) | Time (s) |
|---|---|---|---|---|---|---|---|
| GL2 | 2.0e-3 | 7.1e-3 | 5.9 | 3.4e-3 | 2.8e-2 | +0.46 | 1.0 |
| GL4 | 6.9e-4 | 4.1e-1 | 9.0 | 1.2e-3 | 2.0e0 | -0.45 | 1.8 |
| GL6 | 2.6e-4 | 6.9e-3 | 11.3 | 1.6e-3 | 2.8e-2 | -0.56 | 2.6 |
| Lobatto IIIA 4 | 6.9e-4 | 4.1e-1 | 11.8 | 1.2e-3 | 2.0e0 | -0.45 | 2.4 |
| Lobatto IIIB 4 | 6.9e-4 | 4.1e-1 | 12.2 | 1.2e-3 | 2.0e0 | -0.45 | 2.5 |
| Radau IIA 3 | 5.2e-4 | 1.5e-4 | 10.2 | 1.1e-3 | 2.0e-4 | -1.44 | 1.8 |
| Lobatto IIIC 4 | 4.7e-4 | 8.6e-5 | 11.2 | 7.9e-4 | 1.4e-4 | -1.40 | 2.7 |
| Radau IIA 5 | 3.2e-4 | 4.2e-5 | 11.4 | 6.2e-4 | 8.0e-5 | -0.96 | 2.3 |
| GL4 + 6 Radau IIA 5 | 6.9e-4 | 8.7e-5 | 9.1 | 8.9e-4 | 1.0e-4 | -0.88 | 1.8 |

Radau IIA 5 gives the smallest errors. It was therefore chosen as the default solver.

## Summary

* The line, the network, the generator controls and the grounding schemes agree with independent references.
* The prefault state is exact, so no settling time is needed.
* An L-stable integrator is needed for accurate fault currents after a switching event.

## Tests

The test suite (`tests/`, 155 tests) repeats the main checks with fixed tolerances:

```bash
scripts/run_tests.sh
```
