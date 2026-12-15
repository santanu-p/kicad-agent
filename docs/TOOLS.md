# Tool reference

143 tools in 11 toolsets. In-place editors write atomically and keep a timestamped `.bak`; 19 tools accept `dry_run=true` (for the rest, take a `snapshot_project` first). Toolsets can be loaded/unloaded at runtime (`load_toolset`/`unload_toolset`) or preselected with `KICAD_MCP_TOOLSETS=core,schematic,pcb`.

## core (11)

| Tool | Mutates | Description |
|---|---|---|
| `server_info` | no | Server version, toolsets, tool count, safety settings. |
| `detect_kicad` | no | Detect local KiCad install (kicad-cli, version, libraries, IPC socket) and what it unlocks. |
| `search_tools` | no | Keyword-search the tool catalog (name/description/toolset). |
| `list_toolsets` | no | List toolsets with tool counts and whether each is loaded. |
| `load_toolset` | no | Load one or more toolsets so their tools appear in tools/list. |
| `unload_toolset` | no | Unload toolsets (core always stays loaded). |
| `sexpr_validate` | no | Validate a KiCad S-expression file's syntax and report its type/version. |
| `sexpr_query` | no | Find nodes by head name in a KiCad file, e.g. all (zone ...) or (segment ...) nodes. Capped output. |
| `doctor` | no | One-call environment diagnosis: version, Python, tool/toolset counts, optional software detection (KiCad/Freerouting/ngspice/FreeCAD/OpenSCAD/SolidCraft/Blender), sandbox root, and a quick self-benchmark. |
| `batch_call` | yes | Execute several tools in one request (fewer MCP round trips). Calls run sequentially; each result is reported independently, failures don't stop the batch unless stop_on_error=true. |
| `project_health` | yes | One-call project dashboard: review verdict, DRC-lite, BOM health, connector check, visual warnings, board stats and a 0-100 score with the next actions that matter most. |

**`search_tools`** arguments: `query`* (string)  (* = required)

**`load_toolset`** arguments: `toolsets`* (array)  (* = required)

**`unload_toolset`** arguments: `toolsets`* (array)  (* = required)

**`sexpr_validate`** arguments: `path`* (string)  (* = required)

**`sexpr_query`** arguments: `path`* (string), `node`* (string), `limit` (number)  (* = required)

**`batch_call`** arguments: `calls`* (array), `stop_on_error` (boolean)  (* = required)

**`project_health`** arguments: `directory`* (string)  (* = required)

## project (13)

| Tool | Mutates | Description |
|---|---|---|
| `create_project` | yes | Create a new KiCad project (directory + .kicad_pro + empty .kicad_sch + .kicad_pcb with outline). |
| `project_info` | no | Summarize a project directory or .kicad_pro: files, component/net counts, board size. |
| `list_project_files` | no | List KiCad files under a directory (recursive). |
| `snapshot_project` | yes | Copy project files into a timestamped snapshot folder (checkpoint before big edits). |
| `validate_project` | no | Syntax-validate every KiCad file in a project and flag missing sch/pcb pairs. |
| `get_net_classes` | no | Read net classes (width/clearance/via/diff-pair rules + net assignments/patterns) from a .kicad_pro. |
| `set_net_classes` | yes | Write net classes into a .kicad_pro. classes=[{name,nets,patterns,track_width_mm,clearance_mm,via_diameter_mm,via_drill_mm,diff_pair_width_mm,diff_pair_gap_mm}]. The autorouter emits them as per-class DSN rules. |
| `search_design` | no | Search a project for references, values, lib_ids and net names matching a query (case-insensitive substring) across schematic and PCB. |
| `compare_designs` | no | Diff two PCB files: footprints added/removed/moved, nets added/removed, segment/via counts. For revision reviews. |
| `set_title_block` | yes | Set title/revision/company/date/comment in schematic and/or PCB title blocks. |
| `list_fab_presets` | no | List fab design-rule presets (JLCPCB standard/4-layer, PCBWay, generic conservative): min track/clearance/via/drill/annular/edge plus recommended Default-class values. Conservative standard-process figures — verify against the fab's current capability page. |
| `apply_fab_preset` | yes | Apply a fab preset to a .kicad_pro: sets Default net class (recommended track/clearance/via) and board DRC minima (min track/clearance/via/drill/annular/edge), preserving other classes/assignments. preset=jlcpcb_standard\|jlcpcb_4layer\|pcbway_standard\|generic_conservative (aliases jlcpcb/pcbway/generic). add_power_class=true also creates/updates a Power class. dry_run previews. |
| `revision_notes` | no | Human-readable changelog between two revisions of a project: parts added/removed/changed, footprint moves, track/via/net deltas. |

**`create_project`** arguments: `directory`* (string), `name`* (string), `board_width_mm` (number), `board_height_mm` (number), `overwrite` (boolean)  (* = required)

