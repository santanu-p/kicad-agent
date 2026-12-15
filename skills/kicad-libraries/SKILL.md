---
name: kicad-libraries
description: >-
  KiCad symbol and footprint libraries via the kicad-agent MCP tools:
  searching installed libraries, creating datasheet-driven symbols
  (.kicad_sym) and footprints (.kicad_mod in .pretty), pin/pad mapping,
  and land-pattern verification. Use when a part is missing from
  libraries, a custom footprint is needed, or pinouts must be verified.
---

# KiCad libraries

## Search before creating
`search_symbols` / `search_footprints` scan installed KiCad libraries
(plus `extra_dirs`, `KICAD_SYMBOL_DIR`, `KICAD_FOOTPRINT_DIR`). Prefer
official library parts — reviewed geometry beats generated geometry.
Report exact `lib_id`s found; if libraries are absent (no KiCad
installed), say so and create project-local parts instead.

## Creating symbols
`create_symbol` builds a box symbol from a pin list. Requirements:
- Pin numbers/names/types transcribed from the datasheet pin table —
  cite the datasheet in the `Datasheet` field.
- Electrical types correct (power_in/out, input, output, bidirectional,
  passive, no_connect) so ERC means something.
- Default footprint set to the intended land pattern.
- Multi-unit parts (opamps, logic): this generator makes single-unit
  symbols; note that limitation and split manually in KiCad if needed.

## Creating footprints
`create_footprint` writes a `.kicad_mod` into a `.pretty` library from
explicit pads: number, x/y (mm, origin at part center unless datasheet
says otherwise), w/h, type (smd/thru_hole), drill. Transcribe the
datasheet *recommended land pattern*, not the package outline. Check:
pad 1 location/orientation, pitch, thermal/exposed pad (number it as
the datasheet does, often the highest number or "EP"), courtyard and
silkscreen are auto-generated rectangles — refine in KiCad for
production. For standard packages (0603, SOIC, QFN...) prefer official
library footprints; generated ones are for genuinely custom parts.

## Verification habit
After creating: `sexpr_validate` the file, `search_*` to confirm it is
discoverable, place it (`add_component`/`add_footprint`), and run
`design_review`. Pin-to-pad mapping check: every symbol pin number has
exactly one footprint pad with the same number — state this check
explicitly in your report; mismatches here scrap boards.

## Parametric footprints
`generate_footprint` creates SOIC/QFN/DIP/SOT-23 .kicad_mod files
from pin count/pitch/body — verify against the datasheet land
pattern before ordering.

## Checklist
- [ ] Search installed libraries before generating anything
- [ ] Generated footprints verified against datasheet land pattern
## Common failures
- Generic pad layouts ordered as production footprints.
- Pin numbering mirrored (top vs bottom view) — check pin 1 marker.
## Verification
Generated `.kicad_mod` pad count/positions match the datasheet
  drawing (inspect the file / `search_footprints`); `get_footprint`
  reads a footprint placed on a PCB by reference.
