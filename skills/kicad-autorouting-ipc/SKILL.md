---
name: kicad-autorouting-ipc
description: >-
  Freerouting autorouting and KiCad IPC live editing via the kicad-agent
  MCP tools: DSN export, autoroute runs, SES import, and editing the
  board open in the running KiCad editor (move footprints, add
  tracks/vias, rip up, refill zones) as single undo steps. Use for
  "autoroute this board", Freerouting, DSN/SES files, and live/GUI
  editing requests.
---

# Autorouting (Freerouting) + IPC live editing

## Autorouting pipeline
1. `autorouter_status` — native `freerouting-cli` binary, jar+Java, or
   Docker/Podman image. If absent, the tool returns install steps;
   `route_autorouter` still exports the DSN so work is prepared.
2. Before routing: placement sane (`pcb_summary`), outline present,
   `design_review` errors fixed (unrouted nets are the expected one).
3. `route_autorouter` with intent:
   - `ignore_nets: ["GND"]` when a GND pour/plane carries ground
     (zone becomes a Specctra plane; router won't waste vias on it).
   - `track_width_mm` / `clearance_mm` from the fab's capabilities and
     current needs — state assumptions.
   - `replace_existing (defaults to **true** — existing/manual routing is ripped up unless you pass false): true` to rip up and reroute; `false` protects
     existing wiring (exported as fixed) and only routes the rest.
   - `max_passes` 20 for quick iterations, 100 default for final.
4. Read the result honestly: `fully_routed`, Freerouting stats
   (unrouted/violations), imported track/via counts, and the post-route
   `design_review` verdict. Then `drc_run` if kicad-cli exists —
   autorouted ≠ DRC-clean until proven.
5. Manual interchange when needed: `export_dsn` / `import_ses`
   (SES import replaces unlocked tracks, KiCad semantics).

Limits: Freerouting is a strong general autorouter, not impedance/
length-tuning/diff-pair aware design. High-speed nets: route critical
pairs manually (GUI/IPC), protect them, autoroute the rest.

## IPC live editing (KiCad 9/10, board open in editor)
Setup: `pip install kicad-python`; KiCad Preferences > Plugins >
Enable KiCad API; board open in PCB editor. `ipc_status` diagnoses
each layer (kipy? socket? connected? board?).
- Read: `ipc_board_info`, `ipc_list_footprints`, `ipc_selection`.
- Edit: `ipc_move_footprints` (batch = one undo step),
  `ipc_add_track`, `ipc_add_via`, `ipc_remove_tracks`,
  `ipc_refill_zones`. Use `dry_run` to preview moves/rip-ups.
- `ipc_save_board` warns before saving: API save can be lossy on some
  KiCad versions — prefer the user pressing Ctrl+S; only pass
  `confirm=true` with explicit user approval.
- Coordinates are mm in the live board's frame — verify against
  `ipc_list_footprints` before moving anything; the file on disk and
  the live document diverge until saved, so don't mix file edits and
  IPC edits on the same board in one session without saving/reloading.
- If IPC is unavailable, fall back to file tools and tell the user to
  reload the board in KiCad — never pretend a live edit happened.

## Checklist
- [ ] Placement final before routing; plane nets excluded from autorouter
- [ ] Net classes set so power tracks route wide
## Common failures
- Autorouting a bad placement — fix placement first (`auto_place`).
- IPC edits without confirm on save (lossy) — batch = one undo step.
## Verification
0 unrouted, clearance clean, `visual_check` routing looks sane.