**`project_info`** arguments: `path`* (string)  (* = required)

**`list_project_files`** arguments: `directory`* (string)  (* = required)

**`snapshot_project`** arguments: `directory`* (string), `label` (string)  (* = required)

**`validate_project`** arguments: `directory`* (string)  (* = required)

**`get_net_classes`** arguments: `project`* (string)  (* = required)

**`set_net_classes`** arguments: `project`* (string), `classes`* (array)  (* = required)

**`search_design`** arguments: `directory`* (string), `query`* (string)  (* = required)

**`compare_designs`** arguments: `pcb_a`* (string), `pcb_b`* (string)  (* = required)

**`set_title_block`** arguments: `directory`* (string), `title` (string), `revision` (string), `company` (string), `date` (string), `comment` (string)  (* = required)

**`apply_fab_preset`** arguments: `project`* (string), `preset`* (string), `add_power_class` (boolean), `dry_run` (boolean)  (* = required)

**`revision_notes`** arguments: `old_directory`* (string), `new_directory`* (string)  (* = required)

## generate (4)

| Tool | Mutates | Description |
|---|---|---|
| `validate_spec` | no | Validate a structured design spec (components/pins/nets) before generating files. |
| `design_from_spec` | yes | End-to-end: structured spec -> KiCad project (schematic with label connectivity + PCB with placed footprints, net-assigned pads, outline, mounting holes, GND pour) + review verdict. Spec: {name, board:{width_mm,height_mm}, components:[{reference,value,lib_id,footprint,pins:[{number,name,type}],fields,pads?}], nets:[{name,connections:['U1.8','R1.1']}]} |
| `list_templates` | no | List starter design templates (LED indicator, LDO, sensor divider, MOSFET switch) with their parameters. |
| `create_from_template` | yes | Create a full KiCad project from a starter template with parameter overrides, ready to simulate/route/review. |

**`validate_spec`** arguments: `spec`* (object)  (* = required)

**`design_from_spec`** arguments: `spec`* (object), `output_dir`* (string), `overwrite` (boolean)  (* = required)

**`create_from_template`** arguments: `template`* (string), `output_dir`* (string), `params` (object)  (* = required)

## schematic (10)

| Tool | Mutates | Description |
|---|---|---|
| `schematic_summary` | no | Components, labels/nets, wires, hierarchy of a .kicad_sch file. |
| `list_components` | no | List schematic components (ref, value, footprint, position). |
| `get_component` | no | Full detail for one component by reference. |
| `add_component` | yes | Add a component with an embedded generic symbol (pins split left/right). For exact library symbols, place in KiCad or supply pins from the datasheet. |
| `edit_component` | yes | Edit a component's value/footprint/fields/dnp or move/rotate it. Wires do not follow moves. |
| `delete_component` | yes | Delete a component by reference (wires/labels stay). |
| `add_wire` | yes | Add a schematic wire segment between two grid points (mm). |
| `add_net_label` | yes | Add a net/global/hierarchical label — label connectivity is how generated schematics connect pins. |
| `connect_pins` | yes | Connect two schematic points with an orthogonal (Manhattan) wire route + junction if needed. |
| `annotate_schematic` | yes | Number unannotated references (R? -> R1, R2...) like KiCad Tools > Annotate. |

**`schematic_summary`** arguments: `path`* (string)  (* = required)

**`list_components`** arguments: `path`* (string)  (* = required)

**`get_component`** arguments: `path`* (string), `reference`* (string)  (* = required)

**`add_component`** arguments: `path`* (string), `reference`* (string), `value`* (string), `lib_id` (string), `footprint` (string), `pins` (array), `x` (number), `y` (number), `angle` (number), `fields` (object), `dry_run` (boolean)  (* = required)

**`edit_component`** arguments: `path`* (string), `reference`* (string), `value` (string), `footprint` (string), `fields` (object), `dnp` (boolean), `x` (number), `y` (number), `angle` (number), `dry_run` (boolean)  (* = required)

**`delete_component`** arguments: `path`* (string), `reference`* (string), `dry_run` (boolean)  (* = required)

**`add_wire`** arguments: `path`* (string), `x1`* (number), `y1`* (number), `x2`* (number), `y2`* (number)  (* = required)

**`add_net_label`** arguments: `path`* (string), `net`* (string), `x`* (number), `y`* (number), `angle` (number), `kind` (string)  (* = required)

**`connect_pins`** arguments: `path`* (string), `x1`* (number), `y1`* (number), `x2`* (number), `y2`* (number)  (* = required)

**`annotate_schematic`** arguments: `path`* (string), `dry_run` (boolean)  (* = required)

## pcb (29)

