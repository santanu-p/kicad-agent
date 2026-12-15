"""Bridge to a locally installed KiCad (kicad-cli) and IPC detection.

Everything file-based in this plugin works with no KiCad installed.
ERC / DRC / Gerber / STEP need the real KiCad engine, so those tools
shell out to ``kicad-cli`` when present and return a structured,
actionable error when it is not — never a fake pass.
"""
from __future__ import annotations

import glob
import json
import os
import platform
import shutil
import socket
import subprocess
from pathlib import Path

_CANDIDATES = [
    "kicad-cli",
    "/usr/bin/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/kicad/bin/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\8.0\bin\kicad-cli.exe",
]


def find_kicad_cli() -> str | None:
    env = os.environ.get("KICAD_CLI", "").strip()
    if env and Path(env).exists():
        return env
    for cand in _CANDIDATES:
        found = shutil.which(cand) if "/" not in cand and "\\" not in cand else (cand if Path(cand).exists() else None)
        if found:
            return found
    for pattern in (r"C:\Program Files\KiCad\*\bin\kicad-cli.exe",
                    "/Applications/KiCad*/KiCad.app/Contents/MacOS/kicad-cli"):
        hits = sorted(glob.glob(pattern), reverse=True)
        if hits:
            return hits[0]
    return None


