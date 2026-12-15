---
name: kicad-signal-integrity
description: >-
  Net classes, differential pairs, length/skew budgets and routing rules
  for KiCad boards with kicad-agent: define classes in the spec or with
  set_net_classes, route power fat and signals tight in one Freerouting
  run, then verify with net_length_report, clearance_check and drc_lite.
  Use for USB/Ethernet/LVDS/HDMI, high-current nets, controlled
  clearance, "match these lengths", or impedance questions.
---

# Signal integrity & net classes

## Net classes first, routing second
Define rules before routing, in the spec or on an existing project:

```json
"net_classes": [
  {"name": "Power", "nets": ["VIN", "VOUT_5V"], "track_width_mm": 0.6,
   "clearance_mm": 0.25, "via_diameter_mm": 0.9, "via_drill_mm": 0.5},
  {"name": "USB", "patterns": ["USB_*"], "track_width_mm": 0.2,
   "clearance_mm": 0.15, "diff_pair_width_mm": 0.2, "diff_pair_gap_mm": 0.15}
]
```

- Spec classes land in `.kicad_pro` net_settings (assignments +
  patterns); `get_net_classes`/`set_net_classes` edit them later.
- `export_dsn`/`route_autorouter` emit per-class DSN rules + via
  padstacks automatically, so Freerouting routes each class to its
  own width/clearance in one run. Confirm in the result's
  `net_classes` map that every net landed in the intended class —
  a typo'd net name silently falls back to Default.
- Width from current + allowed temp rise (IPC-2221); clearance from
  voltage + fab capability. State the numbers you chose and why.

## Differential pairs
- Name pairs `_P/_N` (also `_DP/_DN`, `+/-`, `_H/_L`) so
  `net_length_report` finds them and reports skew in mm and ps
  (~6.7ps/mm FR4 estimate).
- Budget: USB FS/HS skew < ~1mm is a sane default; tighter protocols
  state their own. Set `skew_budget_mm` explicitly and report
  `within_budget` per pair.
- Freerouting does not length-tune or serpentine. If skew fails:
  shorten the long leg by re-placement/re-route, or hand-tune in
  KiCad — say so honestly instead of claiming matched lengths.
- Impedance: use `impedance_calculator` (microstrip
  Hammerstad-Jensen, stripline IPC-2141, differential coupling) to
  get width for a target Z0/Zdiff from dielectric height + er.
  It is a closed-form estimate (few-ohm class, no solder mask /
  roughness / etch profile): state height/er assumptions, and for
  a controlled-impedance order confirm with the fab's stackup
  table — never present a calculated Z0 as fab-verified. Anchor:
  3mm on 1.6mm FR4 (er 4.4) = ~50 ohm; 50 ohm on 0.2mm dielectric
  needs ~0.33mm.

## Verification loop
1. `net_length_report` — lengths, vias per net, pair skew.
2. `clearance_check` at the tightest class clearance.
3. `drc_lite` combined gate (airwires + clearance + review).
4. `board_statistics` — copper coverage sanity per layer.

## Length tuning
`tune_net_length` meanders the shorter leg of a pair (serpentine on
its longest segment). Tune to the skew from `net_length_report`,
then re-check `clearance_check` — meanders eat spacing. Keep
amplitude >= 3x trace spacing from neighbors where possible.

## Checklist
- [ ] Controlled-impedance nets identified; stackup chosen first
- [ ] Diff pairs length-matched (`net_length_report` skew in ps)
## Common failures
- Impedance from estimate alone — fab stackup is authoritative.
- Serpentine tuning on the wrong layer/reference plane.
## Verification
Skew and impedance numbers reported with estimate caveats.