| Tool | Mutates | Description |
|---|---|---|
| `pcb_summary` | no | Footprints, nets, tracks, vias, zones, layers, board outline of a .kicad_pcb. |
| `list_footprints` | no | List PCB footprints with position/layer/pad count. |
| `get_footprint` | no | One footprint with full pad/net detail. |
| `list_nets` | no | All nets with pad counts and routed status. |
| `list_tracks` | no | Track segments, optionally filtered by net. |
| `add_footprint` | yes | Place a footprint. Supply real pads from the datasheet/library, or pad_count for a generic layout. |
| `move_footprint` | yes | Move/rotate/flip a footprint. Tracks do not follow. |
| `delete_footprint` | yes | Remove a footprint from the PCB. |
| `set_board_outline` | yes | Replace the Edge.Cuts outline with a rectangle (x,y = top-left, mm). |
| `add_track` | yes | Add a copper track segment on a net (creates the net if needed). |
| `route_net_manhattan` | yes | Route a net between two points with orthogonal segments (simple L/Z route, no obstacle avoidance — verify with DRC). |
| `add_via` | yes | Add a via on a net. |
| `add_zone` | yes | Add a copper pour zone (e.g. GND plane) as a polygon. |
| `add_silkscreen_text` | yes | Add silkscreen/fab text (board name, revision, polarity). |
| `assign_pad_net` | yes | Assign (or clear, net='') the net of one footprint pad. |
| `auto_place` | yes | Force-directed auto-placement (net springs + repulsion, deterministic). Reports MST wirelength before/after; dry_run=true previews without moving. |
| `align_footprints` | yes | Align/distribute footprints: mode=left\|right\|top\|bottom\|center_x\|center_y\|distribute_x\|distribute_y over the given references. |
| `add_fiducials` | yes | Add fiducial marks (1mm copper dot + solder-mask opening, excluded from BOM/POS) at the given positions — for SMT assembly optical alignment. |
| `add_keepout` | yes | Add a keepout rule area (no tracks/vias/pads/pour) polygon on a layer — antenna zones, mounting clearance, isolation barriers. |
| `rename_net` | yes | Rename a net everywhere in the PCB (declarations, pads, tracks, vias, zones). |
| `measure` | no | Measure distance between two footprints (references), pads (REF.PIN) or raw points ([x,y]): dx, dy, straight-line distance in mm. |
| `get_stackup` | no | Read PCB stackup: copper layers with types, board thickness, dielectric layers. |
| `set_stackup` | yes | Convert board to 2/4/6 copper layers: rewrites layer table + stackup, adds inner GND plane zone(s) (In1, +In4 on 6-layer) and optional power plane on In2. |
| `add_stitching_vias` | yes | Add ground stitching vias on a grid (or edge fence) inside the outline, skipping any point too close to other-net copper, pads, tracks or mounting holes. |
| `tune_net_length` | yes | Length-tune a net by replacing its longest straight segment with a serpentine meander adding approximately add_mm of track (amplitude/spacing configurable). Reports length before/after; run clearance_check afterwards. |
| `panelize` | yes | Panelize a board into a rows x cols grid with spacing: replicates footprints, tracks, vias, zones and outlines with offsets, adds a panel outline. References repeat per board (standard for panels). |
| `thermal_vias` | yes | Add a thermal via array under/near a footprint (e.g. regulator tab) on a net, skipping points colliding with other-net pads. |
| `add_test_points` | yes | Add test-point footprints for named nets at given positions (1mm SMD pad, net-assigned, excluded from BOM). |
| `add_silkscreen_labels` | yes | Add silkscreen text labels at given positions (net names, warnings, revision marks). |

**`pcb_summary`** arguments: `path`* (string), `include_pads` (boolean)  (* = required)

**`list_footprints`** arguments: `path`* (string)  (* = required)

**`get_footprint`** arguments: `path`* (string), `reference`* (string)  (* = required)

**`list_nets`** arguments: `path`* (string)  (* = required)

**`list_tracks`** arguments: `path`* (string), `net` (string), `limit` (number)  (* = required)

**`add_footprint`** arguments: `path`* (string), `reference`* (string), `value` (string), `lib_id` (string), `x`* (number), `y`* (number), `angle` (number), `layer` (string), `pads` (array), `pad_count` (number), `thru_hole` (boolean), `pad_nets` (object), `dry_run` (boolean)  (* = required)

**`move_footprint`** arguments: `path`* (string), `reference`* (string), `x` (number), `y` (number), `angle` (number), `layer` (string), `dry_run` (boolean)  (* = required)

**`delete_footprint`** arguments: `path`* (string), `reference`* (string), `dry_run` (boolean)  (* = required)

**`set_board_outline`** arguments: `path`* (string), `x` (number), `y` (number), `width_mm`* (number), `height_mm`* (number), `dry_run` (boolean)  (* = required)

