---
name: kicad-erc-drc-debugging
description: >-
  Debugging KiCad ERC and DRC violations via the kicad-agent MCP tools:
  running checks with kicad-cli, interpreting JSON findings, and fixing
  root causes (power flags, unconnected pins, clearance, unrouted nets,
  courtyard/silk issues, schematic parity). Use when ERC/DRC fails or the
  user pastes violation messages.
---

# ERC/DRC debugging

## Run and read
`erc_run` (schematic) and `drc_run` (PCB + schematic parity) return
structured findings: severity, type, description, items. Work errors
first, then warnings. If kicad-cli is missing, the tool says so and
`design_review` heuristics are the fallback — never report ERC/DRC as
passed when they did not run.

## Common ERC causes
- **Power pin not driven**: a `power_in` net has no `power_out` source.
  Fix the pin type if wrong, connect the regulator output, or (in KiCad
  GUI) add a PWR_FLAG. Do not silence by retyping pins to passive.
- **Unconnected pin**: connect it, label it, or mark no-connect
  deliberately (spec generation flags unconnected pins automatically).
- **Conflicting outputs / multiple drivers**: real design bug or wrong
  pin electrical types — check datasheet.
- **Duplicate reference / unannotated**: `annotate_schematic`.
- **Footprint missing**: assign before PCB work (SCH-003).

## Common DRC causes
- **Clearance / shorting**: Manhattan routes crossing pads/tracks.
  Re-route that net on another layer with vias, or move the part.
- **Unconnected items**: `connectivity_report` names the nets; route
  pad-to-pad using `abs_x/abs_y` from `pcb_summary(include_pads=true)`.
- **Courtyard overlap**: parts too close — spread placement.
- **Silk over pads / silk clearance**: move text (`add_silkscreen_text`
  anew; delete old in GUI) or accept with user sign-off.
- **Board edge clearance**: parts/tracks too close to Edge.Cuts.
- **Schematic parity**: PCB stale vs schematic — `cross_check_sch_pcb`
  names the drift; update PCB from schematic in KiCad (F8) or fix refs/
  footprints with editing tools.

## Fix loop discipline
One root cause at a time -> re-run the same check -> show count delta.
Snapshot before bulk fixes. Exclusions/waivers only with explicit user
approval, recorded with the reason. A clean run you can quote (error/
warning counts from the tool) is the only acceptable "passes" claim.

## Checklist
- [ ] Reproduce with `erc_lite`/`drc_lite` first (fast), then kicad-cli
- [ ] Fix root cause (net name typo, missing connection), not the symptom
## Common failures
- Renaming a net: `rename_net` renames on the PCB only — rename in
  the schematic too (labels), or parity breaks.
- Clearance violations from pour too close to pads — check zone settings.
## Verification
Zero errors in authoritative ERC/DRC when KiCad exists; otherwise
state clearly that only headless gates ran.
