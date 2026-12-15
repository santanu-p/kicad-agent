---
name: kicad-schematic
description: >-
  Schematic capture and editing in KiCad via the kicad-agent MCP tools:
  adding/editing components, wires, net labels, power nets, annotation,
  hierarchical sheets, and reading existing .kicad_sch files. Use for
  circuit design, schematic changes, "add a decoupling cap", "wire U1 to
  the connector", net naming, pin connections, and ERC preparation.
---

# KiCad schematic editing

## Reading first
`schematic_summary` (components, labels, nets, wires, hierarchy),
`list_components`, `get_component`. Never edit a schematic you have not
summarized in this session.

## Adding components
`add_component` embeds a generic box symbol from your pin list. Supply
the *real* pin list from the datasheet: number, name, electrical type
(`power_in`, `power_out`, `input`, `output`, `bidirectional`, `passive`,
`no_connect`). Electrical types drive ERC quality — a VCC pin typed
`passive` hides missing-power errors. Prefer real library symbols when
KiCad is installed: `search_symbols` to find the exact `lib_id`, and
still pass pins so the embedded symbol is correct headless.
Always set: value (real, e.g. `10k`, `100n`, not `R`), footprint lib_id,
and fields `MPN`/`LCSC`/`Datasheet` when known.

Positions snap to the 1.27mm grid. `add_component` returns `pin_offsets`;
pin absolute position = component (x,y) + offset (note schematic Y grows
downward; offsets already account for that).

## Connecting
Label connectivity is first-class KiCad and the reliable agent pattern:
stub wire from the pin (`add_wire`) + `add_net_label` with the net name.
Use consistent net names: `VCC`, `+3V3`, `GND`, `SDA`, `SCL`, `TX`, `RX`,
`LED_DRIVE` — descriptive, uppercase, no spaces. Power nets: same label
everywhere; ERC needs a `power_out` (or PWR_FLAG in KiCad GUI) driving
each power net. `connect_pins` draws Manhattan wires between two points
for short local connections. Unused pins: leave unconnected only
deliberately; ERC will flag them — that flag is information, not noise.

## Editing safely
`edit_component` (value/footprint/fields/dnp/move/rotate — wires do not
follow moves; rewire after moving), `delete_component`,
`annotate_schematic` for `R?` -> `R1...`. Snapshot first on user projects
(`snapshot_project`). After edits: `design_review` + `erc_run`.

## Circuit conventions checklist
- Decoupling: 100nF per IC power pin pair, bulk cap per rail.
- I2C: pull-ups (4.7k typical) to the correct rail, once per bus.
- Reset/enable pins: defined state (pull-up/down), not floating.
- Connectors: pin 1 marked, power pins fused/protected where sensible,
  ESD on exposed interfaces.
- LEDs: series resistor sized from (Vrail - Vf) / If; state the math.
- Regulators: feedback divider computed, input/output caps per datasheet.
- Every IC: datasheet field set; every part: footprint assigned.

## Anti-patterns
- Inventing pin numbers from memory. Verify or flag.
- Net label typos creating single-use nets (review rule SCH-006 catches).
- Generic values (`R`, `C`) reaching the BOM (SCH-004).
- Editing while the user has the schematic open in KiCad with unsaved
  changes — ask them to save/close first; file edits and GUI state diverge.

## Netlist, ERC-lite, power tree
`schematic_netlist` extracts components/nets/pin-types geometrically;
`erc_lite` checks output shorts, power-output conflicts, undriven
power_in and unconnected pins headless; `power_tree` lists rails with
sources/loads. Generated schematics carry `power:` symbols (#PWR refs)
for power nets. All three are pre-checks — KiCad ERC is authoritative.

## Checklist
- [ ] Every pin connected or explicitly no-connect; power nets named consistently
- [ ] Decoupling per IC, datasheet pinout verified (`search_symbols`)
- [ ] `erc_lite` clean; `schematic_netlist` matches intent net by net
## Common failures
- Swapped pin numbers from memory — always check the datasheet/library.
- Floating enable/reset pins; missing pull-ups on open-drain outputs.
## Verification
`design_review` SCH-* rules pass; simulate critical nets before layout.
