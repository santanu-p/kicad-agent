# kicad-agent — KiCad PCB design for AI agents

[![CI](https://github.com/santanu-p/kicad-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/santanu-p/kicad-agent/actions/workflows/ci.yml)
[![CodeQL](https://github.com/santanu-p/kicad-agent/actions/workflows/codeql.yml/badge.svg)](https://github.com/santanu-p/kicad-agent/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**143 MCP tools, 11 toolsets, 13 skills, 2 agents.** An end-to-end,
zero-dependency Python MCP server that lets an AI agent design real
KiCad boards: structured spec → schematic → PCB → simulation →
autorouting → design review → visual verification → BOM →
manufacturing package → 3D enclosure.

> **Status:** pre-release (v2.8.0). Not published to npm or PyPI —
> by design. Install from the release zip, a git clone, or `npx`
> straight from GitHub / a tarball (no npm registry needed).

**The core idea:** agents supply structured intent (a JSON design
spec, tool arguments); the server owns KiCad file syntax. Agents
never hand-write S-expressions. Every stage has a **fail-closed
gate**: a check that did not run did not pass, and missing optional
software is reported honestly — never a fake pass.

## Contents

- [Quickstart](#quickstart-60-seconds)
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Connecting your AI client](#connecting-your-ai-client)
- [Usage](#usage)
- [Tool catalog](#tool-catalog)
- [Skills & agents](#skills--agents)
- [Optional software: connecting each](#optional-software-connecting-each)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Capability matrix & honest limitations](#capability-matrix--honest-limitations)
- [Security & safety](#security--safety)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Project layout](#project-layout)
- [Contributing](#contributing)
- [Prior art & license](#prior-art--license)

## Quickstart (60 seconds)

```bash
# 1. Get the code (release zip or clone), then:
cd kicad-agent-plugin
PYTHONPATH=src python3 -m kicad_agent_mcp detect      # what's installed?
PYTHONPATH=src python3 -m kicad_agent_mcp list-tools  # 143 tools

# 2. Connect your AI client — run the installer FROM your board
#    project directory (config is written there), example Claude Code:
cd /path/to/your-board-project
python3 /path/to/kicad-agent-plugin/scripts/install.py \
    --client claude-code --write --skills ~/.claude/skills

# 3. Restart the client (in that project) and ask:
#    "Run doctor, then design a 5V LED indicator board from a template,
#     autoroute it if Freerouting is installed, and show me the visual check."
```

No KiCad installation is required to start — the headless engine
authors and reviews `.kicad_sch` / `.kicad_pcb` files directly.
Installing KiCad unlocks authoritative ERC/DRC and Gerber export
(see [Requirements](#requirements)).

## Features

- **Design generation** — `validate_spec` → `design_from_spec`:
  components, pins, nets, net classes, 2/4/6-layer stackups,
  hierarchical sheets, power symbols, real pad geometry from spec
  `pads` or a `.kicad_mod` file. Six starter templates
  (`list_templates` / `create_from_template`).
- **Schematic & PCB editing** — add/move/rotate/delete components
  and footprints, wires, labels, tracks, vias, zones, keepouts,
  fiducials, test points, silkscreen, alignment, auto-placement,
  panelization, length tuning.
- **Autorouting** — headless Specctra DSN export → Freerouting →
  SES import → review, with per-net-class track widths. Verified
  end-to-end against Freerouting 2.6.0.
- **Live KiCad editing (IPC)** — 10 `ipc_*` tools edit the board
  open in KiCad 9/10 via the official `kicad-python` API; a batch
  is one undo step and saving is confirm-gated.
- **Simulation** — built-in zero-dependency SPICE engine (operating
  point, DC sweep, transient, AC) with diode/LED/zener, BJT,
  MOSFET, and behavioral opamp/comparator models; Monte Carlo,
  worst-case corners, temperature sweep, sensitivity analysis.
  raw SPICE decks run through ngspice when installed. See [docs/SIMULATION.md](docs/SIMULATION.md).
- **Engineering analysis** — design review with stable rule IDs,
  true airwire connectivity, clearance DRC-lite, ERC-lite,
  impedance calculator, creepage/clearance estimate, thermal
  estimate, power tree/budget, connector check, preflight gate,
  project health score, risk register.
- **Visual verification** — `render_pcb_png`, `render_schematic_svg`,
  `visual_check`, and a one-file HTML `design_report` (board image
  + schematic + findings + BOM). Pure stdlib, no KiCad needed.
- **Manufacturing** — BOM with orderability health, JLCPCB BOM/CPL,
  fab design-rule presets (JLCPCB/PCBWay), cost estimate,
  assembly guide, bring-up plan, manufacturing package.
- **3D enclosure** — board STL, parametric enclosure (STL + STEP +
  OpenSCAD + FreeCAD script + SolidCraft handoff), connector
  cutouts, vents, screw bosses / snap clips, Blender scene script.
- **Fast & easy** — ~60 ms server import (measured on the dev VM),
  mtime parse cache, `batch_call` for multi-tool requests, `doctor`
  one-call environment diagnosis, on-demand toolsets +
  `search_tools` so agents load only what they need.
- **Agent-safe** — atomic writes with timestamped `.bak`,
  `snapshot_project`, optional `KICAD_MCP_ROOT` sandbox, mutating
  tools annotated as such, CLI parity for every tool.

## Requirements

Only **Python 3.10+** is required. Everything else is optional and
unlocks more capability; without it, the affected tools say so
instead of faking results.

| Software | Needed for | Without it |
|---|---|---|
| **Python 3.10+** (required) | the MCP server itself | — |
| Node 16+ | `npx` distribution route only | use zip/clone/pip |
| KiCad 8/9/10 (`kicad-cli`) | authoritative ERC/DRC, Gerber/drill/position/STEP/PDF export, zone refill | headless review + ERC/DRC-lite only; `fab_ready: false` |
| Freerouting (CLI, or jar + Java 21+, or Docker) | autorouting | manual/Manhattan routing tools |
| ngspice | manufacturer SPICE models | built-in approximate models |
| `kicad-python` (`pip install kicad-python`) + KiCad 9/10 | live IPC editing of the open board | file-based editing |
| FreeCAD / OpenSCAD / SolidCraft | parametric enclosure editing, analytic STEP | generated STL/STEP/scripts still produced |
| Blender | rendered board/enclosure images | generated `bpy` script still produced |

**Full-potential setup:** Python + KiCad + Freerouting gives the
complete loop — design → simulate → autoroute → ERC/DRC → Gerber.
Add ngspice for manufacturer models and FreeCAD/Blender for 3D.

Verify what you have: `kicad-agent-mcp detect` reports
KiCad/Freerouting/IPC; ask the agent to run the `doctor` tool for
the full optional-software diagnosis (including FreeCAD, OpenSCAD,
SolidCraft, Blender, ngspice, Node).

## Installation

### Option A: release zip or git clone (works today)

```bash
unzip kicad-agent-v2.8.0.zip && cd kicad-agent-plugin
# or, once the repo is public:
# git clone https://github.com/santanu-p/kicad-agent.git kicad-agent-plugin
# cd kicad-agent-plugin
```

Nothing to build and no dependencies to install. The server runs
straight from the source tree with `PYTHONPATH=src`.

### Option B: pip

```bash
pip install .            # from the unzipped/cloned directory (works today)
kicad-agent-mcp detect
# (Not published to PyPI — pip install . from the repo is the route.)
```

Note: the pip package installs the **server only**. Skills and
agents come from the zip/repo (see
[Installing the skills bundle](#installing-the-skills-bundle)).

### Option C: npx (no npm publish needed)

`npx` can run the package straight from GitHub or a tarball — it
does not need to be published to the npm registry:

```bash
# From GitHub (once the repo is public):
npx -y github:santanu-p/kicad-agent list-tools        # 143 tools
npx -y github:santanu-p/kicad-agent                    # starts the MCP server

# From a local clone / unzipped release:
npm pack
npx --yes --package ./kicad-agent-mcp-2.8.0.tgz kicad-agent-mcp list-tools
```

For MCP client config, use the same form as the command, e.g.
`"command": "npx", "args": ["-y", "github:santanu-p/kicad-agent", "serve"]`.

The npx launcher finds Python 3.10+ on your PATH
(`KICAD_AGENT_PYTHON` overrides which interpreter it uses).

### Verify your install

```bash
PYTHONPATH=src python3 -m kicad_agent_mcp detect
PYTHONPATH=src python3 -m kicad_agent_mcp list-tools   # 143 tools
PYTHONPATH=src python3 -m unittest discover -s tests   # 79 tests
PYTHONPATH=src python3 -m kicad_agent_mcp call doctor --args '{}'
```

## Connecting your AI client

The installer merges the server into your client's config without
clobbering other servers (existing files get a `.bak`). Run it from
your project directory (config is written there), e.g.
`python3 /path/to/kicad-agent-plugin/scripts/install.py ...`; add `--write` to actually write (default is
print-only), and `--root /path/to/projects` to sandbox all file
access to that directory.

```bash
python3 scripts/install.py --client claude-code --write   # ./.mcp.json
python3 scripts/install.py --client codex                 # prints TOML for ~/.codex/config.toml
python3 scripts/install.py --client cursor --write        # ./.cursor/mcp.json
python3 scripts/install.py --client vscode --write        # ./.vscode/mcp.json
python3 scripts/install.py --client generic               # prints JSON for any MCP client
```

Restart the client afterwards. **Success check:** ask the agent to
run `doctor` — it should report version 2.8.0 and 143 tools.

### Claude Code

`--client claude-code --write` writes `./.mcp.json` in the current
project. Install skills to `~/.claude/skills` (below) so Claude
loads the playbooks automatically.

### Codex

`--client codex` prints a TOML snippet; paste it into
`~/.codex/config.toml`. The repo also ships `.codex-plugin/plugin.json`
for plugin-style installs.

### ChatGPT / Codex plugin upload

Upload the **release zip** as a plugin. The manifests
(`plugin.json`, `.claude-plugin/plugin.json`,
`.codex-plugin/plugin.json`) include the `interface` and `author`
fields the validator requires. After installing, smoke-test with:
*"Run doctor and list the kicad-agent toolsets."* If the validator
rejects a future upload, the error names the missing manifest field
— add it to all three manifests and re-zip (see
[RELEASING.md](RELEASING.md)).

### Cursor / VS Code

`--client cursor --write` / `--client vscode --write` write the
project MCP config (VS Code uses the `"servers"` key; the installer
handles that). Skills: copy the `skills/` folders wherever your
client loads agent skills/rules from.

### Generic MCP client (manual config)

```json
{
  "mcpServers": {
    "kicad-agent": {
      "command": "python3",
      "args": ["-m", "kicad_agent_mcp", "serve"],
      "env": {
        "PYTHONPATH": "/path/to/kicad-agent-plugin/src",
        "KICAD_MCP_ROOT": "/path/to/your/projects"
      }
    }
  }
}
```

Via npx from GitHub: `"command": "npx", "args": ["-y", "github:santanu-p/kicad-agent", "serve"]`.

HTTP transport is also available:
`python3 -m kicad_agent_mcp serve --http 8765` — it binds
**127.0.0.1 only** and has no authentication; never expose it
beyond localhost (tools can write files; use `KICAD_MCP_ROOT`).

### Installing the skills bundle

Skills teach the agent the workflows (playbooks, checklists,
failure modes, verification gates). The installer copies all 13
without overwriting existing ones:

```bash
python3 scripts/install.py --client claude-code --write --skills ~/.claude/skills
```

For other clients, copy each `skills/<name>/` folder to wherever
that client loads skills from. The two agents
(`agents/pcb-designer.md`, `agents/design-reviewer.md`) install the
same way as your client's agent definitions.

## Usage

### First design

```bash
PYTHONPATH=src python3 -m kicad_agent_mcp call design_from_spec \
  --args "{\"spec\": $(cat examples/led_blink_spec.json), \"output_dir\": \"/tmp/led_blink\"}"
```

This generates the ATtiny85 LED-blinker project. **Expected:** the
freshly generated board is intentionally unrouted, so
`design_review` returns verdict `fail` with airwires — that is the
fail-closed gate working, not a bug. Route it (autorouter or
manual tools) and re-review to reach `pass`. The checked-in
`examples/led_blink/` copy is already routed and passing; see
[examples/README.md](examples/README.md).

### Example prompts

- *"Design a 12V→5V buck converter board, 2A output. Simulate the
  feedback divider, autoroute with a 0.6mm power net class, and
  show me the visual check before I order."*
- *"Review the KiCad project in ./my-board — run project_health and
  tell me the top risks."*
- *"Start from the mosfet_switch template, place and autoroute it,
  then generate an enclosure with vents and screw bosses."*
- *"Simulate this divider at −40, 25 and 125 °C and run a Monte
  Carlo with 1% resistors. What's the worst-case output?"*
- *"Prepare the manufacturing package: preflight, BOM health,
  JLCPCB files, assembly guide and bring-up plan."*

CLI equivalents (no MCP client needed):

```bash
PYTHONPATH=src python3 -m kicad_agent_mcp call doctor --args '{}'
PYTHONPATH=src python3 -m kicad_agent_mcp call project_health \
  --args '{"directory": "/path/to/project"}'
PYTHONPATH=src python3 -m kicad_agent_mcp call design_report \
  --args '{"directory": "/path/to/project", "output": "/tmp/report.html"}'
```

### Design spec format

Agents author a JSON spec; `validate_spec` checks it before
`design_from_spec` generates the project:

```json
{
  "name": "led_indicator",
  "board": {"width_mm": 40, "height_mm": 30},
  "components": [
    {"reference": "J1", "value": "PWR", "footprint": "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
     "pins": [{"number": "1", "name": "5V"}, {"number": "2", "name": "GND"}]},
    {"reference": "R1", "value": "330", "footprint": "Resistor_SMD:R_0805",
     "pins": [{"number": "1", "name": "~"}, {"number": "2", "name": "~"}]},
    {"reference": "D1", "value": "LED_RED", "footprint": "LED_SMD:LED_0805",
     "pins": [{"number": "1", "name": "K"}, {"number": "2", "name": "A"}]}
  ],
  "nets": [
    {"name": "5V",  "connections": ["J1.1", "R1.1"]},
    {"name": "LED_A", "connections": ["R1.2", "D1.2"]},
    {"name": "GND", "connections": ["J1.2", "D1.1"]}
  ]
}
```

Full schema (pads, footprint files, net classes, stackups,
hierarchical sheets, fields/MPN): [docs/SPEC.md](docs/SPEC.md).

### Templates

`list_templates` / `create_from_template` — `led_indicator`,
`ldo_3v3` (AMS1117), `sensor_divider`, `mosfet_switch` (AO3400),
`buck_converter` (LM2596), `esp32_breakout`. Templates are
simplified starters: generic pad geometry, no MPNs, unrouted by
design (review fails on airwires until routed). Verify pinouts and
land patterns against datasheets before ordering.

### Reviewing an existing board / manufacturing release

1. `project_health` — 0–100 score + next actions.
2. `preflight_check` — review + DRC-lite + connector + BOM gate.
3. `visual_check` — render and eyeball `board.png`.
4. `bom_health` — every part orderable? `import_bom_csv` to assign
   MPN/LCSC.
5. `manufacturing_package` — Gerber/drill/position via kicad-cli
   when installed; reports `fab_ready` honestly.

## Tool catalog

143 tools in 11 toolsets. Agents can load/unload toolsets at
runtime (`load_toolset` / `unload_toolset`), preselect with
`KICAD_MCP_TOOLSETS=core,schematic,pcb`, and keyword-search with
`search_tools`. Full reference: [docs/TOOLS.md](docs/TOOLS.md).

| Toolset | Tools | Purpose |
|---|---:|---|
| core | 11 | server info, doctor, search, batch, health |
| project | 13 | create/open/snapshot projects, net classes, stackup |
| generate | 4 | spec validation/generation, templates |
| schematic | 10 | components, wires, labels, hierarchy |
| pcb | 29 | footprints, tracks, zones, placement, panelize |
| autorouter | 4 | Freerouting DSN/SES pipeline |
| ipc | 10 | live KiCad GUI editing |
| library | 6 | symbol/footprint search & generation |
| analysis | 33 | review, ERC/DRC-lite, SPICE, engineering calcs |
| export | 17 | Gerber/BOM/JLCPCB/report/visual exports |
| cad3d | 6 | STL/STEP/enclosure/Blender |

The server also exposes MCP **prompts** (`new_board`,
`design_review`, `manufacturing_release`) and **resources**
(tool catalog, skills index) for clients that support them.

Argument conventions vary by tool — check the schema. Common
exceptions: `erc_run`/`drc_run` take `path`; `connector_check`,
`preflight_check`, `project_health`, `risk_register` take
`directory`; `apply_fab_preset`/`get_net_classes`/
`set_net_classes` take `project` (the `.kicad_pro` file);
`compare_designs` takes `pcb_a`/`pcb_b`. 19 tools accept
`dry_run=true`; for the rest, take a `snapshot_project` first.

## Skills & agents

13 skills — a master workflow with playbooks plus 12 domain
skills, each with a checklist, common failures, and verification gates:

| Skill | Use when |
|---|---|
| kicad-design-workflow | any end-to-end board design (start here) |
| kicad-schematic | schematic capture, hierarchy, net labels |
| kicad-pcb-layout | placement, routing, pours, stackup |
| kicad-design-review | reviewing a design, rule findings |
| kicad-erc-drc-debugging | ERC/DRC errors, connectivity faults |
| kicad-libraries | symbols, footprints, parametric generation |
| kicad-manufacturing | fab release, assembly, bring-up |
| kicad-bom-sourcing | BOM, MPN/LCSC, cost |
| kicad-autorouting-ipc | Freerouting, live IPC editing |
| kicad-emc-power | power integrity, thermal, creepage |
| kicad-signal-integrity | impedance, diff pairs, length tuning |
| kicad-simulation | SPICE, Monte Carlo, worst-case |
| kicad-3d-enclosure | enclosure, STL/STEP, Blender |

Agents: **pcb-designer** (designs boards end-to-end) and
**design-reviewer** (audits designs, reports findings by severity).

## Optional software: connecting each

Nothing to configure in most cases — install the tool, make sure
it's on your `PATH`, restart your AI client, and verify with
`doctor`.

- **KiCad** — install KiCad 8/9/10 from kicad.org. The plugin finds
  `kicad-cli` on PATH or in standard install locations; otherwise
  set `KICAD_CLI=/path/to/kicad-cli`. Extra libraries:
  `KICAD_SYMBOL_DIR` / `KICAD_FOOTPRINT_DIR`.
- **Freerouting** — download the CLI from the Freerouting GitHub
  releases and put `freerouting-cli` on PATH, or set
  `FREEROUTING_BIN=/path/to/freerouting-cli`. Alternatives the
  plugin auto-detects: `FREEROUTING_JAR` + Java 21+ (`JAVA_HOME`
  honored), or Docker.
- **ngspice** — install and put on PATH; simulation tools then
  run raw SPICE decks (manufacturer models) through it.
- **KiCad IPC (live GUI editing)** — `pip install kicad-python`,
  open KiCad 9/10 with your board, enable the API server
  (Preferences → Plugins → Enable KiCad API). Non-default endpoint:
  `KICAD_API_SOCKET=/path/to/socket` or
  `KICAD_API_ADDRESS=host:port`.
- **FreeCAD** — run the generated `enclosure_freecad.py` with
  `freecadcmd enclosure_freecad.py` (exports STEP) or paste it into
  FreeCAD's Python console.
- **OpenSCAD** — open `enclosure.scad`, edit parameters, re-render.
- **SolidCraft** — open the generated STL/STEP, or register its own
  MCP server alongside this one (`solidcraft-cli mcp`) and hand the
  agent `enclosure_solidcraft.json`.
- **Blender** — put `blender` on PATH; `export_blender_scene` with
  `render=true` renders headless, or run
  `blender --background --python enclosure_blender.py`.

## Configuration

Environment variables go in the `env` block of your MCP client
config. Full reference: [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

| Variable | Meaning |
|---|---|
| `PYTHONPATH` | must include the plugin `src/` when running from source |
| `KICAD_MCP_ROOT` | sandbox: all file access confined to this directory |
| `KICAD_MCP_TOOLSETS` | preselect toolsets, e.g. `core,schematic,pcb` |
| `KICAD_CLI` | path to `kicad-cli` if not on PATH |
| `KICAD_SYMBOL_DIR` / `KICAD_FOOTPRINT_DIR` | extra KiCad library directories |
| `KICAD_API_SOCKET` / `KICAD_API_ADDRESS` | KiCad IPC endpoint override |
| `FREEROUTING_BIN` | path to Freerouting CLI |
| `FREEROUTING_JAR` | path to Freerouting jar (needs Java 21+) |
| `JAVA_HOME` | Java installation for the jar route |
| `KICAD_AGENT_PYTHON` | Python interpreter for the npx launcher |

```json
"env": {
  "PYTHONPATH": "/path/to/kicad-agent-plugin/src",
  "KICAD_CLI": "/usr/bin/kicad-cli",
  "FREEROUTING_BIN": "/opt/freerouting/freerouting-cli",
  "KICAD_MCP_ROOT": "/path/to/your/projects"
}
```

## How it works

```
AI agent ──MCP (stdio/HTTP)──▶ kicad-agent-mcp (143 tools)
                                  │
              ┌───────────────────┼────────────────────┐
        headless engine      kicad-cli bridge     optional externals
        (S-expression        (ERC/DRC/Gerber/     (Freerouting, ngspice,
         author + review,     STEP/PDF when        FreeCAD, SolidCraft,
         SPICE, geometry,     KiCad installed)     Blender, KiCad IPC)
         visual render)
```

- **Structured spec, not S-expressions.** `validate_spec` rejects
  bad intent before any file is written.
- **Fail-closed gates.** Airwires, clearance, design review,
  preflight, visual check — a stage that did not run did not pass.
- **Honest degradation.** Missing KiCad/Freerouting/ngspice is
  reported with install guidance, never simulated success.
- **Independent package.** Server, skills, agents, examples, tests,
  installer, and manifests are self-contained; external CAD/EDA
  tools are optional unlocks. The pip package installs the server;
  the plugin zip/repo carries skills + agents.

Architecture detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Prior-art research: [docs/RESEARCH.md](docs/RESEARCH.md).
Simulation models: [docs/SIMULATION.md](docs/SIMULATION.md).

## Capability matrix & honest limitations

| Capability | Without KiCad | With KiCad 8/9/10 |
|---|---|---|
| Schematic/PCB authoring & editing | ✅ headless | ✅ |
| Design review, ERC-lite, DRC-lite, clearance, airwires | ✅ heuristics | ✅ |
| Autorouting (Freerouting) | ✅ | ✅ |
| SPICE simulation (built-in models) | ✅ approximate | ✅ |
| Visual verification (PNG/SVG/HTML) | ✅ | ✅ |
| 3D enclosure (STL/STEP/scripts) | ✅ faceted STEP | ✅ |
| Authoritative ERC/DRC | ❌ reported, not faked | ✅ via kicad-cli |
| Gerber/drill/position/STEP/PDF export | ❌ reported, not faked | ✅ via kicad-cli |
| Live GUI editing (IPC) | ❌ | ✅ KiCad 9/10 + kicad-python |

IPC live editing and FreeCAD/OpenSCAD/SolidCraft/Blender execution paths are implemented and verified offline/by parsing, not against live installs on the dev VM.

Known limits, stated plainly:

- Headless review/ERC-lite/DRC-lite are heuristics, **not** ERC/DRC.
- Generic/template footprints must be verified against the real
  datasheet land pattern before ordering.
- Built-in SPICE models are approximate behavioral models;
  simulation proves the model, not the board (no parasitics).
- Impedance/creepage/thermal/via numbers are estimates; the fab's
  stackup and the applicable safety standard are authoritative.
- Generated placement is a starting point; Manhattan routing has
  no obstacle avoidance (use Freerouting for real boards).
- Enclosure component heights are typical values — verify tall
  parts and connector cutouts before printing a final case.

## Security & safety

- **Sandbox:** set `KICAD_MCP_ROOT` to confine all file access to
  your projects directory; path traversal outside it is rejected.
- **Atomic writes:** in-place edits write via temp-file replacement
  and keep a timestamped `.bak`; `snapshot_project` checkpoints a
  whole project.
- **HTTP transport** binds 127.0.0.1 only, no authentication —
  never expose it beyond localhost.
- **Mutating tools** are annotated (`readOnlyHint: false`) so
  clients can gate them; IPC save requires explicit confirmation.
- No network calls, no telemetry. Subprocesses (kicad-cli,
  Freerouting) run with argument arrays, never a shell.
- See [SECURITY.md](SECURITY.md).

## Troubleshooting

- **Tools don't appear in the client** — restart the client after
  installing; check the config path the installer wrote; ask the
  agent to `search_tools` / `load_toolset` (a toolset subset may be
  preselected via `KICAD_MCP_TOOLSETS`).
- **`doctor` shows KiCad missing** — install KiCad or set
  `KICAD_CLI`; file-based tools still work without it.
- **Autorouting unavailable** — install Freerouting CLI, or set
  `FREEROUTING_BIN` / `FREEROUTING_JAR` (+ Java 21+), or Docker.
- **IPC tools can't connect** — KiCad 9/10 must be running with the
  board open and the API enabled (Preferences → Plugins → Enable
  KiCad API); `pip install kicad-python` in the server's Python.
- **ChatGPT plugin upload rejected** — the error names the missing
  manifest field; add it to all three `plugin.json` files and
  re-zip.
- **`npx kicad-agent-mcp` fails** — not on the npm registry (by
  design); use `npx -y github:santanu-p/kicad-agent`, the
  local-tarball route, or zip/clone. If Python is older than
  3.10, set `KICAD_AGENT_PYTHON` to a newer interpreter.
- **Review fails on a fresh template/example** — expected: they are
  unrouted by design (airwires). Route, then re-review.
- **Windows** — use `py` if `python3` is not on PATH; the npx
  launcher tries `python3`, `python`, then `py`.

## FAQ

**Do I need KiCad installed?** No — authoring, review, simulation,
autorouting, and visual verification work headless. You need KiCad
for authoritative ERC/DRC and Gerber export before ordering.

**Is a generated board fab-ready?** Only when `preflight_check`
passes, `bom_health` says ready-to-order, footprints are verified
against datasheets, and KiCad ERC/DRC + zone refill have run. The
tools report `fab_ready` honestly; believe it.

**Which AI client should I use?** Any MCP client. Claude Code and
Codex get skills/agents natively; ChatGPT accepts the plugin zip;
Cursor/VS Code/generic clients use the MCP config.

**How do I update?** Replace the plugin directory with the new
release zip (or `git pull`), re-run the installer, restart the
client. Skills are not overwritten by the installer — delete old
skill folders first if you want fresh copies.

**How do I uninstall?** Remove the `kicad-agent` entry from your
client's MCP config and delete the plugin directory / skill
folders. Your KiCad projects are ordinary files and stay untouched.

## Project layout

```
kicad-agent-plugin/
├── src/kicad_agent_mcp/   # MCP server (143 tools, zero dependencies)
├── skills/                # 13 agent skills (playbooks/checklists)
├── agents/                # pcb-designer, design-reviewer
├── examples/              # led_blink spec + routed example project
├── docs/                  # TOOLS, SPEC, CONFIGURATION, SIMULATION,
│                          # ARCHITECTURE, RESEARCH
├── scripts/               # install.py, gen_tools_doc.py
├── bin/kicad-agent-mcp.js # npx launcher
├── kicad_plugin/          # KiCad PCM metadata + launcher stub
├── plugin.json, .claude-plugin/, .codex-plugin/, .mcp.json
├── package.json (npm) · pyproject.toml (pip)
└── tests/                 # 79 tests
```

## Contributing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests   # 79 tests
python3 scripts/gen_tools_doc.py                      # regenerate docs/TOOLS.md
```

Ground rules: fail-closed verdicts, zero-dependency core, no copied
code from other projects, never fabricate part data/prices/codes.
Full guide: [CONTRIBUTING.md](CONTRIBUTING.md). Release process:
[RELEASING.md](RELEASING.md).

## License

[MIT](LICENSE) licensed. Not affiliated with the KiCad project.
