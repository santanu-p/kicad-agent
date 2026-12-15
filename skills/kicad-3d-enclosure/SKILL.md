---
name: kicad-3d-enclosure
description: 3D design for PCB projects — board STL export, parametric enclosure generation (OpenSCAD, FreeCAD, SolidCraft, Blender), and enclosure fit checks. Use when the user wants an enclosure/case, 3D preview, render, or mechanical fit verification.
---

# 3D enclosure design

## Tools (cad3d toolset)
- `cad3d_status` — which of FreeCAD/OpenSCAD/SolidCraft/Blender/kicad-cli
  are installed. Generation works without any of them.
- `export_board_stl` — PCB slab + component boxes (typical heights).
  Import into SolidCraft (opens STL/STEP), FreeCAD, or a slicer.
- `generate_enclosure` — fitted enclosure from board outline +
  mounting holes: base/lid STL (3D-print ready), parametric
  `enclosure.scad` (OpenSCAD), `enclosure_freecad.py` (FreeCAD Part
  solids → STEP), `enclosure_solidcraft.json` (parameters + MCP
  workflow for SolidCraft's own MCP server).
- `export_blender_scene` — from-scratch Blender bpy script: board,
  components, enclosure, materials, camera; `render=true` renders
  headless when Blender is installed.
- `enclosure_fit_check` — tallest parts vs inner height, with margin.

## Workflow
1. `enclosure_fit_check` first if a case already exists.
2. `generate_enclosure` with wall/clearance/standoff for the process
   (FDM: wall ≥2mm; connector cutouts are auto-detected for edge
connectors — verify size/position against the real part).
3. Parametric changes belong in the .scad/FreeCAD script, not the STL.
4. Verify tall-part heights against datasheets; keyword heights are
   typical values only. Connector/LED/button apertures must be added
   in CAD before printing a final case.

## Cutouts and vents
`generate_enclosure` auto-detects edge connectors (J/P within 8mm of
an edge) and cuts wall openings for them in STL/OpenSCAD/FreeCAD;
`vents=true` adds lid vent slots. Verify cutout size against the
real connector before printing.

## Lid styles and STEP
`lid_style=screw` adds corner M3 bosses; `lid_style=snap` adds
snap-fit clips. `export_enclosure_step` writes native STEP AP214
(faceted B-rep) with no FreeCAD needed.

## Checklist
- [ ] `enclosure_fit_check` margin positive; tallest parts verified
- [ ] Connector cutouts aligned; vents where heat is
- [ ] Lid style chosen (screw bosses vs snap clips)
## Common failures
- Keyword component heights trusted for tall parts — measure real ones.
- Printing before eyeballing STL/STEP in a viewer.
## Verification
Open STL/STEP/PNG render and eyeball fit before printing.
