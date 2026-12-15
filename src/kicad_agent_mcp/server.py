"""MCP server (stdio + optional HTTP) and CLI, zero dependencies.

Implements the Model Context Protocol JSON-RPC surface agents need:
initialize, ping, tools/list, tools/call, resources/list+read,
prompts/list+get, and notifications/tools/list_changed for toolsets.
Protocol versions: negotiates 2025-06-18 / 2025-03-26 / 2024-11-05.

CLI (same tools, for agents/humans without MCP):
  kicad-agent-mcp serve [--http PORT]
  kicad-agent-mcp list-tools [--toolset schematic]
  kicad-agent-mcp call design_review --args '{"directory": "..."}'
  kicad-agent-mcp detect
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

from .tools import TOOLS, VERSION, ToolError

SUPPORTED_PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]

_default = os.environ.get("KICAD_MCP_TOOLSETS", "").strip()
if _default:
    ACTIVE_TOOLSETS: set[str] = {t.strip() for t in _default.split(",") if t.strip()} | {"core"}
else:
    ACTIVE_TOOLSETS = {t.toolset for t in TOOLS.values()}

_stdout = sys.stdout
SERVING_STDIO = False


def notify_tools_changed() -> None:
    if not SERVING_STDIO:
        return
    try:
        _send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
    except Exception:
        pass


def _send(obj: dict) -> None:
    _stdout.write(json.dumps(obj) + "\n")
    _stdout.flush()


def _result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


PROMPTS = {
    "new_board": {
        "description": "Design a new board end-to-end from a requirements brief",
        "arguments": [{"name": "requirements", "description": "What the board must do",
                       "required": True}],
        "template": (
            "Design a KiCad board for: {requirements}\n\n"
            "Workflow (kicad-agent tools): 1) detect_kicad. 2) Write a structured spec "
            "(components with real pin lists from datasheets, nets as REF.PIN connections) and "
            "validate_spec it. 3) design_from_spec. 4) design_review; fix every error. "
            "5) erc_run + drc_run if kicad-cli exists; never claim a pass you did not run. "
            "6) Route remaining nets, re-run DRC. 7) bom_health, then manufacturing_package. "
            "Report verdicts honestly, including unrouted nets and generic-footprint risks."
        ),
    },
    "design_review": {
        "description": "Review an existing KiCad project before ordering boards",
        "arguments": [{"name": "directory", "description": "Project directory", "required": True}],
        "template": (
            "Review the KiCad project at {directory}. Run project_info, design_review, "
            "cross_check_sch_pcb, bom_health, connectivity_report, and erc_run/drc_run if "
            "kicad-cli is available. Group findings by severity with rule IDs and evidence, "
            "separate 'must fix before fab' from 'should fix', and do not edit files unless asked."
        ),
    },
    "manufacturing_release": {
        "description": "Prepare a fab-ready manufacturing package with release gates",
        "arguments": [{"name": "directory", "description": "Project directory", "required": True}],
        "template": (
            "Prepare a manufacturing release for {directory}. Gates, in order: design_review "
            "verdict != fail; erc_run and drc_run pass (or explicitly report kicad-cli missing); "
            "bom_health ready_to_order or list blockers; then manufacturing_package and report "
            "zip path, included/missing items, and fab_ready exactly as returned."
        ),
    },
}


def _resources() -> list[dict]:
    return [
        {"uri": "kicad://server-info", "name": "Server info", "mimeType": "application/json"},
        {"uri": "kicad://tools", "name": "Tool catalog", "mimeType": "application/json"},
        {"uri": "kicad://skills", "name": "Bundled skills index", "mimeType": "text/markdown"},
        {"uri": "kicad://workflow", "name": "End-to-end workflow", "mimeType": "text/markdown"},
    ]


def _read_resource(uri: str) -> dict:
    if uri == "kicad://server-info":
        text = json.dumps(TOOLS["server_info"].handler({}), indent=2)
        mime = "application/json"
    elif uri == "kicad://tools":
        text = json.dumps([{"name": t.name, "toolset": t.toolset,
                            "description": t.description} for t in TOOLS.values()], indent=2)
        mime = "application/json"
    elif uri == "kicad://skills":
        text = _skills_index()
        mime = "text/markdown"
    elif uri == "kicad://workflow":
        text = WORKFLOW
        mime = "text/markdown"
    else:
        raise ToolError(f"unknown resource {uri}")
    return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}


def _skills_index() -> str:
    roots = [Path(__file__).resolve().parents[2] / "skills",
             Path.cwd() / "skills"]
    lines = ["# Bundled KiCad skills", ""]
    for root in roots:
        if root.is_dir():
            for skill in sorted(root.glob("*/SKILL.md")):
                lines.append(f"- **{skill.parent.name}** — {skill}")
            break
    if len(lines) == 2:
        lines.append("(skills folder not found next to the server; see plugin repo)")
    return "\n".join(lines)


WORKFLOW = """# KiCad agent workflow (end to end)

