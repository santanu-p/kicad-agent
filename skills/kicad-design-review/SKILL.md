---
name: kicad-design-review
description: >-
  Design review and audit of KiCad projects: schematic/PCB heuristics with
  stable rule IDs, schematic-to-PCB parity, connectivity, BOM health, and
  ERC/DRC interpretation. Use for "review my board", "check this design
  before I order", pre-fab audits, and analyzing someone else's KiCad
  project. Read-only by default — findings first, edits only on request.
---

# KiCad design review

## Method
1. `project_info` — what exists (sch/pcb pair? board size? counts?).
2. `design_review` — headless heuristics, verdict pass/warning/fail.
3. `cross_check_sch_pcb` — parity (missing parts, footprint/value drift).
4. `connectivity_report` — unrouted / single-pad nets.
5. `bom_health` — orderability.
6. `erc_run` / `drc_run` when kicad-cli exists — authoritative checks.
   If it does not, state that ERC/DRC were *not run*; heuristics are a
   subset, never a substitute claim.

## Rule IDs (design_review)
Schematic: SCH-001 duplicate refs, SCH-002 unannotated, SCH-003 missing
footprint, SCH-004 generic value, SCH-005 IC without datasheet,
SCH-006 single-use net label (typo/dangling), SCH-007 ICs but no caps,
SCH-008 DNP list.
PCB: PCB-001 duplicate footprint refs, PCB-002 no outline, PCB-003 parts
outside outline, PCB-004 likely overlaps, PCB-005 single-pad nets,
PCB-006 unrouted nets, PCB-007 pads without nets, PCB-008 GND without
pour, PCB-009 no silkscreen.
Parity: X-001 in sch not PCB, X-002 on PCB not sch, X-003 footprint
drift, X-004 value drift.

## Reporting
Group by severity; every finding gets rule ID + evidence (refs/nets).
Separate **must fix before fab** (errors, unrouted, parity, outline)
from **should fix** (warnings) and **notes** (info). Add engineering
judgment the heuristics cannot: power tree sanity, decoupling adequacy,
connector pinout vs cable, regulator feedback math, LED resistor math,
pull-up presence, crystal load caps, protection on exposed pins —
computed from actual values in the design, with the math shown.
Label confidence: verified from files / inferred / needs datasheet.

## Boundaries
Read-only unless the user asks for fixes. When fixing: snapshot first,
fix by rule ID, re-run the same review and show the delta. Never
downgrade a finding to make the verdict pass.


## Connectivity & clearance gates (v0.3)
- `PCB-006` now counts true airwires (geometric islands per net), not
  just "net has tracks". GND airwires usually mean SMD pads vs a
  single-layer pour — add the pour on the pads' layer or stitch vias.
- `PCB-010` is clearance DRC-lite: gap ~0 between different nets is a
  short (error); <0.2mm is a warning. Zones are not checked; KiCad
  DRC remains authoritative.
- Always report airwire count, clearance count and verdict together.

## One-verdict gate
`drc_lite` combines airwires + clearance + PCB review rules;
`erc_lite` is the schematic counterpart. Report both verdicts with
counts; neither replaces KiCad ERC/DRC when kicad-cli is available.

## Fix suggestions
`drc_suggestions` maps every review finding to a concrete fix and
the tool that applies it — work the list top-down, re-run until pass.

## Connectors
`connector_check` lists every J/P pinout and flags unconnected
pins, missing ground, sch/PCB pin-count mismatch.

## Checklist
- [ ] Work findings top-down by severity; re-run until pass
- [ ] Every warning either fixed or explicitly accepted with a reason
## Common failures
- Treating headless review as ERC/DRC — it is heuristics, say so.
- Ignoring X-* parity findings; they mean sch/PCB have drifted.
## Verification
`preflight_check` verdict pass; visual_check reviewed by a human/agent eye.

## Risks & revisions
`risk_register` ranks design risks with mitigations;
`revision_notes` writes the human changelog between two revisions.
