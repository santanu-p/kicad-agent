# Configuration reference

## Environment variables

Set these in the `env` block of your MCP client config (or the
shell for CLI use).

| Variable | Default | Meaning |
|---|---|---|
| `PYTHONPATH` | — | must include plugin `src/` when running from source |
| `KICAD_MCP_ROOT` | unset (no sandbox) | confine all file access to this directory; traversal rejected |
| `KICAD_MCP_TOOLSETS` | all | comma list of toolsets to load, e.g. `core,schematic,pcb` |
| `KICAD_CLI` | PATH/standard locations | path to `kicad-cli` |
| `KICAD_SYMBOL_DIR` | KiCad defaults | extra symbol library directory |
| `KICAD_FOOTPRINT_DIR` | KiCad defaults | extra footprint library directory |
| `KICAD_API_SOCKET` | KiCad default socket | IPC socket path override |
| `KICAD_API_ADDRESS` | — | IPC TCP endpoint `host:port` |
| `FREEROUTING_BIN` | PATH | path to Freerouting CLI binary |
| `FREEROUTING_JAR` | — | path to Freerouting jar (Java 21+) |
| `JAVA_HOME` | PATH java | Java installation for the jar route |
| `KICAD_AGENT_PYTHON` | python3/python/py | interpreter for the npx launcher |

## CLI

```
kicad-agent-mcp serve [--http PORT]     # MCP server (stdio default;
                                        # HTTP binds 127.0.0.1 only)
kicad-agent-mcp list-tools [--toolset]  # tool catalog
kicad-agent-mcp call <tool> --args '<json>'
kicad-agent-mcp detect                  # KiCad/Freerouting/IPC detection
```

From source: `PYTHONPATH=src python3 -m kicad_agent_mcp ...`.

## Toolsets

11 toolsets (core, project, generate, schematic, pcb, autorouter,
ipc, library, analysis, export, cad3d). Load/unload at runtime with
`load_toolset`/`unload_toolset` (clients get
`notifications/tools/list_changed`), preselect with
`KICAD_MCP_TOOLSETS`, discover with `search_tools`.

## Safety model

Atomic writes + timestamped `.bak` for in-place edits;
`snapshot_project` checkpoints; mutating tools annotated
`readOnlyHint: false`; IPC save confirm-gated; HTTP localhost-only
with no authentication. See [../SECURITY.md](../SECURITY.md).
