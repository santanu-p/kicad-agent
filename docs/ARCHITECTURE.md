# Architecture

## Layers

```
AI agent (Claude Code / Codex / Cursor / any MCP client)
        │  MCP JSON-RPC (stdio | HTTP)        skills/ teach the workflow
┌───────▼──────────────────────────────────────────────────────────────┐
│ server.py   protocol: initialize, tools, resources, prompts,         │
│             toolset load/unload + list_changed, CLI parity           │
│ tools.py    143 tools / 11 toolsets, schemas, dry_run, backups        │
├──────────────────────────────────────────────────────────────────────┤
│ spec_gen.py   structured IR -> schematic + PCB (deterministic)       │
│ design_templates.py  6 starter templates                             │
│ review.py     heuristics + rule IDs, parity, BOM, connectivity       │
│ analysis.py   net lengths, ERC/DRC-lite, power tree, compare         │
│ engineering.py thermal, creepage, via, worst-case, sensitivity      │
│ impedance.py  microstrip/stripline/differential estimates            │
│ fab.py        JLCPCB/PCBWay design-rule presets                      │
│ spice.py      built-in SPICE engine + behavioral models              │
│ geometry.py   board model, connectivity, clearance, SVG render       │
│ netclasses.py net classes spec -> .kicad_pro -> DSN rules            │
│ visual.py     PNG board render + visual_check                        │
│ report.py     schematic SVG + HTML design report                     │
│ cad3d.py      STL/STEP/OpenSCAD/FreeCAD/SolidCraft/Blender           │
│ templates.py  KiCad 8 file/symbol/footprint generators               │
│ kicad_files.py parsing/summaries, atomic writes, path sandbox, cache │
│ sexpr.py      S-expression parser/serializer (KiCad style)           │
│ cli_bridge.py kicad-cli discovery + ERC/DRC/export                   │
│ specctra.py   DSN export / SES import (Freerouting interchange)      │
│ freerouting.py autorouter discovery (binary/jar/Docker) + pipeline  │
│ ipc.py        KiCad IPC live editing via optional kipy              │
└───────┬──────────────────────────────────────────────────────────────┘
        ▼
.kicad_pro/.kicad_sch/.kicad_pcb files  +  kicad-cli (when installed)
```

## Key decisions

1. **Files are the interface.** KiCad formats are S-expressions; editing
   them headless works in CI, containers and agent sandboxes where no GUI
   or IPC endpoint exists, and every change is a reviewable diff. Live IPC editing (KiCad 9/10, 10 `ipc_*` tools) complements
   file editing when the GUI is running; when it is not, that is
   reported, not faked.
2. **The model writes IR, code writes syntax.** Spec JSON in, valid
   KiCad out. Pin/pad geometry, UUIDs, grid snapping and net IDs are
   deterministic — the failure mode of LLM-authored S-expressions is
   designed out.
3. **Fail-closed gates.** Review verdicts, ERC/DRC and `fab_ready` only
   pass on evidence. Missing kicad-cli yields structured errors listing
   exactly what could not be verified.
4. **Zero dependencies (core).** Stdlib-only Python removes the install matrix
   (Node + Python + SWIG builds) that makes other KiCad MCP servers
   fragile across KiCad versions. Protocol is implemented directly
   (2025-06-18 / 2025-03-26 / 2024-11-05 negotiation).
5. **Toolsets on demand.** 143 tools are manageable, but agents can unload
   toolsets (`KICAD_MCP_TOOLSETS`, `load_toolset`) to save context;
   `search_tools` provides keyword discovery either way.
6. **Safety defaults.** Atomic writes + `.bak`, `dry_run` previews,
   snapshot checkpoints, optional `KICAD_MCP_ROOT` sandbox, no network
   calls, no telemetry, HTTP transport binds localhost only.

## Extension points

- New tool: add a `@tool(...)` handler in `tools.py`, regenerate
  `docs/TOOLS.md` (`python3 scripts/gen_tools_doc.py`), add a test,
  mention it in a skill.
- New review rule: `review.py` with the next stable ID in its family.
- Real library symbols/footprints: `search_symbols`/`search_footprints`
  already read installed KiCad libraries; embedding exact library
  geometry into generated designs is the natural next step.
- IPC schematic editing: kipy's schematic API behind `ipc_sch_*` tools,
  mirroring the board tools.