**`add_track`** arguments: `path`* (string), `net`* (string), `x1`* (number), `y1`* (number), `x2`* (number), `y2`* (number), `width` (number), `layer` (string)  (* = required)

**`route_net_manhattan`** arguments: `path`* (string), `net`* (string), `x1`* (number), `y1`* (number), `x2`* (number), `y2`* (number), `width` (number), `layer` (string), `via_at_midpoint` (boolean)  (* = required)

**`add_via`** arguments: `path`* (string), `net`* (string), `x`* (number), `y`* (number), `size` (number), `drill` (number)  (* = required)

**`add_zone`** arguments: `path`* (string), `net`* (string), `points`* (array), `layer` (string), `clearance` (number)  (* = required)

**`add_silkscreen_text`** arguments: `path`* (string), `text`* (string), `x`* (number), `y`* (number), `layer` (string), `size` (number), `angle` (number)  (* = required)

**`assign_pad_net`** arguments: `path`* (string), `reference`* (string), `pad`* (string), `net`* (string)  (* = required)

**`auto_place`** arguments: `pcb`* (string), `fix_references` (array), `iterations` (number), `dry_run` (boolean)  (* = required)

**`align_footprints`** arguments: `pcb`* (string), `references`* (array), `mode`* (string), `dry_run` (boolean)  (* = required)

**`add_fiducials`** arguments: `pcb`* (string), `positions`* (array)  (* = required)

**`add_keepout`** arguments: `pcb`* (string), `points`* (array), `layer` (string)  (* = required)

**`rename_net`** arguments: `pcb`* (string), `old`* (string), `new`* (string), `dry_run` (boolean)  (* = required)

**`measure`** arguments: `pcb`* (string), `from`* (string), `to`* (string)  (* = required)

**`get_stackup`** arguments: `pcb`* (string)  (* = required)

**`set_stackup`** arguments: `pcb`* (string), `copper_layers`* (number), `thickness_mm` (number), `ground_net` (string), `power_plane_net` (string)  (* = required)

**`add_stitching_vias`** arguments: `pcb`* (string), `net` (string), `spacing_mm` (number), `edge_offset_mm` (number), `clearance_mm` (number), `via_diameter_mm` (number), `via_drill_mm` (number), `dry_run` (boolean)  (* = required)

**`tune_net_length`** arguments: `pcb`* (string), `net`* (string), `add_mm`* (number), `amplitude_mm` (number), `spacing_mm` (number), `dry_run` (boolean)  (* = required)

**`panelize`** arguments: `pcb`* (string), `rows` (number), `cols` (number), `spacing_mm` (number), `output_path` (string)  (* = required)

**`thermal_vias`** arguments: `pcb`* (string), `reference`* (string), `net` (string), `rows` (number), `cols` (number), `pitch_mm` (number), `dry_run` (boolean)  (* = required)

**`add_test_points`** arguments: `pcb`* (string), `points`* (array)  (* = required)

**`add_silkscreen_labels`** arguments: `pcb`* (string), `labels`* (array)  (* = required)

## autorouter (4)

| Tool | Mutates | Description |
|---|---|---|
| `autorouter_status` | no | Detect Freerouting (native CLI binary, jar+Java, or Docker/Podman image) and how to install it. |
| `export_dsn` | yes | Export a .kicad_pcb as Specctra DSN for Freerouting (headless; zones become planes, existing wiring protected unless include_existing_wiring=false). |
| `import_ses` | yes | Import a Freerouting Specctra session (.ses) into a .kicad_pcb (KiCad semantics: unlocked existing tracks/vias replaced by default). |
| `route_autorouter` | yes | Full Freerouting pipeline: DSN export -> autoroute -> SES import -> design review. Without Freerouting installed, exports the DSN and returns install steps. |

**`export_dsn`** arguments: `pcb`* (string), `output` (string), `track_width_mm` (number), `clearance_mm` (number), `ignore_nets` (array), `include_existing_wiring` (boolean)  (* = required)

**`import_ses`** arguments: `pcb`* (string), `ses`* (string), `replace_existing` (boolean), `dry_run` (boolean)  (* = required)

**`route_autorouter`** arguments: `pcb`* (string), `max_passes` (number), `threads` (number), `optimizer` (boolean), `track_width_mm` (number), `clearance_mm` (number), `ignore_nets` (array), `replace_existing` (boolean), `timeout_seconds` (number)  (* = required)

## ipc (10)

