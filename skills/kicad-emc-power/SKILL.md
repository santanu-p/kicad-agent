---
name: kicad-emc-power
description: >-
  Power integrity and EMC layout practice for KiCad boards designed with
  kicad-agent: decoupling, ground pours/planes, hot loops in switchers,
  return paths, net-class widths, thermal relief, and pre-compliance
  checks using connectivity_report, clearance_check and design_review.
  Use for power supplies, buck/boost/LDO boards, motor drivers, noisy
  digital, or "will this pass EMC / why is it noisy" questions.
---

# EMC & power integrity

## Ground strategy (the big one)
- Solid GND pour on **both** outer layers for 2-layer boards (the
  generator does F.Cu+B.Cu). SMD GND pads only connect to a pour on
  their own layer or via stitching vias — `connectivity_report`
  airwires expose this; a B-only pour with SMD parts is a classic
  silent failure.
- Never split ground under high-speed or switching signals; return
  current follows the trace. Route signals over unbroken pour.
- Stitch pours with vias around board edge and near connectors/ICs
  (`add_via` on GND) when layers must act as one plane.

## Decoupling
- One 100nF ceramic per IC power pin pair, placed at the pin, plus
  bulk capacitance per rail. In the spec these are real components
  with real nets — review flags missing values, not missing caps:
  check the schematic yourself against the datasheet.
- Capacitor loop (pin -> cap -> GND pour) as small as placement
  allows; `auto_place` optimizes wirelength, not loops — hand-place
  decoupling after auto-placement.

## Switching converters
- Hot loop (input cap -> switch -> catch diode -> input cap) compact;
  SW node copper small (it is an antenna), feedback divider far from
  SW/inductor, FB trace short and never under the inductor.
- Values from the datasheet design procedure (inductor ripple, diode
  rating >= 1.3x load, cap voltage >= 1.5x rail, ESR ripple) — show
  the arithmetic in the design notes.
- Thermal: estimate dissipation (Vin-Vout)*I for LDOs, ~ (1-eff)*Pout
  for switchers; tab copper/heatsink above ~1W in still air.

## Widths & clearances
- Power nets wider than signal: route/autoroute at the widest width
  the geometry allows (0.5-1mm for amps on 1oz), then
  `clearance_check` at the fab's minimum (0.2mm default) and
  `connectivity_report` for airwires + per-net track length.
- Mains/high voltage: creepage rules are safety law, not heuristics —
  state the standard and spacing used, or refuse to guess.

## Pre-compliance checklist (report each explicitly)
1. Airwires = 0 (`connectivity_report`), clearance violations = 0.
2. Decoupling present per IC/rail; bulk caps rated with margin.
3. Pour continuity under clocks/switch nodes; stitching vias placed.
4. Connectors: ground pins adjacent to signals, shield/ESD strategy.
5. No floating copper, no acute-angle acid traps on power nets.
6. ERC/DRC via kicad-cli when available — DRC-lite is not DRC.

## Power net classes
Give power nets their own class (width/clearance/via) via spec
`net_classes` or `set_net_classes` so the autorouter routes them fat
in the same run as signals — see kicad-signal-integrity. Verify with
`net_length_report` (short, wide power paths) and `power_tree`.

## 4-layer stackup
Signal / GND plane (In1) / power plane (In2) / signal is the default
4-layer build (`board.layers: 4`, `power_plane_net`). Solid In1 GND
under every signal layer; `add_stitching_vias` ties outer pours to
the plane (grid ~10mm, tighter near connectors/switchers).

## Isolation distances
`creepage_clearance` estimates IEC 60664 distances by voltage/
pollution/insulation — a starting point only; safety isolation must
be verified against the applicable standard. `via_check` sizes
parallel vias for power currents.

## Checklist
- [ ] `power_tree` + `power_budget` reviewed; hottest part checked
- [ ] Creepage/clearance estimated for any mains/high voltage
- [ ] Stitching vias around board edge / plane transitions
## Common failures
- Regulator thermal surprise — `thermal_estimate` before layout.
- Split ground under fast signals.
## Verification
Thermal margins stated; isolation distances verified vs standard.
