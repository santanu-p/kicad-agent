"""Reading / summarizing KiCad design files + safe-write plumbing."""
from __future__ import annotations

import math
import os
import shutil
import time
from pathlib import Path

from . import sexpr
from .sexpr import Q, at_xy, child, children, find_all, head, num, properties, uuid_of

# ---------------------------------------------------------------- safety

def allowed_root() -> Path | None:
    root = os.environ.get("KICAD_MCP_ROOT", "").strip()
    return Path(root).expanduser().resolve() if root else None


def resolve_path(raw: str, must_exist: bool = True) -> Path:
    if not raw or not str(raw).strip():
        raise ValueError("path is required")
    p = Path(str(raw)).expanduser()
    if not p.is_absolute():
        base = allowed_root() or Path.cwd()
        p = base / p
    p = p.resolve()
    root = allowed_root()
    if root is not None and root not in p.parents and p != root:
        raise ValueError(
            f"path {p} is outside KICAD_MCP_ROOT={root}. "
            "Refusing: widen the root env var if this is intentional."
        )
    if must_exist and not p.exists():
        raise FileNotFoundError(f"not found: {p}")
    return p


_SEXPR_CACHE: dict = {}


def _cached_sexpr(path: Path) -> list:
    """Parsed S-expression cached by (path, mtime, size); returns a
    deep copy so callers may mutate freely. Repeated analysis calls
    on an unchanged board skip re-parsing."""
    import copy
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _SEXPR_CACHE:
        if len(_SEXPR_CACHE) > 32:
            _SEXPR_CACHE.clear()
        _SEXPR_CACHE[key] = _parse_sexpr_file(path)
    return copy.deepcopy(_SEXPR_CACHE[key])


def _parse_sexpr_file(path: Path) -> list:
    return sexpr.parse(path.read_text(encoding="utf-8", errors="replace"))


def read_sexpr(path: Path) -> list:
    return _cached_sexpr(path)


def _atomic_write(path: Path, text: str, backup: bool) -> dict:
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = None
    if backup and path.exists() and not path.is_symlink():
        stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
        backup_path = path.with_suffix(path.suffix + f".{stamp}.bak")
        if backup_path.is_symlink():
            backup_path.unlink()
        shutil.copy2(path, backup_path)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent),
                                    prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return {"path": str(path), "backup": str(backup_path) if backup_path else None,
            "bytes": path.stat().st_size}


def write_sexpr(path: Path, root: list, backup: bool = True) -> dict:
    """Atomic write with a timestamped .bak of the previous file."""
    return _atomic_write(path, sexpr.dump_file(root), backup)


def write_text(path: Path, text: str, backup: bool = True) -> dict:
    return _atomic_write(path, text, backup)


# ---------------------------------------------------------------- schematic

def schematic_components(root: list) -> list[dict]:
    out = []
    for sym in children(root, "symbol"):
        lib_id_node = child(sym, "lib_id")
        if lib_id_node is None:
            continue  # embedded lib definition lives under lib_symbols
        props = properties(sym)
        x, y, angle = at_xy(sym)
        out.append({
            "reference": props.get("Reference", "?"),
            "value": props.get("Value", ""),
            "lib_id": str(lib_id_node[1]) if len(lib_id_node) > 1 else "",
            "footprint": props.get("Footprint", ""),
            "datasheet": props.get("Datasheet", ""),
            "x": x, "y": y, "angle": angle,
            "unit": int(num(child(sym, "unit")[1], 1)) if child(sym, "unit") else 1,
            "in_bom": _yes_no(sym, "in_bom", True),
            "on_board": _yes_no(sym, "on_board", True),
            "dnp": _yes_no(sym, "dnp", False),
            "uuid": uuid_of(sym),
            "fields": {k: v for k, v in props.items()
                       if k not in ("Reference", "Value", "Footprint", "Datasheet")},
            "_node": sym,
        })
    return out


def _yes_no(node: list, name: str, default: bool) -> bool:
    c = child(node, name)
    if c is None or len(c) < 2:
        return default
    return str(c[1]).lower() in ("yes", "true")


