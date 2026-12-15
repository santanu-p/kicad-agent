#!/usr/bin/env python3
"""Install kicad-agent MCP + skills into an AI client.

Examples:
  python3 scripts/install.py --client claude-code            # print config
  python3 scripts/install.py --client claude-code --write    # merge ./.mcp.json
  python3 scripts/install.py --client codex --write          # ~/.codex/config.toml snippet appended
  python3 scripts/install.py --client cursor --write         # merge ./.cursor/mcp.json
  python3 scripts/install.py --client vscode --write         # merge ./.vscode/mcp.json
  python3 scripts/install.py --client generic                # print JSON for any MCP client
  python3 scripts/install.py --skills ~/.claude/skills       # copy skills bundle there

Merging never clobbers other servers; existing files get a .bak copy.
Add --root /path/to/projects to sandbox the server with KICAD_MCP_ROOT.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]


def server_config(root: str | None) -> dict:
    env = {"PYTHONPATH": str(PLUGIN_ROOT / "src")}
    if root:
        env["KICAD_MCP_ROOT"] = str(Path(root).expanduser().resolve())
    return {
        "command": sys.executable or "python3",
        "args": ["-m", "kicad_agent_mcp", "serve"],
        "env": env,
    }


def merge_json(path: Path, key: str, server: dict) -> None:
    data = {}
    if path.exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            raise SystemExit(f"{path} is not valid JSON — fix it first (backup kept)")
    data.setdefault(key, {})["kicad-agent"] = server
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {path} (server 'kicad-agent' merged under '{key}')")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client", choices=["claude-code", "codex", "cursor",
                                             "vscode", "generic"], default="generic")
    parser.add_argument("--write", action="store_true",
                        help="actually write/merge the client config (default: print)")
    parser.add_argument("--root", help="sandbox directory for KICAD_MCP_ROOT")
    parser.add_argument("--skills", metavar="DIR",
                        help="copy the skills bundle into DIR (combines with --client/--write)")
    args = parser.parse_args()

    if args.skills:
        dest = Path(args.skills).expanduser()
        dest.mkdir(parents=True, exist_ok=True)
        copied = []
        for skill in sorted((PLUGIN_ROOT / "skills").glob("*/SKILL.md")):
            target = dest / skill.parent.name
            if target.exists():
                print(f"skip {target} (exists)")
                continue
            shutil.copytree(skill.parent, target)
            copied.append(skill.parent.name)
        print(f"installed skills: {copied or 'none (all present)'} -> {dest}")
        if not args.write and "--client" not in __import__("sys").argv:
            return 0

    server = server_config(args.root)
    if args.client == "codex":
        env_lines = "\n".join(f'{k} = "{v}"' for k, v in server["env"].items())
        snippet = (f'\n[mcp_servers.kicad-agent]\ncommand = "{server["command"]}"\n'
                   f'args = ["-m", "kicad_agent_mcp", "serve"]\n\n'
                   f'[mcp_servers.kicad-agent.env]\n{env_lines}\n')
        if args.write:
            config = Path.home() / ".codex" / "config.toml"
            config.parent.mkdir(parents=True, exist_ok=True)
            existing = config.read_text() if config.exists() else ""
            if "mcp_servers.kicad-agent" in existing:
                print(f"{config} already has kicad-agent — leaving it unchanged")
                return 0
            if config.exists():
                shutil.copy2(config, config.with_suffix(".toml.bak"))
            with config.open("a") as fh:
                fh.write(snippet)
            print(f"appended kicad-agent to {config}")
        else:
            print("# add to ~/.codex/config.toml:" + snippet)
        return 0

    targets = {
        "claude-code": (Path.cwd() / ".mcp.json", "mcpServers"),
        "cursor": (Path.cwd() / ".cursor" / "mcp.json", "mcpServers"),
        "vscode": (Path.cwd() / ".vscode" / "mcp.json", "servers"),
    }
    if args.client == "generic" or not args.write:
        key = targets.get(args.client, (None, "mcpServers"))[1]
        print(json.dumps({key: {"kicad-agent": server}}, indent=2))
        if args.client in targets:
            print(f"# merge into {targets[args.client][0]} (or re-run with --write)",
                  file=sys.stderr)
        return 0
    path, key = targets[args.client]
    merge_json(path, key, server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
