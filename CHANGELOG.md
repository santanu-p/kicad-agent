# Changelog

## 2.8.0 — final verification fixes (143 tools, 79 tests)
Four max-reasoning reviewers. preflight_check now requires a PCB
and gates BOM readiness; ERC/DRC require recognized KiCad report
structure; design_review surfaces geometry-check failures as
errors (fail closed). README quickstart/clone/npx wording fixed;
skills argument table + replace_existing/add_zone warnings;
branch renamed master->main; discussion template slug q-a;
release zip exclusions hardened; broken npm test script removed;
.gitignore completed.

## 2.7.0 — bounds, rename safety, npx-without-npm (143 tools, 77 tests)
- Numeric bounds: SPICE dc/ac/tran sweeps, stitching spacing,
  panelize rows/cols/spacing, PNG width — no more hangs/OOM.
- rename_net scoped to net declarations/references only (never
  silkscreen/values) and refuses merging into an existing net.
- panelize regenerates UUIDs for cloned boards.
- DSN export no longer crashes with zero routable nets.
- Distribution decision: no npm publish; npx runs from GitHub
  (`npx -y github:santanu-p/kicad-agent`) or a local tarball.
- Full GitHub open-source infrastructure: CI (permissions +
  concurrency), CodeQL, PR checks (secret/path scan, changelog,
  TOOLS sync), tag-triggered release workflow (zip + tarball +
  SHA256SUMS), Dependabot, issue/discussion/PR templates,
  CODEOWNERS, CODE_OF_CONDUCT, funding placeholder, README badges,
  repo-settings checklist in RELEASING.md.

## 2.6.0 — final review fixes (143 tools, 74 tests)
Four max-reasoning reviewers (code/docs/skills/packaging). Fixed:
installer --skills+--write now compose (quickstart actually
connects); hierarchical sheet-name sandbox traversal; .tmp/.bak
symlink safety + unique tmp files; manufacturing_package verifies
Gerber/drill/position files exist before fab_ready; HTTP transport
rejects cross-origin/non-JSON/oversized requests; Freerouting
requires exit 0; net-class width_mm alias honored (was silently
ignored); stale README versions; ngspice wording; argument
conventions corrected; docs/README.md index added.

## 2.5.0 — CI hardening + release kit refresh (143 tools, 71 tests)
- CI: TOOLS.md drift check, manifest version-consistency check,
  npx launcher smoke test, npm tarball bytecode check.
- Release kit regenerated at current version (was stale v1.4.3).

## 2.4.0 — input validation + coverage (143 tools, 71 tests)
- call_tool now type-validates arguments against tool schemas
  (clear errors instead of tracebacks/silent misbehavior).
- Coverage: smoke tests for previously untested core tools and a
  fake kicad-cli ERC test (report parsing + passed logic).

## 2.3.0 — documentation overhaul (143 tools, 68 tests)
Four max-reasoning review agents audited README/docs/skills/
examples+release. README rewritten as a complete user guide
(quickstart, install routes, per-client connect, usage, spec
example, tool catalog, skills table, configuration, security,
troubleshooting, FAQ). New docs: SPEC, CONFIGURATION, SIMULATION,
RELEASING, SECURITY; scripts/gen_tools_doc.py regenerates TOOLS.md
(fixes stale Mutates column); ARCHITECTURE module map completed;
examples README corrected; stale skill guidance fixed (pour layers,
diff-pair tuning, cutouts, rename_net scope); agents expanded.

## 2.2.0 — final review fixes (143 tools, 68 tests)
Four parallel review agents audited code/docs/packaging/tests.
Fixed: ERC/DRC no longer report passed when kicad-cli failed (stale
reports deleted); Freerouting never imports a stale SES; sandbox
name traversal in create_footprint/spec generation; SPICE value
parsing (1M=mega, 1m=milli, 4k7, 1e3); risk_register connector
check argument; writer tools correctly marked mutating; AO3400
template pinout (G=1,S=2,D=3); stale tool counts in manifests/
docs; .npmignore excludes __pycache__.

