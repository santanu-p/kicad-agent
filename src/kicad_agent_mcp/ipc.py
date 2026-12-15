"""KiCad IPC live editing via the official kicad-python (kipy) binding.

KiCad 9+ exposes an IPC API (protobuf over an NNG socket) when enabled in
Preferences > Plugins > Enable KiCad API, with a board open in the PCB
editor. Edits land in the live editor as single undo steps (commit
batches) — the user sees them immediately and can Ctrl-Z.

kipy is an *optional* dependency (`pip install kicad-python`); everything
else in this plugin stays zero-dependency. When kipy or a running KiCad
is absent, tools return structured setup instructions instead of failing
opaquely. File-based tools remain the headless path.

API surface used (verified against kicad-python 0.9.3):
  KiCad(socket_path, timeout_ms).get_version() / .get_board()
  board.get_footprints/get_tracks/get_vias/get_nets/get_zones
  board.begin_commit/push_commit/drop_commit, update_items/create_items/
  remove_items, refill_zones, save, get_selection
  FootprintInstance.position/orientation/reference_field, Track, Via, Net
  kipy.geometry.Vector2.from_xy_mm, Angle.from_degrees
Units: kipy positions are nanometres; this module speaks millimetres.
"""
from __future__ import annotations

import importlib
import os
from typing import Any

from . import cli_bridge

NM_PER_MM = 1_000_000

SETUP = [
    "pip install kicad-python   (the official kipy binding; optional dependency)",
    "In KiCad 9/10: Preferences > Plugins > Enable KiCad API, restart KiCad",
    "Open the board in the PCB editor (IPC edits the live, open document)",
    "If KiCad runs elsewhere, set KICAD_API_SOCKET to its socket path",
]