| Tool | Mutates | Description |
|---|---|---|
| `ipc_status` | no | KiCad IPC live-editing status: kipy installed?, socket found?, connected board? |
| `ipc_board_info` | no | Live board info from the running KiCad editor (counts, nets, layers). Needs KiCad 9+ API enabled + board open. |
| `ipc_list_footprints` | no | Footprints on the live board with mm positions (from the running KiCad editor). |
| `ipc_move_footprints` | yes | Move/rotate footprints in the live KiCad editor as ONE undo step. moves: [{reference, x, y, angle}] in mm/degrees. |
| `ipc_add_track` | yes | Add a track segment in the live KiCad editor (one undo step). |
| `ipc_add_via` | yes | Add a via in the live KiCad editor (one undo step). |
| `ipc_remove_tracks` | yes | Rip up tracks/vias in the live editor (one net or all), one undo step. |
| `ipc_refill_zones` | yes | Refill copper zones in the live KiCad editor. |
| `ipc_selection` | no | What is currently selected in the live KiCad PCB editor? |
| `ipc_save_board` | yes | Save the live board via IPC. Warns first: API save can be lossy on some KiCad versions — prefer user Ctrl+S. Requires confirm=true. |

**`ipc_move_footprints`** arguments: `moves`* (array), `dry_run` (boolean)  (* = required)

**`ipc_add_track`** arguments: `net`* (string), `x1`* (number), `y1`* (number), `x2`* (number), `y2`* (number), `width_mm` (number), `layer` (string)  (* = required)

**`ipc_add_via`** arguments: `net`* (string), `x`* (number), `y`* (number), `diameter_mm` (number), `drill_mm` (number)  (* = required)

**`ipc_remove_tracks`** arguments: `net` (string), `dry_run` (boolean)  (* = required)

**`ipc_save_board`** arguments: `confirm` (boolean)  (* = required)

## library (6)

| Tool | Mutates | Description |
|---|---|---|
| `search_symbols` | no | Search installed KiCad symbol libraries by name substring. |
| `search_footprints` | no | Search installed KiCad footprint libraries (.pretty) by name. |
| `create_symbol` | yes | Create/extend a .kicad_sym library with a box symbol from a pin list (datasheet-driven). |
| `create_footprint` | yes | Create a .kicad_mod footprint inside a .pretty library from explicit pads (datasheet land pattern). |
| `generate_footprint` | yes | Generate a parametric .kicad_mod footprint (SOIC/QFN/DIP/SOT-23) from pin count + pitch + body size. Verify against the datasheet land pattern before ordering. |
| `import_bom_csv` | yes | Assign MPN/LCSC fields in the schematic from a CSV (reference,mpn,lcsc columns). Dry-run by default. |

**`search_symbols`** arguments: `query`* (string), `extra_dirs` (array), `limit` (number)  (* = required)

**`search_footprints`** arguments: `query`* (string), `extra_dirs` (array), `limit` (number)  (* = required)

**`create_symbol`** arguments: `library_path`* (string), `name`* (string), `pins`* (array), `value` (string), `footprint` (string), `overwrite` (boolean)  (* = required)

**`create_footprint`** arguments: `library_dir`* (string), `name`* (string), `pads`* (array), `description` (string), `overwrite` (boolean)  (* = required)

**`generate_footprint`** arguments: `package`* (string), `pins`* (number), `pitch_mm` (number), `body_width_mm` (number), `output`* (string)  (* = required)

**`import_bom_csv`** arguments: `schematic`* (string), `csv`* (string), `dry_run` (boolean)  (* = required)

## analysis (33)