def schematic_summary(path: Path) -> dict:
    root = read_sexpr(path)
    comps = schematic_components(root)
    labels = []
    for kind in ("label", "global_label", "hierarchical_label"):
        for lab in children(root, kind):
            x, y, angle = at_xy(lab)
            labels.append({"net": str(lab[1]) if len(lab) > 1 else "", "kind": kind,
                           "x": x, "y": y, "angle": angle})
    sheets = []
    for sh in children(root, "sheet"):
        props = properties(sh)
        x, y, _ = at_xy(sh)
        sheets.append({"name": props.get("Sheetname", ""), "file": props.get("Sheetfile", ""),
                       "x": x, "y": y, "uuid": uuid_of(sh)})
    return {
        "path": str(path), "format_version": _version(root),
        "component_count": len(comps),
        "components": [{k: v for k, v in c.items() if k != "_node"} for c in comps],
        "labels": labels,
        "net_names_from_labels": sorted({l["net"] for l in labels if l["net"]}),
        "wire_count": len(children(root, "wire")),
        "junction_count": len(children(root, "junction")),
        "no_connect_count": len(children(root, "no_connect")),
        "hierarchical_sheets": sheets,
        "embedded_lib_symbols": _embedded_lib_ids(root),
    }


def _embedded_lib_ids(root: list) -> list[str]:
    lib = child(root, "lib_symbols")
    if lib is None:
        return []
    return [str(s[1]) for s in children(lib, "symbol") if len(s) > 1]


def _version(root: list) -> str | None:
    v = child(root, "version")
    return str(v[1]) if v and len(v) > 1 else None


# ---------------------------------------------------------------- PCB

def pcb_nets(root: list) -> dict[int, str]:
    nets: dict[int, str] = {}
    for n in children(root, "net"):
        if len(n) >= 3:
            nets[int(num(n[1]))] = str(n[2])
    return nets


def pcb_footprints(root: list) -> list[dict]:
    out = []
    for fp in children(root, "footprint"):
        props = properties(fp)
        x, y, angle = at_xy(fp)
        layer_node = child(fp, "layer")
        attr_node = child(fp, "attr")
        pads = []
        for pad in children(fp, "pad"):
            px, py, pangle = at_xy(pad)
            size = child(pad, "size")
            net = child(pad, "net")
            pads.append({
                "number": str(pad[1]) if len(pad) > 1 else "",
                "type": str(pad[2]) if len(pad) > 2 else "",
                "shape": str(pad[3]) if len(pad) > 3 else "",
                "x": px, "y": py, "angle": pangle,
                "w": num(size[1]) if size and len(size) > 2 else 0,
                "h": num(size[2]) if size and len(size) > 2 else 0,
                "net_id": int(num(net[1])) if net and len(net) > 2 else 0,
                "net": str(net[2]) if net and len(net) > 2 else "",
            })
        # Absolute pad coordinates (footprint origin + rotated offset) —
        # what an agent needs to route track endpoints onto pads.
        rad = math.radians(angle)
        for pad in pads:
            pad["abs_x"] = round(x + pad["x"] * math.cos(rad) - pad["y"] * math.sin(rad), 3)
            pad["abs_y"] = round(y + pad["x"] * math.sin(rad) + pad["y"] * math.cos(rad), 3)
        out.append({
            "reference": props.get("Reference", "?"),
            "value": props.get("Value", ""),
            "lib_id": str(fp[1]) if len(fp) > 1 else "",
            "x": x, "y": y, "angle": angle,
            "layer": str(layer_node[1]) if layer_node and len(layer_node) > 1 else "",
            "attr": " ".join(str(a) for a in attr_node[1:]) if attr_node else "",
            "uuid": uuid_of(fp),
            "pad_count": len(pads), "pads": pads,
            "fields": {k: v for k, v in props.items() if k not in ("Reference", "Value")},
            "_node": fp,
        })
    return out