class IpcUnavailable(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason

    def as_dict(self) -> dict:
        return {"ok": False, "connected": False, "error": self.reason,
                "setup": SETUP,
                "fallback": "file-based tools (move_footprint, add_track, ...) "
                            "edit the .kicad_pcb on disk; reload it in KiCad"}


def _kipy():
    try:
        return importlib.import_module("kipy")
    except ImportError:
        raise IpcUnavailable("kicad-python (kipy) is not installed")


def kipy_installed() -> dict:
    try:
        kipy = importlib.import_module("kipy")
        version = None
        try:
            from importlib.metadata import version as pkg_version
            version = pkg_version("kicad-python")
        except Exception:
            pass
        return {"installed": True, "version": version,
                "api_version": str(getattr(kipy, "KICAD_API_VERSION", "") or "") or None}
    except ImportError:
        return {"installed": False, "version": None}


def connect(socket_path: str | None = None, timeout_ms: int = 5000):
    """Return (kicad, board). Raises IpcUnavailable with setup steps."""
    kipy = _kipy()
    sock = socket_path or os.environ.get("KICAD_API_SOCKET") or None
    try:
        kicad = kipy.KiCad(socket_path=sock, timeout_ms=timeout_ms) \
            if sock else kipy.KiCad(timeout_ms=timeout_ms)
        version = kicad.get_version()
    except IpcUnavailable:
        raise
    except Exception as e:
        raise IpcUnavailable(
            f"could not connect to KiCad IPC ({type(e).__name__}: {e}). "
            "Is KiCad running with the API enabled?")
    try:
        board = kicad.get_board()
    except Exception as e:
        raise IpcUnavailable(
            f"connected to KiCad {version} but no board is open in the PCB "
            f"editor ({type(e).__name__}: {e})")
    return kicad, board, version


def status(connect_attempt: bool = True) -> dict:
    result: dict[str, Any] = {
        "kipy": kipy_installed(),
        "socket": cli_bridge.ipc_status(),
        "connected": False,
    }
    if not result["kipy"]["installed"]:
        result["setup"] = SETUP
        return result
    if connect_attempt:
        try:
            kicad, board, version = connect()
            result.update({
                "connected": True,
                "kicad_version": str(version),
                "board": _board_name(board),
                "footprint_count": len(list(board.get_footprints())),
                "net_count": len(list(board.get_nets())),
            })
        except IpcUnavailable as e:
            result["error"] = e.reason
            result["setup"] = SETUP
    return result


def _board_name(board) -> str | None:
    try:
        return board.name
    except Exception:
        try:
            doc = board.document
            return getattr(doc, "board_filename", None) or str(doc)
        except Exception:
            return None


def _ref_of(fp) -> str:
    """Reference designator across kipy versions (field path has moved)."""
    for path in (("reference_field", "text", "value"),
                 ("reference_field", "value"),
                 ("reference",)):
        obj: Any = fp
        try:
            for attr in path:
                obj = getattr(obj, attr)
            if isinstance(obj, str) and obj:
                return obj
        except Exception:
            continue
    return "?"


def _value_of(fp) -> str:
    for path in (("value_field", "text", "value"), ("value_field", "value"),
                 ("value",)):
        obj: Any = fp
        try:
            for attr in path:
                obj = getattr(obj, attr)
            if isinstance(obj, str):
                return obj
        except Exception:
            continue
    return ""


def _mm(nm: float) -> float:
    return round(nm / NM_PER_MM, 4)


def _angle_degrees(fp) -> float | None:
    try:
        angle = fp.orientation
        for attr in ("degrees", "as_degrees"):
            if hasattr(angle, attr):
                value = getattr(angle, attr)
                return round(float(value() if callable(value) else value), 3)
        return round(float(angle), 3)
    except Exception:
        return None


def board_info() -> dict:
    kicad, board, version = connect()
    return {
        "connected": True, "kicad_version": str(version),
        "board": _board_name(board),
        "footprints": len(list(board.get_footprints())),
        "tracks": len(list(board.get_tracks())),
        "vias": len(list(board.get_vias())),
        "zones": len(list(board.get_zones())),
        "nets": [n.name for n in board.get_nets() if getattr(n, "name", "")],
        "copper_layers": _safe(lambda: board.get_copper_layer_count()),
    }


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def list_footprints() -> dict:
    _, board, _ = connect()
    out = []
    for fp in board.get_footprints():
        pos = fp.position
        out.append({
            "reference": _ref_of(fp), "value": _value_of(fp),
            "x_mm": _mm(pos.x), "y_mm": _mm(pos.y),
            "angle": _angle_degrees(fp),
            "locked": bool(getattr(fp, "locked", False)),
        })
    return {"board": _board_name(board), "footprints": out, "count": len(out)}


def move_footprints(moves: list[dict], dry_run: bool = False) -> dict:
    """Batch move/rotate in ONE commit = one undo step in KiCad."""
    kipy = _kipy()
    from kipy.geometry import Angle, Vector2
    _, board, _ = connect()
    by_ref = {_ref_of(fp): fp for fp in board.get_footprints()}
    planned, missing = [], []
    for move in moves:
        ref = str(move.get("reference", ""))
        fp = by_ref.get(ref)
        if fp is None:
            missing.append(ref)
            continue
        planned.append((fp, move))
    if missing:
        raise IpcUnavailable(f"footprint(s) not on live board: {missing}")
    summary = [{"reference": _ref_of(fp),
                "from": [_mm(fp.position.x), _mm(fp.position.y)],
                "to": [move.get("x", _mm(fp.position.x)),
                       move.get("y", _mm(fp.position.y))],
                "angle": move.get("angle", _angle_degrees(fp))}
               for fp, move in planned]
    if dry_run:
        return {"dry_run": True, "moves": summary}
    commit = board.begin_commit()
    try:
        updated = []
        for fp, move in planned:
            x = float(move.get("x", _mm(fp.position.x)))
            y = float(move.get("y", _mm(fp.position.y)))
            fp.position = Vector2.from_xy_mm(x, y)
            if move.get("angle") is not None:
                fp.orientation = Angle.from_degrees(float(move["angle"]))
            updated.append(fp)
        board.update_items(updated)
        board.push_commit(commit, f"kicad-agent: move {len(updated)} footprint(s)")
    except Exception:
        _safe(lambda: board.drop_commit(commit))
        raise
    return {"moved": summary, "undo": "one Ctrl-Z in KiCad reverts the batch"}


_LAYER_ENUM = {
    "F.Cu": "BL_F_Cu", "B.Cu": "BL_B_Cu",
    "In1.Cu": "BL_In1_Cu", "In2.Cu": "BL_In2_Cu",
    "In3.Cu": "BL_In3_Cu", "In4.Cu": "BL_In4_Cu",
    "F.SilkS": "BL_F_SilkS", "B.SilkS": "BL_B_SilkS",
    "Edge.Cuts": "BL_Edge_Cuts",
}


def _layer_value(name: str):
    from kipy.proto.board import board_types_pb2
    enum_name = _LAYER_ENUM.get(name)
    if enum_name is None or not hasattr(board_types_pb2, enum_name):
        raise IpcUnavailable(
            f"layer {name!r} not mapped for IPC; supported: {sorted(_LAYER_ENUM)}")
    return getattr(board_types_pb2, enum_name)


def _net_by_name(board, name: str):
    for net in board.get_nets():
        if getattr(net, "name", "") == name:
            return net
    raise IpcUnavailable(f"net {name!r} not on live board "
                         f"(nets: {[n.name for n in board.get_nets()]})")


def add_track(net: str, x1: float, y1: float, x2: float, y2: float,
              width_mm: float = 0.25, layer: str = "F.Cu") -> dict:
    _kipy()
    from kipy.board_types import Track
    from kipy.geometry import Vector2
    _, board, _ = connect()
    track = Track()
    track.start = Vector2.from_xy_mm(x1, y1)
    track.end = Vector2.from_xy_mm(x2, y2)
    track.width = int(width_mm * NM_PER_MM)
    track.layer = _layer_value(layer)
    track.net = _net_by_name(board, net)
    commit = board.begin_commit()
    try:
        board.create_items(track)
        board.push_commit(commit, f"kicad-agent: track on {net}")
    except Exception:
        _safe(lambda: board.drop_commit(commit))
        raise
    return {"added_track": {"net": net, "layer": layer, "width_mm": width_mm,
                            "start": [x1, y1], "end": [x2, y2]}}


def add_via(net: str, x: float, y: float, diameter_mm: float = 0.8,
            drill_mm: float = 0.4) -> dict:
    _kipy()
    from kipy.board_types import Via
    from kipy.geometry import Vector2
    _, board, _ = connect()
    via = Via()
    via.position = Vector2.from_xy_mm(x, y)
    via.diameter = int(diameter_mm * NM_PER_MM)
    via.drill_diameter = int(drill_mm * NM_PER_MM)
    via.net = _net_by_name(board, net)
    commit = board.begin_commit()
    try:
        board.create_items(via)
        board.push_commit(commit, f"kicad-agent: via on {net}")
    except Exception:
        _safe(lambda: board.drop_commit(commit))
        raise
    return {"added_via": {"net": net, "x": x, "y": y,
                          "diameter_mm": diameter_mm, "drill_mm": drill_mm}}


def remove_tracks(net: str | None = None, dry_run: bool = False) -> dict:
    """Rip up tracks (optionally one net) in the live editor, one commit."""
    _, board, _ = connect()
    tracks = [t for t in board.get_tracks()
              if net is None or getattr(getattr(t, "net", None), "name", "") == net]
    vias = [v for v in board.get_vias()
            if net is None or getattr(getattr(v, "net", None), "name", "") == net]
    summary = {"net": net or "(all)", "tracks": len(tracks), "vias": len(vias)}
    if dry_run:
        return {"dry_run": True, **summary}
    commit = board.begin_commit()
    try:
        if tracks or vias:
            board.remove_items(list(tracks) + list(vias))
        board.push_commit(commit, f"kicad-agent: rip up {summary['net']}")
    except Exception:
        _safe(lambda: board.drop_commit(commit))
        raise
    return {"removed": summary, "undo": "one Ctrl-Z in KiCad reverts the rip-up"}


def refill_zones() -> dict:
    _, board, _ = connect()
    board.refill_zones()
    return {"refilled": True, "zones": len(list(board.get_zones()))}


def selection() -> dict:
    _, board, _ = connect()
    items = list(board.get_selection())
    refs = []
    for item in items:
        ref = _ref_of(item)
        if ref != "?":
            refs.append(ref)
    return {"selected_count": len(items), "selected_references": refs}


def save_board(confirm: bool = False) -> dict:
    if not confirm:
        return {"ok": False, "saved": False,
                "warning": "IPC board.save() round-trips through the API model and "
                           "can drop items the model does not represent on some "
                           "KiCad versions. Prefer the user pressing Ctrl+S. "
                           "Pass confirm=true to save anyway."}
    _, board, _ = connect()
    board.save()
    return {"saved": True, "board": _board_name(board)}
