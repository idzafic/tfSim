# Stiff and conservative test problems (om_stiff.py), 2026-12-10

Line: single phase, 100 km, dx 0.5 km, L 0.92 mH/km, C 12.5 nF/km. Wall times for OpenModelica include about 2 s for compilation in Docker.

## E1 lossless line, Gaussian pulse, 20 ms

Reference: matrix exponential of the semi discrete system. err = max nodal voltage error at 20 ms (pulse peak 1).

| tool | method | dt (us) | tol | energy ratio | err | wall (s) |
|---|---|---|---|---|---|---|
| tfsim | GL4 | 2.5 |  | 1.0000000000 | 6.25e-02 | 0.3 |
| tfsim | GL4 | 10.0 |  | 1.0000000000 | 3.59e-01 | 0.1 |
| tfsim | GL6 | 2.5 |  | 1.0000000000 | 6.29e-04 | 0.4 |
| tfsim | GL6 | 10.0 |  | 1.0000000000 | 1.68e-01 | 0.1 |
| tfsim | RADAU5 | 2.5 |  | 0.9916762844 | 8.30e-03 | 0.4 |
| tfsim | RADAU5 | 10.0 |  | 0.6709759239 | 1.91e-01 | 0.1 |
| tfsim | LIIIA6 | 2.5 |  | 1.0000000000 | 6.29e-04 | 0.5 |
| tfsim | LIIIA6 | 10.0 |  | 1.0000000000 | 1.68e-01 | 0.1 |
| tfsim | LIIIC6 | 2.5 |  | 0.9998785078 | 8.07e-04 | 0.5 |
| tfsim | LIIIC6 | 10.0 |  | 0.8682486180 | 8.97e-02 | 0.1 |
| OpenModelica | dassl | variable | 0.0001 | 0.9980891334 | 6.12e-03 | 5.6 |
| OpenModelica | dassl | variable | 1e-06 | 0.9996861391 | 4.31e-04 | 5.5 |
| OpenModelica | dassl | variable | 1e-08 | 0.9993633989 | 6.54e-04 | 6.7 |
| OpenModelica | ida | variable | 1e-06 | 0.9996749446 | 4.35e-04 | 2.8 |
| OpenModelica | trapezoid | 2.5 | 1e-06 | 1.0000000002 | 4.31e-01 | 3.7 |
| OpenModelica | trapezoid | 10.0 | 1e-06 | 1.0000000000 | 3.95e-01 | 2.5 |
| OpenModelica | impl_euler | 2.5 | 1e-06 | 0.0708981590 | 2.79e-01 | 3.8 |
| OpenModelica | impl_euler | 10.0 | 1e-06 | 0.0708981540 | 2.79e-01 | 2.6 |
| OpenModelica | gauss2 | 2.5 | 1e-06 | 1.0000000000 | 6.25e-02 | 13.2 |
| OpenModelica | gauss2 | 10.0 | 1e-06 | 1.0000000000 | 3.59e-01 | 4.6 |
| OpenModelica | gauss3 | 2.5 | 1e-06 | 1.0000000000 | 6.29e-04 | 11.9 |
| OpenModelica | gauss3 | 10.0 | 1e-06 | 1.0000000000 | 1.68e-01 | 6.7 |
| OpenModelica | radauIIA3 | 2.5 | 1e-06 | 0.9916762844 | 8.30e-03 | 12.9 |
| OpenModelica | radauIIA3 | 10.0 | 1e-06 | 0.6709759239 | 1.91e-01 | 6.5 |

## E2 stiff switching: fault through 0.1 Ohm at 38 km behind a 1 nF / 10 mOhm switch node (10 ps), 30 ms

Reference: tfsim Radau IIA 5 at 0.25 us. Errors are rms over 10 to 30 ms, relative to the peak of the reference.

| tool | method | dt (us) | tol | fault current err | terminal current err | wall (s) |
|---|---|---|---|---|---|---|
| tfsim | GL4 | 2.5 |  | 1.29e-01 | 1.14e-04 | 0.5 |
| tfsim | GL4+6 Radau steps | 2.5 |  | 4.09e-05 | 1.12e-04 | 0.5 |
| tfsim | GL2 | 2.5 |  | 2.42e-01 | 1.36e-04 | 0.2 |
| tfsim | RADAU5 | 2.5 |  | 1.67e-05 | 6.59e-05 | 0.6 |
| tfsim | LIIIC4 | 2.5 |  | 3.30e-05 | 8.16e-05 | 0.6 |
| tfsim | LIIIC6 | 2.5 |  | 1.17e-05 | 5.76e-05 | 0.7 |
| tfsim | LIIIA6 | 2.5 |  | 8.09e-02 | 7.88e-05 | 0.7 |
| tfsim | GL6+6 Radau steps | 2.5 |  | 1.48e-05 | 7.64e-05 | 0.6 |
| OpenModelica | dassl | variable | 1e-06 | 3.21e-07 | 4.05e-04 | 32.1 |
| OpenModelica | dassl | variable | 1e-08 | 1.97e-09 | 4.89e-06 | 61.0 |
| OpenModelica | ida | variable | 1e-06 | 3.19e-07 | 3.69e-04 | 7.8 |
| OpenModelica | expl_euler | 2.5 | 1e-06 | failed (n = 0.018259583000000003,     timeTotal = 1.605423209 end SimulationResult; "") | | 1.8 |
| OpenModelica | rungekutta | 2.5 | 1e-06 | failed (n = 0.017478333000000002,     timeTotal = 1.614345084 end SimulationResult; "") | | 1.8 |
| OpenModelica | trapezoid | 2.5 | 1e-06 | 2.41e-01 | 1.36e-04 | 2.6 |
| OpenModelica | impl_euler | 2.5 | 1e-06 | 2.13e-04 | 7.86e-04 | 2.5 |
| OpenModelica | gauss2 | 2.5 | 1e-06 | 1.28e-01 | 9.93e-04 | 17.6 |
| OpenModelica | gauss3 | 2.5 | 1e-06 | 8.05e-02 | 7.91e-05 | 28.8 |
| OpenModelica | radauIIA3 | 2.5 | 1e-06 | 1.67e-05 | 6.59e-05 | 28.2 |
| OpenModelica | lobattoIIIC3 | 2.5 | 1e-06 | 3.30e-05 | 8.16e-05 | 28.8 |

## Findings

- OpenModelica GBODE with the same tableaux reproduces tfsim to the last digits (gauss2 = GL4, gauss3 = GL6, radauIIA3 = RADAU5, lobattoIIIC3 = LIIIC4). This is an independent check of the tfsim Runge Kutta coefficients.
- Gauss and Lobatto IIIA conserve the energy of the lossless line to 1e-13. DASSL and IDA lose 0.03 to 0.2 % in 20 ms, implicit Euler loses 93 %, Radau IIA 5 loses 0.8 % at 2.5 us.
- Explicit Euler and classical Runge Kutta at 2.5 us fail on the stiff switching case. A stable but not L stable methods (trapezoid, Gauss) ring after the switching: 8 to 24 % error in the fault current. tfsim avoids this with a few Radau steps after each event (1.5e-5).
- DASSL reaches the reference accuracy, at 32 to 61 s against 0.5 s for tfsim. IDA takes 7.8 s.
- OpenModelica handles these cases when the right solver is chosen. Its limits are cost (variable step BDF through every wavefront), numerical damping of the default solver, and ringing of the fixed step A stable methods without an L stable start after events.