def kicad_cli_version(cli: str | None = None) -> str | None:
    cli = cli or find_kicad_cli()
    if not cli:
        return None
    try:
        r = subprocess.run([cli, "version"], capture_output=True, text=True, timeout=30)
        return (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else None
    except Exception:
        return None


def library_dirs() -> dict:
    """Standard KiCad symbol/footprint library locations that exist here."""
    home = Path.home()
    symbol_candidates = [
        "/usr/share/kicad/symbols", "/usr/local/share/kicad/symbols",
        "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols",
        r"C:\Program Files\KiCad\9.0\share\kicad\symbols",
        r"C:\Program Files\KiCad\8.0\share\kicad\symbols",
        str(home / ".local/share/kicad/symbols"),
    ]
    footprint_candidates = [p.replace("symbols", "footprints") for p in symbol_candidates]
    env_sym = os.environ.get("KICAD_SYMBOL_DIR", "")
    env_fp = os.environ.get("KICAD_FOOTPRINT_DIR", "")
    if env_sym:
        symbol_candidates.insert(0, env_sym)
    if env_fp:
        footprint_candidates.insert(0, env_fp)
    return {
        "symbol_dirs": [p for p in symbol_candidates if Path(p).is_dir()],
        "footprint_dirs": [p for p in footprint_candidates if Path(p).is_dir()],
    }


def ipc_status() -> dict:
    """Detect a running KiCad IPC API endpoint (KiCad 9+, opt-in in prefs).

    We only *detect*; live-editor mutation over IPC needs KiCad running
    with Preferences > Plugins > Enable KiCad API. File-based tools in
    this plugin are the headless path and need no running editor.
    """
    sock = os.environ.get("KICAD_API_SOCKET", "")
    candidates = [sock] if sock else []
    tmp = os.environ.get("TMPDIR", "/tmp")
    candidates += glob.glob(os.path.join(tmp, "kicad", "api*.sock"))
    candidates += glob.glob("/tmp/kicad/api*.sock")
    found = [c for c in candidates if c and Path(c).exists()]
    tcp = os.environ.get("KICAD_API_ADDRESS", "")
    tcp_open = None
    if tcp and ":" in tcp:
        host, _, port = tcp.rpartition(":")
        try:
            with socket.create_connection((host or "127.0.0.1", int(port)), timeout=1.5):
                tcp_open = True
        except Exception:
            tcp_open = False
    return {
        "ipc_socket_found": bool(found),
        "ipc_sockets": found,
        "ipc_tcp_address": tcp or None,
        "ipc_tcp_reachable": tcp_open,
        "hint": ("Enable in KiCad: Preferences > Plugins > Enable KiCad API, "
                 "then restart KiCad. Headless file tools work without it."),
    }


def detect() -> dict:
    cli = find_kicad_cli()
    try:
        from . import freerouting as _fr
        autorouter = _fr.detect()
    except Exception as e:
        autorouter = {"available": False, "error": str(e)}
    try:
        from . import ipc as _ipc
        kipy = _ipc.kipy_installed()
    except Exception:
        kipy = {"installed": False}
    return {
        "autorouter": autorouter,
        "ipc_kipy": kipy,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "kicad_cli": cli,
        "kicad_cli_version": kicad_cli_version(cli) if cli else None,
        "kicad_installed": bool(cli),
        "libraries": library_dirs(),
        "ipc": ipc_status(),
        "capabilities": {
            "file_based_design": True,
            "autorouting": bool(autorouter.get("available")),
            "ipc_live_editing": bool(kipy.get("installed")),
            "erc_drc": bool(cli),
            "gerber_step_pdf_export": bool(cli),
            "note": ("Install KiCad 8/9/10 for ERC/DRC and manufacturing exports; "
                     "schematic/PCB authoring, review and BOM work without it.")
            if not cli else "Full toolchain available via kicad-cli.",
        },
    }


class KicadCliMissing(RuntimeError):
    pass


def run_cli(args: list[str], timeout: int = 300) -> dict:
    cli = find_kicad_cli()
    if not cli:
        raise KicadCliMissing(
            "kicad-cli not found. Install KiCad 8/9/10 (https://www.kicad.org/download/) "
            "or set KICAD_CLI=/path/to/kicad-cli. File-based tools still work."
        )
    proc = subprocess.run([cli, *args], capture_output=True, text=True, timeout=timeout)
    return {
        "command": [cli, *args],
        "exit_code": proc.returncode,
        "stdout": proc.stdout[-8000:],
        "stderr": proc.stderr[-8000:],
        "ok": proc.returncode == 0,
    }


def run_check(kind: str, design_file: Path, report_path: Path) -> dict:
    """ERC or DRC with a JSON report parsed back into structured findings."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "erc":
        args = ["sch", "erc", "--format", "json", "-o", str(report_path), str(design_file)]
    else:
        args = ["pcb", "drc", "--format", "json", "--schematic-parity",
                "-o", str(report_path), str(design_file)]
    if report_path.exists():
        report_path.unlink()  # never parse a stale report
    result = run_cli(args)
    findings: list = []
    if report_path.exists():
        try:
            data = json.loads(report_path.read_text(encoding="utf-8", errors="replace"))
            findings = _extract_findings(data)
            result["report"] = data
        except Exception as e:  # report may be plain text on old versions
            result["report_parse_error"] = str(e)
            result["report_text"] = report_path.read_text(errors="replace")[-8000:]
    errors = [f for f in findings if str(f.get("severity", "")).lower() == "error"]
    warnings = [f for f in findings if str(f.get("severity", "")).lower() == "warning"]
    report = result.get("report")
    recognized = isinstance(report, dict) and bool(
        {"violations", "sheets", "$schema", "coordinate_units"} & set(report))
    if "report" in result and not recognized:
        result["report_unrecognized"] = (
            "report parsed but has no recognized KiCad ERC/DRC structure; "
            "not counted as a pass")
    result.update({
        "kind": kind, "file": str(design_file), "report_path": str(report_path),
        "findings": findings, "error_count": len(errors), "warning_count": len(warnings),
        "passed": bool(result.get("ok")) and recognized and len(errors) == 0,
    })
    return result


def _extract_findings(data) -> list[dict]:
    out: list[dict] = []

    def visit(obj):
        if isinstance(obj, dict):
            if "severity" in obj and ("description" in obj or "type" in obj):
                out.append({
                    "severity": obj.get("severity"),
                    "type": obj.get("type"),
                    "description": obj.get("description"),
                    "items": obj.get("items"),
                })
            for v in obj.values():
                visit(v)
        elif isinstance(obj, list):
            for v in obj:
                visit(v)

    visit(data)
    return out