## 2.1.0 — revision notes + risk register (143 tools)
- revision_notes: parts added/removed/changed, moves, track deltas.
- risk_register: ranked risks with mitigations (BOM, connectors,
  review errors, high-voltage nets).
- 143 tools, 64 tests.

## 2.0.0 — project health dashboard + full audit (141 tools)
- project_health: 0-100 score + next actions from preflight,
  visual check, BOM health and board stats (buck board: 97).
- Full audit + clean-room verification for the 2.0 release.
- 141 tools, 11 toolsets, 13 skills, 63 tests.

## 1.9.0 — bring-up plan + assembly guide (140 tools)
- bringup_plan: continuity checks, current-limited first power,
  per-power-net measurements (verified VIN/VOUT on buck board).
- assembly_guide: staged soldering order + polarity warnings.
- 140 tools, 62 tests.

## 1.8.0 — schematic visual + HTML design report (138 tools)
- render_schematic_svg: component/wire schematic render.
- design_report: one HTML file with board PNG, schematic SVG,
  review findings and BOM (verified on buck board: pass/pass).
- 138 tools, 61 tests.

## 1.7.0 — improved skills/workflows + visual verification (136 tools)
- Skills: master playbooks (new board / modify / debug / release)
  with exact tool sequences; every skill gained checklist, common
  failures and verification sections.
- render_pcb_png: stdlib PNG board render (tracks/pads/vias/zones).
- visual_check: PNG+SVG render + visual sanity warnings/verdict.
- 136 tools, 60 tests.

## 1.6.0 — parametric footprints, cost estimate, BOM import (134 tools)
- generate_footprint: SOIC/QFN/DIP/SOT-23 .kicad_mod from pin
  count/pitch/body (verify land pattern before ordering).
- cost_estimate: user-supplied prices + PCB cost by quantity.
- import_bom_csv: assign MPN/LCSC fields from CSV (dry-run default;
  verified ready_to_order flips true).
- 134 tools, 59 tests.

## 1.5.0 — faster & easier MCP server (131 tools)
- doctor: one-call environment diagnosis (version, Python, optional
  software, sandbox, self-check).
- batch_call: several tools in one MCP request, per-call results.
- mtime parse cache: repeated analysis on unchanged boards skips
  re-parsing (~2x faster summaries measured; server import ~60ms).
- 131 tools, 58 tests.

## 1.4.5 — connecting optional tools documentation
- README: how to connect KiCad, Freerouting, ngspice, KiCad IPC,
  FreeCAD, OpenSCAD, SolidCraft and Blender (PATH detection, env
  vars KICAD_CLI/FREEROUTING_BIN/KICAD_API_*, verification).

## 1.4.4 — software requirements documentation
- README: full software-requirements table — Python 3.10+ required;
  Node (npx), KiCad, Freerouting, ngspice, kicad-python, FreeCAD,
  OpenSCAD, SolidCraft, Blender optional with what each unlocks and
  what happens without it.

## 1.4.3 — npx distribution
- `npx kicad-agent-mcp` runs the server with no clone: package.json
  + Node launcher that finds Python 3.10+ (KICAD_AGENT_PYTHON
  override) and execs the bundled zero-dependency sources.
  Verified via npm pack + npx from the tarball (129 tools).

## 1.4.2 — setup documentation
- README: full step-by-step setup & connect guide (prerequisites,
  verify, per-client installer commands, ChatGPT/Codex plugin
  upload, manual MCP config, pip install, first design,
  troubleshooting).

## 1.4.1 — plugin manifest author field
- Added required `author` to .codex-plugin/plugin.json and the other
  plugin manifests (ChatGPT/Codex upload validation).

## 1.4.0 — preflight gate, test points, CI (129 tools)
- preflight_check: design review + DRC-lite + connector check + BOM
  health in one verdict (buck board: pass, 14/16 orderable noted).
- add_test_points, add_silkscreen_labels for bring-up finishing.
- GitHub Actions CI workflow (Python 3.10-3.13, tests + install).
- 129 tools, 57 tests.

