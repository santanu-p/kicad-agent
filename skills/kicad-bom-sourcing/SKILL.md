---
name: kicad-bom-sourcing
description: >-
  Bill of materials and component sourcing for KiCad designs via the
  kicad-agent MCP tools: grouped BOM generation, orderability checks,
  MPN/LCSC field management, DNP handling, and cost/stock readiness.
  Use for BOM export, "what parts do I need", sourcing, JLCPCB assembly
  prep, and component substitution questions.
---

# BOM & sourcing

## Source of truth
BOM data lives in schematic symbol fields: Reference, Value, Footprint,
plus `MPN`, `LCSC`, `Datasheet` custom fields. Fix data at the symbol
(`edit_component` fields), never by editing the exported CSV — the next
export would lose it.

## Workflow
1. `bom_generate` — grouped rows + CSV (references, value, footprint,
   lib_id, mpn, lcsc, datasheet, dnp, quantity).
2. `bom_health` — per-part blockers: no footprint, generic value,
   no MPN/LCSC (not orderable as-is).
3. Fill gaps: identify exact orderable parts matching value + footprint
   + voltage/tolerance needs; write `MPN` (and `LCSC` for JLCPCB
   assembly) back with `edit_component`. State assumptions (tolerance,
   voltage rating, dielectric) explicitly.
4. Re-run `bom_health` until `ready_to_order` or remaining blockers are
   user decisions (e.g. connector choice).

## Judgment calls to surface
- Generic passives (10k 0603) have many equivalents — pick a stocked,
  sane default and name it; do not block the BOM on commodity parts.
- ICs/connectors/crystals: exact MPN matters; verify package + pinout
  against the footprint in the design (kicad-libraries skill).
- DNP: confirm intent; DNP parts stay in BOM with dnp=true.
- Substitutions change footprint/pinout sometimes — re-run
  `design_review` + parity after any part swap.
- Pricing/stock: only quote numbers from a live source you actually
  checked in this session; otherwise say pricing was not checked.

## Cost & MPN import
`import_bom_csv` assigns MPN/LCSC from CSV (dry-run default);
`cost_estimate` totals user-supplied prices + PCB cost by quantity.
Prices are never invented.

## Checklist
- [ ] Every line has MPN (and LCSC for JLCPCB); quantities grouped
- [ ] `cost_estimate` with real quoted prices, missing prices listed
## Common failures
- Invented LCSC codes/prices — never; import from CSV instead.
- DNP parts silently included in order quantity.
## Verification
`bom_health` ready_to_order=true before claiming orderable.