| Tool | Mutates | Description |
|---|---|---|
| `design_review` | no | Headless design review: duplicate refs, missing footprints, unrouted/single-pad nets, outline, sch<->pcb parity, decoupling/BOM smells. Stable rule IDs + evidence. |
| `cross_check_sch_pcb` | no | Schematic <-> PCB parity: missing parts, footprint/value drift. |
| `bom_generate` | yes | Grouped BOM from the schematic (rows + CSV), optionally written to a file. |
| `bom_health` | no | Is this BOM orderable? Missing footprints/values/MPN/LCSC per part. |
| `connectivity_report` | no | True airwire connectivity: pads/segments/vias/zones unioned by geometry per net. Reports islands, airwire count, unconnected pad groups and track length per net. |
| `erc_run` | no | Run KiCad ERC via kicad-cli, JSON report parsed into findings. Needs KiCad installed. |
| `drc_run` | no | Run KiCad DRC (+ schematic parity) via kicad-cli, JSON findings. Needs KiCad installed. |
| `clearance_check` | no | Headless clearance DRC-lite: different-net copper closer than clearance_mm on the same layer (rect pads, capsule tracks, circle vias; zones excluded). Catches shorts/gross violations without KiCad; not a substitute for KiCad DRC. |
| `net_length_report` | no | Per-net routed length/vias plus differential-pair skew (_P/_N, _DP/_DN, +/-, _H/_L) with delay estimate and skew budget check. |
| `erc_lite` | no | Headless ERC-lite: extracted schematic netlist + pin types; output shorts, power-output conflicts, undriven power_in, dangling/unconnected pins. Not a substitute for KiCad ERC. |
| `drc_lite` | no | Combined headless DRC gate: airwires + clearance + PCB review rules in one verdict. Run before manufacturing_package; KiCad DRC remains authoritative. |
| `board_statistics` | no | Board stats: size/area, footprints/pads/segments/vias/zones/nets, airwires, total track length, copper area/coverage per layer. |
| `schematic_netlist` | no | Extract the schematic netlist geometrically: components, nets as REF.PIN lists, pin types/names, unconnected pins. Hierarchical sheets listed, not flattened. |
| `power_tree` | no | Power rails inferred from schematic net names + pin types: sources and loads per rail. |
| `spice_simulate` | no | Simulate the schematic: analysis={type:op} \| {type:dc,source,start,stop,step} \| {type:tran,tstep,tstop} \| {type:ac,fstart,fstop,points_per_decade}. sources={V1:{type:dc,value:5}\|{type:pulse,v1,v2,pw,per}\|{type:sin,voff,vamp,freq}\|{type:ac,mag:1}} or net-keyed {VCC:{value:5}}. Built-in MNA engine: R/C/L/V/I, diodes/LED/zener, BJT, MOSFET, behavioral opamps/comparators (U with value/Spice_Model from spice_models, pins 1=IN+ 2=IN- 3=V+ 4=V- 5=OUT; LM393/LM339 open-collector need a pull-up). Or ngspice deck if analysis.deck given and ngspice installed. Other ICs are excluded with warnings, never faked. |
| `spice_models` | no | List built-in approximate simulation models (diode/BJT/MOSFET/opamp/comparator) with pin orders, and ngspice availability. |
| `courtyard_check` | no | Footprint courtyard/bounding-box overlap check from pad extents: pairs whose pad bounding boxes (plus margin) intersect — placement collisions. |
| `monte_carlo` | no | Monte Carlo tolerance analysis: vary R/C/L values per tolerance % (tolerances={R1:1,C:10} ref-or-prefix, default_pct for the rest), run repeated op / single dc point / tran-final simulations with a seeded RNG, report nominal/mean/std/min/max/percentiles of a probe net and yield vs optional limits={min,max}. distribution uniform (+-pct) or gaussian (pct = 3-sigma). Deterministic for a given seed. |
| `impedance_calculator` | no | Microstrip (Hammerstad-Jensen) / stripline (IPC-2141) characteristic impedance: give width_mm for Z0, target_ohm to solve width, and/or spacing_mm + target_diff_ohm for differential pairs. height_mm = dielectric trace-to-plane (microstrip) or plane-to-plane (stripline); er default 4.4 (FR4), copper 0.035mm. Closed-form estimate — confirm controlled impedance with the fab stackup. |
| `worst_case_analysis` | no | Worst-case tolerance corners: probe voltage extremes with every R/C/L at +/- tolerance (full 2^n corners for small circuits, sensitivity-directed otherwise), with the corner that produces each extreme. |
| `thermal_estimate` | no | Per-component dissipation from the DC operating point and junction-temperature estimate from package thetaJA (still air). Flags the hottest part. |
| `creepage_clearance` | no | IEC 60664-1 simplified creepage/clearance estimate by working voltage, pollution degree and insulation type. Safety distances must be verified against the applicable standard — estimate only. |
| `via_check` | no | Via annular ring and rough current capacity per via type on the board; optionally how many parallel vias a given current needs. |
| `drc_suggestions` | no | Run design review + DRC-lite and map every finding to a concrete fix suggestion naming the tool to use. |
| `temperature_sweep` | no | Probe voltage vs temperature (-40..125C default): Vt(T), diode Is doubling per 10C, resistor tempco. Reports drift and ppm/C. |
| `sensitivity_analysis` | no | Rank components by probe-voltage sensitivity to value perturbation — where to spend tolerance budget. |
| `power_budget` | no | Rail currents and total power from the operating point, plus battery runtime estimate given capacity/voltage. |
| `connector_check` | no | Connector sanity: pinouts, unconnected pins, missing ground, schematic vs PCB pin-count parity for J/P references. |
| `preflight_check` | no | One-verdict preflight: design review + DRC-lite + connector check + BOM health aggregated into pass/fail with per-gate detail. Run before manufacturing_package. |
| `cost_estimate` | no | Board cost estimate from BOM + user-supplied unit prices and PCB fabrication cost, at several quantities. Prices are never invented — supply them per reference or value. |
| `visual_check` | yes | Visual verification: render board PNG+SVG and flag visual problems (missing outline, unrouted, footprints outside the board). Open the images to eyeball placement/routing before manufacturing. |
| `bringup_plan` | no | Board bring-up checklist: pre-power continuity checks, current-limited first power, rail measurements (from power nets), functional steps. |
| `risk_register` | no | Design risk register: aggregates BOM orderability, thermal, connector, creepage-relevant nets and review findings into ranked risks with mitigations. |