## 1.3.1 — Codex/ChatGPT plugin manifest fix
- Added required `interface` object (displayName, shortDescription,
  longDescription, developerName, category, capabilities) to
  .codex-plugin/plugin.json and the other plugin manifests, fixing
  the upload validation error on ChatGPT/Codex.

## 1.3.0 — screw bosses/snap-fit, native STEP, more templates (126 tools)
- Enclosure lid_style: screw (corner M3 bosses) or snap (clips).
- export_enclosure_step: native STEP AP214 faceted B-rep, no
  FreeCAD required. Verified on buck enclosure (900 faces).
- Templates: LM2596 buck converter, ESP32-WROOM breakout (6 total).
- 126 tools, 56 tests.

## 1.2.0 — independent full package polish
- Audit pass: README corrected (13 skills, cad3d toolset), every one
  of the 125 tools now covered by a skill, docs/manifests in sync.
- Verified standalone: clean-room unzip -> full test suite + MCP
  server + installer; pip install of the server package.
- Package is self-contained (server, skills, agents, examples,
  tests, installer, client manifests); KiCad/Freerouting/FreeCAD/
  SolidCraft/Blender remain optional external unlocks.

## 1.1.0 — enclosure cutouts/vents + design templates (125 tools)
- generate_enclosure auto-detects edge connectors and cuts wall
  openings (STL/OpenSCAD/FreeCAD); vents=true adds lid vent slots.
  Verified on buck board: J1 left / J2 right cutouts detected.
- list_templates / create_from_template: LED indicator, AMS1117
  LDO, sensor divider, MOSFET switch starter projects.
- 125 tools, 55 tests.

## 1.0.0 — 3D design toolset (123 tools, 13 skills)
- New cad3d toolset interoperating with SolidCraft, FreeCAD,
  OpenSCAD and Blender instead of reimplementing a B-rep kernel:
  export_board_stl, generate_enclosure (base/lid STL + parametric
  OpenSCAD + FreeCAD Python/STEP script + SolidCraft handoff JSON
  with MCP workflow), export_blender_scene (from-scratch bpy scene
  script, headless render when Blender installed),
  enclosure_fit_check, cad3d_status.
- Verified on the LM2596 buck board: 70x45mm board -> 76x51x19.6mm
  enclosure, standoffs at the 4 mounting holes.
- New kicad-3d-enclosure skill (13th). 123 tools, 53 tests.

## 0.9.0 — temperature/sensitivity/power (118 tools)
- temperature_sweep: probe vs -40..125C with Is(T) bandgap physics
  (LED Vf falls with temperature, verified), resistor tempco,
  warm-started Newton walk.
- sensitivity_analysis: rank parts by probe influence.
- power_budget: rail currents/power + battery runtime estimate.
- connector_check: J/P pinouts, unconnected/missing-ground/parity.
- 118 tools, 51 tests.

## 0.8.0 — engineering calculators (114 tools)
- worst_case_analysis: tolerance-corner extremes (full 2^n or
  sensitivity-directed) with producing corners. Verified divider
  2.375/2.625V at +/-5%.
- thermal_estimate: per-part dissipation from operating point +
  package thetaJA junction estimate, hottest part flagged.
- creepage_clearance: IEC 60664-1 simplified estimate by voltage/
  pollution/insulation, with explicit safety-verification caveat.
- via_check: annular ring + rough current capacity + parallel count.
- drc_suggestions: review findings mapped to concrete fixes/tools.
- Simulation/EMC/review skills updated. 114 tools, 49 tests.

## 0.7.0 — opamp/comparator models, Monte Carlo, impedance, fab presets
- SPICE engine: behavioral opamps (GENERIC_OPAMP/LM358/LM741/TL072/
  NE5532/MCP6002) and comparators (GENERIC_COMPARATOR, LM393/LM339
  open-collector, TLV3501 push-pull + hysteresis). Pins
  1=IN+ 2=IN- 3=V+ 4=V- 5=OUT. Saturating VCVS branch (gain, Vos,
  rail headroom, Rout, soft current limit), single-pole GBW in
  AC/tran, slew limiting, gain-stepping homotopy, convergence now
  reported instead of returning unconverged numbers. Verified:
  LM358 gain-11 amp 2.182V (Vos), saturation 3.46V on 5V, AC -3dB
  ~90kHz (GBW/gain), slew ~0.49V/us; LM393 0.146V low / 5.0V
  pulled-up; TLV3501 hysteresis threshold ~2.503V on 2.5V ref.
