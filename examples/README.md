# Examples

## led_blink_spec.json — ATtiny85 LED blinker, end to end

```bash
cd kicad-agent-plugin
# 1. Generate the project (schematic + PCB + review verdict)
PYTHONPATH=src python3 -m kicad_agent_mcp call design_from_spec \
  --args "{\"spec\": $(cat examples/led_blink_spec.json), \"output_dir\": \"/tmp/led_blink\"}"

# 2. Review: verdict is "fail" — LED_DRIVE / LED_A / VCC are unrouted (by design)
PYTHONPATH=src python3 -m kicad_agent_mcp call design_review \
  --args '{"directory": "/tmp/led_blink"}'

# 3. Route it: with Freerouting installed, route_autorouter does this in
#    one call; or route pad-to-pad manually with route_net_manhattan using
#    absolute pad coordinates from pcb_summary(include_pads=true).
#    Then design_review again -> "pass".
#    (The test suite instead imports a captured Freerouting SES fixture:
#     tests/fixtures/led_blink.ses — same end state, deterministic in CI.)
PYTHONPATH=src python3 -m unittest tests.test_kicad_agent.TestEndToEnd -v

# 4. BOM + manufacturing package (fab_ready=false without kicad-cli, with reasons)
PYTHONPATH=src python3 -m kicad_agent_mcp call manufacturing_package \
  --args '{"directory": "/tmp/led_blink"}'
```

Open `/tmp/led_blink/led_blink.kicad_pro` in KiCad 8/9/10 to inspect,
refine placement/routing in the GUI, run ERC/DRC, and export Gerbers.
Note the honest limits in the `design_from_spec` output: generic pad
layouts (verify land patterns), grid placement, no autorouting.

## Checked-in example vs fresh generation

`examples/led_blink/` is a **routed, passing** copy of the generated
project (design_review pass). Regenerating from the spec gives the
**unrouted** starting point (review fail on airwires, by design).
Both are correct — one is the start, the other is the finish.

## More to try

- Templates: `create_from_template` with `buck_converter`, then
  `visual_check` + `design_report` for the HTML report.
- Simulation: `spice_simulate` the LED current; `monte_carlo` the
  resistor tolerance.
- Enclosure: `generate_enclosure` on the routed board.
