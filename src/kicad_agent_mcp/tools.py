"""Tool registry: every MCP tool this plugin exposes.

Toolsets (load on demand to save agent context):
  core, project, schematic, pcb, library, analysis, export, generate

Mutating tools are atomic and keep a timestamped .bak unless
``backup=false``; most accept ``dry_run=true`` to preview.
"""
from __future__ import annotations

import json
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Callable

from . import cli_bridge, kicad_files as kf, review, spec_gen, templates as tpl
from .sexpr import child, children, head, num, properties, q, set_at, set_property

VERSION = "2.8.0"


class ToolError(RuntimeError):
    pass


def _schema(props: dict, required: list[str]) -> dict:
    properties_out = {}
    for name, spec in props.items():
        if isinstance(spec, tuple):
            typ, desc = spec
            properties_out[name] = {"type": typ, "description": desc}
        else:
            properties_out[name] = spec
    return {"type": "object", "properties": properties_out,
            "required": required, "additionalProperties": True}


class Tool:
    def __init__(self, name, toolset, description, props, required, handler, mutating=False):
        self.name, self.toolset, self.description = name, toolset, description
        self.input_schema = _schema(props, required)
        self.handler, self.mutating = handler, mutating

    def public(self) -> dict:
        return {"name": self.name, "description": f"[{self.toolset}] {self.description}",
                "inputSchema": self.input_schema,
                "annotations": {"readOnlyHint": not self.mutating,
                                "destructiveHint": self.mutating}}


TOOLS: dict[str, Tool] = {}


def tool(name, toolset, description, props=None, required=None, mutating=False):
    def deco(fn: Callable) -> Callable:
        TOOLS[name] = Tool(name, toolset, description, props or {}, required or [], fn, mutating)
        return fn
    return deco


S = ("string",)
def s(desc): return ("string", desc)
def n(desc): return ("number", desc)
def b(desc): return ("boolean", desc)
def arr(desc): return ("array", desc)
def obj(desc): return ("object", desc)


def _path(args, key="path", must_exist=True) -> Path:
    return kf.resolve_path(args.get(key, ""), must_exist=must_exist)


def _dry(args) -> bool:
    return bool(args.get("dry_run"))


def _save(args, path: Path, root: list, summary: dict) -> dict:
    if _dry(args):
        return {"dry_run": True, "would_write": str(path), **summary}
    result = kf.write_sexpr(path, root, backup=args.get("backup", True))
    return {**summary, **result}


# ================================================================ core

@tool("server_info", "core", "Server version, toolsets, tool count, safety settings.")
def server_info(args):
    toolsets: dict[str, int] = {}
    for t in TOOLS.values():
        toolsets[t.toolset] = toolsets.get(t.toolset, 0) + 1
    root = kf.allowed_root()
    return {"name": "kicad-agent-mcp", "version": VERSION,
            "tool_count": len(TOOLS), "toolsets": toolsets,
            "kicad_mcp_root": str(root) if root else None,
            "safety": "atomic writes + .bak backups; set KICAD_MCP_ROOT to sandbox file access"}


@tool("detect_kicad", "core",
      "Detect local KiCad install (kicad-cli, version, libraries, IPC socket) and what it unlocks.")
def detect_kicad(args):
    return cli_bridge.detect()


@tool("search_tools", "core", "Keyword-search the tool catalog (name/description/toolset).",
      {"query": s("keywords, e.g. 'gerber export' or 'move footprint'")}, ["query"])
def search_tools(args):
    words = [w for w in re.split(r"\W+", str(args["query"]).lower()) if w]
    scored = []
    for t in TOOLS.values():
        hay = f"{t.name} {t.toolset} {t.description}".lower()
        score = sum(3 if w in t.name else 1 for w in words if w in hay)
        if score:
            scored.append((score, t))
    scored.sort(key=lambda x: -x[0])
    return {"query": args["query"],
            "matches": [{"name": t.name, "toolset": t.toolset, "description": t.description}
                        for _, t in scored[:20]]}


@tool("list_toolsets", "core", "List toolsets with tool counts and whether each is loaded.")
def list_toolsets(args):
    from .server import ACTIVE_TOOLSETS  # late import: server owns session state
    out: dict[str, dict] = {}
    for t in TOOLS.values():
        entry = out.setdefault(t.toolset, {"toolset": t.toolset, "tools": [],
                                           "loaded": t.toolset in ACTIVE_TOOLSETS})
        entry["tools"].append(t.name)
    return {"toolsets": list(out.values()),
            "hint": "load_toolset/unload_toolset trim tools/list to save context"}


@tool("load_toolset", "core", "Load one or more toolsets so their tools appear in tools/list.",
      {"toolsets": arr("toolset names, e.g. ['schematic','pcb']")}, ["toolsets"])
def load_toolset(args):
    from . import server
    names = args["toolsets"] if isinstance(args["toolsets"], list) else [args["toolsets"]]
    unknown = [x for x in names if x not in {t.toolset for t in TOOLS.values()}]
    if unknown:
        raise ToolError(f"unknown toolset(s) {unknown}; see list_toolsets")
    server.ACTIVE_TOOLSETS.update(names)
    server.notify_tools_changed()
    return {"loaded": sorted(server.ACTIVE_TOOLSETS)}


@tool("unload_toolset", "core", "Unload toolsets (core always stays loaded).",
      {"toolsets": arr("toolset names to unload")}, ["toolsets"])
def unload_toolset(args):
    from . import server
    names = args["toolsets"] if isinstance(args["toolsets"], list) else [args["toolsets"]]
    server.ACTIVE_TOOLSETS.difference_update([x for x in names if x != "core"])
    server.notify_tools_changed()
    return {"loaded": sorted(server.ACTIVE_TOOLSETS)}


@tool("sexpr_validate", "core", "Validate a KiCad S-expression file's syntax and report its type/version.",
      {"path": s(".kicad_sch / .kicad_pcb / .kicad_sym / .kicad_mod path")}, ["path"])
def sexpr_validate(args):
    from . import sexpr
    path = _path(args)
    return {"path": str(path), **sexpr.validate(path.read_text(errors="replace"))}


@tool("sexpr_query", "core",
      "Find nodes by head name in a KiCad file, e.g. all (zone ...) or (segment ...) nodes. Capped output.",
      {"path": s("KiCad file path"), "node": s("node head, e.g. 'footprint', 'zone', 'wire'"),
       "limit": n("max nodes to return (default 50)")}, ["path", "node"])
def sexpr_query(args):
    from .sexpr import dumps, find_all
    path = _path(args)
    root = kf.read_sexpr(path)
    nodes = find_all(root, str(args["node"]))
    limit = int(args.get("limit", 50))
    return {"path": str(path), "node": args["node"], "count": len(nodes),
            "nodes": [dumps(x) for x in nodes[:limit]], "truncated": len(nodes) > limit}


# ================================================================ project

@tool("create_project", "project",
      "Create a new KiCad project (directory + .kicad_pro + empty .kicad_sch + .kicad_pcb with outline).",
      {"directory": s("parent directory"), "name": s("project name"),
       "board_width_mm": n("default 80"), "board_height_mm": n("default 60"),
       "overwrite": b("replace existing project files (keeps .bak)")},
      ["directory", "name"], mutating=True)
def create_project(args):
    parent = kf.resolve_path(args["directory"], must_exist=False)
    name = re.sub(r"[^\w\- ]", "_", str(args["name"])).strip() or "project"
    directory = parent / name
    directory.mkdir(parents=True, exist_ok=True)
    pro, sch_p, pcb_p = (directory / f"{name}.kicad_pro", directory / f"{name}.kicad_sch",
                         directory / f"{name}.kicad_pcb")
    for p in (pro, sch_p, pcb_p):
        if p.exists() and not args.get("overwrite"):
            raise ToolError(f"{p} exists — pass overwrite=true to replace")
    sheet_uuid = tpl.new_uuid()
    kf.write_text(pro, tpl.project_json(name, sheet_uuid))
    kf.write_sexpr(sch_p, tpl.empty_schematic(sheet_uuid))
    pcb = tpl.empty_pcb()
    w, h = float(args.get("board_width_mm", 80)), float(args.get("board_height_mm", 60))
    pcb.append(tpl.board_outline(100, 100, w, h))
    pcb.append(tpl.gr_text(f"{name} rev A", 100 + w / 2, 104, size=1.5))
    kf.write_sexpr(pcb_p, pcb)
    return {"name": name, "directory": str(directory), "project": str(pro),
            "schematic": str(sch_p), "pcb": str(pcb_p), "board_mm": [w, h]}


@tool("project_info", "project",
      "Summarize a project directory or .kicad_pro: files, component/net counts, board size.",
      {"path": s("project directory or .kicad_pro path")}, ["path"])
def project_info(args):
    path = _path(args)
    directory = path if path.is_dir() else path.parent
    files = kf.project_files(directory)
    info: dict = {"directory": str(directory), "files": files}
    for f in files:
        if f["kind"] == "kicad_sch":
            ssum = kf.schematic_summary(Path(f["path"]))
            info["schematic"] = {k: ssum[k] for k in
                                 ("component_count", "wire_count", "net_names_from_labels")}
        if f["kind"] == "kicad_pcb":
            psum = kf.pcb_summary(Path(f["path"]))
            info["pcb"] = {k: psum[k] for k in
                           ("footprint_count", "net_count", "track_segment_count",
                            "via_count", "zone_count", "board_outline", "copper_layers")}
    return info


@tool("list_project_files", "project", "List KiCad files under a directory (recursive).",
      {"directory": s("directory to scan")}, ["directory"])
def list_project_files(args):
    directory = _path(args, "directory")
    return {"directory": str(directory), "files": kf.project_files(directory)}


@tool("snapshot_project", "project",
      "Copy project files into a timestamped snapshot folder (checkpoint before big edits).",
      {"directory": s("project directory"), "label": s("optional label")},
      ["directory"], mutating=True)
def snapshot_project(args):
    directory = _path(args, "directory")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    label = re.sub(r"[^\w\-]", "_", str(args.get("label", ""))).strip("_")
    dest = directory / "snapshots" / (f"{stamp}-{label}" if label else stamp)
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for f in kf.project_files(directory):
        src = Path(f["path"])
        if "snapshots" in src.parts:
            continue
        target = dest / src.name
        shutil.copy2(src, target)
        copied.append(str(target))
    return {"snapshot": str(dest), "files_copied": copied}


@tool("validate_project", "project",
      "Syntax-validate every KiCad file in a project and flag missing sch/pcb pairs.",
      {"directory": s("project directory")}, ["directory"])
def validate_project(args):
    from . import sexpr
    directory = _path(args, "directory")
    results, kinds = [], set()
    for f in kf.project_files(directory):
        kinds.add(f["kind"])
        if f["kind"] in ("kicad_sch", "kicad_pcb", "kicad_sym", "kicad_mod"):
            results.append({"file": f["name"],
                            **sexpr.validate(Path(f["path"]).read_text(errors="replace"))})
    warnings = []
    if "kicad_sch" in kinds and "kicad_pcb" not in kinds:
        warnings.append("schematic without a PCB file")
    if "kicad_pcb" in kinds and "kicad_sch" not in kinds:
        warnings.append("PCB without a schematic file")
    return {"directory": str(directory), "files": results, "warnings": warnings,
            "all_valid": all(r["valid"] for r in results)}


# ================================================================ schematic

def _sch_root(args):
    path = _path(args)
    return path, kf.read_sexpr(path)


def _find_symbol(root, reference):
    for c in kf.schematic_components(root):
        if c["reference"] == reference:
            return c
    raise ToolError(f"component {reference} not found in schematic")


@tool("schematic_summary", "schematic",
      "Components, labels/nets, wires, hierarchy of a .kicad_sch file.",
      {"path": s(".kicad_sch path")}, ["path"])
def schematic_summary(args):
    return kf.schematic_summary(_path(args))


@tool("list_components", "schematic", "List schematic components (ref, value, footprint, position).",
      {"path": s(".kicad_sch path")}, ["path"])
def list_components(args):
    root = kf.read_sexpr(_path(args))
    return {"components": [{k: v for k, v in c.items() if k != "_node"}
                           for c in kf.schematic_components(root)]}


@tool("get_component", "schematic", "Full detail for one component by reference.",
      {"path": s(".kicad_sch path"), "reference": s("e.g. U1")}, ["path", "reference"])
def get_component(args):
    _, root = _sch_root(args)
    c = _find_symbol(root, args["reference"])
    return {k: v for k, v in c.items() if k != "_node"}


@tool("add_component", "schematic",
      "Add a component with an embedded generic symbol (pins split left/right). "
      "For exact library symbols, place in KiCad or supply pins from the datasheet.",
      {"path": s(".kicad_sch path"), "reference": s("e.g. R1, U3"),
       "value": s("e.g. 10k, LM358"), "lib_id": s("e.g. Device:R (default Agent:<prefix>)"),
       "footprint": s("e.g. Resistor_SMD:R_0603"),
       "pins": arr("[{number, name, type}] — type: passive/input/output/power_in/power_out/..."),
       "x": n("mm, snapped to 1.27 grid"), "y": n("mm"), "angle": n("0/90/180/270"),
       "fields": obj("extra fields, e.g. {MPN: ..., LCSC: ...}"),
       "dry_run": b("preview only")},
      ["path", "reference", "value"], mutating=True)