- monte_carlo tool: seeded tolerance analysis over R/C/L
  (uniform/gaussian, per-ref/prefix/default %), op/dc-point/
  tran-final, mean/std/percentiles/yield vs limits. Verified vs
  analytic divider spread (std 0.0515 vs 0.0510 predicted).
- impedance_calculator tool: microstrip Hammerstad-Jensen,
  stripline + differential IPC-2141, width solve for target
  Z0/Zdiff, delay/capacitance. Verified: 3mm on 1.6mm FR4 =
  50.05 ohm; 50 ohm on 0.2mm dielectric = 0.332mm. Estimate only —
  confirm controlled impedance with the fab stackup.
- list_fab_presets/apply_fab_preset tools: JLCPCB standard/4-layer,
  PCBWay, generic conservative presets write Default net class +
  board DRC minima into .kicad_pro (dry_run, preserves other
  classes, optional Power class). Conservative published-process
  figures; verify with the fab before ordering.
- Simulation/signal-integrity/manufacturing/workflow skills updated;
  README skill/tool/test counts corrected. 109 tools, 12 skills,
  47 tests.

## 0.6.0 — transistor simulation, length tuning, panelization
- SPICE engine: BJT Ebers-Moll (2N2222/2N3904/BC547/2N3906/BC557)
  and MOSFET level-1 (2N7000/AO3400/IRF540/AO3401) approximate
  models, numeric-Jacobian Newton stamps, step limiting. Pin order
  Q=C,B,E M=D,G,S. Verified: 2N3904 switch Vbe 0.71V, Vce(sat)
  0.075V; 2N7000 switch on.
- tune_net_length serpentine meander for diff-pair skew.
- panelize rows x cols panel replication with panel outline.
- courtyard_check placement collisions, thermal_vias arrays,
  assembly_drawing SVG with pin-1 markers.
- Simulation/signal-integrity/manufacturing skills updated.
  105 tools, 12 skills, 43 tests.

## 0.5.0 — SPICE simulation, stackup/planes, hierarchy (100 tools)
- spice_simulate: built-in zero-dependency MNA engine — operating
  point, DC sweep, transient (backward Euler), AC (dB/phase) for
  R/C/L/V/I + Shockley diodes/LEDs/zener with approximate built-in
  models (spice_models); ngspice deck passthrough when installed.
  Transistors/ICs excluded with warnings, never faked. Verified:
  LED Vf 2.11V, RC tau transient, -3dB at 159Hz for 1k/1u.
- export_spice netlist; sources dc/pulse/sin/ac, net-keyed rails.
- 2/4/6-layer stackup: spec board.layers/thickness/power_plane_net,
  inner GND plane (In1, +In4), DSN power-type plane layers;
  get_stackup/set_stackup convert existing boards. Verified 4-layer
  Freerouting + drc_lite pass.
- add_stitching_vias (clearance-aware grid), set_title_block.
- Schematic hierarchy: spec sheets -> sub-sheet files, hierarchical
  labels + sheet pins for crossing nets, global power labels.
- 12th skill kicad-simulation; workflow/EMC/schematic skills updated.
  100 tools, 41 tests.

## 0.4.0 — net classes, 16 new tools, signal-integrity skill
- Net classes end-to-end: spec `net_classes` -> .kicad_pro
  net_settings (assignments + patterns) -> per-class Specctra DSN
  rules/via padstacks. Verified with real Freerouting on the buck
  board: Power nets routed 0.6mm, Signal 0.25mm, 0 unrouted,
  drc_lite pass. New get_net_classes/set_net_classes tools.
- 16 new tools (93 total): net_length_report (diff-pair skew),
  erc_lite, drc_lite, board_statistics, schematic_netlist,
  power_tree, search_design, compare_designs, align_footprints,
  add_fiducials, add_keepout, rename_net, measure,
  export_design_json, get/set_net_classes.
