"""KiCad PCM action plugin: launches / reports the kicad-agent MCP server.

Install via KiCad Plugin and Content Manager (metadata.json in this
folder's parent package) or copy this folder into KiCad's scripting
plugins directory. The MCP server itself is the product; this plugin is
the in-KiCad front door: it shows how to connect your AI agent and can
start the HTTP transport for local clients.
"""
import os
import subprocess
import sys
import threading

try:
    import pcbnew
    import wx
except Exception:  # headless import (tests, docs) must not crash
    pcbnew = None
    wx = None


def _plugin_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def start_http_server(port: int = 8765) -> subprocess.Popen:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(_plugin_root(), "src")
    return subprocess.Popen(
        [sys.executable, "-m", "kicad_agent_mcp", "serve", "--http", str(port)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


if pcbnew is not None and wx is not None:

    class KicadAgentPlugin(pcbnew.ActionPlugin):
        def defaults(self):
            self.name = "KiCad Agent (MCP)"
            self.category = "AI / Automation"
            self.description = ("Start the kicad-agent MCP server and show "
                                "AI-client connection instructions")
            self.show_toolbar_button = True

        def Run(self):  # noqa: N802 - KiCad API name
            proc = start_http_server()
            board = pcbnew.GetBoard()
            board_path = board.GetFileName() if board else "(no board open)"
            message = (
                "kicad-agent MCP server started (HTTP JSON-RPC):\n"
                "  http://127.0.0.1:8765/\n\n"
                f"Open board: {board_path}\n\n"
                "Connect your AI agent (Claude Code / Codex / Cursor) with the\n"
                "stdio config from scripts/install.py, or point an HTTP MCP\n"
                "client at the URL above. Skills bundle: skills/ in the plugin.\n\n"
                f"Server PID: {proc.pid} (stop it from your task manager / kill)."
            )
            wx.MessageBox(message, "KiCad Agent (MCP)", wx.OK | wx.ICON_INFORMATION)

    KicadAgentPlugin().register()
