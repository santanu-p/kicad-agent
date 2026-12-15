---
name: kicad-pcb-layout
description: >-
  PCB layout and routing in KiCad via the kicad-agent MCP tools: board
  outline, footprint placement, tracks, vias, copper zones/pours,
  silkscreen, net assignment, and connectivity verification on .kicad_pcb
  files. Use for board layout, placement, routing, ground pours, mounting
  holes, and "lay out / route this board" requests.
---

# KiCad PCB layout & routing

## Reading first
`pcb_summary(include_pads=true)` — footprints with absolute pad
coordinates (`abs_x`, `abs_y`), nets, outline, layers. `list_nets` and
`connectivity_report` show what is unrouted. Route endpoints must land
on pad `abs_x/abs_y`, not footprint origins.

## Placement principles
- Outline first (`set_board_outline`), mounting holes at corners with
  keep-out from copper (generated designs include H1-H4).
- Connectors on board edges, pin 1 orientation consistent.
- Decoupling caps tight to IC power pins; crystal tight to MCU with
  ground guard; switching regulator hot loop compact.
- Group by function (power, MCU, interface); keep analog away from
  switching nodes; respect courtyard spacing (review PCB-004 flags
  origin collisions; DRC is authoritative).
- `move_footprint` / `add_footprint` / `delete_footprint`; tracks do not
  follow moves — move before routing, or rip up and re-route that net.

## Routing with these tools
`route_net_manhattan` (L/Z route, no obstacle avoidance),
`add_track` (single segment, width/layer), `add_via`, `add_zone`
(GND pour on F.Cu+B.Cu (SMD pads need top copper)), `assign_pad_net`.
Widths: signal 0.25mm default; power wider by current (state your
assumption; 0.5mm ~1A class on 1oz external with modest rise — verify
for real loads). Keep differential pairs (USB, etc.) for KiCad GUI
routing with `tune_net_length` serpentines; verify skew with
`net_length_report`.
After routing: `connectivity_report` airwires=0 ->
`clearance_check`=0 -> `design_review` pass -> `visual_check`.
Manhattan routes *will* sometimes violate clearance — DRC findings are
the fix list, not a surprise.

## Zones and planes
GND pour on F.Cu+B.Cu (2-layer) with clearance 0.5mm default; stitching vias
near connectors/IC grounds (`add_via` on GND). Zone fill is computed by
KiCad (DRC refills); connectivity is computed geometrically —
SMD ground pads need pour on their own layer or vias to the plane.

## Silkscreen & fab marks
`add_silkscreen_text`: board name + revision + date, pin-1 dots/labels
on connectors, polarity (+/-) where it matters. Keep silk off pads.

## Autorouting & live editing
For full-board routing use `route_autorouter` (Freerouting pipeline:
DSN export -> autoroute -> SES import -> review); see the
kicad-autorouting-ipc skill. When KiCad is running with its API
enabled, `ipc_*` tools edit the live board as single undo steps.

## Honest scope
Manhattan primitives and Freerouting cover general routing, not
impedance-controlled or length-tuned design. Dense/high-speed boards:
route critical nets manually (GUI/IPC), protect them, autoroute the
rest, and tell the user exactly where that boundary is.

## Layout helpers
`align_footprints` (align/distribute rows), `measure` (REF, REF.PIN or
'x,y' distances), `add_fiducials` for SMT optical alignment,
`add_keepout` rule areas (antenna/isolation), `rename_net` across the
whole PCB, `board_statistics` for copper/coverage sanity.

## Checklist
- [ ] Outline + mounting holes first; connectors at edges (`connector_check`)
- [ ] Power nets in a Power net class (width); ground pour F.Cu+B.Cu or plane
- [ ] Decoupling caps tight to IC power pins; hot parts have copper/thermal vias
- [ ] Test points on power + key signals; silkscreen labels readable
## Common failures
- SMD ground pads vs single-layer pour (airwires) — pour both sides.
- Routing before placement settles; courtyard overlaps (`courtyard_check`).
## Verification
airwires=0, clearance=0, review pass, `visual_check` + eyeball PNG.
`render_pcb_png` renders the board image directly; `visual_check` adds warnings + SVG.
`list_footprints` / `list_tracks` enumerate placed parts and tracks.


`add_zone` is **one layer per call** (default `B.Cu`): for a
GND pour on F.Cu+B.Cu, call it twice with explicit `layer`,
`points`, and `clearance` — a single call leaves SMD GND pads
unconnected on the other layer.