- Generated schematics now include power symbols (#PWR) for power
  nets; schematic netlist extraction is geometric (pins/wires/labels).
- 11th skill kicad-signal-integrity; workflow/schematic/layout/
  review/manufacturing/EMC skills updated for the new tools.
  37 tests.

## 0.3.0 — connectivity/clearance gates, real pads, auto-place
- True airwire connectivity: pads/segments/vias/zones unioned by
  geometry per net (`connectivity_report` rewritten; islands,
  unconnected groups, per-net track length). Caught a real flaw in
  our own boards: SMD GND pads vs single-layer pour — generator now
  pours GND on F.Cu+B.Cu, example/buck boards fixed and re-verified
  (0 airwires).
- Clearance DRC-lite (`clearance_check`, review rule PCB-010):
  different-net copper gap model catches shorts (error) and
  <0.2mm violations (warning) headless. It flagged 5 shorts in the
  old Manhattan-routed example; example re-routed with Freerouting.
- Real pad geometry: spec `pads` documented/validated and
  `footprint_file` (.kicad_mod) embedding; `pad_geometry` in the
  generate result marks every component spec/footprint_file/generic.
- `auto_place` force-directed placement with MST wirelength
  before/after (42% improvement on the example grid), connector fixing.
- `render_pcb_svg` preview and `export_jlcpcb` BOM+CPL headless
  (missing LCSC flagged, never invented).
- 10th skill kicad-emc-power; workflow/review/manufacturing skills
  updated with the new gates. 77 tools, 32 tests.

## 0.2.0 — Freerouting autorouter + IPC live editing
- Autorouter toolset (4 tools): `autorouter_status`, `export_dsn`,
  `import_ses`, `route_autorouter`. Headless Specctra DSN export
  (zones as planes, protected existing wiring, ignore-nets), Freerouting
  discovery (native CLI binary / jar+Java / Docker-Podman) with legacy
  flag fallback, SES import with KiCad replace-unlocked semantics,
  post-route design review. Verified end-to-end against real
  Freerouting 2.6.0 CLI: example board routed 0 unrouted / 0 violations.
- IPC toolset (10 tools): `ipc_status`, `ipc_board_info`,
  `ipc_list_footprints`, `ipc_move_footprints`, `ipc_add_track`,
  `ipc_add_via`, `ipc_remove_tracks`, `ipc_refill_zones`,
  `ipc_selection`, `ipc_save_board` (confirm-gated). Live editing in
  KiCad 9/10 via optional `kicad-python` (kipy, `pip install
  kicad-agent-mcp[ipc]`); batch edits are single undo steps; structured
  setup guidance when kipy/KiCad/board is absent. API shapes verified
  against kicad-python 0.9.3 offline; live-server path needs a running
  KiCad to prove.
- 73 tools / 10 toolsets; 9th skill (kicad-autorouting-ipc); 27 tests
  (incl. real Freerouting SES fixture + fake-kipy live-edit tests).

## 0.1.0 — first release
- 59 MCP tools in 8 toolsets (core, project, generate, schematic, pcb,
  library, analysis, export) over stdio + HTTP JSON-RPC, zero dependencies.
- Headless KiCad 8-format S-expression engine: author/edit/review
  .kicad_sch and .kicad_pcb with no KiCad installed; atomic writes, .bak
  backups, dry-run, KICAD_MCP_ROOT sandbox.
- Structured spec -> schematic + PCB generation with fail-closed review.
- kicad-cli bridge: ERC, DRC (+parity), Gerber, drill, position, netlist,
  STEP, PDF/SVG; honest structured errors when KiCad is absent.
- Design review heuristics with stable rule IDs (SCH/PCB/X), BOM +
  orderability, connectivity report, manufacturing package zip.
- 8 bundled skills, 2 agents, Claude Code / Codex / generic plugin
  manifests, KiCad PCM action plugin, install script for
  Claude Code / Codex / Cursor / VS Code / generic MCP clients.
- 19 end-to-end tests (protocol, generation, routing loop, BOM, package,
  libraries, sandbox) — no KiCad required.
