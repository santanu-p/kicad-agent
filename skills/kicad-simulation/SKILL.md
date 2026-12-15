---
name: kicad-simulation
description: >-
  SPICE simulation of KiCad schematics with kicad-agent: operating
  point, DC sweep, transient and AC analysis via spice_simulate
  (built-in MNA engine or ngspice), SPICE netlist export, built-in
  diode/LED/zener/BJT/MOSFET and behavioral opamp/comparator models,
  Monte Carlo tolerance analysis, source specs (dc/pulse/sin/ac).
  Use for "simulate this", filter cutoff, LED current, amplifier gain,
  comparator thresholds, tolerance/yield, regulator/feedback checks,
  RC timing, bias points, or verifying a design before layout.
---

# SPICE simulation

## Workflow
1. `export_spice` to inspect the netlist; check `needs_model` list.
2. `spice_simulate` with explicit sources and analysis; probe the
   nets that prove the design intent (output, feedback, switch node).
3. Compare against hand calculation (divider ratio, fc=1/2πRC,
   tau=RC, LED Vf + resistor drop). Report both; investigate any
   mismatch instead of trusting either blindly.

## Sources
```json
"sources": {
  "V1": {"type": "dc", "value": 12},
  "V2": {"type": "pulse", "v1": 0, "v2": 5, "pw": 0.001, "per": 0.002},
  "V3": {"type": "sin", "voff": 0, "vamp": 1, "freq": 1000},
  "V4": {"type": "ac", "mag": 1}
}
```
Net-keyed sources drive a rail directly: `"VCC": {"value": 5}`.
Schematic V/I components are sources by default (value = DC volts).

## Analyses
- `{"type":"op"}` — bias point, all node voltages.
- `{"type":"dc","source":"V1","start":0,"stop":12,"step":0.5}` — sweep.
- `{"type":"tran","tstep":1e-5,"tstop":0.01}` — time domain
  (backward-Euler; keep tstep <= tau/20 for accuracy).
- `{"type":"ac","fstart":10,"fstop":100000}` — magnitude dB + phase;
  set the input source `{"type":"ac","mag":1}`.

## Engine honesty
- Built-in MNA engine: R, C, L, V, I, diodes/LEDs/zener (Shockley +
  Rs, approximate textbook models — `spice_models` lists them).
  Set a component's `Spice_Model` field to a built-in name
  (1N4148, SS34, LED_RED, BZX84C5V1, ...) to select it.
- Other ICs are **excluded with warnings** by the built-in engine.
  For those, install ngspice and pass a full deck:
  `analysis={"deck": "<spice deck with .model/.subckt + .control>"}` —
  manufacturer models only, never invented parameters.
- Simulation proves the *model*, not the board: parasitics, layout
  inductance and thermal effects are not in these results. Say so
  when reporting margins.

## Transistors (built-in engine)
BJT Ebers-Moll (2N2222/2N3904/BC547/2N3906/BC557) and MOSFET
level-1 (2N7000/AO3400/IRF540/AO3401) approximate models included.
Pin order is **Q: C,B,E** and **M: D,G,S** — check the schematic pin
numbers match before trusting results.

## Opamps & comparators (built-in engine)
Behavioral models: GENERIC_OPAMP, LM358, LM741, TL072, NE5532,
MCP6002; comparators GENERIC_COMPARATOR, LM393/LM339
(open-collector — **needs an external pull-up**), TLV3501
(push-pull, 6mV hysteresis). Set the U component's value or
`Spice_Model` field to the model name. Pin order is
**U: 1=IN+, 2=IN-, 3=V+, 4=V-, 5=OUT** — this is the SPICE
subcircuit convention, *not* any package pinout; map schematic pin
numbers to it explicitly.
Model includes open-loop gain, input offset, output headroom from
each rail, Rout + soft current limit, single-pole GBW rolloff
(AC + transient), slew limit (transient), Rin/Ib/Iq. Not modeled:
input common-mode range, noise, CMRR/PSRR, extra phase lag,
propagation delay. Sanity anchors: closed-loop gain, saturation at
rail-headroom, -3dB near GBW/closed-loop-gain, comparator threshold
at the reference (+hysteresis/2 rising).

## Monte Carlo tolerance analysis
`monte_carlo` varies R/C/L values (per-ref or per-prefix
`tolerances`, else `default_pct`=5) over repeated op / dc-point /
tran-final runs, seeded (`seed`, deterministic). Report nominal,
mean, std, p5/p95 and `yield_pct` vs `limits` — and state the
distribution (uniform +-pct, or gaussian with pct = 3-sigma).
Component values only: no temperature/aging/source/model spread.
Cross-check one case by hand (worst-case corners) before quoting
yield.

## Worst-case & thermal
`worst_case_analysis` gives tolerance-corner extremes (complement to
Monte Carlo statistics); `thermal_estimate` turns the operating
point into per-part dissipation + junction estimate. Check both
before layout on anything that dissipates or sets a threshold.

## Temperature, sensitivity, power
`temperature_sweep` (Is(T) bandgap physics + tempco), 
`sensitivity_analysis` (rank parts by probe influence — spend
tolerance budget there), `power_budget` (rail currents + battery
runtime). Together with Monte Carlo/worst-case these form the
pre-layout verification set.

## Checklist
- [ ] Operating point sane before transient/AC; convergence reported
- [ ] Monte Carlo + worst-case + temperature on threshold-setting nets
- [ ] Sensitivity ranking decides where tolerance budget goes
## Common failures
- Trusting approximate behavioral models for production margins.
- Forgetting parasitics/layout inductance — sim proves the model.
## Verification
Numbers compared against hand calculation for at least one net.