1. `detect_kicad` — know whether ERC/DRC/Gerber are available before promising them.
2. New design: write a structured spec, `validate_spec`, then `design_from_spec`.
   Existing design: `project_info` + `schematic_summary` + `pcb_summary`.
3. `design_review` — fix every `error` finding; warnings need a conscious decision.
4. `erc_run` / `drc_run` when kicad-cli exists. Never report a pass that did not run.
5. Route (`route_net_manhattan`, `add_track`, `add_via`, `add_zone`), re-run DRC.
6. `bom_generate` + `bom_health` — every part needs footprint + orderable identity.
7. `manufacturing_package` — report `fab_ready`, `included`, `missing` verbatim.

Safety: mutating tools write atomically and keep `.bak` files; `dry_run`
previews; `KICAD_MCP_ROOT` sandboxes all file access to one tree.
"""


def handle(request: dict) -> dict | None:
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params") or {}
    is_notification = req_id is None

    try:
        if method == "initialize":
            client_version = params.get("protocolVersion", "")
            version = client_version if client_version in SUPPORTED_PROTOCOLS \
                else SUPPORTED_PROTOCOLS[0]
            return _result(req_id, {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": True},
                                 "resources": {}, "prompts": {}},
                "serverInfo": {"name": "kicad-agent-mcp", "version": VERSION},
                "instructions": WORKFLOW,
            })
        if method in ("notifications/initialized", "notifications/cancelled"):
            return None
        if method == "ping":
            return _result(req_id, {})
        if method == "tools/list":
            tools = [t.public() for t in TOOLS.values() if t.toolset in ACTIVE_TOOLSETS]
            return _result(req_id, {"tools": tools})
        if method == "tools/call":
            return _result(req_id, call_tool(params.get("name", ""),
                                             params.get("arguments") or {}))
        if method == "resources/list":
            return _result(req_id, {"resources": _resources()})
        if method == "resources/read":
            return _result(req_id, _read_resource(params.get("uri", "")))
        if method == "prompts/list":
            return _result(req_id, {"prompts": [
                {"name": name, "description": p["description"], "arguments": p["arguments"]}
                for name, p in PROMPTS.items()]})
        if method == "prompts/get":
            prompt = PROMPTS.get(params.get("name", ""))
            if not prompt:
                return _error(req_id, -32602, f"unknown prompt {params.get('name')}")
            args = params.get("arguments") or {}
            text = prompt["template"]
            for key, value in args.items():
                text = text.replace("{" + key + "}", str(value))
            return _result(req_id, {
                "description": prompt["description"],
                "messages": [{"role": "user",
                              "content": {"type": "text", "text": text}}]})
        if is_notification:
            return None
        return _error(req_id, -32601, f"method not found: {method}")
    except Exception as e:  # protocol-level failure; tool errors are isError results
        traceback.print_exc(file=sys.stderr)
        if is_notification:
            return None
        return _error(req_id, -32603, f"internal error: {e}")


def call_tool(name: str, arguments: dict) -> dict:
    tool = TOOLS.get(name)
    if tool is None:
        return _tool_error(f"unknown tool {name!r} — try search_tools")
    if tool.toolset not in ACTIVE_TOOLSETS:
        return _tool_error(
            f"tool {name} is in toolset '{tool.toolset}', which is not loaded. "
            f"Call load_toolset with ['{tool.toolset}'] first.")
    missing = [r for r in tool.input_schema.get("required", []) if r not in arguments]
    if missing:
        return _tool_error(f"{name}: missing required argument(s): {missing}")
    if not isinstance(arguments, dict):
        return _tool_error(f"{name}: arguments must be an object")
    type_checks = {"string": str, "number": (int, float), "integer": int,
                   "boolean": bool, "array": list, "object": dict}
    for arg, spec in tool.input_schema.get("properties", {}).items():
        if arg not in arguments or arguments[arg] is None:
            continue
        expected = spec.get("type")
        if expected in type_checks:
            value = arguments[arg]
            if expected in ("number", "integer") and isinstance(value, bool):
                return _tool_error(f"{name}: argument {arg!r} must be {expected}")
            if not isinstance(value, type_checks[expected]):
                return _tool_error(
                    f"{name}: argument {arg!r} must be {expected}, "
                    f"got {type(value).__name__}")
    try:
        result = tool.handler(arguments)
    except (ToolError, FileNotFoundError, ValueError) as e:
        return _tool_error(str(e))
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        return _tool_error(f"{name} failed: {type(e).__name__}: {e}")
    if not isinstance(result, dict):
        result = {"result": result}
    return {
        "content": [{"type": "text", "text": json.dumps(result, indent=2, default=str)}],
        "structuredContent": result,
        "isError": bool(result.get("ok") is False and result.get("error")),
    }


def _tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": json.dumps({"error": message}, indent=2)}],
            "structuredContent": {"error": message}, "isError": True}


def serve_stdio() -> int:
    global SERVING_STDIO
    SERVING_STDIO = True
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            _send(_error(None, -32700, "parse error"))
            continue
        response = handle(request)
        if response is not None:
            _send(response)
    return 0


def serve_http(port: int) -> int:
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            host = (self.headers.get("Host") or "").split(":")[0]
            origin = self.headers.get("Origin") or ""
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
            if host not in ("127.0.0.1", "localhost", "::1", ""):
                self._reply(403, _error(None, -32600, "forbidden host"))
                return
            if origin and not any(origin.startswith(f"http://{h}")
                                  for h in ("127.0.0.1", "localhost")):
                self._reply(403, _error(None, -32600, "cross-origin forbidden"))
                return
            if ctype != "application/json":
                self._reply(415, _error(None, -32600,
                                        "Content-Type must be application/json"))
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                self._reply(400, _error(None, -32600, "bad Content-Length"))
                return
            if length < 0 or length > 10_000_000:
                self._reply(413, _error(None, -32600, "body too large"))
                return
            try:
                request = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                self._reply(400, _error(None, -32700, "parse error"))
                return
            response = handle(request)
            if response is None:
                self.send_response(202)
                self.end_headers()
            else:
                self._reply(200, response)

        def do_GET(self):  # noqa: N802
            self._reply(200, {"name": "kicad-agent-mcp", "version": VERSION,
                              "transport": "http-jsonrpc", "tools": len(TOOLS)})

        def _reply(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # keep stdout clean
            print(*args, file=sys.stderr)

    print(f"kicad-agent-mcp HTTP JSON-RPC on http://127.0.0.1:{port}/ "
          "(local only; put a reverse proxy + auth in front for anything else)",
          file=sys.stderr)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kicad-agent-mcp",
                                     description="KiCad MCP server + CLI for AI agents")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="run the MCP server (stdio default)")
    serve.add_argument("--http", type=int, metavar="PORT", help="serve HTTP JSON-RPC instead")
    lst = sub.add_parser("list-tools", help="list tools as JSON")
    lst.add_argument("--toolset", help="filter by toolset")
    call = sub.add_parser("call", help="call one tool directly")
    call.add_argument("tool")
    call.add_argument("--args", default="{}", help="JSON arguments")
    sub.add_parser("detect", help="detect local KiCad installation")
    args = parser.parse_args(argv)

    if args.command in (None, "serve"):
        if getattr(args, "http", None):
            return serve_http(args.http)
        return serve_stdio()
    if args.command == "list-tools":
        tools = [t for t in TOOLS.values()
                 if not args.toolset or t.toolset == args.toolset]
        try:
            print(json.dumps([{"name": t.name, "toolset": t.toolset,
                               "description": t.description,
                               "inputSchema": t.input_schema} for t in tools], indent=2))
        except BrokenPipeError:
            pass
        return 0
    if args.command == "detect":
        print(json.dumps(TOOLS["detect_kicad"].handler({}), indent=2))
        return 0
    if args.command == "call":
        try:
            arguments = json.loads(args.args)
        except json.JSONDecodeError as e:
            print(json.dumps({"error": f"--args is not valid JSON: {e}"}))
            return 2
        result = call_tool(args.tool, arguments)
        print(result["content"][0]["text"])
        return 1 if result["isError"] else 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