**`design_review`** arguments: `directory` (string), `schematic` (string), `pcb` (string)  (* = required)

**`cross_check_sch_pcb`** arguments: `schematic`* (string), `pcb`* (string)  (* = required)

**`bom_generate`** arguments: `schematic`* (string), `output_csv` (string), `group` (boolean)  (* = required)

**`bom_health`** arguments: `schematic`* (string)  (* = required)

**`connectivity_report`** arguments: `pcb`* (string)  (* = required)

**`erc_run`** arguments: `path`* (string), `report_path` (string)  (* = required)

**`drc_run`** arguments: `path`* (string), `report_path` (string)  (* = required)

**`clearance_check`** arguments: `pcb`* (string), `clearance_mm` (number)  (* = required)

**`net_length_report`** arguments: `pcb`* (string), `skew_budget_mm` (number)  (* = required)

**`erc_lite`** arguments: `schematic`* (string)  (* = required)

**`drc_lite`** arguments: `pcb`* (string), `clearance_mm` (number)  (* = required)

**`board_statistics`** arguments: `pcb`* (string)  (* = required)

**`schematic_netlist`** arguments: `schematic`* (string)  (* = required)

**`power_tree`** arguments: `schematic`* (string)  (* = required)

**`spice_simulate`** arguments: `schematic`* (string), `analysis`* (object), `sources` (object), `probes` (array)  (* = required)

**`courtyard_check`** arguments: `pcb`* (string), `margin_mm` (number)  (* = required)

**`monte_carlo`** arguments: `schematic`* (string), `probe`* (string), `sources` (object), `tolerances` (object), `default_pct` (number), `runs` (number), `seed` (number), `distribution` (string), `analysis` (object), `limits` (object)  (* = required)

**`impedance_calculator`** arguments: `structure` (string), `width_mm` (number), `height_mm` (number), `er` (number), `thickness_mm` (number), `target_ohm` (number), `spacing_mm` (number), `target_diff_ohm` (number)  (* = required)

**`worst_case_analysis`** arguments: `schematic`* (string), `probe`* (string), `sources` (object), `tolerance_pct` (number), `tolerances` (object)  (* = required)

**`thermal_estimate`** arguments: `schematic`* (string), `sources` (object), `ambient_c` (number)  (* = required)

**`creepage_clearance`** arguments: `voltage_v`* (number), `pollution_degree` (number), `insulation` (string), `impulse_v` (number)  (* = required)

**`via_check`** arguments: `pcb`* (string), `current_a` (number)  (* = required)

**`drc_suggestions`** arguments: `directory`* (string)  (* = required)

**`temperature_sweep`** arguments: `schematic`* (string), `probe`* (string), `sources` (object), `temps_c` (array), `resistor_tempco_ppm` (number)  (* = required)

**`sensitivity_analysis`** arguments: `schematic`* (string), `probe`* (string), `sources` (object), `perturbation_pct` (number)  (* = required)

**`power_budget`** arguments: `schematic`* (string), `sources` (object), `battery_mah` (number), `battery_v` (number)  (* = required)

**`connector_check`** arguments: `directory`* (string)  (* = required)

**`preflight_check`** arguments: `directory`* (string)  (* = required)

**`cost_estimate`** arguments: `schematic`* (string), `prices`* (object), `pcb_cost_each` (number), `quantities` (array)  (* = required)

**`visual_check`** arguments: `pcb`* (string), `output_dir`* (string)  (* = required)

**`bringup_plan`** arguments: `schematic`* (string), `pcb` (string)  (* = required)

**`risk_register`** arguments: `directory`* (string)  (* = required)

## export (17)

