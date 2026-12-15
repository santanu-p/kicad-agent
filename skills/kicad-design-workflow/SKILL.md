---
name: kicad-design-workflow
description: >-
  End-to-end KiCad PCB design workflow for AI agents using the kicad-agent
  MCP server: requirements -> structured spec -> schematic -> PCB -> ERC/DRC
  -> routing -> BOM -> manufacturing package, with fail-closed quality gates
  at every stage. Use whenever the user wants a new board designed, a KiCad
  project created or continued, or asks "design a PCB that...". Triggers on
  .kicad_pro/.kicad_sch/.kicad_pcb, PCB design, circuit board, hardware
  prototype, schematic capture, board layout.
---

# KiCad design workflow (end to end)

You are the design engineer; the MCP tools are your hands. The server is
`kicad-agent-mcp` (143 tools, 11 toolsets). If tools are missing, call
`search_tools` / `load_toolset` first. If MCP is unavailable, the same
tools run via CLI: `kicad-agent-mcp call <tool> --args '<json>'`.

## Non-negotiable rules

1. **Never hand-write S-expressions.** Supply structured intent (spec JSON,
   tool arguments); the server owns KiCad file syntax.
2. **Fail-closed gates.** A stage that did not run did not pass. If
   `erc_run`/`drc_run` report kicad-cli missing, say so — do not claim
   ERC/DRC passed. `design_review` verdict `fail` blocks manufacturing.
3. **Datasheet truth.** Pin numbers/names and pad geometry come from the
   datasheet or the installed KiCad libraries (`search_symbols`,
   `search_footprints`), never from memory of "typical" parts. Flag any
   pin/pad you could not verify.
4. **Checkpoint before destructive edits**: `snapshot_project`. Mutating
   tools keep `.bak` files; preview risky edits with `dry_run` where supported (19 tools) or snapshot first.
5. **Honest limits.** Generated placement is a starting grid; Manhattan
   routing has no obstacle avoidance; generic footprints must be verified
   against the real land pattern before ordering.

## Workflow

### 0. Environment
`detect_kicad` — note whether kicad-cli exists (unlocks ERC/DRC/Gerber/
STEP) and where libraries live. Set expectations with the user up front.

### 1. Brief (before any file)
Confirm: function, power source/rails, interfaces/connectors, size limits,
mounting, quantity/manufacturing (hand-solder vs JLCPCB assembly), and
acceptance criteria. One short brief, user confirms, then build.

### 2. Spec, not spaghetti
Write the structured spec: components (reference, value, lib_id, footprint,
full pin list, MPN/LCSC fields) and nets as `REF.PIN` connections.
For real land patterns add per-component `pads` (explicit geometry) or
`footprint_file` (path to a .kicad_mod) — check `pad_geometry` in the
generate result and treat every `generic` entry as unverified.
`validate_spec` until valid; resolve every unconnected-pin warning
deliberately (connect it or accept the no-connect flag).

### 3. Generate
`design_from_spec` -> schematic (label connectivity) + PCB (placed
footprints, net-assigned pads, outline, mounting holes, GND pour).
Read the returned `design_review` and `honest_limits`.

### 4. Review loop
`design_review` -> fix every `error` (rule IDs tell you what/where) ->
re-run. Then `erc_run` + `drc_run` if available; fix, re-run. Iterate
until clean or until remaining items are consciously accepted by the user.

### 5. Layout & routing
Refine placement (`auto_place` for a force-directed start — fix
connectors with `fix_references` — then `move_footprint` /
`ipc_move_footprints` by hand for thermal/mechanical/decoupling),
then route: `route_autorouter` (Freerouting) for the full board,
`route_net_manhattan`/`add_track`/`add_via`/`add_zone` for surgical
work. Gates after routing, all three: `connectivity_report`
airwires = 0, `clearance_check` violations = 0, `design_review`
pass — then KiCad DRC if available. `render_pcb_svg` for a visual.
See kicad-autorouting-ipc and kicad-emc-power.

### 6. BOM & manufacturing
`bom_health` until orderable (or blockers listed), `bom_generate`,
then `manufacturing_package`. Report `fab_ready`, `included`, `missing`
exactly as returned. Never tell the user to order when `fab_ready` is
false without naming why.

## Existing projects
`project_info` -> `schematic_summary`/`pcb_summary` -> `design_review` ->
propose edits -> snapshot -> edit -> re-review. Cross-check parity with
`cross_check_sch_pcb` after any schematic change.

## Related skills
kicad-schematic, kicad-pcb-layout, kicad-design-review,
kicad-erc-drc-debugging, kicad-libraries, kicad-bom-sourcing,
kicad-manufacturing, kicad-autorouting-ipc, kicad-emc-power,
kicad-signal-integrity, kicad-simulation.

## v0.4 gates & tools
- Spec may carry `net_classes` (see kicad-signal-integrity); generated
  schematics include power symbols for power nets.
- After generate: `erc_lite` + `power_tree` sanity; after routing:
  `drc_lite` one-verdict gate, `net_length_report` for diff pairs.
