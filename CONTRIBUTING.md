# Contributing to kicad-agent

Thanks for helping make AI-driven PCB design safer and more capable.

## Ground rules

- **Fail closed.** Never return a fake pass. If KiCad/Freerouting/an
  external tool is missing or a check cannot run, return a structured
  error or an explicit "not verified" — the honest capability matrix
  in the README is a feature, not a limitation.
- **Zero dependencies in the core.** The MCP server must keep running
  on the Python 3.10+ standard library alone. Optional integrations
  (kicad-python, ngspice, FreeCAD…) are detected at runtime.
- **No copied code** from commercial/closed-source EDA tools.
  Architectural lessons are welcome; implementations must be original.
- **Never fabricate** part data, LCSC codes, prices, or model
  parameters. Approximate models must say so in their output.

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests   # full suite
PYTHONPATH=src python3 -m kicad_agent_mcp list-tools   # tool registry
```

- New tools: register in `src/kicad_agent_mcp/tools.py` (or the
  relevant module) with argument descriptions and a correct
  `mutating` flag (writers must not advertise read-only), add tests,
  regenerate `docs/TOOLS.md` with
  `python3 scripts/gen_tools_doc.py`, and cover the tool in at
  least one skill under `skills/`.
- New skills: one directory per skill with a `SKILL.md`
  (frontmatter `name` + `description` with triggers, then workflow,
  checklist, common failures, verification).
- Keep version/counts in sync (full list in
  [RELEASING.md](RELEASING.md)): `tools.py` VERSION, `plugin.json`,
  `.claude-plugin/`, `.codex-plugin/`, `package.json`,
  `pyproject.toml`, `kicad_plugin/metadata.json`, README counts,
  workflow skill count, `docs/TOOLS.md`, CHANGELOG.
- Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
  Spec format: [docs/SPEC.md](docs/SPEC.md).

## Pull requests

Small, focused PRs with tests. Describe what was verified and how —
especially anything touching ERC/DRC, routing, simulation models, or
manufacturing output. If a change was verified against real KiCad,
Freerouting, FreeCAD, SolidCraft, or Blender, say which version.

## License

By contributing you agree your work is licensed under the MIT License
(see `LICENSE`).