| Tool | Mutates | Description |
|---|---|---|
| `export_gerbers` | yes | Export Gerber files via kicad-cli into a directory. |
| `export_drill` | yes | Export Excellon drill files via kicad-cli. |
| `export_position` | yes | Export pick-and-place position file (CSV) via kicad-cli. |
| `export_schematic_pdf` | yes | Export schematic PDF (or SVG with format=svg) via kicad-cli. |
| `export_pcb_pdf` | yes | Export PCB layer PDF/SVG via kicad-cli. |
| `export_netlist` | yes | Export schematic netlist (kicadsexpr) via kicad-cli — the readback gate. |
| `export_step` | yes | Export 3D STEP model via kicad-cli. |
| `manufacturing_package` | yes | Build a fab-ready zip: Gerbers + drill + position + BOM + design-review report. Without kicad-cli, packages BOM + review + design files and says exactly what is missing. |
| `render_pcb_svg` | yes | Render a PCB preview SVG (tracks by layer, pads, vias, zones, references) — no KiCad needed. Returns the SVG or writes it to output_path. |
| `export_jlcpcb` | yes | JLCPCB assembly files headless: BOM CSV (Comment,Designator,Footprint,LCSC) + CPL pick-and-place CSV (Designator,Mid X,Mid Y,Layer,Rotation) from the PCB. Rows missing LCSC are flagged, never invented. |
| `export_design_json` | no | Reverse-engineer a structured design spec (components, nets, board, net classes) from an existing project — feed it back into design_from_spec or diff revisions. |
| `export_spice` | yes | SPICE netlist from the schematic: R/C/L/D/Q/M by reference prefix with values, ICs as X subcircuits (model from Spice_Model field or value). GND -> node 0. Models for semiconductors/ICs must be supplied by the user — flagged in output. |
| `assembly_drawing` | yes | Assembly drawing SVG: board outline, footprint outlines with references/values and pin-1 markers — for hand assembly / fab documentation. |
| `render_pcb_png` | yes | Render the PCB to a PNG image (tracks/pads/vias/zones/outline) for visual verification. Pure stdlib, no KiCad needed. |
| `render_schematic_svg` | yes | Render the schematic to SVG (component boxes, values, wires) for visual verification without KiCad. |
| `design_report` | yes | HTML design report: board PNG + schematic SVG visuals, review findings, BOM table — one file to eyeball/share. |
| `assembly_guide` | no | Hand-assembly order: low-profile passives first, ICs, then tall/polarized parts last, with polarity warnings per reference. |

**`export_gerbers`** arguments: `pcb`* (string), `output_dir`* (string)  (* = required)

**`export_drill`** arguments: `pcb`* (string), `output_dir`* (string)  (* = required)

**`export_position`** arguments: `pcb`* (string), `output`* (string)  (* = required)

**`export_schematic_pdf`** arguments: `schematic`* (string), `output`* (string), `format` (string)  (* = required)

**`export_pcb_pdf`** arguments: `pcb`* (string), `output`* (string), `format` (string), `layers` (string)  (* = required)

**`export_netlist`** arguments: `schematic`* (string), `output`* (string)  (* = required)

**`export_step`** arguments: `pcb`* (string), `output`* (string)  (* = required)

**`manufacturing_package`** arguments: `directory`* (string), `output_zip` (string)  (* = required)

**`render_pcb_svg`** arguments: `pcb`* (string), `output_path` (string)  (* = required)

**`export_jlcpcb`** arguments: `directory`* (string), `output_dir` (string)  (* = required)

**`export_design_json`** arguments: `directory`* (string)  (* = required)

**`export_spice`** arguments: `schematic`* (string), `output_path` (string)  (* = required)

**`assembly_drawing`** arguments: `pcb`* (string), `output_path` (string)  (* = required)

**`render_pcb_png`** arguments: `pcb`* (string), `output`* (string), `width_px` (number)  (* = required)

**`render_schematic_svg`** arguments: `schematic`* (string), `output`* (string)  (* = required)

**`design_report`** arguments: `directory`* (string), `output`* (string)  (* = required)

**`assembly_guide`** arguments: `schematic`* (string)  (* = required)

## cad3d (6)

| Tool | Mutates | Description |
|---|---|---|
| `cad3d_status` | no | Detect installed 3D CAD tools: FreeCAD, OpenSCAD, SolidCraft, kicad-cli. |
| `export_board_stl` | yes | Export the PCB as an STL mesh: board slab + component boxes with typical heights. Import into SolidCraft, FreeCAD or a slicer for fit checks. |
| `generate_enclosure` | yes | Generate a parametric enclosure fitted to the PCB: base+lid STL, OpenSCAD script, FreeCAD Python script (STEP export), SolidCraft handoff JSON. Standoffs placed at mounting holes. |
| `enclosure_fit_check` | no | Check whether the board + tallest components fit a given enclosure inner height; lists tallest parts and margin. |
| `export_blender_scene` | yes | Generate a from-scratch Blender (bpy) scene script: PCB + components + enclosure with materials, camera and render setup. Optionally render headless if Blender is installed. |
| `export_enclosure_step` | yes | Export the fitted enclosure as native STEP AP214 (faceted B-rep) without needing FreeCAD installed. |

**`export_board_stl`** arguments: `pcb`* (string), `output`* (string), `board_thickness_mm` (number)  (* = required)

**`generate_enclosure`** arguments: `pcb`* (string), `output_dir`* (string), `wall_mm` (number), `clearance_mm` (number), `standoff_mm` (number), `lid` (boolean), `vents` (boolean), `lid_style` (string)  (* = required)

**`enclosure_fit_check`** arguments: `pcb`* (string), `inner_height_mm`* (number), `standoff_mm` (number)  (* = required)

**`export_blender_scene`** arguments: `pcb`* (string), `output_dir`* (string), `render` (boolean)  (* = required)

**`export_enclosure_step`** arguments: `pcb`* (string), `output`* (string), `wall_mm` (number), `vents` (boolean), `lid_style` (string)  (* = required)