def board_outline(root: list) -> dict:
    pts: list[tuple[float, float]] = []
    for kind in ("gr_rect", "gr_line", "gr_arc", "gr_circle", "gr_poly"):
        for g in children(root, kind):
            layer = child(g, "layer")
            if not layer or str(layer[1]) != "Edge.Cuts":
                continue
            for tag in ("start", "end", "center"):
                c = child(g, tag)
                if c and len(c) >= 3:
                    pts.append((num(c[1]), num(c[2])))
            for xy in find_all(g, "xy"):
                if len(xy) >= 3:
                    pts.append((num(xy[1]), num(xy[2])))
    if not pts:
        return {"present": False}
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return {"present": True, "min_x": min(xs), "min_y": min(ys),
            "max_x": max(xs), "max_y": max(ys),
            "width_mm": round(max(xs) - min(xs), 3),
            "height_mm": round(max(ys) - min(ys), 3)}


def pcb_summary(path: Path, include_pads: bool = False) -> dict:
    root = read_sexpr(path)
    fps = pcb_footprints(root)
    nets = pcb_nets(root)
    segments = children(root, "segment")
    vias = children(root, "via")
    zones = children(root, "zone")
    layers_node = child(root, "layers")
    layers = []
    if layers_node:
        for entry in layers_node[1:]:
            if isinstance(entry, list) and len(entry) >= 3:
                layers.append({"id": int(num(entry[0])), "name": str(entry[1]), "type": str(entry[2])})
    copper = [l["name"] for l in layers if l["name"].endswith(".Cu")]
    comp_list = []
    for f in fps:
        item = {k: v for k, v in f.items() if k != "_node"}
        if not include_pads:
            item.pop("pads", None)
        comp_list.append(item)
    return {
        "path": str(path), "format_version": _version(root),
        "footprint_count": len(fps), "footprints": comp_list,
        "net_count": len([n for n in nets.values() if n]),
        "nets": [{"id": i, "name": n} for i, n in sorted(nets.items()) if n],
        "track_segment_count": len(segments),
        "track_length_mm": round(sum(_seg_len(s) for s in segments), 2),
        "via_count": len(vias), "zone_count": len(zones),
        "copper_layers": copper, "layers": layers,
        "board_outline": board_outline(root),
        "silkscreen_texts": [str(t[1]) for t in children(root, "gr_text") if len(t) > 1],
    }


def _seg_len(seg: list) -> float:
    s, e = child(seg, "start"), child(seg, "end")
    if not s or not e:
        return 0.0
    return ((num(e[1]) - num(s[1])) ** 2 + (num(e[2]) - num(s[2])) ** 2) ** 0.5


def tracks(root: list, net: str | None = None, limit: int = 500) -> list[dict]:
    nets = pcb_nets(root)
    out = []
    for seg in children(root, "segment"):
        s, e = child(seg, "start"), child(seg, "end")
        w, layer, net_node = child(seg, "width"), child(seg, "layer"), child(seg, "net")
        net_id = int(num(net_node[1])) if net_node and len(net_node) > 1 else 0
        name = nets.get(net_id, "")
        if net and name != net:
            continue
        out.append({
            "start": [num(s[1]), num(s[2])] if s else None,
            "end": [num(e[1]), num(e[2])] if e else None,
            "width": num(w[1]) if w and len(w) > 1 else 0,
            "layer": str(layer[1]) if layer and len(layer) > 1 else "",
            "net_id": net_id, "net": name, "uuid": uuid_of(seg),
        })
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- project

PROJECT_EXTS = {".kicad_pro", ".kicad_sch", ".kicad_pcb", ".kicad_prl", ".kicad_dru",
                ".kicad_sym", ".kicad_mod", ".kicad_wks", ".net", ".csv"}


def project_files(directory: Path) -> list[dict]:
    out = []
    for p in sorted(directory.rglob("*")):
        if p.is_file() and (p.suffix in PROJECT_EXTS or p.suffix == ".pretty" or ".pretty" in str(p)):
            out.append({"path": str(p), "name": p.name, "kind": p.suffix.lstrip("."),
                        "bytes": p.stat().st_size})
    return out


def sibling(path: Path, suffix: str) -> Path:
    return path.with_suffix(suffix)
