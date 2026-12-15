---
name: kicad-manufacturing
description: >-
  Manufacturing outputs for KiCad boards via the kicad-agent MCP tools:
  Gerbers, drill files, pick-and-place, BOM, STEP, PDF/SVG, and the
  gated manufacturing_package zip for fab houses like JLCPCB/PCBWay.
  Use for "export gerbers", "prepare for JLCPCB", fab release, assembly
  files, and ordering preparation.
---

# KiCad manufacturing release

## Release gates (in order, fail-closed)
1. `design_review` verdict is not `fail`.
2. `erc_run` + `drc_run` pass — or kicad-cli absence is explicitly
   reported and the user accepts releasing without them (they should
   not for a paid order).
3. `connectivity_report`: no unrouted nets.
4. `bom_health`: orderable, or blockers listed for the user.
5. Only then `manufacturing_package`.

## Outputs
`manufacturing_package` zips Gerbers + drill + position CSV + BOM +
design-review JSON when kicad-cli exists; without it, it packages BOM +
review + design files and lists gerbers/drill/position as missing with
`fab_ready: false`. Individual exports: `export_gerbers`,
`export_drill`, `export_position`, `export_schematic_pdf` (pdf/svg),
`export_pcb_pdf`, `export_netlist`, `export_step`.
Report `fab_ready`, `included`, `missing`, and the zip path verbatim.

## Fab-house notes
- JLCPCB/PCBWay accept the Gerber+drill zip directly; assembly also
  needs BOM (with LCSC part numbers for JLCPCB) + position/CPL file.
  Our BOM CSV carries MPN/LCSC columns when fields are set — fill them
  via `edit_component` fields before release.
- Board specs to confirm with user: layers, thickness (1.6mm default),
  finish (HASL/ENIG), mask/silk colors, impedance control if any.
- DNP parts: excluded from assembly; confirm BOM DNP column intent.
- Panelization, fiducials, tooling holes: assembly-house requirements;
  generated mounting holes are not a substitute — flag if assembly is
  planned.

## Never
- Tell the user to order when `fab_ready` is false without naming why.
- Hand-edit Gerbers. Fix the design, re-export.
- Reuse a stale zip after design changes; re-run the package (it is
  timestamped) and quote the new path.


## JLCPCB assembly
`export_jlcpcb` writes BOM (Comment,Designator,Footprint,LCSC) + CPL
pick-and-place headless. Missing LCSC rows are flagged — resolve them
in the schematic fields, never invent part numbers. Verify CPL
rotation offsets per footprint against JLCPCB's library before
ordering assembly; generic footprints need real land patterns first.

## Assembly prep
Add `add_fiducials` (3, asymmetric) before SMT assembly orders and
re-run `drc_lite` + `export_jlcpcb` afterwards so CPL/BOM match the
final board.

## Panelization & assembly docs
`panelize` replicates the board into a rows x cols panel with panel
outline; add tabs/mouse-bites/tooling holes per fab rules before
ordering. `assembly_drawing` exports a reference/value/pin-1 SVG for
hand assembly. `courtyard_check` catches placement collisions and
`thermal_vias` adds via arrays under hot parts before release.

## Fab design-rule presets
`list_fab_presets` / `apply_fab_preset` set the Default net class
(recommended track/clearance/via) and board DRC minima in the
`.kicad_pro` for jlcpcb_standard, jlcpcb_4layer, pcbway_standard or
generic_conservative, preserving other classes. Apply early (before
routing), `dry_run` first, `add_power_class` when power nets exist.
Preset numbers are conservative standard-process figures of the
kind fabs publish — capabilities change with layers/copper/finish,
so verify against the fab's current capability page before
ordering and say so in the release report.

## Checklist
- [ ] `preflight_check` pass; `bom_health` ready_to_order
- [ ] Fab preset applied; fiducials + test points present
- [ ] `visual_check` eyeballed; assembly drawing generated
## Common failures
- Ordering with generic footprints / missing MPNs / no zone refill.
- Claiming fab_ready without kicad-cli Gerber/DRC.
## Verification
Manufacturing package contents listed; missing items named honestly.

## Assembly & bring-up
`assembly_guide` gives soldering order + polarity warnings;
`bringup_plan` gives the current-limited first-power checklist with
per-rail measurements. Never first-power from an unlimited supply.
