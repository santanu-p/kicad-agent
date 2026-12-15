# Design spec format

The spec is the structured JSON an agent authors instead of
hand-writing KiCad S-expressions. `validate_spec` checks it;
`design_from_spec` generates `.kicad_pro` + `.kicad_sch` +
`.kicad_pcb`. A complete working example:
[`examples/led_blink_spec.json`](../examples/led_blink_spec.json).

## Top level

| Field | Type | Meaning |
|---|---|---|
| `name` | string | project/file base name (sanitized) |
| `board` | object | `width_mm`, `height_mm`, optional `layers` (2/4/6), `thickness_mm`, `power_plane_net` |
| `components` | array | see below |
| `nets` | array | `{name, connections: ["R1.1", "D1.2"]}` — `REF.PIN` |
| `net_classes` | array | `{name, track_width_mm, nets: [...]}` → `.kicad_pro` + autorouter rules |
| `sheets` | array | hierarchical sheets: `{name, components: [refs]}` |

## Components

| Field | Meaning |
|---|---|
| `reference` | e.g. `U1`, `R3` (unique) |
| `value` | e.g. `10k`, `LM2596`, `LED_RED` |
| `footprint` | KiCad footprint id, e.g. `Resistor_SMD:R_0805` |
| `pins` | `[{number, name, type?}]` — pin numbers/names from the datasheet, never guessed |
| `pads` | optional real pad geometry `[{number, x, y, w, h, layer?}]` (mm, relative) |
| `footprint_file` | optional path to a `.kicad_mod` for real pad geometry |
| `fields` | optional extra schematic fields, e.g. `{"MPN": "...", "LCSC": "C..."}` |
| `x`, `y`, `rotation` | optional placement (mm/degrees); otherwise auto-grid |

Without `pads`/`footprint_file`, pad geometry is **generic** —
verify against the datasheet land pattern before ordering.
`pad_geometry` in summaries reports `spec` / `footprint_file` /
`generic` per part.

## Nets and net classes

Connections use `REF.PINNUMBER`. Power nets (GND, VCC, 5V, …) get
power symbols in the schematic and pours/planes on the PCB.
Net classes set track width per net group end-to-end (spec →
`.kicad_pro` → Freerouting DSN rules):

```json
"net_classes": [
  {"name": "Power", "track_width_mm": 0.6, "nets": ["VIN", "VOUT_5V"]},
  {"name": "Signal", "track_width_mm": 0.25, "nets": ["FB", "LED_A"]}
]
```

## Stackup

`board.layers`: 2 (default), 4 (inner GND plane In1 + power plane
In2 from `power_plane_net`), or 6 (adds In4 GND). Route
power-plane nets on outer layers too unless stitching vias connect
their SMD pads.

## Validation rules (fail-closed)

Duplicate references, unknown pins in connections, missing
footprints, and unreadable `footprint_file` are errors. Unconnected
pins are warnings. A spec that fails validation generates nothing.