def add_component(args):
    path, root = _sch_root(args)
    ref = str(args["reference"])
    existing = {c["reference"] for c in kf.schematic_components(root)}
    if ref in existing:
        raise ToolError(f"{ref} already exists — pick another reference or edit_component")
    pins = args.get("pins") or [{"number": "1", "name": "~"}, {"number": "2", "name": "~"}]
    lib_id = args.get("lib_id") or f"Agent:{re.sub(r'[0-9?]+$', '', ref) or 'U'}"
    lib_symbols = child(root, "lib_symbols")
    if lib_symbols is None:
        lib_symbols = ["lib_symbols"]
        root.insert(5, lib_symbols)
    embedded = [str(s_[1]) for s_ in children(lib_symbols, "symbol") if len(s_) > 1]
    if lib_id not in embedded:
        lib_symbols.append(tpl.generic_lib_symbol(lib_id, pins, args["value"],
                                                  args.get("footprint", "")))
    count = len(existing)
    x = float(args.get("x", 50.8 + (count % 5) * 38.1))
    y = float(args.get("y", 50.8 + (count // 5) * 38.1))
    project = path.stem
    root.append(tpl.symbol_instance(
        lib_id, ref, str(args["value"]), args.get("footprint", ""), x, y,
        angle=float(args.get("angle", 0)), pins=pins, project=project,
        extra_fields=args.get("fields") or {}))
    return _save(args, path, root,
                 {"added": ref, "lib_id": lib_id, "x": tpl.snap(x), "y": tpl.snap(y),
                  "pin_offsets": tpl.pin_offsets(pins)})


@tool("edit_component", "schematic",
      "Edit a component's value/footprint/fields/dnp or move/rotate it. Wires do not follow moves.",
      {"path": s(".kicad_sch path"), "reference": s("e.g. R1"),
       "value": s("new value"), "footprint": s("new footprint"),
       "fields": obj("fields to set/add"), "dnp": b("do-not-populate"),
       "x": n("new x mm"), "y": n("new y mm"), "angle": n("new angle"),
       "dry_run": b("preview only")},
      ["path", "reference"], mutating=True)
def edit_component(args):
    path, root = _sch_root(args)
    comp = _find_symbol(root, args["reference"])
    node_ = comp["_node"]
    changed = {}
    for key, prop in (("value", "Value"), ("footprint", "Footprint")):
        if args.get(key) is not None:
            set_property(node_, prop, str(args[key]))
            changed[key] = args[key]
    for k, v in (args.get("fields") or {}).items():
        if not set_property(node_, str(k), str(v)):
            node_.append(tpl._prop(str(k), str(v), comp["x"], comp["y"], hide=True))
        changed[k] = v
    if args.get("dnp") is not None:
        dnp = child(node_, "dnp")
        if dnp is not None and len(dnp) > 1:
            dnp[1] = "yes" if args["dnp"] else "no"
        changed["dnp"] = args["dnp"]
    if args.get("x") is not None or args.get("y") is not None or args.get("angle") is not None:
        set_at(node_, tpl.snap(float(args.get("x", comp["x"]))),
               tpl.snap(float(args.get("y", comp["y"]))),
               float(args["angle"]) if args.get("angle") is not None else comp["angle"])
        changed["position"] = [args.get("x", comp["x"]), args.get("y", comp["y"])]
    return _save(args, path, root, {"reference": args["reference"], "changed": changed})


@tool("delete_component", "schematic", "Delete a component by reference (wires/labels stay).",
      {"path": s(".kicad_sch path"), "reference": s("e.g. R1"), "dry_run": b("preview")},
      ["path", "reference"], mutating=True)
def delete_component(args):
    path, root = _sch_root(args)
    comp = _find_symbol(root, args["reference"])
    root.remove(comp["_node"])
    return _save(args, path, root, {"deleted": args["reference"]})


@tool("add_wire", "schematic", "Add a schematic wire segment between two grid points (mm).",
      {"path": s(".kicad_sch path"), "x1": n(""), "y1": n(""), "x2": n(""), "y2": n("")},
      ["path", "x1", "y1", "x2", "y2"], mutating=True)
def add_wire(args):
    path, root = _sch_root(args)
    root.append(tpl.wire(args["x1"], args["y1"], args["x2"], args["y2"]))
    return _save(args, path, root, {"wire": [args["x1"], args["y1"], args["x2"], args["y2"]]})


@tool("add_net_label", "schematic",
      "Add a net/global/hierarchical label — label connectivity is how generated schematics connect pins.",
      {"path": s(".kicad_sch path"), "net": s("net name, e.g. VCC, SDA"),
       "x": n("mm"), "y": n("mm"), "angle": n("0/90/180/270"),
       "kind": s("label | global_label | hierarchical_label")},
      ["path", "net", "x", "y"], mutating=True)
def add_net_label(args):
    path, root = _sch_root(args)
    kind = args.get("kind", "label")
    if kind not in ("label", "global_label", "hierarchical_label"):
        raise ToolError("kind must be label, global_label or hierarchical_label")
    root.append(tpl.label(str(args["net"]), args["x"], args["y"],
                          angle=float(args.get("angle", 0)), kind=kind))
    return _save(args, path, root, {"label": args["net"], "kind": kind})


@tool("connect_pins", "schematic",
      "Connect two schematic points with an orthogonal (Manhattan) wire route + junction if needed.",
      {"path": s(".kicad_sch path"), "x1": n(""), "y1": n(""), "x2": n(""), "y2": n("")},
      ["path", "x1", "y1", "x2", "y2"], mutating=True)
def connect_pins(args):
    path, root = _sch_root(args)
    x1, y1, x2, y2 = (tpl.snap(float(args[k])) for k in ("x1", "y1", "x2", "y2"))
    segments = []
    if x1 == x2 or y1 == y2:
        segments = [(x1, y1, x2, y2)]
    else:
        mid_x = tpl.snap((x1 + x2) / 2)
        segments = [(x1, y1, mid_x, y1), (mid_x, y1, mid_x, y2), (mid_x, y2, x2, y2)]
    for seg in segments:
        root.append(tpl.wire(*seg))
    return _save(args, path, root, {"segments": segments})


@tool("annotate_schematic", "schematic",
      "Number unannotated references (R? -> R1, R2...) like KiCad Tools > Annotate.",
      {"path": s(".kicad_sch path"), "dry_run": b("preview")}, ["path"], mutating=True)
def annotate_schematic(args):
    path, root = _sch_root(args)
    comps = kf.schematic_components(root)
    used: dict[str, set[int]] = {}
    for c in comps:
        m = re.match(r"^([A-Za-z]+)(\d+)$", c["reference"])
        if m:
            used.setdefault(m.group(1), set()).add(int(m.group(2)))
    renamed = {}
    for c in comps:
        ref = c["reference"]
        if ref.endswith("?"):
            prefix = ref[:-1] or "U"
            taken = used.setdefault(prefix, set())
            num_ = 1
            while num_ in taken:
                num_ += 1
            taken.add(num_)
            new_ref = f"{prefix}{num_}"
            set_property(c["_node"], "Reference", new_ref)
            _update_instance_ref(c["_node"], new_ref)
            renamed[ref + f"@{c['x']},{c['y']}"] = new_ref
    return _save(args, path, root, {"renamed": renamed, "count": len(renamed)})


def _update_instance_ref(sym_node, new_ref):
    for inst in children(sym_node, "instances"):
        for proj in children(inst, "project"):
            for p in children(proj, "path"):
                ref_node = child(p, "reference")
                if ref_node is not None and len(ref_node) > 1:
                    ref_node[1] = q(new_ref)


# ================================================================ PCB

def _pcb_root(args):
    path = _path(args)
    return path, kf.read_sexpr(path)


def _find_footprint(root, reference):
    for f in kf.pcb_footprints(root):
        if f["reference"] == reference:
            return f
    raise ToolError(f"footprint {reference} not found on PCB")


def _ensure_net(root, name: str) -> int:
    nets = kf.pcb_nets(root)
    for nid, nname in nets.items():
        if nname == name:
            return nid
    new_id = (max(nets) + 1) if nets else 1
    # Insert after the last (net ...) declaration.
    idx = max((i for i, c in enumerate(root) if head(c) == "net"), default=len(root) - 1)
    root.insert(idx + 1, ["net", new_id, q(name)])
    return new_id


@tool("pcb_summary", "pcb", "Footprints, nets, tracks, vias, zones, layers, board outline of a .kicad_pcb.",
      {"path": s(".kicad_pcb path"), "include_pads": b("include per-pad detail")}, ["path"])
def pcb_summary(args):
    return kf.pcb_summary(_path(args), include_pads=bool(args.get("include_pads")))


@tool("list_footprints", "pcb", "List PCB footprints with position/layer/pad count.",
      {"path": s(".kicad_pcb path")}, ["path"])
def list_footprints(args):
    root = kf.read_sexpr(_path(args))
    return {"footprints": [{k: v for k, v in f.items() if k not in ("_node", "pads")}
                           for f in kf.pcb_footprints(root)]}


@tool("get_footprint", "pcb", "One footprint with full pad/net detail.",
      {"path": s(".kicad_pcb path"), "reference": s("e.g. U1")}, ["path", "reference"])
def get_footprint(args):
    _, root = _pcb_root(args)
    f = _find_footprint(root, args["reference"])
    return {k: v for k, v in f.items() if k != "_node"}


@tool("list_nets", "pcb", "All nets with pad counts and routed status.",
      {"path": s(".kicad_pcb path")}, ["path"])
def list_nets(args):
    root = kf.read_sexpr(_path(args))
    nets = kf.pcb_nets(root)
    pad_counts: dict[str, int] = {}
    for f in kf.pcb_footprints(root):
        for pad in f["pads"]:
            if pad["net"]:
                pad_counts[pad["net"]] = pad_counts.get(pad["net"], 0) + 1
    track_nets = {t["net"] for t in kf.tracks(root, limit=100000)}
    return {"nets": [{"id": i, "name": n, "pads": pad_counts.get(n, 0),
                      "has_tracks": n in track_nets}
                     for i, n in sorted(nets.items()) if n]}


@tool("list_tracks", "pcb", "Track segments, optionally filtered by net.",
      {"path": s(".kicad_pcb path"), "net": s("net name filter"),
       "limit": n("default 500")}, ["path"])
def list_tracks(args):
    root = kf.read_sexpr(_path(args))
    tracks = kf.tracks(root, net=args.get("net"), limit=int(args.get("limit", 500)))
    return {"count": len(tracks), "tracks": tracks}


@tool("add_footprint", "pcb",
      "Place a footprint. Supply real pads from the datasheet/library, or pad_count for a generic layout.",
      {"path": s(".kicad_pcb path"), "reference": s("e.g. R1"), "value": s("e.g. 10k"),
       "lib_id": s("e.g. Resistor_SMD:R_0603"), "x": n("mm"), "y": n("mm"),
       "angle": n("degrees"), "layer": s("F.Cu | B.Cu"),
       "pads": arr("[{number,x,y,w,h,type,drill}] relative to footprint origin"),
       "pad_count": n("generic pads if pads omitted"), "thru_hole": b("generic thru-hole pads"),
       "pad_nets": obj("{pad_number: net_name}"), "dry_run": b("preview")},
      ["path", "reference", "x", "y"], mutating=True)
def add_footprint(args):
    path, root = _pcb_root(args)
    ref = str(args["reference"])
    if ref in {f["reference"] for f in kf.pcb_footprints(root)}:
        raise ToolError(f"{ref} already on PCB")
    pads = args.get("pads") or tpl.default_pads(int(args.get("pad_count", 2)),
                                                thru_hole=bool(args.get("thru_hole")))
    pad_nets = {}
    for pad_num, net_name in (args.get("pad_nets") or {}).items():
        pad_nets[str(pad_num)] = (_ensure_net(root, str(net_name)), str(net_name))
    root.append(tpl.footprint_node(
        args.get("lib_id", "Agent:Generic"), ref, str(args.get("value", "")),
        float(args["x"]), float(args["y"]), pads,
        angle=float(args.get("angle", 0)), layer=args.get("layer", "F.Cu"),
        nets=pad_nets, attr="through_hole" if args.get("thru_hole") else "smd"))
    return _save(args, path, root, {"added": ref, "pads": len(pads)})


@tool("move_footprint", "pcb", "Move/rotate/flip a footprint. Tracks do not follow.",
      {"path": s(".kicad_pcb path"), "reference": s("e.g. U1"),
       "x": n("mm"), "y": n("mm"), "angle": n("degrees"), "layer": s("F.Cu | B.Cu"),
       "dry_run": b("preview")}, ["path", "reference"], mutating=True)
def move_footprint(args):
    path, root = _pcb_root(args)
    fp = _find_footprint(root, args["reference"])
    node_ = fp["_node"]
    set_at(node_, float(args.get("x", fp["x"])), float(args.get("y", fp["y"])),
           float(args["angle"]) if args.get("angle") is not None else fp["angle"])
    if args.get("layer"):
        layer_node = child(node_, "layer")
        if layer_node is not None and len(layer_node) > 1:
            layer_node[1] = q(args["layer"])
    return _save(args, path, root, {"reference": args["reference"],
                                    "x": args.get("x", fp["x"]), "y": args.get("y", fp["y"]),
                                    "angle": args.get("angle", fp["angle"])})


@tool("delete_footprint", "pcb", "Remove a footprint from the PCB.",
      {"path": s(".kicad_pcb path"), "reference": s("e.g. R1"), "dry_run": b("preview")},
      ["path", "reference"], mutating=True)
def delete_footprint(args):
    path, root = _pcb_root(args)
    fp = _find_footprint(root, args["reference"])
    root.remove(fp["_node"])
    return _save(args, path, root, {"deleted": args["reference"]})


@tool("set_board_outline", "pcb", "Replace the Edge.Cuts outline with a rectangle (x,y = top-left, mm).",
      {"path": s(".kicad_pcb path"), "x": n("default 100"), "y": n("default 100"),
       "width_mm": n(""), "height_mm": n(""), "dry_run": b("preview")},
      ["path", "width_mm", "height_mm"], mutating=True)
def set_board_outline(args):
    path, root = _pcb_root(args)
    removed = 0
    for kind in ("gr_rect", "gr_line", "gr_arc", "gr_circle", "gr_poly"):
        for g in list(children(root, kind)):
            layer = child(g, "layer")
            if layer and str(layer[1]) == "Edge.Cuts":
                root.remove(g)
                removed += 1
    root.append(tpl.board_outline(float(args.get("x", 100)), float(args.get("y", 100)),
                                  float(args["width_mm"]), float(args["height_mm"])))
    return _save(args, path, root, {"outline_mm": [args["width_mm"], args["height_mm"]],
                                    "replaced_shapes": removed})


@tool("add_track", "pcb", "Add a copper track segment on a net (creates the net if needed).",
      {"path": s(".kicad_pcb path"), "net": s("net name"),
       "x1": n(""), "y1": n(""), "x2": n(""), "y2": n(""),
       "width": n("mm, default 0.25"), "layer": s("F.Cu | B.Cu | In1.Cu...")},
      ["path", "net", "x1", "y1", "x2", "y2"], mutating=True)
def add_track(args):
    path, root = _pcb_root(args)
    net_id = _ensure_net(root, str(args["net"]))
    root.append(tpl.segment(args["x1"], args["y1"], args["x2"], args["y2"],
                            width=float(args.get("width", 0.25)),
                            layer=args.get("layer", "F.Cu"), net=net_id))
    return _save(args, path, root, {"track_net": args["net"], "net_id": net_id})


@tool("route_net_manhattan", "pcb",
      "Route a net between two points with orthogonal segments (simple L/Z route, no obstacle avoidance — verify with DRC).",
      {"path": s(".kicad_pcb path"), "net": s("net name"),
       "x1": n(""), "y1": n(""), "x2": n(""), "y2": n(""),
       "width": n("mm, default 0.25"), "layer": s("default F.Cu"),
       "via_at_midpoint": b("drop a via at the bend (layer change placeholder)")},
      ["path", "net", "x1", "y1", "x2", "y2"], mutating=True)
def route_net_manhattan(args):
    path, root = _pcb_root(args)
    net_id = _ensure_net(root, str(args["net"]))
    x1, y1, x2, y2 = (float(args[k]) for k in ("x1", "y1", "x2", "y2"))
    width, layer = float(args.get("width", 0.25)), args.get("layer", "F.Cu")
    if x1 == x2 or y1 == y2:
        points = [(x1, y1), (x2, y2)]
    else:
        points = [(x1, y1), (x2, y1), (x2, y2)]
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        root.append(tpl.segment(ax, ay, bx, by, width=width, layer=layer, net=net_id))
    if args.get("via_at_midpoint") and len(points) == 3:
        root.append(tpl.via(points[1][0], points[1][1], net=net_id))
    return _save(args, path, root, {"net": args["net"], "points": points,
                                    "warning": "no obstacle/clearance avoidance — run DRC"})


@tool("add_via", "pcb", "Add a via on a net.",
      {"path": s(".kicad_pcb path"), "net": s("net name"), "x": n(""), "y": n(""),
       "size": n("diameter mm, default 0.8"), "drill": n("mm, default 0.4")},
      ["path", "net", "x", "y"], mutating=True)
def add_via(args):
    path, root = _pcb_root(args)
    net_id = _ensure_net(root, str(args["net"]))
    root.append(tpl.via(args["x"], args["y"], net=net_id,
                        size=float(args.get("size", 0.8)), drill=float(args.get("drill", 0.4))))
    return _save(args, path, root, {"via_net": args["net"]})


@tool("add_zone", "pcb", "Add a copper pour zone (e.g. GND plane) as a polygon.",
      {"path": s(".kicad_pcb path"), "net": s("net name, e.g. GND"),
       "points": arr("[[x,y],...] polygon corners mm"), "layer": s("default B.Cu"),
       "clearance": n("mm, default 0.5")},
      ["path", "net", "points"], mutating=True)
def add_zone(args):
    path, root = _pcb_root(args)
    net_id = _ensure_net(root, str(args["net"]))
    points = [(float(p[0]), float(p[1])) for p in args["points"]]
    if len(points) < 3:
        raise ToolError("zone polygon needs at least 3 points")
    root.append(tpl.zone(net_id, str(args["net"]), points,
                         layer=args.get("layer", "B.Cu"),
                         clearance=float(args.get("clearance", 0.5))))
    return _save(args, path, root, {"zone_net": args["net"], "points": points,
                                    "note": "zone fill is computed by KiCad (press B / DRC refills)"})


@tool("add_silkscreen_text", "pcb", "Add silkscreen/fab text (board name, revision, polarity).",
      {"path": s(".kicad_pcb path"), "text": s(""), "x": n(""), "y": n(""),
       "layer": s("F.SilkS | B.SilkS"), "size": n("mm, default 1.0"), "angle": n("degrees")},
      ["path", "text", "x", "y"], mutating=True)
def add_silkscreen_text(args):
    path, root = _pcb_root(args)
    root.append(tpl.gr_text(str(args["text"]), args["x"], args["y"],
                            layer=args.get("layer", "F.SilkS"),
                            size=float(args.get("size", 1.0)),
                            angle=float(args.get("angle", 0))))
    return _save(args, path, root, {"text": args["text"]})


@tool("assign_pad_net", "pcb", "Assign (or clear, net='') the net of one footprint pad.",
      {"path": s(".kicad_pcb path"), "reference": s("e.g. U1"),
       "pad": s("pad number"), "net": s("net name, '' to clear")},
      ["path", "reference", "pad", "net"], mutating=True)
def assign_pad_net(args):
    path, root = _pcb_root(args)
    fp = _find_footprint(root, args["reference"])
    for pad in children(fp["_node"], "pad"):
        if len(pad) > 1 and str(pad[1]) == str(args["pad"]):
            existing = child(pad, "net")
            if existing is not None:
                pad.remove(existing)
            if args["net"]:
                net_id = _ensure_net(root, str(args["net"]))
                pad.insert(len(pad) - 1, ["net", net_id, q(args["net"])])
            return _save(args, path, root, {"reference": args["reference"],
                                            "pad": args["pad"], "net": args["net"]})
    raise ToolError(f"pad {args['pad']} not found on {args['reference']}")


# ================================================================ library

def _search_library(kind: str, query: str, extra_dirs: list | None, limit: int) -> dict:
    dirs = cli_bridge.library_dirs()
    search_dirs = [Path(d) for d in (dirs["symbol_dirs"] if kind == "symbol"
                                     else dirs["footprint_dirs"])]
    for d in extra_dirs or []:
        search_dirs.append(kf.resolve_path(d))
    if not search_dirs:
        return {"matches": [], "searched_dirs": [],
                "note": "No KiCad libraries found. Install KiCad or pass extra_dirs / set "
                        "KICAD_SYMBOL_DIR / KICAD_FOOTPRINT_DIR."}
    pattern = re.compile(re.escape(query), re.I) if query else None
    matches = []
    for base in search_dirs:
        if kind == "symbol":
            for lib_file in sorted(base.glob("*.kicad_sym")):
                try:
                    root = kf.read_sexpr(lib_file)
                except Exception:
                    continue
                for sym in children(root, "symbol"):
                    if len(sym) < 2:
                        continue
                    name = str(sym[1])
                    if ":" in name:
                        continue  # sub-unit
                    lib_id = f"{lib_file.stem}:{name}"
                    if pattern and not pattern.search(lib_id):
                        continue
                    props = properties(sym)
                    matches.append({"lib_id": lib_id, "value": props.get("Value", ""),
                                    "footprint": props.get("Footprint", ""),
                                    "datasheet": props.get("Datasheet", ""),
                                    "library_file": str(lib_file)})
                    if len(matches) >= limit:
                        return {"matches": matches, "searched_dirs": [str(d) for d in search_dirs]}
        else:
            for pretty in sorted(base.glob("*.pretty")):
                for mod in sorted(pretty.glob("*.kicad_mod")):
                    lib_id = f"{pretty.stem}:{mod.stem}"
                    if pattern and not pattern.search(lib_id):
                        continue
                    matches.append({"lib_id": lib_id, "file": str(mod)})
                    if len(matches) >= limit:
                        return {"matches": matches, "searched_dirs": [str(d) for d in search_dirs]}
    return {"matches": matches, "searched_dirs": [str(d) for d in search_dirs]}


@tool("search_symbols", "library", "Search installed KiCad symbol libraries by name substring.",
      {"query": s("e.g. LM358, ATmega, USB_C"), "extra_dirs": arr("extra symbol dirs"),
       "limit": n("default 50")}, ["query"])
def search_symbols(args):
    return _search_library("symbol", str(args["query"]), args.get("extra_dirs"),
                           int(args.get("limit", 50)))


@tool("search_footprints", "library", "Search installed KiCad footprint libraries (.pretty) by name.",
      {"query": s("e.g. QFN-32, 0603, SOIC"), "extra_dirs": arr("extra footprint dirs"),
       "limit": n("default 50")}, ["query"])
def search_footprints(args):
    return _search_library("footprint", str(args["query"]), args.get("extra_dirs"),
                           int(args.get("limit", 50)))


@tool("create_symbol", "library",
      "Create/extend a .kicad_sym library with a box symbol from a pin list (datasheet-driven).",
      {"library_path": s(".kicad_sym file to create/append"), "name": s("symbol name"),
       "pins": arr("[{number,name,type}]"), "value": s("default value"),
       "footprint": s("default footprint lib_id"), "overwrite": b("replace same-name symbol")},
      ["library_path", "name", "pins"], mutating=True)
def create_symbol(args):
    path = kf.resolve_path(args["library_path"], must_exist=False)
    name = str(args["name"])
    if path.exists():
        root = kf.read_sexpr(path)
        for sym in list(children(root, "symbol")):
            if len(sym) > 1 and str(sym[1]) == name:
                if not args.get("overwrite"):
                    raise ToolError(f"symbol {name} already in {path} — pass overwrite=true")
                root.remove(sym)
    else:
        root = tpl.symbol_lib_file([])
    root.append(tpl.generic_lib_symbol(name, args["pins"], args.get("value", name),
                                       args.get("footprint", "")))
    result = kf.write_sexpr(path, root)
    return {"symbol": name, "pins": len(args["pins"]), **result}


@tool("create_footprint", "library",
      "Create a .kicad_mod footprint inside a .pretty library from explicit pads (datasheet land pattern).",
      {"library_dir": s(".pretty directory (created if needed)"), "name": s("footprint name"),
       "pads": arr("[{number,x,y,w,h,type,drill}] mm"), "description": s(""),
       "overwrite": b("replace existing footprint")},
      ["library_dir", "name", "pads"], mutating=True)
def create_footprint(args):
    lib_dir = kf.resolve_path(args["library_dir"], must_exist=False)
    if lib_dir.suffix != ".pretty":
        lib_dir = lib_dir.with_suffix(".pretty")
    lib_dir.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "_.-" else "_"
                   for c in str(args["name"])).strip(".") or "unnamed"
    path = kf.resolve_path(str(lib_dir / f"{safe}.kicad_mod"),
                           must_exist=False)
    if path.exists() and not args.get("overwrite"):
        raise ToolError(f"{path} exists — pass overwrite=true")
    root = tpl.footprint_lib_file(str(args["name"]), args["pads"],
                                  descr=args.get("description", ""))
    result = kf.write_sexpr(path, root)
    return {"footprint": f"{lib_dir.stem}:{args['name']}", "pads": len(args["pads"]), **result}


# ================================================================ analysis

def _sch_pcb_paths(args):
    sch = kf.resolve_path(args["schematic"]) if args.get("schematic") else None
    pcb = kf.resolve_path(args["pcb"]) if args.get("pcb") else None
    if args.get("directory"):
        directory = kf.resolve_path(args["directory"])
        for f in kf.project_files(directory):
            if f["kind"] == "kicad_sch" and sch is None:
                sch = Path(f["path"])
            if f["kind"] == "kicad_pcb" and pcb is None:
                pcb = Path(f["path"])
    return sch, pcb


@tool("design_review", "analysis",
      "Headless design review: duplicate refs, missing footprints, unrouted/single-pad nets, "
      "outline, sch<->pcb parity, decoupling/BOM smells. Stable rule IDs + evidence.",
      {"directory": s("project directory (auto-finds sch/pcb)"),
       "schematic": s(".kicad_sch path"), "pcb": s(".kicad_pcb path")}, [])
def design_review(args):
    sch, pcb = _sch_pcb_paths(args)
    if not sch and not pcb:
        raise ToolError("give directory, schematic and/or pcb")
    return {"schematic": str(sch) if sch else None, "pcb": str(pcb) if pcb else None,
            **review.design_review(sch, pcb)}


@tool("cross_check_sch_pcb", "analysis", "Schematic <-> PCB parity: missing parts, footprint/value drift.",
      {"schematic": s(".kicad_sch path"), "pcb": s(".kicad_pcb path")},
      ["schematic", "pcb"])
def cross_check(args):
    sch, pcb = _sch_pcb_paths(args)
    findings = review.cross_check(sch, pcb)
    return {"findings": findings, "in_sync": not any(f["severity"] == "error" for f in findings)}


@tool("bom_generate", "analysis", "Grouped BOM from the schematic (rows + CSV), optionally written to a file.",
      {"schematic": s(".kicad_sch path"), "output_csv": s("optional CSV path to write"),
       "group": b("group identical parts (default true)")}, ["schematic"], mutating=True)
def bom_generate(args):
    sch = kf.resolve_path(args["schematic"])
    rows = review.bom_rows(sch, group=args.get("group", True))
    result = {"rows": rows, "line_items": len(rows),
              "total_parts": sum(r["quantity"] for r in rows), "csv": review.bom_csv(rows)}
    if args.get("output_csv"):
        out = kf.resolve_path(args["output_csv"], must_exist=False)
        result["written"] = kf.write_text(out, result["csv"])
    return result


@tool("bom_health", "analysis",
      "Is this BOM orderable? Missing footprints/values/MPN/LCSC per part.",
      {"schematic": s(".kicad_sch path")}, ["schematic"])
def bom_health(args):
    return review.bom_health(kf.resolve_path(args["schematic"]))


@tool("connectivity_report", "analysis",
      "True airwire connectivity: pads/segments/vias/zones unioned by geometry per net. "
      "Reports islands, airwire count, unconnected pad groups and track length per net.",
      {"pcb": s(".kicad_pcb path")}, ["pcb"])
def connectivity_report(args):
    from . import geometry
    result = geometry.connectivity(kf.resolve_path(args["pcb"]))
    result["unrouted"] = result["unrouted_nets"]
    return result


def _check_tool(kind):
    def handler(args):
        design = kf.resolve_path(args["path"])
        report = Path(args["report_path"]) if args.get("report_path") else \
            design.with_suffix(f".{kind}.json")
        report = kf.resolve_path(str(report), must_exist=False)
        try:
            return cli_bridge.run_check(kind, design, report)
        except cli_bridge.KicadCliMissing as e:
            return {"ok": False, "kind": kind, "passed": None,
                    "error": str(e),
                    "fallback": "design_review tool gives headless heuristics meanwhile"}
    return handler


TOOLS["erc_run"] = Tool(
    "erc_run", "analysis",
    "Run KiCad ERC via kicad-cli, JSON report parsed into findings. Needs KiCad installed.",
    {"path": s(".kicad_sch path"), "report_path": s("optional report JSON path")},
    ["path"], _check_tool("erc"))
TOOLS["drc_run"] = Tool(
    "drc_run", "analysis",
    "Run KiCad DRC (+ schematic parity) via kicad-cli, JSON findings. Needs KiCad installed.",
    {"path": s(".kicad_pcb path"), "report_path": s("optional report JSON path")},
    ["path"], _check_tool("drc"))


# ================================================================ export

def _export(args, cli_args: list[str], outputs: list[Path]) -> dict:
    try:
        result = cli_bridge.run_cli(cli_args)
    except cli_bridge.KicadCliMissing as e:
        return {"ok": False, "error": str(e),
                "would_run": ["kicad-cli", *cli_args]}
    result["outputs"] = [str(p) for p in outputs]
    result["existing_outputs"] = [str(p) for p in outputs if p.exists()]
    return result


@tool("export_gerbers", "export", "Export Gerber files via kicad-cli into a directory.",
      {"pcb": s(".kicad_pcb path"), "output_dir": s("directory")},
      ["pcb", "output_dir"], mutating=True)
def export_gerbers(args):
    pcb = kf.resolve_path(args["pcb"])
    out = kf.resolve_path(args["output_dir"], must_exist=False)
    out.mkdir(parents=True, exist_ok=True)
    return _export(args, ["pcb", "export", "gerbers", "-o", str(out), str(pcb)],
                   sorted(out.glob("*")))


@tool("export_drill", "export", "Export Excellon drill files via kicad-cli.",
      {"pcb": s(".kicad_pcb path"), "output_dir": s("directory")},
      ["pcb", "output_dir"], mutating=True)
def export_drill(args):
    pcb = kf.resolve_path(args["pcb"])
    out = kf.resolve_path(args["output_dir"], must_exist=False)
    out.mkdir(parents=True, exist_ok=True)
    return _export(args, ["pcb", "export", "drill", "-o", str(out), str(pcb)],
                   sorted(out.glob("*")))


@tool("export_position", "export", "Export pick-and-place position file (CSV) via kicad-cli.",
      {"pcb": s(".kicad_pcb path"), "output": s("CSV path")},
      ["pcb", "output"], mutating=True)
def export_position(args):
    pcb = kf.resolve_path(args["pcb"])
    out = kf.resolve_path(args["output"], must_exist=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    return _export(args, ["pcb", "export", "pos", "--format", "csv", "-o", str(out), str(pcb)],
                   [out])


@tool("export_schematic_pdf", "export", "Export schematic PDF (or SVG with format=svg) via kicad-cli.",
      {"schematic": s(".kicad_sch path"), "output": s("output path"),
       "format": s("pdf | svg")}, ["schematic", "output"], mutating=True)
def export_schematic_pdf(args):
    sch = kf.resolve_path(args["schematic"])
    out = kf.resolve_path(args["output"], must_exist=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    fmt = args.get("format", "pdf")
    if fmt not in ("pdf", "svg"):
        raise ToolError("format must be pdf or svg")
    return _export(args, ["sch", "export", fmt, "-o", str(out), str(sch)], [out])


@tool("export_pcb_pdf", "export", "Export PCB layer PDF/SVG via kicad-cli.",
      {"pcb": s(".kicad_pcb path"), "output": s("output path"), "format": s("pdf | svg"),
       "layers": s("comma list, default F.Cu,B.Cu,F.SilkS,Edge.Cuts")},
      ["pcb", "output"], mutating=True)
def export_pcb_pdf(args):
    pcb = kf.resolve_path(args["pcb"])
    out = kf.resolve_path(args["output"], must_exist=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    fmt = args.get("format", "pdf")
    layers = args.get("layers", "F.Cu,B.Cu,F.SilkS,Edge.Cuts")
    return _export(args, ["pcb", "export", fmt, "--layers", layers, "-o", str(out), str(pcb)],
                   [out])


@tool("export_netlist", "export", "Export schematic netlist (kicadsexpr) via kicad-cli — the readback gate.",
      {"schematic": s(".kicad_sch path"), "output": s("output .net path")},
      ["schematic", "output"], mutating=True)
def export_netlist(args):
    sch = kf.resolve_path(args["schematic"])
    out = kf.resolve_path(args["output"], must_exist=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    return _export(args, ["sch", "export", "netlist", "--format", "kicadsexpr",
                          "-o", str(out), str(sch)], [out])


@tool("export_step", "export", "Export 3D STEP model via kicad-cli.",
      {"pcb": s(".kicad_pcb path"), "output": s(".step path")},
      ["pcb", "output"], mutating=True)
def export_step(args):
    pcb = kf.resolve_path(args["pcb"])
    out = kf.resolve_path(args["output"], must_exist=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    return _export(args, ["pcb", "export", "step", "-o", str(out), str(pcb)], [out])


@tool("manufacturing_package", "export",
      "Build a fab-ready zip: Gerbers + drill + position + BOM + design-review report. "
      "Without kicad-cli, packages BOM + review + design files and says exactly what is missing.",
      {"directory": s("project directory"), "output_zip": s("optional zip path")},
      ["directory"], mutating=True)
def manufacturing_package(args):
    directory = kf.resolve_path(args["directory"])
    sch, pcb = _sch_pcb_paths({"directory": str(directory)})
    if not pcb:
        raise ToolError("no .kicad_pcb found in project directory")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    staging = directory / "manufacturing" / stamp
    staging.mkdir(parents=True, exist_ok=True)
    included, missing = [], []

    report = review.design_review(sch, pcb)
    (staging / "design_review.json").write_text(json.dumps(report, indent=2))
    included.append("design_review.json")
    if sch:
        rows = review.bom_rows(sch)
        (staging / "bom.csv").write_text(review.bom_csv(rows))
        included.append("bom.csv")
    cli = cli_bridge.find_kicad_cli()
    if cli:
        gerber_dir = staging / "gerbers"
        gerber_dir.mkdir(exist_ok=True)
        for label, cli_args in (
                ("gerbers", ["pcb", "export", "gerbers", "-o", str(gerber_dir), str(pcb)]),
                ("drill", ["pcb", "export", "drill", "-o", str(gerber_dir), str(pcb)]),
                ("position", ["pcb", "export", "pos", "--format", "csv",
                              "-o", str(staging / "position.csv"), str(pcb)])):
            res = cli_bridge.run_cli(cli_args)
            produced = (any(gerber_dir.iterdir()) if label != "position"
                        else (staging / "position.csv").exists())
            if res["ok"] and produced:
                included.append(label)
            elif res["ok"]:
                missing.append(f"{label}: kicad-cli exited 0 but produced no files")
            else:
                missing.append(f"{label}: kicad-cli exit {res['exit_code']}: {res['stderr'][-300:]}")
    else:
        missing.append("gerbers/drill/position: kicad-cli not installed")
        for design in (sch, pcb):
            if design:
                shutil.copy2(design, staging / design.name)
                included.append(design.name)
    zip_path = kf.resolve_path(args["output_zip"], must_exist=False) if args.get("output_zip") \
        else directory / "manufacturing" / f"{directory.name}-fab-{stamp}.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(staging.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(staging))
    return {"zip": str(zip_path), "staging": str(staging), "included": included,
            "missing": missing, "review_verdict": report["verdict"],
            "fab_ready": bool(cli and sch and not missing
                              and report["verdict"] == "pass"),
            "warning": None if report["verdict"] != "fail" else
            "design_review verdict is FAIL — fix errors before ordering"}


# ================================================================ generate

@tool("validate_spec", "generate",
      "Validate a structured design spec (components/pins/nets) before generating files.",
      {"spec": obj("design spec JSON — see design_from_spec")}, ["spec"])
def validate_spec_tool(args):
    return spec_gen.validate_spec(args["spec"])


@tool("design_from_spec", "generate",
      "End-to-end: structured spec -> KiCad project (schematic with label connectivity + PCB with "
      "placed footprints, net-assigned pads, outline, mounting holes, GND pour) + review verdict. "
      "Spec: {name, board:{width_mm,height_mm}, components:[{reference,value,lib_id,footprint,"
      "pins:[{number,name,type}],fields,pads?}], nets:[{name,connections:['U1.8','R1.1']}]}",
      {"spec": obj("design spec JSON"), "output_dir": s("directory to create project in"),
       "overwrite": b("replace existing design files (keeps .bak)")},
      ["spec", "output_dir"], mutating=True)
def design_from_spec(args):
    out_dir = kf.resolve_path(args["output_dir"], must_exist=False)
    result = spec_gen.generate(args["spec"], out_dir, overwrite=bool(args.get("overwrite")))
    if result.get("ok"):
        result["design_review"] = review.design_review(
            Path(result["schematic"]), Path(result["pcb"]))
    return result


# ================================================================ autorouter

from . import freerouting as _fr  # noqa: E402
from . import specctra as _specctra  # noqa: E402


@tool("autorouter_status", "autorouter",
      "Detect Freerouting (native CLI binary, jar+Java, or Docker/Podman image) and how to install it.")
def autorouter_status(args):
    return _fr.detect()


@tool("export_dsn", "autorouter",
      "Export a .kicad_pcb as Specctra DSN for Freerouting (headless; zones become planes, "
      "existing wiring protected unless include_existing_wiring=false).",
      {"pcb": s(".kicad_pcb path"), "output": s("optional .dsn path (default beside PCB)"),
       "track_width_mm": n("default 0.25"), "clearance_mm": n("default 0.2"),
       "ignore_nets": arr("nets to leave to pours, e.g. ['GND']"),
       "include_existing_wiring": b("protect existing tracks (default true)")},
      ["pcb"], mutating=True)
def export_dsn_tool(args):
    pcb = kf.resolve_path(args["pcb"])
    out = kf.resolve_path(args["output"], must_exist=False) if args.get("output") \
        else pcb.with_suffix(".dsn")
    dsn, report = _specctra.export_dsn(
        pcb, track_width_mm=float(args.get("track_width_mm", 0.25)),
        clearance_mm=float(args.get("clearance_mm", 0.2)),
        ignore_nets=args.get("ignore_nets"),
        include_existing_wiring=args.get("include_existing_wiring", True))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dsn)
    return {"dsn": str(out), "bytes": len(dsn), **report}


@tool("import_ses", "autorouter",
      "Import a Freerouting Specctra session (.ses) into a .kicad_pcb "
      "(KiCad semantics: unlocked existing tracks/vias replaced by default).",
      {"pcb": s(".kicad_pcb path"), "ses": s(".ses path"),
       "replace_existing": b("default true"), "dry_run": b("preview counts only")},
      ["pcb", "ses"], mutating=True)
def import_ses_tool(args):
    pcb = kf.resolve_path(args["pcb"])
    ses = kf.resolve_path(args["ses"])
    return _specctra.import_ses(pcb, ses.read_text(),
                                replace_existing=args.get("replace_existing", True),
                                dry_run=_dry(args))


@tool("route_autorouter", "autorouter",
      "Full Freerouting pipeline: DSN export -> autoroute -> SES import -> design review. "
      "Without Freerouting installed, exports the DSN and returns install steps.",
      {"pcb": s(".kicad_pcb path"), "max_passes": n("default 100"),
       "threads": n("0 = Freerouting default"), "optimizer": b("default true"),
       "track_width_mm": n("default 0.25"), "clearance_mm": n("default 0.2"),
       "ignore_nets": arr("nets to leave to pours, e.g. ['GND']"),
       "replace_existing": b("rip up existing routing first (default true)"),
       "timeout_seconds": n("default 900")},
      ["pcb"], mutating=True)
def route_autorouter(args):
    pcb = kf.resolve_path(args["pcb"])
    return _fr.route_board(
        pcb, max_passes=int(args.get("max_passes", 100)),
        threads=int(args.get("threads", 0)),
        optimizer=args.get("optimizer", True),
        track_width_mm=float(args.get("track_width_mm", 0.25)),
        clearance_mm=float(args.get("clearance_mm", 0.2)),
        ignore_nets=args.get("ignore_nets"),
        replace_existing=args.get("replace_existing", True),
        timeout=int(args.get("timeout_seconds", 900)))


# ================================================================ IPC live editing

from . import ipc as _ipc  # noqa: E402


def _ipc_call(fn, *fn_args, **fn_kwargs):
    try:
        return fn(*fn_args, **fn_kwargs)
    except _ipc.IpcUnavailable as e:
        return e.as_dict()


@tool("ipc_status", "ipc",
      "KiCad IPC live-editing status: kipy installed?, socket found?, connected board?")
def ipc_status_tool(args):
    return _ipc.status()


@tool("ipc_board_info", "ipc",
      "Live board info from the running KiCad editor (counts, nets, layers). Needs KiCad 9+ API enabled + board open.")
def ipc_board_info(args):
    return _ipc_call(_ipc.board_info)


@tool("ipc_list_footprints", "ipc",
      "Footprints on the live board with mm positions (from the running KiCad editor).")
def ipc_list_footprints(args):
    return _ipc_call(_ipc.list_footprints)


@tool("ipc_move_footprints", "ipc",
      "Move/rotate footprints in the live KiCad editor as ONE undo step. "
      "moves: [{reference, x, y, angle}] in mm/degrees.",
      {"moves": arr("[{reference, x, y, angle}]"), "dry_run": b("preview only")},
      ["moves"], mutating=True)
def ipc_move_footprints(args):
    return _ipc_call(_ipc.move_footprints, args["moves"], dry_run=_dry(args))


@tool("ipc_add_track", "ipc", "Add a track segment in the live KiCad editor (one undo step).",
      {"net": s("net name"), "x1": n("mm"), "y1": n("mm"), "x2": n("mm"), "y2": n("mm"),
       "width_mm": n("default 0.25"), "layer": s("F.Cu | B.Cu | In1.Cu...")},
      ["net", "x1", "y1", "x2", "y2"], mutating=True)
def ipc_add_track(args):
    return _ipc_call(_ipc.add_track, str(args["net"]), float(args["x1"]),
                     float(args["y1"]), float(args["x2"]), float(args["y2"]),
                     width_mm=float(args.get("width_mm", 0.25)),
                     layer=args.get("layer", "F.Cu"))


@tool("ipc_add_via", "ipc", "Add a via in the live KiCad editor (one undo step).",
      {"net": s("net name"), "x": n("mm"), "y": n("mm"),
       "diameter_mm": n("default 0.8"), "drill_mm": n("default 0.4")},
      ["net", "x", "y"], mutating=True)
def ipc_add_via(args):
    return _ipc_call(_ipc.add_via, str(args["net"]), float(args["x"]), float(args["y"]),
                     diameter_mm=float(args.get("diameter_mm", 0.8)),
                     drill_mm=float(args.get("drill_mm", 0.4)))


@tool("ipc_remove_tracks", "ipc",
      "Rip up tracks/vias in the live editor (one net or all), one undo step.",
      {"net": s("net name; omit for all"), "dry_run": b("preview counts")},
      [], mutating=True)
def ipc_remove_tracks(args):
    return _ipc_call(_ipc.remove_tracks, net=args.get("net"), dry_run=_dry(args))


@tool("ipc_refill_zones", "ipc", "Refill copper zones in the live KiCad editor.", mutating=True)
def ipc_refill_zones(args):
    return _ipc_call(_ipc.refill_zones)


@tool("ipc_selection", "ipc", "What is currently selected in the live KiCad PCB editor?")
def ipc_selection(args):
    return _ipc_call(_ipc.selection)


@tool("ipc_save_board", "ipc",
      "Save the live board via IPC. Warns first: API save can be lossy on some KiCad "
      "versions — prefer user Ctrl+S. Requires confirm=true.",
      {"confirm": b("explicitly confirm IPC save")}, [], mutating=True)
def ipc_save_board(args):
    return _ipc_call(_ipc.save_board, confirm=bool(args.get("confirm")))


# ================================================================ v0.3 analysis/layout

from . import geometry as _geometry  # noqa: E402


@tool("clearance_check", "analysis",
      "Headless clearance DRC-lite: different-net copper closer than clearance_mm "
      "on the same layer (rect pads, capsule tracks, circle vias; zones excluded). "
      "Catches shorts/gross violations without KiCad; not a substitute for KiCad DRC.",
      {"pcb": s(".kicad_pcb path"), "clearance_mm": n("default 0.2")}, ["pcb"])
def clearance_check_tool(args):
    return _geometry.clearance_check(kf.resolve_path(args["pcb"]),
                                     float(args.get("clearance_mm", 0.2)))


@tool("auto_place", "pcb",
      "Force-directed auto-placement (net springs + repulsion, deterministic). "
      "Reports MST wirelength before/after; dry_run=true previews without moving.",
      {"pcb": s(".kicad_pcb path"), "fix_references": arr("refs to keep in place (connectors)"),
       "iterations": n("default 300"), "dry_run": b("preview only")},
      ["pcb"], mutating=True)
def auto_place_tool(args):
    pcb = kf.resolve_path(args["pcb"])
    result = _geometry.auto_place(pcb, fix_references=args.get("fix_references"),
                                  iterations=int(args.get("iterations", 300)))
    if _dry(args):
        return {"dry_run": True, **result}
    for ref, (x, y) in result["positions"].items():
        move_footprint({"path": str(pcb), "reference": ref, "x": x, "y": y})
    return {"applied": len(result["positions"]), **result}


@tool("render_pcb_svg", "export",
      "Render a PCB preview SVG (tracks by layer, pads, vias, zones, references) — "
      "no KiCad needed. Returns the SVG or writes it to output_path.",
      {"pcb": s(".kicad_pcb path"), "output_path": s("optional .svg path")}, ["pcb"],
      mutating=True)
def render_pcb_svg(args):
    pcb = kf.resolve_path(args["pcb"])
    svg = _geometry.render_svg(pcb)
    if args.get("output_path"):
        out = kf.resolve_path(args["output_path"], must_exist=False)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(svg)
        return {"svg_path": str(out), "bytes": len(svg)}
    return {"svg": svg, "bytes": len(svg)}


@tool("export_jlcpcb", "export",
      "JLCPCB assembly files headless: BOM CSV (Comment,Designator,Footprint,LCSC) + "
      "CPL pick-and-place CSV (Designator,Mid X,Mid Y,Layer,Rotation) from the PCB. "
      "Rows missing LCSC are flagged, never invented.",
      {"directory": s("project directory"), "output_dir": s("optional output directory")},
      ["directory"], mutating=True)
def export_jlcpcb(args):
    import csv as _csv
    import io as _io
    directory = kf.resolve_path(args["directory"])
    sch = next(iter(sorted(directory.glob("*.kicad_sch"))), None)
    pcb = next(iter(sorted(directory.glob("*.kicad_pcb"))), None)
    if not sch or not pcb:
        raise ToolError("export_jlcpcb needs a .kicad_sch and .kicad_pcb in directory")
    rows = review.bom_rows(sch, group=True)
    buf = _io.StringIO()
    writer = _csv.writer(buf)
    writer.writerow(["Comment", "Designator", "Footprint", "LCSC Part Number"])
    missing_lcsc = []
    for row in rows:
        if row["dnp"]:
            continue
        writer.writerow([row["value"], row["references"],
                         row["footprint"].split(":")[-1], row["lcsc"]])
        if not row["lcsc"]:
            missing_lcsc.append(row["references"])
    bom_csv_text = buf.getvalue()
    summary = kf.pcb_summary(pcb)
    buf = _io.StringIO()
    writer = _csv.writer(buf)
    writer.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    placed = 0
    for fp in summary["footprints"]:
        if "MountingHole" in fp["lib_id"] or "exclude_from_pos_files" in fp.get("attr", ""):
            continue
        writer.writerow([fp["reference"], f"{fp['x']:.2f}mm", f"{-fp['y']:.2f}mm",
                         "Top" if fp["layer"] == "F.Cu" else "Bottom",
                         f"{fp['angle']:.0f}"])
        placed += 1
    cpl_csv_text = buf.getvalue()
    result = {"bom_csv": bom_csv_text, "cpl_csv": cpl_csv_text,
              "placed_parts": placed, "missing_lcsc": missing_lcsc,
              "note": "CPL Y is negated per JLCPCB convention; verify rotation "
                      "offsets per footprint before assembly order"}
    if args.get("output_dir"):
        out = kf.resolve_path(args["output_dir"], must_exist=False)
        out.mkdir(parents=True, exist_ok=True)
        (out / "jlcpcb_bom.csv").write_text(bom_csv_text)
        (out / "jlcpcb_cpl.csv").write_text(cpl_csv_text)
        result["written"] = [str(out / "jlcpcb_bom.csv"), str(out / "jlcpcb_cpl.csv")]
    return result


# ================================================================ v0.4 tools

from . import analysis as _analysis  # noqa: E402
from . import netclasses as _netclasses  # noqa: E402


@tool("get_net_classes", "project",
      "Read net classes (width/clearance/via/diff-pair rules + net assignments/patterns) "
      "from a .kicad_pro.",
      {"project": s(".kicad_pro path")}, ["project"])
def get_net_classes(args):
    return {"classes": _netclasses.read_project_classes(kf.resolve_path(args["project"]))}


@tool("set_net_classes", "project",
      "Write net classes into a .kicad_pro. classes=[{name,nets,patterns,track_width_mm,"
      "clearance_mm,via_diameter_mm,via_drill_mm,diff_pair_width_mm,diff_pair_gap_mm}]. "
      "The autorouter emits them as per-class DSN rules.",
      {"project": s(".kicad_pro path"), "classes": arr("net class definitions")},
      ["project", "classes"], mutating=True)
def set_net_classes(args):
    return _netclasses.write_project_classes(kf.resolve_path(args["project"]),
                                             args["classes"])


@tool("net_length_report", "analysis",
      "Per-net routed length/vias plus differential-pair skew (_P/_N, _DP/_DN, +/-, _H/_L) "
      "with delay estimate and skew budget check.",
      {"pcb": s(".kicad_pcb path"), "skew_budget_mm": n("default 1.0")}, ["pcb"])
def net_length_report(args):
    return _analysis.net_length_report(kf.resolve_path(args["pcb"]),
                                       float(args.get("skew_budget_mm", 1.0)))


@tool("erc_lite", "analysis",
      "Headless ERC-lite: extracted schematic netlist + pin types; output shorts, "
      "power-output conflicts, undriven power_in, dangling/unconnected pins. "
      "Not a substitute for KiCad ERC.",
      {"schematic": s(".kicad_sch path")}, ["schematic"])
def erc_lite_tool(args):
    return _analysis.erc_lite(kf.resolve_path(args["schematic"]))


@tool("drc_lite", "analysis",
      "Combined headless DRC gate: airwires + clearance + PCB review rules in one verdict. "
      "Run before manufacturing_package; KiCad DRC remains authoritative.",
      {"pcb": s(".kicad_pcb path"), "clearance_mm": n("default 0.2")}, ["pcb"])
def drc_lite_tool(args):
    return _analysis.drc_lite(kf.resolve_path(args["pcb"]),
                              float(args.get("clearance_mm", 0.2)))


@tool("board_statistics", "analysis",
      "Board stats: size/area, footprints/pads/segments/vias/zones/nets, airwires, "
      "total track length, copper area/coverage per layer.",
      {"pcb": s(".kicad_pcb path")}, ["pcb"])
def board_statistics(args):
    return _analysis.board_statistics(kf.resolve_path(args["pcb"]))


@tool("schematic_netlist", "analysis",
      "Extract the schematic netlist geometrically: components, nets as REF.PIN lists, "
      "pin types/names, unconnected pins. Hierarchical sheets listed, not flattened.",
      {"schematic": s(".kicad_sch path")}, ["schematic"])
def schematic_netlist_tool(args):
    return _analysis.schematic_netlist(kf.resolve_path(args["schematic"]))


@tool("power_tree", "analysis",
      "Power rails inferred from schematic net names + pin types: sources and loads per rail.",
      {"schematic": s(".kicad_sch path")}, ["schematic"])
def power_tree_tool(args):
    return _analysis.power_tree(kf.resolve_path(args["schematic"]))


@tool("search_design", "project",
      "Search a project for references, values, lib_ids and net names matching a query "
      "(case-insensitive substring) across schematic and PCB.",
      {"directory": s("project directory"), "query": s("search text")},
      ["directory", "query"])
def search_design(args):
    directory = kf.resolve_path(args["directory"])
    query = args["query"].lower()
    hits = []
    sch = next(iter(sorted(directory.glob("*.kicad_sch"))), None)
    if sch:
        for comp in kf.schematic_summary(sch)["components"]:
            blob = f"{comp['reference']} {comp['value']} {comp['lib_id']}".lower()
            if query in blob:
                hits.append({"kind": "component", "reference": comp["reference"],
                             "value": comp["value"], "lib_id": comp["lib_id"]})
    pcb = next(iter(sorted(directory.glob("*.kicad_pcb"))), None)
    if pcb:
        summary = kf.pcb_summary(pcb)
        for fp in summary["footprints"]:
            if query in f"{fp['reference']} {fp['value']} {fp['lib_id']}".lower():
                hits.append({"kind": "footprint", "reference": fp["reference"],
                             "value": fp["value"], "x": fp["x"], "y": fp["y"]})
        for net in list_nets({"path": str(pcb)})["nets"]:
            if query in net["name"].lower():
                hits.append({"kind": "net", "name": net["name"],
                             "pads": net.get("pads")})
    return {"query": args["query"], "hits": hits, "count": len(hits)}


@tool("compare_designs", "project",
      "Diff two PCB files: footprints added/removed/moved, nets added/removed, "
      "segment/via counts. For revision reviews.",
      {"pcb_a": s("first .kicad_pcb"), "pcb_b": s("second .kicad_pcb")},
      ["pcb_a", "pcb_b"])
def compare_designs(args):
    a = kf.pcb_summary(kf.resolve_path(args["pcb_a"]))
    b = kf.pcb_summary(kf.resolve_path(args["pcb_b"]))
    fa = {f["reference"]: f for f in a["footprints"]}
    fb = {f["reference"]: f for f in b["footprints"]}
    moved = [{"reference": ref,
              "from": [fa[ref]["x"], fa[ref]["y"]], "to": [fb[ref]["x"], fb[ref]["y"]]}
             for ref in fa.keys() & fb.keys()
             if abs(fa[ref]["x"] - fb[ref]["x"]) > 0.01
             or abs(fa[ref]["y"] - fb[ref]["y"]) > 0.01]
    na = {n["name"] for n in a["nets"]}
    nb = {n["name"] for n in b["nets"]}
    return {
        "footprints_added": sorted(fb.keys() - fa.keys()),
        "footprints_removed": sorted(fa.keys() - fb.keys()),
        "footprints_moved": moved,
        "nets_added": sorted(nb - na), "nets_removed": sorted(na - nb),
        "segments": [a["track_segment_count"], b["track_segment_count"]],
        "vias": [a["via_count"], b["via_count"]],
    }


@tool("align_footprints", "pcb",
      "Align/distribute footprints: mode=left|right|top|bottom|center_x|center_y|"
      "distribute_x|distribute_y over the given references.",
      {"pcb": s(".kicad_pcb path"), "references": arr("footprint references"),
       "mode": s("alignment mode"), "dry_run": b("preview only")},
      ["pcb", "references", "mode"], mutating=True)
def align_footprints(args):
    pcb = kf.resolve_path(args["pcb"])
    summary = kf.pcb_summary(pcb)
    fps = {f["reference"]: f for f in summary["footprints"]}
    refs = [r for r in args["references"] if r in fps]
    if len(refs) < 2:
        raise ToolError("need at least 2 existing references to align")
    mode = args["mode"]
    positions = {}
    if mode in ("left", "right", "center_x"):
        target = {"left": min(fps[r]["x"] for r in refs),
                  "right": max(fps[r]["x"] for r in refs),
                  "center_x": sum(fps[r]["x"] for r in refs) / len(refs)}[mode]
        positions = {r: [round(target, 2), fps[r]["y"]] for r in refs}
    elif mode in ("top", "bottom", "center_y"):
        target = {"top": min(fps[r]["y"] for r in refs),
                  "bottom": max(fps[r]["y"] for r in refs),
                  "center_y": sum(fps[r]["y"] for r in refs) / len(refs)}[mode]
        positions = {r: [fps[r]["x"], round(target, 2)] for r in refs}
    elif mode in ("distribute_x", "distribute_y"):
        axis = "x" if mode.endswith("_x") else "y"
        ordered = sorted(refs, key=lambda r: fps[r][axis])
        lo, hi = fps[ordered[0]][axis], fps[ordered[-1]][axis]
        for i, ref in enumerate(ordered):
            value = lo + (hi - lo) * i / (len(ordered) - 1)
            pos = [fps[ref]["x"], fps[ref]["y"]]
            pos[0 if axis == "x" else 1] = round(value, 2)
            positions[ref] = pos
    else:
        raise ToolError(f"unknown align mode {mode}")
    if _dry(args):
        return {"dry_run": True, "mode": mode, "positions": positions}
    for ref, (x, y) in positions.items():
        move_footprint({"path": str(pcb), "reference": ref, "x": x, "y": y})
    return {"mode": mode, "positions": positions}


@tool("add_fiducials", "pcb",
      "Add fiducial marks (1mm copper dot + solder-mask opening, excluded from BOM/POS) "
      "at the given positions — for SMT assembly optical alignment.",
      {"pcb": s(".kicad_pcb path"), "positions": arr("[[x,y],...] mm")},
      ["pcb", "positions"], mutating=True)
def add_fiducials(args):
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    existing = {f["reference"] for f in kf.pcb_summary(pcb)["footprints"]}
    added = []
    n = 1
    for pos in args["positions"]:
        while f"FID{n}" in existing:
            n += 1
        ref = f"FID{n}"
        existing.add(ref)
        root.append(tpl.footprint_node(
            "Fiducial:Fiducial_1mm_Mask2mm", ref, "Fiducial",
            float(pos[0]), float(pos[1]),
            [{"number": "", "x": 0, "y": 0, "w": 1.0, "h": 1.0,
              "type": "smd", "shape": "circle"}],
            attr="exclude_from_pos_files exclude_from_bom", descr="Fiducial"))
        added.append(ref)
        n += 1
    return {"added": added, **kf.write_sexpr(pcb, root, backup=True)}


@tool("add_keepout", "pcb",
      "Add a keepout rule area (no tracks/vias/pads/pour) polygon on a layer — "
      "antenna zones, mounting clearance, isolation barriers.",
      {"pcb": s(".kicad_pcb path"), "points": arr("[[x,y],...] polygon mm"),
       "layer": s("default F.Cu")}, ["pcb", "points"], mutating=True)
def add_keepout(args):
    from .sexpr import node as _node, q as _q
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    root.append([
        "zone", _node("net", 0), _node("net_name", _q("")),
        _node("layer", _q(args.get("layer", "F.Cu"))),
        _node("uuid", _q(tpl.new_uuid())), _node("hatch", "edge", 0.5),
        ["keepout", _node("tracks", "not_allowed"), _node("vias", "not_allowed"),
         _node("pads", "not_allowed"), _node("copperpour", "not_allowed"),
         _node("footprints", "allowed")],
        ["polygon", ["pts"]] + [_node("xy", float(x), float(y))
                                 for x, y in args["points"]],
    ])
    return {"keepout_added": True, "layer": args.get("layer", "F.Cu"),
            **kf.write_sexpr(pcb, root, backup=True)}


@tool("rename_net", "pcb",
      "Rename a net everywhere in the PCB (declarations, pads, tracks, vias, zones).",
      {"pcb": s(".kicad_pcb path"), "old": s("current net name"),
       "new": s("new net name"), "dry_run": b("preview only")},
      ["pcb", "old", "new"], mutating=True)
def rename_net(args):
    from .sexpr import Q as Quoted
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    declared = {str(n[2]) for n in kf.children(root, "net") if len(n) > 2}
    if args["old"] not in declared:
        raise ToolError(f"net {args['old']} not declared in PCB "
                        f"(declared: {sorted(declared)})")
    if args["new"] in declared:
        raise ToolError(f"net {args['new']} already exists — refusing to "
                        "merge two nets")
    count = 0

    def walk(node):
        # Only rename inside (net <id> "NAME") declarations/references —
        # never silkscreen text, values, or footprint names.
        nonlocal count
        if not isinstance(node, list) or not node:
            return
        if str(node[0]) == "net" and len(node) >= 3 and \
                isinstance(node[2], Quoted) and str(node[2]) == args["old"]:
            node[2] = Quoted(args["new"])
            count += 1
        for item in node:
            if isinstance(item, list):
                walk(item)

    walk(root)
    if count == 0:
        raise ToolError(f"net {args['old']} not found in PCB")
    if _dry(args):
        return {"dry_run": True, "occurrences": count}
    return {"renamed": count, "old": args["old"], "new": args["new"],
            **kf.write_sexpr(pcb, root, backup=True)}


@tool("measure", "pcb",
      "Measure distance between two footprints (references), pads (REF.PIN) or raw "
      "points ([x,y]): dx, dy, straight-line distance in mm.",
      {"pcb": s(".kicad_pcb path"), "from": s("REF, REF.PIN or 'x,y'"),
       "to": s("REF, REF.PIN or 'x,y'")}, ["pcb", "from", "to"])
def measure(args):
    pcb = kf.resolve_path(args["pcb"])
    summary = kf.pcb_summary(pcb, include_pads=True)
    fps = {f["reference"]: f for f in summary["footprints"]}

    def resolve(spec):
        if "," in spec and spec.replace(",", "").replace(".", "").replace("-", "").strip().isdigit():
            x, y = spec.split(",")
            return float(x), float(y)
        if "." in spec:
            ref, pin = spec.rsplit(".", 1)
            pad = next((p for p in fps[ref]["pads"] if p["number"] == pin), None)
            if pad is None:
                raise ToolError(f"pad {spec} not found")
            return pad["abs_x"], pad["abs_y"]
        if spec not in fps:
            raise ToolError(f"footprint {spec} not found")
        return fps[spec]["x"], fps[spec]["y"]

    import math as _math
    x1, y1 = resolve(args["from"])
    x2, y2 = resolve(args["to"])
    return {"from": [x1, y1], "to": [x2, y2],
            "dx_mm": round(x2 - x1, 3), "dy_mm": round(y2 - y1, 3),
            "distance_mm": round(_math.hypot(x2 - x1, y2 - y1), 3)}


@tool("export_design_json", "export",
      "Reverse-engineer a structured design spec (components, nets, board, net classes) "
      "from an existing project — feed it back into design_from_spec or diff revisions.",
      {"directory": s("project directory")}, ["directory"])
def export_design_json(args):
    directory = kf.resolve_path(args["directory"])
    pcb = next(iter(sorted(directory.glob("*.kicad_pcb"))), None)
    sch = next(iter(sorted(directory.glob("*.kicad_sch"))), None)
    pro = next(iter(sorted(directory.glob("*.kicad_pro"))), None)
    if not pcb:
        raise ToolError("no .kicad_pcb in directory")
    summary = kf.pcb_summary(pcb, include_pads=True)
    sch_values = {}
    if sch:
        sch_values = {c["reference"]: c for c in kf.schematic_summary(sch)["components"]}
    components, nets = [], {}
    for fp in summary["footprints"]:
        if "MountingHole" in fp["lib_id"] or fp["reference"].startswith("FID"):
            continue
        pins = [{"number": p["number"]} for p in fp["pads"] if p["number"]]
        comp = {"reference": fp["reference"], "value": fp["value"],
                "lib_id": sch_values.get(fp["reference"], {}).get("lib_id", ""),
                "footprint": fp["lib_id"], "pins": pins,
                "pcb_x": fp["x"], "pcb_y": fp["y"], "pcb_angle": fp["angle"]}
        fields = sch_values.get(fp["reference"], {}).get("fields", {})
        if fields:
            comp["fields"] = fields
        components.append(comp)
        for pad in fp["pads"]:
            if pad["net"] and pad["number"]:
                nets.setdefault(pad["net"], []).append(
                    f"{fp['reference']}.{pad['number']}")
    outline = summary["board_outline"]
    return {"spec": {
        "name": pcb.stem,
        "board": {"width_mm": outline.get("width_mm"), "height_mm": outline.get("height_mm")},
        "components": components,
        "nets": [{"name": name, "connections": sorted(conns)}
                 for name, conns in sorted(nets.items())],
        "net_classes": _netclasses.read_project_classes(pro) if pro else [],
    }}


# ================================================================ v0.5 tools


@tool("get_stackup", "pcb",
      "Read PCB stackup: copper layers with types, board thickness, dielectric layers.",
      {"pcb": s(".kicad_pcb path")}, ["pcb"])
def get_stackup(args):
    from .sexpr import child as _child, children as _children
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    summary = kf.pcb_summary(pcb)
    copper = [l for l in summary["layers"] if l["name"].endswith(".Cu")]
    setup = _child(root, "setup")
    stackup = _child(setup, "stackup") if setup else None
    dielectrics = []
    if stackup:
        for layer in _children(stackup, "layer"):
            props = {str(c[0]): c[1] for c in layer[2:] if isinstance(c, list) and len(c) > 1}
            if str(props.get("type", "")) != "copper":
                dielectrics.append({"name": str(layer[1]),
                                    "type": str(props.get("type", "")),
                                    "thickness_mm": props.get("thickness")})
    general = _child(root, "general")
    thickness = None
    if general:
        t = _child(general, "thickness")
        thickness = t[1] if t and len(t) > 1 else None
    return {"copper_layers": len(copper),
            "layers": [{"name": l["name"], "type": l.get("type")} for l in copper],
            "thickness_mm": thickness, "dielectrics": dielectrics}


@tool("set_stackup", "pcb",
      "Convert board to 2/4/6 copper layers: rewrites layer table + stackup, adds inner "
      "GND plane zone(s) (In1, +In4 on 6-layer) and optional power plane on In2.",
      {"pcb": s(".kicad_pcb path"), "copper_layers": n("2, 4 or 6"),
       "thickness_mm": n("default 1.6"), "ground_net": s("default GND"),
       "power_plane_net": s("optional net for In2 plane")},
      ["pcb", "copper_layers"], mutating=True)
def set_stackup(args):
    from .sexpr import child as _child
    pcb = kf.resolve_path(args["pcb"])
    layers_wanted = int(args["copper_layers"])
    if layers_wanted not in (2, 4, 6):
        raise ToolError("copper_layers must be 2, 4 or 6")
    thickness = float(args.get("thickness_mm", 1.6))
    root = kf.read_sexpr(pcb)
    summary = kf.pcb_summary(pcb)
    # rebuild layer table preserving non-copper entries
    old_layers = _child(root, "layers")
    non_copper = [e for e in old_layers[1:]
                  if isinstance(e, list) and len(e) > 1
                  and not str(e[1]).endswith(".Cu")]
    from .sexpr import q as _q
    new_layers = ["layers"] + [
        [lid, _q(name), ltype] for lid, name, ltype in tpl.COPPER_STACKS[layers_wanted]
    ] + non_copper
    root[root.index(old_layers)] = new_layers
    general = _child(root, "general")
    if general:
        t = _child(general, "thickness")
        if t:
            t[1] = thickness
    setup = _child(root, "setup")
    if setup:
        old_stackup = _child(setup, "stackup")
        if old_stackup:
            setup[setup.index(old_stackup)] = tpl.stackup_node(layers_wanted, thickness)
        else:
            setup.insert(1, tpl.stackup_node(layers_wanted, thickness))
    added_planes = []
    outline = summary["board_outline"]
    if outline.get("present") and layers_wanted >= 4:
        nets = {name: i for i, name in kf.pcb_nets(root).items()}
        ox, oy = outline["min_x"], outline["min_y"]
        w, h = outline["width_mm"], outline["height_mm"]
        rect = [(ox + 0.5, oy + 0.5), (ox + w - 0.5, oy + 0.5),
                (ox + w - 0.5, oy + h - 0.5), (ox + 0.5, oy + h - 0.5)]
        existing_zones = {(str(_child(z, "layer")[1]), str(_child(z, "net_name")[1]))
                          for z in root if isinstance(z, list) and z and z[0] == "zone"
                          and _child(z, "layer") and _child(z, "net_name")}
        ground = args.get("ground_net", "GND")
        plane_specs = [("In1.Cu", ground)]
        if layers_wanted >= 6:
            plane_specs.append(("In4.Cu", ground))
        if args.get("power_plane_net"):
            plane_specs.append(("In2.Cu", args["power_plane_net"]))
        for layer, net in plane_specs:
            if net in nets and (layer, net) not in existing_zones:
                root.append(tpl.zone(nets[net], net, rect, layer=layer))
                added_planes.append(f"{layer}:{net}")
    return {"copper_layers": layers_wanted, "thickness_mm": thickness,
            "planes_added": added_planes, **kf.write_sexpr(pcb, root, backup=True)}


@tool("add_stitching_vias", "pcb",
      "Add ground stitching vias on a grid (or edge fence) inside the outline, skipping "
      "any point too close to other-net copper, pads, tracks or mounting holes.",
      {"pcb": s(".kicad_pcb path"), "net": s("default GND"),
       "spacing_mm": n("grid spacing, default 10"), "edge_offset_mm": n("inset from outline, default 3"),
       "clearance_mm": n("keep-away from other copper, default 0.6"),
       "via_diameter_mm": n("default 0.6"), "via_drill_mm": n("default 0.3"),
       "dry_run": b("preview only")}, ["pcb"], mutating=True)
def add_stitching_vias(args):
    import math as _math
    pcb = kf.resolve_path(args["pcb"])
    net = args.get("net", "GND")
    spacing = float(args.get("spacing_mm", 10))
    if spacing < 1:
        raise ToolError("spacing_mm must be >= 1")
    inset = float(args.get("edge_offset_mm", 3))
    clearance = float(args.get("clearance_mm", 0.6))
    via_r = float(args.get("via_diameter_mm", 0.6)) / 2
    model = _geometry.board_model(pcb)
    outline = model["summary"]["board_outline"]
    if not outline.get("present"):
        raise ToolError("no board outline found")
    ox, oy = outline["min_x"], outline["min_y"]
    w, h = outline["width_mm"], outline["height_mm"]

    def blocked(x, y):
        for pad in model["pads"]:
            if pad["net"] == net:
                continue
            if _geometry._pt_pad_dist(x, y, pad) < clearance + via_r:
                return True
        for seg in model["segments"]:
            if seg["net"] == net:
                continue
            if _geometry._pt_seg_dist(x, y, seg["x1"], seg["y1"],
                                      seg["x2"], seg["y2"]) < clearance + via_r + seg["width"] / 2:
                return True
        for via in model["vias"]:
            if _math.hypot(x - via["x"], y - via["y"]) < spacing * 0.6:
                return True
        for fp in model["summary"]["footprints"]:
            if "MountingHole" in fp["lib_id"] and \
                    _math.hypot(x - fp["x"], y - fp["y"]) < 4:
                return True
        return False

    points = []
    x = ox + inset
    while x <= ox + w - inset + 0.01:
        y = oy + inset
        while y <= oy + h - inset + 0.01:
            if not blocked(round(x, 2), round(y, 2)):
                points.append([round(x, 2), round(y, 2)])
            y += spacing
        x += spacing
    if _dry(args):
        return {"dry_run": True, "net": net, "via_count": len(points), "points": points}
    for px, py in points:
        add_via({"path": str(pcb), "net": net, "x": px, "y": py,
                 "size": float(args.get("via_diameter_mm", 0.6)),
                 "drill": float(args.get("via_drill_mm", 0.3))})
    return {"net": net, "vias_added": len(points), "points": points}


@tool("export_spice", "export",
      "SPICE netlist from the schematic: R/C/L/D/Q/M by reference prefix with values, "
      "ICs as X subcircuits (model from Spice_Model field or value). GND -> node 0. "
      "Models for semiconductors/ICs must be supplied by the user — flagged in output.",
      {"schematic": s(".kicad_sch path"), "output_path": s("optional .cir path")},
      ["schematic"], mutating=True)
def export_spice(args):
    sch = kf.resolve_path(args["schematic"])
    netlist = _analysis.schematic_netlist(sch)
    summary = kf.schematic_summary(sch)
    fields = {c["reference"]: c.get("fields", {}) for c in summary["components"]}
    pin_net = {}
    for net, pins in netlist["nets"].items():
        for pin in pins:
            pin_net[pin] = "0" if net.upper() in ("GND", "AGND", "DGND", "VSS") else net
    lines = [f"* SPICE netlist exported by kicad-agent from {sch.name}",
             "* Semiconductor/IC models are NOT included — add .model/.subckt definitions.",
             "* U (opamp/comparator) pin order: IN+ IN- V+ V- OUT."]
    needs_model = []
    for comp in netlist["components"]:
        ref, value = comp["reference"], comp["value"] or "?"
        pins = sorted([p for p in pin_net if p.rsplit(".", 1)[0] == ref],
                      key=lambda p: int(p.rsplit(".", 1)[1])
                      if p.rsplit(".", 1)[1].isdigit() else 99)
        nodes = [pin_net[p] for p in pins]
        prefix = ref[0].upper()
        if prefix in "RCL" and len(nodes) >= 2:
            lines.append(f"{ref} {nodes[0]} {nodes[1]} {value}")
        elif prefix == "D" and len(nodes) >= 2:
            model = fields.get(ref, {}).get("Spice_Model", value)
            lines.append(f"{ref} {nodes[0]} {nodes[1]} {model}")
            needs_model.append(ref)
        elif prefix in "QM" and len(nodes) >= 3:
            model = fields.get(ref, {}).get("Spice_Model", value)
            lines.append(f"{ref} {' '.join(nodes[:3])} {model}")
            needs_model.append(ref)
        elif prefix in "V I".split() and len(nodes) >= 2:
            lines.append(f"{ref} {nodes[0]} {nodes[1]} {value}")
        else:
            model = fields.get(ref, {}).get("Spice_Model", value)
            lines.append(f"X{ref} {' '.join(nodes)} {model}")
            needs_model.append(ref)
    lines.append(".end")
    text = "\n".join(lines) + "\n"
    result = {"spice": text, "needs_model": needs_model}
    if args.get("output_path"):
        out = kf.resolve_path(args["output_path"], must_exist=False)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        result["written"] = str(out)
    return result


@tool("set_title_block", "project",
      "Set title/revision/company/date/comment in schematic and/or PCB title blocks.",
      {"directory": s("project directory"), "title": s(""), "revision": s(""),
       "company": s(""), "date": s(""), "comment": s("")},
      ["directory"], mutating=True)
def set_title_block(args):
    from .sexpr import child as _child, node as _node, q as _q
    directory = kf.resolve_path(args["directory"])
    updated = []
    for pattern in ("*.kicad_sch", "*.kicad_pcb"):
        for path in sorted(directory.glob(pattern)):
            root = kf.read_sexpr(path)
            tb = _child(root, "title_block")
            if tb is None:
                tb = ["title_block"]
                # insert after paper node if present
                idx = next((i for i, e in enumerate(root)
                            if isinstance(e, list) and e and e[0] == "paper"), 2)
                root.insert(idx + 1, tb)
            for key in ("title", "revision", "company", "date"):
                if args.get(key):
                    node = _child(tb, key)
                    if node is None:
                        tb.append(_node(key, _q(args[key])))
                    else:
                        node[1] = _q(args[key])
            if args.get("comment"):
                node = next((c for c in tb[1:] if isinstance(c, list)
                             and c and c[0] == "comment" and len(c) > 2
                             and str(c[1]) == "1"), None)
                if node is None:
                    tb.append(["comment", 1, _q(args["comment"])])
                else:
                    node[2] = _q(args["comment"])
            kf.write_sexpr(path, root, backup=True)
            updated.append(str(path))
    return {"updated": updated}


from . import spice as _spice  # noqa: E402


@tool("spice_simulate", "analysis",
      "Simulate the schematic: analysis={type:op} | {type:dc,source,start,stop,step} | "
      "{type:tran,tstep,tstop} | {type:ac,fstart,fstop,points_per_decade}. "
      "sources={V1:{type:dc,value:5}|{type:pulse,v1,v2,pw,per}|{type:sin,voff,vamp,freq}|"
      "{type:ac,mag:1}} or net-keyed {VCC:{value:5}}. Built-in MNA engine: R/C/L/V/I, "
      "diodes/LED/zener, BJT, MOSFET, behavioral opamps/comparators (U with value/"
      "Spice_Model from spice_models, pins 1=IN+ 2=IN- 3=V+ 4=V- 5=OUT; LM393/LM339 "
      "open-collector need a pull-up). Or ngspice deck if analysis.deck given and "
      "ngspice installed. Other ICs are excluded with warnings, never faked.",
      {"schematic": s(".kicad_sch path"), "analysis": {"type": "object"},
       "sources": {"type": "object"}, "probes": arr("net names to record")},
      ["schematic", "analysis"])
def spice_simulate(args):
    sch = kf.resolve_path(args["schematic"])
    analysis = args["analysis"]
    if analysis.get("deck"):
        return {"engine": "ngspice", **_spice.run_ngspice(analysis["deck"])}
    elements, warnings = _spice.circuit_from_schematic(sch, args.get("sources"))
    if not any(el.source is not None for el in elements):
        raise ToolError("no sources: add V/I components or pass sources={...}")
    result = _spice.simulate(elements, analysis, args.get("probes"))
    return {"engine": "builtin-mna" + (" (ngspice also available)"
                                       if _spice.ngspice_available() else ""),
            "elements_simulated": [el.ref for el in elements],
            "warnings": warnings,
            "model_note": "built-in models are approximate behavioral/"
                          "textbook parameters; use manufacturer models "
                          "for production decisions",
            **result}


@tool("spice_models", "analysis",
      "List built-in approximate simulation models (diode/BJT/MOSFET/opamp/"
      "comparator) with pin orders, and ngspice availability.",
      {}, [])
def spice_models(args):
    return {"ngspice": _spice.ngspice_available(),
            "diode_models": {name: {"Is": v[0], "N": v[1], "Rs": v[2], "BV": v[3]}
                             for name, v in _spice.DIODE_MODELS.items()},
            "bjt_models": {name: v for name, v in _spice.BJT_MODELS.items()},
            "mosfet_models": {name: v for name, v in _spice.MOSFET_MODELS.items()},
            "opamp_models": {name: v for name, v in _spice.OPAMP_MODELS.items()},
            "comparator_models": {name: v for name, v
                                  in _spice.COMPARATOR_MODELS.items()},
            "pin_orders": {"Q": "C,B,E", "M": "D,G,S", "D": "A,K",
                           "U": "1=IN+,2=IN-,3=V+,4=V-,5=OUT"},
            "note": "approximate textbook/behavioral parameters for design "
                    "exploration; opamp model = gain/offset/rails/Rout/"
                    "current-limit/GBW-pole/slew, comparator adds hysteresis "
                    "and open-collector option; no CM range/noise/CMRR"}


# ================================================================ v0.6 tools


@tool("tune_net_length", "pcb",
      "Length-tune a net by replacing its longest straight segment with a serpentine "
      "meander adding approximately add_mm of track (amplitude/spacing configurable). "
      "Reports length before/after; run clearance_check afterwards.",
      {"pcb": s(".kicad_pcb path"), "net": s("net to lengthen"),
       "add_mm": n("extra length to add"), "amplitude_mm": n("meander amplitude, default 1.0"),
       "spacing_mm": n("meander pitch, default 0.6"), "dry_run": b("preview only")},
      ["pcb", "net", "add_mm"], mutating=True)
def tune_net_length(args):
    import math as _math
    from .sexpr import child as _child
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    nets = {name: i for i, name in kf.pcb_nets(root).items()}
    if args["net"] not in nets:
        raise ToolError(f"net {args['net']} not found")
    segments = [seg for seg in root if isinstance(seg, list) and seg
                and seg[0] == "segment"
                and _child(seg, "net") and int(_child(seg, "net")[1]) == nets[args["net"]]]
    if not segments:
        raise ToolError(f"net {args['net']} has no routed segments to meander")

    def seg_len(seg):
        s, e = _child(seg, "start"), _child(seg, "end")
        return _math.hypot(float(e[1]) - float(s[1]), float(e[2]) - float(s[2]))

    longest = max(segments, key=seg_len)
    s, e = _child(longest, "start"), _child(longest, "end")
    x1, y1, x2, y2 = float(s[1]), float(s[2]), float(e[1]), float(e[2])
    length = seg_len(longest)
    amp = float(args.get("amplitude_mm", 1.0))
    pitch = float(args.get("spacing_mm", 0.6))
    add = float(args["add_mm"])
    # each tooth adds ~2*amp; teeth fit along the segment at pitch
    teeth = max(1, round(add / (2 * amp)))
    if teeth * pitch > length:
        raise ToolError(f"segment {length:.1f}mm too short for {teeth} teeth at "
                        f"{pitch}mm pitch; increase amplitude or pick another net")
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    px, py = -uy, ux  # perpendicular
    start_offset = (length - teeth * pitch) / 2
    points = [(x1, y1)]
    for i in range(teeth):
        base = start_offset + i * pitch
        side = amp if i % 2 == 0 else -amp
        points.append((x1 + ux * base + px * side, y1 + uy * base + py * side))
        points.append((x1 + ux * (base + pitch) + px * side,
                       y1 + uy * (base + pitch) + py * side))
    points.append((x2, y2))
    width = float(_child(longest, "width")[1])
    layer = str(_child(longest, "layer")[1])
    before = _analysis.net_length_report(pcb)
    before_len = next(n["length_mm"] for n in before["nets"]
                      if n["net"] == args["net"])
    if _dry(args):
        est = sum(_math.hypot(points[i + 1][0] - points[i][0],
                              points[i + 1][1] - points[i][1])
                  for i in range(len(points) - 1)) - length
        return {"dry_run": True, "net": args["net"], "teeth": teeth,
                "estimated_added_mm": round(est, 2),
                "length_before_mm": before_len}
    root.remove(longest)
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        root.append(tpl.segment(round(ax, 3), round(ay, 3), round(bx, 3),
                                round(by, 3), width=width, layer=layer,
                                net=nets[args["net"]]))
    kf.write_sexpr(pcb, root, backup=True)
    after = _analysis.net_length_report(pcb)
    after_len = next(n["length_mm"] for n in after["nets"] if n["net"] == args["net"])
    return {"net": args["net"], "teeth": teeth,
            "length_before_mm": before_len, "length_after_mm": after_len,
            "added_mm": round(after_len - before_len, 2),
            "note": "run clearance_check + drc_lite; meander may violate spacing"}


@tool("panelize", "pcb",
      "Panelize a board into a rows x cols grid with spacing: replicates footprints, "
      "tracks, vias, zones and outlines with offsets, adds a panel outline. "
      "References repeat per board (standard for panels).",
      {"pcb": s(".kicad_pcb path"), "rows": n("default 2"), "cols": n("default 2"),
       "spacing_mm": n("gap between boards, default 3"),
       "output_path": s("optional output .kicad_pcb (default *_panel.kicad_pcb)")},
      ["pcb"], mutating=True)
def panelize(args):
    import copy as _copy
    from .sexpr import child as _child
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    summary = kf.pcb_summary(pcb)
    outline = summary["board_outline"]
    if not outline.get("present"):
        raise ToolError("no board outline to panelize")
    rows, cols = int(args.get("rows", 2)), int(args.get("cols", 2))
    if not (1 <= rows <= 20 and 1 <= cols <= 20):
        raise ToolError("rows/cols must be between 1 and 20")
    spacing = float(args.get("spacing_mm", 3))
    if spacing < 0:
        raise ToolError("spacing_mm must be >= 0")
    bw, bh = outline["width_mm"], outline["height_mm"]
    ox, oy = outline["min_x"], outline["min_y"]
    replicable = [item for item in root if isinstance(item, list) and item and
                  item[0] in ("footprint", "segment", "via", "zone", "gr_rect",
                              "gr_line", "gr_text", "gr_circle", "gr_arc")]

    def offset_node(node, dx, dy):
        if isinstance(node, list):
            if node and node[0] in ("at", "start", "end", "center", "xy") \
                    and len(node) >= 3 and isinstance(node[1], (int, float)):
                node[1] = round(node[1] + dx, 3)
                node[2] = round(node[2] + dy, 3)
                return
            for child_item in node:
                offset_node(child_item, dx, dy)

    new_root = [item for item in root if item not in replicable]
    for r in range(rows):
        for c in range(cols):
            dx, dy = c * (bw + spacing), r * (bh + spacing)
            for item in replicable:
                clone = _copy.deepcopy(item)
                if (r, c) != (0, 0):
                    def _regen(node):
                        if isinstance(node, list) and node:
                            if node[0] in ("uuid", "tstamp") and len(node) > 1:
                                node[1] = tpl.new_uuid()
                            for sub in node:
                                _regen(sub)
                    _regen(clone)
                # footprint 'at' is absolute; pad 'at' inside is relative.
                # Only offset top-level geometry, not footprint internals.
                if clone[0] == "footprint":
                    at = _child(clone, "at")
                    if at:
                        at[1] = round(float(at[1]) + dx, 3)
                        at[2] = round(float(at[2]) + dy, 3)
                    for sub in clone:
                        if isinstance(sub, list) and sub and sub[0] in (
                                "fp_text", "fp_line", "fp_rect", "fp_circle"):
                            offset_node(sub, 0, 0)  # relative to footprint
                elif clone[0] == "zone":
                    polygon = _child(clone, "polygon")
                    if polygon:
                        offset_node(polygon, dx, dy)
                else:
                    offset_node(clone, dx, dy)
                new_root.append(clone)
    panel_w = cols * bw + (cols - 1) * spacing
    panel_h = rows * bh + (rows - 1) * spacing
    new_root.append(tpl.board_outline(ox - 2, oy - 2, panel_w + 4, panel_h + 4))
    out = kf.resolve_path(args["output_path"], must_exist=False) if args.get("output_path") \
        else pcb.with_name(pcb.stem + "_panel.kicad_pcb")
    kf.write_sexpr(out, new_root, backup=out.exists())
    return {"panel": str(out), "rows": rows, "cols": cols, "boards": rows * cols,
            "panel_mm": [round(panel_w + 4, 1), round(panel_h + 4, 1)],
            "note": "add breakaway tabs/mouse-bites and tooling holes per fab rules; "
                    "references repeat per board"}


@tool("courtyard_check", "analysis",
      "Footprint courtyard/bounding-box overlap check from pad extents: pairs whose "
      "pad bounding boxes (plus margin) intersect — placement collisions.",
      {"pcb": s(".kicad_pcb path"), "margin_mm": n("extra keep-out margin, default 0.25")},
      ["pcb"])
def courtyard_check(args):
    pcb = kf.resolve_path(args["pcb"])
    margin = float(args.get("margin_mm", 0.25))
    summary = kf.pcb_summary(pcb, include_pads=True)
    boxes = {}
    for fp in summary["footprints"]:
        if not fp["pads"]:
            continue
        xs = [p["abs_x"] for p in fp["pads"]]
        ys = [p["abs_y"] for p in fp["pads"]]
        hw = max(p["w"] for p in fp["pads"]) / 2
        hh = max(p["h"] for p in fp["pads"]) / 2
        boxes[fp["reference"]] = (min(xs) - hw - margin, min(ys) - hh - margin,
                                  max(xs) + hw + margin, max(ys) + hh + margin)
    overlaps = []
    refs = sorted(boxes)
    for i, a in enumerate(refs):
        for b in refs[i + 1:]:
            ax1, ay1, ax2, ay2 = boxes[a]
            bx1, by1, bx2, by2 = boxes[b]
            if ax1 < bx2 and bx1 < ax2 and ay1 < by2 and by1 < ay2:
                overlaps.append({"a": a, "b": b,
                                 "overlap_mm": [round(min(ax2, bx2) - max(ax1, bx1), 2),
                                                round(min(ay2, by2) - max(ay1, by1), 2)]})
    return {"overlaps": overlaps, "overlap_count": len(overlaps),
            "footprints_checked": len(boxes),
            "note": "pad-extent bounding boxes + margin; real courtyards may differ"}


@tool("thermal_vias", "pcb",
      "Add a thermal via array under/near a footprint (e.g. regulator tab) on a net, "
      "skipping points colliding with other-net pads.",
      {"pcb": s(".kicad_pcb path"), "reference": s("footprint reference"),
       "net": s("default GND"), "rows": n("default 3"), "cols": n("default 3"),
       "pitch_mm": n("default 1.2"), "dry_run": b("preview only")},
      ["pcb", "reference"], mutating=True)
def thermal_vias(args):
    pcb = kf.resolve_path(args["pcb"])
    summary = kf.pcb_summary(pcb, include_pads=True)
    fp = next((f for f in summary["footprints"]
               if f["reference"] == args["reference"]), None)
    if fp is None:
        raise ToolError(f"footprint {args['reference']} not found")
    net = args.get("net", "GND")
    rows, cols = int(args.get("rows", 3)), int(args.get("cols", 3))
    pitch = float(args.get("pitch_mm", 1.2))
    model = _geometry.board_model(pcb)
    points = []
    for r in range(rows):
        for c in range(cols):
            x = round(fp["x"] + (c - (cols - 1) / 2) * pitch, 2)
            y = round(fp["y"] + (r - (rows - 1) / 2) * pitch, 2)
            blocked = any(pad["net"] != net and
                          _geometry._pt_pad_dist(x, y, pad) < 0.35
                          for pad in model["pads"])
            if not blocked:
                points.append([x, y])
    if _dry(args):
        return {"dry_run": True, "reference": args["reference"],
                "via_count": len(points), "points": points}
    for x, y in points:
        add_via({"path": str(pcb), "net": net, "x": x, "y": y,
                 "size": 0.6, "drill": 0.3})
    return {"reference": args["reference"], "net": net,
            "vias_added": len(points), "points": points}


@tool("assembly_drawing", "export",
      "Assembly drawing SVG: board outline, footprint outlines with references/values "
      "and pin-1 markers — for hand assembly / fab documentation.",
      {"pcb": s(".kicad_pcb path"), "output_path": s("optional .svg path")},
      ["pcb"], mutating=True)
def assembly_drawing(args):
    pcb = kf.resolve_path(args["pcb"])
    summary = kf.pcb_summary(pcb, include_pads=True)
    outline = summary["board_outline"]
    if not outline.get("present"):
        raise ToolError("no board outline")
    ox, oy, w, h = outline["min_x"], outline["min_y"], \
        outline["width_mm"], outline["height_mm"]
    scale = 1100 / max(w, 1)
    height_px = int(h * scale) + 40

    def X(x):
        return round((x - ox) * scale + 20, 1)

    def Y(y):
        return round((y - oy) * scale + 20, 1)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1140" '
             f'height="{height_px}" viewBox="0 0 1140 {height_px}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<rect x="{X(ox)}" y="{Y(oy)}" width="{w * scale:.0f}" '
             f'height="{h * scale:.0f}" fill="#f7f7f7" stroke="black"/>']
    for fp in summary["footprints"]:
        if not fp["pads"]:
            continue
        xs = [p["abs_x"] for p in fp["pads"]]
        ys = [p["abs_y"] for p in fp["pads"]]
        x1, y1, x2, y2 = min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1
        parts.append(f'<rect x="{X(x1)}" y="{Y(y1)}" width="{(x2 - x1) * scale:.0f}" '
                     f'height="{(y2 - y1) * scale:.0f}" fill="none" stroke="#3366cc"/>')
        pin1 = next((p for p in fp["pads"] if p["number"] == "1"), None)
        if pin1:
            parts.append(f'<circle cx="{X(pin1["abs_x"])}" cy="{Y(pin1["abs_y"])}" '
                         f'r="3" fill="red"/>')
        parts.append(f'<text x="{X(fp["x"])}" y="{Y(fp["y"])}" font-size="11" '
                     f'text-anchor="middle" font-family="sans-serif">'
                     f'{fp["reference"]}</text>')
        parts.append(f'<text x="{X(fp["x"])}" y="{Y(fp["y"]) + 12}" font-size="8" '
                     f'text-anchor="middle" fill="#555" font-family="sans-serif">'
                     f'{fp["value"]}</text>')
    parts.append("</svg>")
    svg = "\n".join(parts)
    if args.get("output_path"):
        out = kf.resolve_path(args["output_path"], must_exist=False)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(svg)
        return {"svg_path": str(out), "bytes": len(svg)}
    return {"svg": svg, "bytes": len(svg)}


# ================================================================ v0.7 tools

from . import fab as _fab  # noqa: E402
from . import impedance as _impedance  # noqa: E402


@tool("monte_carlo", "analysis",
      "Monte Carlo tolerance analysis: vary R/C/L values per tolerance % "
      "(tolerances={R1:1,C:10} ref-or-prefix, default_pct for the rest), run "
      "repeated op / single dc point / tran-final simulations with a seeded "
      "RNG, report nominal/mean/std/min/max/percentiles of a probe net and "
      "yield vs optional limits={min,max}. distribution uniform (+-pct) or "
      "gaussian (pct = 3-sigma). Deterministic for a given seed.",
      {"schematic": s(".kicad_sch path"), "probe": s("net name to measure"),
       "sources": {"type": "object"},
       "tolerances": obj("{ref_or_prefix: pct}"),
       "default_pct": n("default tolerance % for R/C/L, default 5"),
       "runs": n("default 200, max 5000"), "seed": n("default 1"),
       "distribution": s("uniform (default) | gaussian"),
       "analysis": obj("{type:op} | {type:dc,source,value} | {type:tran,tstep,tstop}"),
       "limits": obj("{min, max} for yield_pct")},
      ["schematic", "probe"])
def monte_carlo(args):
    sch = kf.resolve_path(args["schematic"])
    elements, warnings = _spice.circuit_from_schematic(sch, args.get("sources"))
    if not any(el.source is not None for el in elements):
        raise ToolError("no sources: add V/I components or pass sources={...}")
    try:
        result = _spice.monte_carlo(
            elements, args["probe"], tolerances=args.get("tolerances"),
            default_pct=float(args.get("default_pct", 5.0)),
            runs=int(args.get("runs", 200)), seed=int(args.get("seed", 1)),
            distribution=args.get("distribution", "uniform"),
            analysis=args.get("analysis"), limits=args.get("limits"))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {"engine": "builtin-mna", "warnings": warnings, **result}


@tool("impedance_calculator", "analysis",
      "Microstrip (Hammerstad-Jensen) / stripline (IPC-2141) characteristic "
      "impedance: give width_mm for Z0, target_ohm to solve width, and/or "
      "spacing_mm + target_diff_ohm for differential pairs. height_mm = "
      "dielectric trace-to-plane (microstrip) or plane-to-plane (stripline); "
      "er default 4.4 (FR4), copper 0.035mm. Closed-form estimate — confirm "
      "controlled impedance with the fab stackup.",
      {"structure": s("microstrip (default) | stripline"),
       "width_mm": n("trace width"), "height_mm": n("dielectric height, default 0.2"),
       "er": n("relative permittivity, default 4.4"),
       "thickness_mm": n("copper thickness, default 0.035"),
       "target_ohm": n("solve width for this Z0"),
       "spacing_mm": n("edge-to-edge gap for differential"),
       "target_diff_ohm": n("solve width for this Zdiff (needs spacing_mm)")},
      [])
def impedance_calculator(args):
    try:
        return _impedance.impedance(
            structure=args.get("structure", "microstrip"),
            width_mm=args.get("width_mm"),
            height_mm=float(args.get("height_mm", 0.2)),
            er=float(args.get("er", 4.4)),
            thickness_mm=float(args.get("thickness_mm", 0.035)),
            target_ohm=args.get("target_ohm"),
            spacing_mm=args.get("spacing_mm"),
            target_diff_ohm=args.get("target_diff_ohm"))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@tool("list_fab_presets", "project",
      "List fab design-rule presets (JLCPCB standard/4-layer, PCBWay, "
      "generic conservative): min track/clearance/via/drill/annular/edge "
      "plus recommended Default-class values. Conservative standard-process "
      "figures — verify against the fab's current capability page.",
      {}, [])
def list_fab_presets(args):
    return _fab.list_presets()


@tool("apply_fab_preset", "project",
      "Apply a fab preset to a .kicad_pro: sets Default net class "
      "(recommended track/clearance/via) and board DRC minima "
      "(min track/clearance/via/drill/annular/edge), preserving other "
      "classes/assignments. preset=jlcpcb_standard|jlcpcb_4layer|"
      "pcbway_standard|generic_conservative (aliases jlcpcb/pcbway/generic). "
      "add_power_class=true also creates/updates a Power class. dry_run previews.",
      {"project": s(".kicad_pro path"), "preset": s("preset name"),
       "add_power_class": b("also set Power class"),
       "dry_run": b("preview only")},
      ["project", "preset"], mutating=True)
def apply_fab_preset(args):
    try:
        return _fab.apply_preset(kf.resolve_path(args["project"]),
                                 args["preset"], dry_run=_dry(args),
                                 add_power_class=bool(args.get("add_power_class")))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


# ================================================================ v0.8 tools

from . import engineering as _eng  # noqa: E402


@tool("worst_case_analysis", "analysis",
      "Worst-case tolerance corners: probe voltage extremes with every R/C/L at "
      "+/- tolerance (full 2^n corners for small circuits, sensitivity-directed "
      "otherwise), with the corner that produces each extreme.",
      {"schematic": s(".kicad_sch path"), "probe": s("net to measure"),
       "sources": {"type": "object"}, "tolerance_pct": n("default 5"),
       "tolerances": {"type": "object"}},
      ["schematic", "probe"])
def worst_case_analysis(args):
    return _eng.worst_case(kf.resolve_path(args["schematic"]),
                           args.get("sources"), args["probe"],
                           float(args.get("tolerance_pct", 5)),
                           args.get("tolerances"))


@tool("thermal_estimate", "analysis",
      "Per-component dissipation from the DC operating point and junction-temperature "
      "estimate from package thetaJA (still air). Flags the hottest part.",
      {"schematic": s(".kicad_sch path"), "sources": {"type": "object"},
       "ambient_c": n("default 40")}, ["schematic"])
def thermal_estimate(args):
    return _eng.thermal_estimate(kf.resolve_path(args["schematic"]),
                                 args.get("sources"),
                                 float(args.get("ambient_c", 40)))


@tool("creepage_clearance", "analysis",
      "IEC 60664-1 simplified creepage/clearance estimate by working voltage, "
      "pollution degree and insulation type. Safety distances must be verified "
      "against the applicable standard — estimate only.",
      {"voltage_v": n("working voltage RMS/DC"), "pollution_degree": n("1-3, default 2"),
       "insulation": s("functional|basic|supplementary|reinforced"),
       "impulse_v": n("optional impulse voltage for clearance")},
      ["voltage_v"])
def creepage_clearance(args):
    return _eng.creepage_clearance(float(args["voltage_v"]),
                                   int(args.get("pollution_degree", 2)),
                                   args.get("insulation", "basic"),
                                   args.get("impulse_v"))


@tool("via_check", "analysis",
      "Via annular ring and rough current capacity per via type on the board; "
      "optionally how many parallel vias a given current needs.",
      {"pcb": s(".kicad_pcb path"), "current_a": n("optional load current")},
      ["pcb"])
def via_check(args):
    return _eng.via_check(kf.resolve_path(args["pcb"]), args.get("current_a"))


@tool("drc_suggestions", "analysis",
      "Run design review + DRC-lite and map every finding to a concrete fix "
      "suggestion naming the tool to use.",
      {"directory": s("project directory")}, ["directory"])
def drc_suggestions(args):
    directory = kf.resolve_path(args["directory"])
    review_result = design_review({"directory": str(directory)})
    fixes = {
        "PCB-006": "route remaining airwires: route_autorouter (ignore plane nets) or add_track/add_via; check pour layer vs SMD pads",
        "PCB-010": "move tracks/pads apart or re-route; clearance_check shows exact pairs",
        "PCB-008": "add ground pour: add_zone on F.Cu+B.Cu (or set_stackup 4-layer for inner plane)",
        "PCB-001": "add board outline: set_board_outline",
        "PCB-005": "single-pad net: check schematic connection or rename_net typo",
        "SCH-001": "duplicate references: annotate_schematic",
        "X-001": "schematic/PCB parity: regenerate or add missing footprint with add_footprint",
    }
    suggestions = []
    for finding in review_result["findings"]:
        suggestions.append({
            **finding,
            "suggestion": fixes.get(finding["rule"],
                                    "inspect with schematic_summary/pcb_summary, fix, re-run design_review"),
        })
    return {"verdict": review_result["verdict"], "counts": review_result["counts"],
            "suggestions": suggestions}


# ================================================================ v0.9 tools


@tool("temperature_sweep", "analysis",
      "Probe voltage vs temperature (-40..125C default): Vt(T), diode Is doubling "
      "per 10C, resistor tempco. Reports drift and ppm/C.",
      {"schematic": s(".kicad_sch path"), "probe": s("net to measure"),
       "sources": {"type": "object"}, "temps_c": arr("temperatures C"),
       "resistor_tempco_ppm": n("default 100")}, ["schematic", "probe"])
def temperature_sweep(args):
    return _eng.temperature_sweep(kf.resolve_path(args["schematic"]),
                                  args.get("sources"), args["probe"],
                                  args.get("temps_c"),
                                  float(args.get("resistor_tempco_ppm", 100)))


@tool("sensitivity_analysis", "analysis",
      "Rank components by probe-voltage sensitivity to value perturbation — "
      "where to spend tolerance budget.",
      {"schematic": s(".kicad_sch path"), "probe": s("net to measure"),
       "sources": {"type": "object"}, "perturbation_pct": n("default 1")},
      ["schematic", "probe"])
def sensitivity_analysis(args):
    return _eng.sensitivity_analysis(kf.resolve_path(args["schematic"]),
                                     args.get("sources"), args["probe"],
                                     float(args.get("perturbation_pct", 1)))


@tool("power_budget", "analysis",
      "Rail currents and total power from the operating point, plus battery "
      "runtime estimate given capacity/voltage.",
      {"schematic": s(".kicad_sch path"), "sources": {"type": "object"},
       "battery_mah": n(""), "battery_v": n("")}, ["schematic"])
def power_budget(args):
    return _eng.power_budget(kf.resolve_path(args["schematic"]),
                             args.get("sources"), args.get("battery_mah"),
                             args.get("battery_v"))


@tool("connector_check", "analysis",
      "Connector sanity: pinouts, unconnected pins, missing ground, "
      "schematic vs PCB pin-count parity for J/P references.",
      {"directory": s("project directory")}, ["directory"])
def connector_check(args):
    return _eng.connector_check(kf.resolve_path(args["directory"]))


# ================================================================ v1.0 3D tools

from . import cad3d as _cad  # noqa: E402



@tool("cad3d_status", "cad3d",
      "Detect installed 3D CAD tools: FreeCAD, OpenSCAD, SolidCraft, kicad-cli.",
      {}, [])
def cad3d_status(args):
    return _cad.cad3d_status()


@tool("export_board_stl", "cad3d",
      "Export the PCB as an STL mesh: board slab + component boxes with typical "
      "heights. Import into SolidCraft, FreeCAD or a slicer for fit checks.",
      {"pcb": s(".kicad_pcb path"), "output": s("output .stl path"),
       "board_thickness_mm": n("default 1.6")}, ["pcb", "output"], mutating=True)
def export_board_stl(args):
    return _cad.export_board_stl(kf.resolve_path(args["pcb"]),
                                 kf.resolve_path(args["output"], must_exist=False),
                                 float(args.get("board_thickness_mm", 1.6)))


@tool("generate_enclosure", "cad3d",
      "Generate a parametric enclosure fitted to the PCB: base+lid STL, OpenSCAD "
      "script, FreeCAD Python script (STEP export), SolidCraft handoff JSON. "
      "Standoffs placed at mounting holes.",
      {"pcb": s(".kicad_pcb path"), "output_dir": s("output directory"),
       "wall_mm": n("default 2"), "clearance_mm": n("default 1"),
       "standoff_mm": n("default 3"), "lid": b("default true"),
       "vents": b("vent slots in lid"),
       "lid_style": s("screw (corner bosses) | snap (clips)")},
      ["pcb", "output_dir"], mutating=True)
def generate_enclosure(args):
    return _cad.generate_enclosure(
        kf.resolve_path(args["pcb"]), kf.resolve_path(args["output_dir"], must_exist=False),
        wall_mm=float(args.get("wall_mm", 2)),
        clearance_mm=float(args.get("clearance_mm", 1)),
        standoff_mm=float(args.get("standoff_mm", 3)),
        lid=args.get("lid", True), vents=bool(args.get("vents", False)),
        lid_style=args.get("lid_style", "screw"))


@tool("enclosure_fit_check", "cad3d",
      "Check whether the board + tallest components fit a given enclosure "
      "inner height; lists tallest parts and margin.",
      {"pcb": s(".kicad_pcb path"), "inner_height_mm": n(""),
       "standoff_mm": n("default 3")}, ["pcb", "inner_height_mm"])
def enclosure_fit_check(args):
    return _cad.enclosure_fit_check(kf.resolve_path(args["pcb"]),
                                    float(args["inner_height_mm"]),
                                    float(args.get("standoff_mm", 3)))


@tool("export_blender_scene", "cad3d",
      "Generate a from-scratch Blender (bpy) scene script: PCB + components + "
      "enclosure with materials, camera and render setup. Optionally render "
      "headless if Blender is installed.",
      {"pcb": s(".kicad_pcb path"), "output_dir": s("output directory"),
       "render": b("render PNG via blender --background if installed")},
      ["pcb", "output_dir"], mutating=True)
def export_blender_scene(args):
    return _cad.export_blender_scene(kf.resolve_path(args["pcb"]),
                                     kf.resolve_path(args["output_dir"], must_exist=False),
                                     bool(args.get("render", False)))


# ================================================================ v1.1 tools

from . import design_templates as _templates  # noqa: E402


@tool("list_templates", "generate",
      "List starter design templates (LED indicator, LDO, sensor divider, "
      "MOSFET switch) with their parameters.",
      {}, [])
def list_templates(args):
    return _templates.list_templates()


@tool("create_from_template", "generate",
      "Create a full KiCad project from a starter template with parameter "
      "overrides, ready to simulate/route/review.",
      {"template": s("template name from list_templates"),
       "output_dir": s("output directory"), "params": {"type": "object"}},
      ["template", "output_dir"], mutating=True)
def create_from_template(args):
    spec = _templates.template_spec(args["template"], args.get("params"))
    result = design_from_spec({"spec": spec, "output_dir": args["output_dir"]})
    return {"template": args["template"], **result}


@tool("export_enclosure_step", "cad3d",
      "Export the fitted enclosure as native STEP AP214 (faceted B-rep) "
      "without needing FreeCAD installed.",
      {"pcb": s(".kicad_pcb path"), "output": s("output .step path"),
       "wall_mm": n("default 2"), "vents": b(""), "lid_style": s("screw|snap")},
      ["pcb", "output"], mutating=True)
def export_enclosure_step(args):
    return _cad.export_enclosure_step(
        kf.resolve_path(args["pcb"]),
        kf.resolve_path(args["output"], must_exist=False),
        wall_mm=float(args.get("wall_mm", 2)),
        vents=bool(args.get("vents", False)),
        lid_style=args.get("lid_style", "screw"))


# ================================================================ v1.4 tools


@tool("preflight_check", "analysis",
      "One-verdict preflight: design review + DRC-lite + connector check + BOM "
      "health aggregated into pass/fail with per-gate detail. Run before "
      "manufacturing_package.",
      {"directory": s("project directory")}, ["directory"])
def preflight_check(args):
    directory = kf.resolve_path(args["directory"])
    gates = {}
    review_result = design_review({"directory": str(directory)})
    gates["design_review"] = {"verdict": review_result["verdict"],
                              "counts": review_result["counts"]}
    pcb = next(iter(sorted(directory.glob("*.kicad_pcb"))), None)
    sch = next(iter(sorted(directory.glob("*.kicad_sch"))), None)
    if pcb:
        lite = _analysis.drc_lite(pcb)
        gates["drc_lite"] = {"verdict": "pass" if lite.get("passed") else "fail",
                             "airwires": lite.get("airwires"),
                             "clearance_violations":
                                 lite.get("clearance_violations")}
    conn = _eng.connector_check(directory)
    gates["connector_check"] = {"issues": conn["issues_total"],
                                "connectors": conn["connector_count"]}
    if sch:
        health = review.bom_health(sch)
        gates["bom_health"] = {"orderable": health.get("orderable_parts"),
                               "total": health.get("total_parts"),
                               "ready_to_order": health.get("ready_to_order")}
    failed = []
    if not pcb:
        failed.append("no_pcb")
        gates["pcb"] = {"verdict": "missing",
                        "note": "no .kicad_pcb — cannot preflight for fab"}
    if gates["design_review"]["verdict"] != "pass":
        failed.append("design_review")
    if pcb and gates["drc_lite"]["verdict"] != "pass":
        failed.append("drc_lite")
    if conn["issues_total"]:
        failed.append("connector_check")
    if sch and not gates.get("bom_health", {}).get("ready_to_order"):
        failed.append("bom_health")
    return {"verdict": "pass" if not failed else "fail",
            "failed_gates": failed, "gates": gates,
            "note": "headless gates only; authoritative ERC/DRC needs kicad-cli"}


@tool("add_test_points", "pcb",
      "Add test-point footprints for named nets at given positions "
      "(1mm SMD pad, net-assigned, excluded from BOM).",
      {"pcb": s(".kicad_pcb path"),
       "points": arr("[{net, x, y}] test points")}, ["pcb", "points"], mutating=True)
def add_test_points(args):
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    summary = kf.pcb_summary(pcb)
    net_ids = {n["name"]: n["id"] for n in summary["nets"]}
    existing = {f["reference"] for f in summary["footprints"]}
    added, n = [], 1
    for point in args["points"]:
        net = point["net"]
        if net not in net_ids:
            raise ToolError(f"net {net} not on board; nets: {sorted(net_ids)}")
        while f"TP{n}" in existing:
            n += 1
        ref = f"TP{n}"
        existing.add(ref)
        root.append(tpl.footprint_node(
            "TestPoint:TestPoint_Pad_D1.0mm", ref, net,
            float(point["x"]), float(point["y"]),
            [{"number": "1", "x": 0, "y": 0, "w": 1.0, "h": 1.0,
              "type": "smd", "shape": "circle",
              "net_id": net_ids[net], "net": net}],
            attr="exclude_from_pos_files exclude_from_bom",
            descr=f"Test point {net}"))
        added.append({"reference": ref, "net": net})
        n += 1
    return {"added": added, **kf.write_sexpr(pcb, root, backup=True)}


@tool("add_silkscreen_labels", "pcb",
      "Add silkscreen text labels at given positions (net names, warnings, "
      "revision marks).",
      {"pcb": s(".kicad_pcb path"),
       "labels": arr("[{text, x, y, size_mm?, layer?}]")}, ["pcb", "labels"], mutating=True)
def add_silkscreen_labels(args):
    from .sexpr import node as _node, q as _q
    pcb = kf.resolve_path(args["pcb"])
    root = kf.read_sexpr(pcb)
    added = []
    for label in args["labels"]:
        size = float(label.get("size_mm", 1.0))
        root.append([
            "gr_text", _q(str(label["text"])),
            _node("at", float(label["x"]), float(label["y"]), 0),
            _node("layer", _q(label.get("layer", "F.SilkS"))),
            _node("uuid", _q(tpl.new_uuid())),
            ["effects", ["font", _node("size", size, size),
                         _node("thickness", round(size * 0.15, 3))]],
        ])
        added.append(label["text"])
    return {"added": added, **kf.write_sexpr(pcb, root, backup=True)}


# ================================================================ v1.5 tools


@tool("doctor", "core",
      "One-call environment diagnosis: version, Python, tool/toolset counts, "
      "optional software detection (KiCad/Freerouting/ngspice/FreeCAD/"
      "OpenSCAD/SolidCraft/Blender), sandbox root, and a quick self-benchmark.",
      {}, [])
def doctor(args):
    import platform
    import shutil as _shutil
    import sys
    import time as _time
    start = _time.perf_counter()
    sample = kf.pcb_summary  # noqa: F841 (import sanity)
    bench_ms = round((_time.perf_counter() - start) * 1000, 2)
    optional = {}
    for name, binaries in {
            "kicad_cli": ["kicad-cli"], "freerouting": ["freerouting-cli", "freerouting"],
            "java": ["java"], "docker": ["docker"], "ngspice": ["ngspice"],
            "freecad": ["freecad", "freecadcmd"], "openscad": ["openscad"],
            "solidcraft": ["solidcraft-cli", "solidcraft.cli"],
            "blender": ["blender"], "node": ["node"]}.items():
        found = next((_shutil.which(b) for b in binaries if _shutil.which(b)), None)
        optional[name] = {"installed": bool(found), "path": found}
    try:
        import kipy  # noqa: F401
        optional["kicad_python"] = {"installed": True, "path": "kipy"}
    except ImportError:
        optional["kicad_python"] = {"installed": False, "path": None}
    return {
        "version": VERSION,
        "python": sys.version.split()[0],
        "platform": platform.system(),
        "tools": len(TOOLS),
        "toolsets": sorted({t.toolset for t in TOOLS.values()}),
        "sandbox_root": str(kf.allowed_root()) if kf.allowed_root() else None,
        "optional_software": optional,
        "ready": True,
        "note": "core needs only Python 3.10+; optional software unlocks "
                "ERC/DRC/Gerber (KiCad), autorouting (Freerouting), "
                "parametric 3D (FreeCAD/SolidCraft/Blender)",
        "self_check_ms": bench_ms,
    }


@tool("batch_call", "core",
      "Execute several tools in one request (fewer MCP round trips). "
      "Calls run sequentially; each result is reported independently, "
      "failures don't stop the batch unless stop_on_error=true.",
      {"calls": arr("[{tool, args}]"), "stop_on_error": b("default false")},
      ["calls"], mutating=True)
def batch_call(args):
    from .server import call_tool as _call
    results = []
    for call in args["calls"]:
        name = call.get("tool", "")
        if name == "batch_call":
            results.append({"tool": name, "is_error": True,
                            "error": "nested batch_call not allowed"})
            if args.get("stop_on_error"):
                break
            continue
        result = _call(name, call.get("args") or {})
        text = result["content"][0]["text"] if result.get("content") else ""
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            parsed = text
        results.append({"tool": name, "is_error": result["isError"],
                        "result": parsed})
        if result["isError"] and args.get("stop_on_error"):
            break
    return {"results": results,
            "succeeded": sum(1 for r in results if not r["is_error"]),
            "failed": sum(1 for r in results if r["is_error"])}


# ================================================================ v1.6 tools


@tool("generate_footprint", "library",
      "Generate a parametric .kicad_mod footprint (SOIC/QFN/DIP/SOT-23) from "
      "pin count + pitch + body size. Verify against the datasheet land "
      "pattern before ordering.",
      {"package": s("SOIC|QFN|DIP|SOT23"), "pins": n("pin count"),
       "pitch_mm": n("default per package"), "body_width_mm": n(""),
       "output": s("output .kicad_mod path")},
      ["package", "pins", "output"], mutating=True)
def generate_footprint(args):
    package = str(args["package"]).upper()
    pins = int(args["pins"])
    defaults = {"SOIC": (1.27, 3.9), "QFN": (0.5, 5.0),
                "DIP": (2.54, 7.62), "SOT23": (0.95, 2.9)}
    if package not in defaults:
        raise ToolError(f"package must be one of {sorted(defaults)}")
    pitch = float(args.get("pitch_mm", defaults[package][0]))
    body_w = float(args.get("body_width_mm", defaults[package][1]))
    pads = []
    if package in ("SOIC", "DIP"):
        per_side = pins // 2
        span = body_w + (1.6 if package == "SOIC" else 0)
        for i in range(per_side):
            y = (i - (per_side - 1) / 2) * pitch
            pads.append({"number": str(i + 1), "x": -span / 2, "y": y})
            pads.append({"number": str(pins - i), "x": span / 2, "y": y})
        pad_w, pad_h = (1.6, 0.6) if package == "SOIC" else (1.7, 1.7)
        pad_type = "smd" if package == "SOIC" else "thru_hole"
    elif package == "QFN":
        per_side = pins // 4
        half = body_w / 2
        n = 1
        for side in range(4):
            for i in range(per_side):
                along = (i - (per_side - 1) / 2) * pitch
                if side == 0:
                    x, y = -half, along
                elif side == 1:
                    x, y = along, half
                elif side == 2:
                    x, y = half, -along
                else:
                    x, y = -along, -half
                pads.append({"number": str(n), "x": x, "y": y})
                n += 1
        pad_w, pad_h, pad_type = 0.8, 0.3, "smd"
    else:  # SOT23
        pads = [{"number": "1", "x": -1.1, "y": -pitch},
                {"number": "2", "x": -1.1, "y": pitch},
                {"number": "3", "x": 1.1, "y": 0}]
        pad_w, pad_h, pad_type = 1.0, 0.6, "smd"
    name = f"{package}-{pins}_P{pitch}mm"
    lines = [f'(footprint "{name}"',
             '  (version 20240108) (generator "kicad-agent")',
             '  (layer "F.Cu")',
             f'  (descr "Parametric {package} {pins} pins, pitch {pitch}mm — verify land pattern")',
             '  (attr smd)' if pad_type == "smd" else '  (attr through_hole)']
    for pad in pads:
        drill = " (drill 0.8)" if pad_type == "thru_hole" else ""
        layers = '"F.Cu" "F.Paste" "F.Mask"' if pad_type == "smd" \
            else '"*.Cu" "*.Mask"'
        lines.append(
            f'  (pad "{pad["number"]}" {pad_type} rect '
            f'(at {pad["x"]:.3f} {pad["y"]:.3f}) '
            f'(size {pad_w} {pad_h}){drill} (layers {layers}))')
    lines.append(")")
    output = kf.resolve_path(args["output"], must_exist=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n")
    return {"path": str(output), "name": name, "pads": len(pads),
            "note": "parametric starting point — verify against datasheet "
                    "recommended land pattern before ordering"}


@tool("cost_estimate", "analysis",
      "Board cost estimate from BOM + user-supplied unit prices and PCB "
      "fabrication cost, at several quantities. Prices are never invented — "
      "supply them per reference or value.",
      {"schematic": s(".kicad_sch path"), "prices": {"type": "object"},
       "pcb_cost_each": n("fabrication cost per board"),
       "quantities": arr("default [1,10,100,1000]")}, ["schematic", "prices"])
def cost_estimate(args):
    bom = {"lines": review.bom_rows(kf.resolve_path(args["schematic"]))}
    prices = args["prices"]
    rows, missing = [], []
    unit_total = 0.0
    for line in bom.get("lines", bom.get("items", [])):
        ref = line.get("references", line.get("reference", ""))
        value = line.get("value", "")
        qty = line.get("quantity", line.get("qty", 1))
        price = None
        for key in (ref, value):
            if key in prices:
                price = float(prices[key])
                break
        if price is None:
            missing.append(ref or value)
            continue
        unit_total += price * qty
        rows.append({"reference": ref, "value": value, "quantity": qty,
                     "unit_price": price, "line_total": round(price * qty, 4)})
    pcb_cost = float(args.get("pcb_cost_each", 0))
    quantities = args.get("quantities") or [1, 10, 100, 1000]
    return {"component_cost_each": round(unit_total, 4),
            "pcb_cost_each": pcb_cost,
            "total_each": round(unit_total + pcb_cost, 4),
            "by_quantity": {str(q): round((unit_total + pcb_cost) * q, 2)
                            for q in quantities},
            "priced_lines": rows, "missing_prices": missing,
            "note": "prices user-supplied; assembly/shipping not included"}


@tool("import_bom_csv", "library",
      "Assign MPN/LCSC fields in the schematic from a CSV "
      "(reference,mpn,lcsc columns). Dry-run by default.",
      {"schematic": s(".kicad_sch path"), "csv": s("CSV path"),
       "dry_run": b("default true")}, ["schematic", "csv"], mutating=True)
def import_bom_csv(args):
    import csv as _csv
    sch = kf.resolve_path(args["schematic"])
    csv_path = kf.resolve_path(args["csv"])
    mapping = {}
    with open(csv_path, newline="") as fh:
        for row in _csv.DictReader(fh):
            ref = (row.get("reference") or row.get("Reference") or "").strip()
            if ref:
                mapping[ref] = {"MPN": (row.get("mpn") or row.get("MPN") or "").strip(),
                                "LCSC": (row.get("lcsc") or row.get("LCSC") or "").strip()}
    summary = kf.schematic_summary(sch)
    matched = [c["reference"] for c in summary["components"]
               if c["reference"] in mapping]
    result = {"matched": matched, "csv_rows": len(mapping),
              "dry_run": args.get("dry_run", True)}
    if args.get("dry_run", True):
        result["note"] = "dry run; set dry_run=false to write fields"
        return result
    root = kf.read_sexpr(sch)
    written = []
    for comp in kf.schematic_components(root):
        ref = comp["reference"]
        if ref not in mapping:
            continue
        for field, value in mapping[ref].items():
            if not value:
                continue
            if not set_property(comp["_node"], field, value):
                comp["_node"].append(tpl._prop(field, value, 0, 0, hide=True)
                                     if hasattr(tpl, "_prop") else
                                     ["property", q(field), q(value),
                                      ["at", 0, 0, 0],
                                      ["effects", ["font", ["size", 1.27, 1.27]],
                                       ["hide", "yes"]]])
            written.append(f"{ref}.{field}")
    result["written"] = written
    result.update(kf.write_sexpr(sch, root, backup=True))
    return result


# ================================================================ v1.7 tools

from . import visual as _visual  # noqa: E402


@tool("render_pcb_png", "export",
      "Render the PCB to a PNG image (tracks/pads/vias/zones/outline) for "
      "visual verification. Pure stdlib, no KiCad needed.",
      {"pcb": s(".kicad_pcb path"), "output": s("output .png path"),
       "width_px": n("default 1100")}, ["pcb", "output"], mutating=True)
def render_pcb_png(args):
    return _visual.render_pcb_png(kf.resolve_path(args["pcb"]),
                                  kf.resolve_path(args["output"], must_exist=False),
                                  int(args.get("width_px", 1100)))


@tool("visual_check", "analysis",
      "Visual verification: render board PNG+SVG and flag visual problems "
      "(missing outline, unrouted, footprints outside the board). Open the "
      "images to eyeball placement/routing before manufacturing.",
      {"pcb": s(".kicad_pcb path"), "output_dir": s("output directory")},
      ["pcb", "output_dir"], mutating=True)
def visual_check(args):
    return _visual.visual_check(kf.resolve_path(args["pcb"]),
                                kf.resolve_path(args["output_dir"], must_exist=False))


# ================================================================ v1.8 tools

from . import report as _report  # noqa: E402


@tool("render_schematic_svg", "export",
      "Render the schematic to SVG (component boxes, values, wires) for "
      "visual verification without KiCad.",
      {"schematic": s(".kicad_sch path"), "output": s("output .svg path")},
      ["schematic", "output"], mutating=True)
def render_schematic_svg(args):
    svg = _report.render_schematic_svg(kf.resolve_path(args["schematic"]))
    output = kf.resolve_path(args["output"], must_exist=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(svg)
    return {"path": str(output), "bytes": output.stat().st_size}


@tool("design_report", "export",
      "HTML design report: board PNG + schematic SVG visuals, review "
      "findings, BOM table — one file to eyeball/share.",
      {"directory": s("project directory"), "output": s("output .html path")},
      ["directory", "output"], mutating=True)
def design_report(args):
    return _report.design_report(
        kf.resolve_path(args["directory"]),
        kf.resolve_path(args["output"], must_exist=False))


# ================================================================ v1.9 tools


@tool("bringup_plan", "analysis",
      "Board bring-up checklist: pre-power continuity checks, current-limited "
      "first power, rail measurements (from power nets), functional steps.",
      {"schematic": s(".kicad_sch path"), "pcb": s(".kicad_pcb path")},
      ["schematic"])
def bringup_plan(args):
    sch = kf.resolve_path(args["schematic"])
    summary = kf.schematic_summary(sch)
    nets = sorted({label["net"] for label in summary.get("labels", [])})
    power_nets = [n for n in nets if any(k in n.upper() for k in
                  ("VCC", "VDD", "VIN", "VOUT", "VBAT", "3V3", "5V", "12V", "PWR"))]
    steps = [
        "Visual inspection: solder bridges, polarity (diodes/LEDs/electrolytics), pin-1 orientation",
        "Continuity: no short between each power net and GND (expect >100 ohm or diode drop)",
        "First power from current-limited supply (start 100mA limit), watch for heating/smell",
    ]
    for net in power_nets:
        steps.append(f"Measure {net} at its test point/cap; compare with design value")
    steps += [
        "Check regulator/output ripple and temperature after 5 minutes",
        "Functional test: exercise each interface/connector",
        "Record measured values vs design; file deviations before revision",
    ]
    return {"power_nets": power_nets, "steps": steps,
            "components": summary["component_count"],
            "note": "adapt limits/voltages to the design; never first-power "
                    "from an unlimited supply"}


@tool("assembly_guide", "export",
      "Hand-assembly order: low-profile passives first, ICs, then tall/"
      "polarized parts last, with polarity warnings per reference.",
      {"schematic": s(".kicad_sch path")}, ["schematic"])
def assembly_guide(args):
    rows = review.bom_rows(kf.resolve_path(args["schematic"]), group=False)
    def stage(row):
        ref = row["reference"]
        fp = row["footprint"].upper()
        if ref.startswith(("R", "C")) and "ELEC" not in fp and "CP" not in fp:
            return 1
        if ref.startswith(("U", "Q", "D")):
            return 2
        return 3
    warnings = []
    for row in rows:
        if row["reference"].startswith(("D", "LED")) or "LED" in row["value"].upper():
            warnings.append(f"{row['reference']}: diode/LED polarity — cathode mark")
        if "CP" in row["footprint"].upper() or "ELEC" in row["footprint"].upper():
            warnings.append(f"{row['reference']}: electrolytic polarity")
        if row["reference"].startswith("U"):
            warnings.append(f"{row['reference']}: IC pin-1 orientation")
    ordered = sorted(rows, key=lambda r: (stage(r), r["reference"]))
    return {"order": [{"stage": stage(r), "reference": r["reference"],
                       "value": r["value"], "footprint": r["footprint"]}
                      for r in ordered],
            "stages": {"1": "passives (R/C)", "2": "ICs/transistors/diodes",
                       "3": "connectors/tall/polarized last"},
            "polarity_warnings": warnings}


# ================================================================ v2.0 tools


@tool("project_health", "core",
      "One-call project dashboard: review verdict, DRC-lite, BOM health, "
      "connector check, visual warnings, board stats and a 0-100 score "
      "with the next actions that matter most.",
      {"directory": s("project directory")}, ["directory"], mutating=True)
def project_health(args):
    from .server import call_tool as _call
    directory = kf.resolve_path(args["directory"])
    sch_files = sorted(directory.glob("*.kicad_sch"))
    pcb_files = sorted(directory.glob("*.kicad_pcb"))
    if not sch_files or not pcb_files:
        raise ToolError("need .kicad_sch and .kicad_pcb in directory")
    sch, pcb = str(sch_files[0]), str(pcb_files[0])

    def run(name, tool_args):
        result = _call(name, tool_args)
        try:
            return json.loads(result["content"][0]["text"])
        except (ValueError, KeyError, IndexError):
            return {}

    preflight = run("preflight_check", {"directory": str(directory)})
    visual_result = run("visual_check", {"pcb": pcb,
                                         "output_dir": str(directory / "visual")})
    stats = run("board_statistics", {"pcb": pcb})
    health = run("bom_health", {"schematic": sch})
    score = 100
    actions = []
    if preflight.get("verdict") != "pass":
        score -= 40
        actions.append("fix preflight findings (design_review/drc_lite)")
    orderable = health.get("orderable_parts", 0)
    total = max(1, health.get("total_parts", 1))
    if orderable < total:
        score -= round(25 * (1 - orderable / total))
        actions.append(f"assign MPN/LCSC to {total - orderable} parts "
                       "(import_bom_csv)")
    if visual_result.get("warnings"):
        score -= 10 * len(visual_result["warnings"])
        actions += visual_result["warnings"]
    if not actions:
        actions.append("ready for manufacturing_package / design_report")
    return {"score": max(0, score),
            "preflight": preflight.get("verdict"),
            "visual": visual_result.get("verdict"),
            "bom_orderable": f"{orderable}/{total}",
            "board": {"footprints": stats.get("footprints"),
                      "tracks": stats.get("segments"),
                      "vias": stats.get("vias"),
                      "nets": stats.get("nets")},
            "next_actions": actions}


# ================================================================ v2.1 tools


def _project_parts(directory):
    sch_files = sorted(directory.glob("*.kicad_sch"))
    pcb_files = sorted(directory.glob("*.kicad_pcb"))
    if not sch_files or not pcb_files:
        raise ToolError(f"need .kicad_sch and .kicad_pcb in {directory}")
    return sch_files[0], pcb_files[0]


@tool("revision_notes", "project",
      "Human-readable changelog between two revisions of a project: parts "
      "added/removed/changed, footprint moves, track/via/net deltas.",
      {"old_directory": s(""), "new_directory": s("")},
      ["old_directory", "new_directory"])
def revision_notes(args):
    old_dir = kf.resolve_path(args["old_directory"])
    new_dir = kf.resolve_path(args["new_directory"])
    old_sch, old_pcb = _project_parts(old_dir)
    new_sch, new_pcb = _project_parts(new_dir)
    old_comps = {c["reference"]: c for c in
                 kf.schematic_summary(old_sch)["components"]}
    new_comps = {c["reference"]: c for c in
                 kf.schematic_summary(new_sch)["components"]}
    added = sorted(set(new_comps) - set(old_comps))
    removed = sorted(set(old_comps) - set(new_comps))
    changed = [ref for ref in sorted(set(old_comps) & set(new_comps))
               if old_comps[ref]["value"] != new_comps[ref]["value"]
               or old_comps[ref]["footprint"] != new_comps[ref]["footprint"]]
    old_fp = {f["reference"]: f for f in kf.pcb_summary(old_pcb)["footprints"]}
    new_fp = {f["reference"]: f for f in kf.pcb_summary(new_pcb)["footprints"]}
    moved = [ref for ref in sorted(set(old_fp) & set(new_fp))
             if abs(old_fp[ref]["x"] - new_fp[ref]["x"]) > 0.01
             or abs(old_fp[ref]["y"] - new_fp[ref]["y"]) > 0.01]
    old_sum, new_sum = kf.pcb_summary(old_pcb), kf.pcb_summary(new_pcb)
    notes = []
    if added:
        notes.append(f"Added: {', '.join(added)}")
    if removed:
        notes.append(f"Removed: {', '.join(removed)}")
    if changed:
        notes.append(f"Value/footprint changed: {', '.join(changed)}")
    if moved:
        notes.append(f"Moved on PCB: {', '.join(moved)}")
    notes.append(f"Tracks {old_sum['track_segment_count']} -> "
                 f"{new_sum['track_segment_count']}, vias "
                 f"{old_sum['via_count']} -> {new_sum['via_count']}")
    return {"added": added, "removed": removed, "changed": changed,
            "moved": moved, "notes": notes}


@tool("risk_register", "analysis",
      "Design risk register: aggregates BOM orderability, thermal, "
      "connector, creepage-relevant nets and review findings into ranked "
      "risks with mitigations.",
      {"directory": s("project directory")}, ["directory"])
def risk_register(args):
    from .server import call_tool as _call
    directory = kf.resolve_path(args["directory"])
    sch, pcb = _project_parts(directory)

    def run(name, tool_args):
        result = _call(name, tool_args)
        try:
            return json.loads(result["content"][0]["text"])
        except (ValueError, KeyError, IndexError):
            return {}

    risks = []
    health = run("bom_health", {"schematic": str(sch)})
    if not health.get("ready_to_order"):
        risks.append({"risk": "parts not orderable (missing MPN/LCSC)",
                      "severity": "high",
                      "mitigation": "import_bom_csv / assign MPNs"})
    connector = run("connector_check", {"directory": str(directory)})
    for issue in connector.get("issues", [])[:5]:
        risks.append({"risk": str(issue), "severity": "medium",
                      "mitigation": "fix connector pinout/ground"})
    review_result = run("design_review", {"directory": str(directory)})
    for finding in review_result.get("findings", []):
        if finding.get("severity") == "error":
            risks.append({"risk": finding.get("message", ""),
                          "severity": "high",
                          "mitigation": "see drc_suggestions"})
    nets = [n.get("name", "") if isinstance(n, dict) else str(n)
            for n in kf.pcb_summary(pcb).get("nets", [])]
    hv = [n for n in nets if any(k in n.upper() for k in
          ("MAINS", "AC_", "HV", "230", "240"))]
    if hv:
        risks.append({"risk": f"high-voltage nets present: {hv}",
                      "severity": "high",
                      "mitigation": "creepage_clearance + safety review"})
    if not risks:
        risks.append({"risk": "no major risks detected headlessly",
                      "severity": "low",
                      "mitigation": "still verify ERC/DRC in KiCad"})
    return {"risks": risks, "count": len(risks)}