- `search_design` to find parts/nets, `compare_designs` for revision
  diffs, `export_design_json` to recover a spec from an existing board.

## v0.5: stackup, hierarchy, simulation
- Spec `board.layers` 2/4/6 (+ `power_plane_net` for In2); inner GND
  plane on In1. `get_stackup`/`set_stackup` convert existing boards.
  Ignore only GND in the autorouter; route the power-plane net on
  outer layers too unless stitching vias connect its SMD pads.
- Spec `sheets` partitions components into hierarchical sub-sheets
  (crossing nets become hierarchical labels + sheet pins; power nets
  stay global).
- Verify analog intent with `spice_simulate` before layout
  (see kicad-simulation); `add_stitching_vias` after routing.

Mechanical: see kicad-3d-enclosure skill (board STL, parametric enclosure for OpenSCAD/FreeCAD/SolidCraft/Blender, fit check).

Starter templates: `list_templates` / `create_from_template`
(LED indicator, AMS1117 LDO, sensor divider, MOSFET switch, LM2596 buck, ESP32 breakout) —
generated projects are unrouted; simulate, route, review as usual.

## Server & project basics
`server_info` reports version/toolsets; `list_toolsets` /
`load_toolset` / `unload_toolset` manage on-demand toolsets.
`create_project`, `list_project_files`, `validate_project` handle
project scaffolding. `sexpr_query` inspects raw KiCad S-expressions
for debugging. `get_footprint` reads footprint details,
`list_tracks` lists routed segments, `set_title_block` sets
schematic title-block fields.

## Preflight
`preflight_check` aggregates design review + DRC-lite + connector
check + BOM health into one verdict — run it before
manufacturing_package. `add_test_points` / `add_silkscreen_labels`
finish a board for bring-up.

## Speed & ease
`doctor` diagnoses the environment in one call. `batch_call` runs
several tools in one MCP request — prefer it for independent checks
(preflight + statistics + status). Repeated analysis on an
unchanged board is served from an mtime cache.

## Playbooks (exact tool sequences)

### New board from a brief
1. `doctor` — know what optional software exists before promising ERC/Gerber.
2. `list_templates` — start from a template if one fits; else write a spec.
3. `validate_spec` -> `design_from_spec` (never hand-write S-expressions).
4. `spice_simulate` + `monte_carlo`/`worst_case_analysis` on critical nets.
5. `auto_place` -> `route_autorouter` (ignore plane nets) or manual routing.
6. Gates: `connectivity_report` airwires=0, `clearance_check`=0,
   `design_review` pass, `visual_check` pass + eyeball board.png.
7. `preflight_check` -> `manufacturing_package`; report fab_ready honestly.

### Modify an existing board
1. `snapshot_project` first. 2. `pcb_summary`/`schematic_summary` +
`schematic_netlist` to understand before touching. 3. Smallest edit
tools (`move_footprint`, `rename_net`, `add_track`...), snapshot first (dry_run where supported).
4. Re-run gates + `visual_check`; compare with `compare_designs`.

### Debug a failing board/design
1. `drc_suggestions` — findings mapped to fixes. 2. `erc_lite`/`drc_lite`
for fast headless signal; `erc_run`/`drc_run` when kicad-cli exists.
3. Simulation first for electrical questions (`sensitivity_analysis`
finds the part that matters), `thermal_estimate` for hot parts.

### Release for fabrication
`preflight_check` pass -> `bom_health` ready_to_order ->
`apply_fab_preset` -> `visual_check` eyeball -> `manufacturing_package`.
State plainly what was NOT verified (no kicad-cli = no authoritative
ERC/DRC/Gerber).

## Visual report
`design_report` produces one HTML file (board PNG, schematic SVG,
findings, BOM) — generate it at every milestone and before ordering;
`render_schematic_svg` for schematic-only eyeballing.

## Health dashboard
`project_health` = one-call score (0-100) + next actions. Run it at
session start on an existing project and before manufacturing.

## Setup & first use
Install: release zip/clone (Python 3.10+ only), pip, or npx once
published. Connect per client with `scripts/install.py`
(claude-code/codex/cursor/vscode/generic), install skills, restart
the client, verify with `doctor` (143 tools). Tools missing?
`search_tools` / `load_toolset`. Sandbox with `KICAD_MCP_ROOT`;
optional software env vars: `KICAD_CLI`, `FREEROUTING_BIN`.
Full guide: README "Installation" + "Connecting your AI client".
First board: template -> simulate -> autoroute -> gates ->
visual_check -> design_report.

## Argument conventions
Schematic/PCB edit tools take `path`; analysis/export take
`schematic`/`pcb`; project tools take `directory`; fab/net-class
tools take `project` (the `.kicad_pro` file). Only 19 tools accept
`dry_run` — otherwise `snapshot_project` before risky edits.
`doctor` is the canonical step 0 (full diagnosis);
`detect_kicad` is the narrower KiCad/Freerouting/IPC check.
