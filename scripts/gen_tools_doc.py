#!/usr/bin/env python3
"""Regenerate docs/TOOLS.md from the live tool registry."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
from kicad_agent_mcp.tools import TOOLS  # noqa: E402

TOOLSETS = ["core", "project", "generate", "schematic", "pcb",
            "autorouter", "ipc", "library", "analysis", "export", "cad3d"]


def main() -> int:
    dry = sum(1 for t in TOOLS.values()
              if "dry_run" in t.input_schema["properties"])
    lines = ["# Tool reference", "",
             f"{len(TOOLS)} tools in {len(TOOLSETS)} toolsets. In-place "
             "editors write atomically and keep a timestamped `.bak`; "
             f"{dry} tools accept `dry_run=true` (for the rest, take a "
             "`snapshot_project` first). Toolsets can be loaded/unloaded "
             "at runtime (`load_toolset`/`unload_toolset`) or preselected "
             "with `KICAD_MCP_TOOLSETS=core,schematic,pcb`.", ""]
    for toolset in TOOLSETS:
        tools = [t for t in TOOLS.values() if t.toolset == toolset]
        lines += [f"## {toolset} ({len(tools)})", "",
                  "| Tool | Mutates | Description |", "|---|---|---|"]
        for t in tools:
            desc = t.description.replace("|", "\\|")
            lines.append(f"| `{t.name}` | {'yes' if t.mutating else 'no'} | {desc} |")
        lines.append("")
        for t in tools:
            props = t.input_schema["properties"]
            required = set(t.input_schema["required"])
            if props:
                lines.append(f"**`{t.name}`** arguments: " + ", ".join(
                    f"`{k}`{'*' if k in required else ''} ({v.get('type', '')})"
                    for k, v in props.items()) + "  (* = required)")
                lines.append("")
    out = pathlib.Path(__file__).parent.parent / "docs" / "TOOLS.md"
    out.write_text("\n".join(lines))
    print(f"docs/TOOLS.md: {len(TOOLS)} tools")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
