"""Headless board geometry: true airwire connectivity, clearance
DRC-lite, net lengths, auto-placement and SVG rendering.

These complement KiCad DRC — they are approximations with stated
models (pads as rectangles, tracks as capsules, zones as polygons),
good enough to catch unrouted islands and gross clearance violations
in CI/agent sandboxes where kicad-cli does not exist. They never
replace a real DRC run before ordering.
"""
from __future__ import annotations

import math
from pathlib import Path

from . import kicad_files as kf
from .sexpr import child, children, num

EPS = 0.02  # mm touch tolerance


# ------------------------------------------------------------------ model

def board_model(pcb_path: Path) -> dict:
    root = kf.read_sexpr(pcb_path)
    summary = kf.pcb_summary(pcb_path, include_pads=True)
    nets = kf.pcb_nets(root)
    pads, segments, vias, zones = [], [], [], []
    copper_layers = [l["name"] for l in summary["layers"]
                     if l["name"].endswith(".Cu")] or ["F.Cu", "B.Cu"]
    for fp in summary["footprints"]:
        for pad in fp["pads"]:
            if not pad["number"]:
                continue
            layers = _pad_layers(pad, fp["layer"], copper_layers)
            pads.append({
                "id": f"{fp['reference']}.{pad['number']}",
                "reference": fp["reference"], "number": pad["number"],
                "net": pad["net"], "x": pad["abs_x"], "y": pad["abs_y"],
                "w": pad["w"], "h": pad["h"], "angle": fp["angle"],
                "layers": layers, "type": pad["type"],
            })
    for seg in children(root, "segment"):
        s, e = child(seg, "start"), child(seg, "end")
        if not s or not e:
            continue
        layer = child(seg, "layer")
        net_node = child(seg, "net")
        segments.append({
            "x1": num(s[1]), "y1": num(s[2]), "x2": num(e[1]), "y2": num(e[2]),
            "width": num(child(seg, "width")[1], 0.25) if child(seg, "width") else 0.25,
            "layer": str(layer[1]) if layer else "F.Cu",
            "net": nets.get(int(num(net_node[1])), "") if net_node else "",
        })
    for via in children(root, "via"):
        at = child(via, "at")
        net_node = child(via, "net")
        if not at:
            continue
        vias.append({
            "x": num(at[1]), "y": num(at[2]),
            "size": num(child(via, "size")[1], 0.8) if child(via, "size") else 0.8,
            "net": nets.get(int(num(net_node[1])), "") if net_node else "",
        })
    for zone in children(root, "zone"):
        nn, layer, polygon = child(zone, "net_name"), child(zone, "layer"), child(zone, "polygon")
        if not nn or not polygon:
            continue
        pts_node = child(polygon, "pts")
        pts = [(num(xy[1]), num(xy[2])) for xy in children(pts_node, "xy")] if pts_node else []
        zones.append({"net": str(nn[1]),
                      "layer": str(layer[1]) if layer else "F.Cu", "pts": pts})
    return {"summary": summary, "pads": pads, "segments": segments,
            "vias": vias, "zones": zones}


def _pad_layers(pad: dict, fp_layer: str,
                copper_layers: list[str] | None = None) -> list[str]:
    if pad["type"] == "thru_hole":
        return copper_layers or ["F.Cu", "B.Cu"]
    return [fp_layer]


# ------------------------------------------------------------- primitives

def _pt_seg_dist(px, py, x1, y1, x2, y2) -> float:
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _seg_seg_dist(a, b) -> float:
    if _segs_intersect(a, b):
        return 0.0
    return min(
        _pt_seg_dist(a["x1"], a["y1"], b["x1"], b["y1"], b["x2"], b["y2"]),
        _pt_seg_dist(a["x2"], a["y2"], b["x1"], b["y1"], b["x2"], b["y2"]),
        _pt_seg_dist(b["x1"], b["y1"], a["x1"], a["y1"], a["x2"], a["y2"]),
        _pt_seg_dist(b["x2"], b["y2"], a["x1"], a["y1"], a["x2"], a["y2"]),
    )


def _segs_intersect(a, b) -> bool:
    def orient(px, py, qx, qy, rx, ry):
        v = (qy - py) * (rx - qx) - (qx - px) * (ry - qy)
        return 0 if abs(v) < 1e-9 else (1 if v > 0 else 2)
    o1 = orient(a["x1"], a["y1"], a["x2"], a["y2"], b["x1"], b["y1"])
    o2 = orient(a["x1"], a["y1"], a["x2"], a["y2"], b["x2"], b["y2"])
    o3 = orient(b["x1"], b["y1"], b["x2"], b["y2"], a["x1"], a["y1"])
    o4 = orient(b["x1"], b["y1"], b["x2"], b["y2"], a["x2"], a["y2"])
    return o1 != o2 and o3 != o4


def _pad_half(pad) -> tuple[float, float]:
    w, h = pad["w"] / 2, pad["h"] / 2
    if pad.get("angle") in (90, 270):
        w, h = h, w
    return w, h


def _pt_pad_dist(px, py, pad) -> float:
    hw, hh = _pad_half(pad)
    dx = max(abs(px - pad["x"]) - hw, 0.0)
    dy = max(abs(py - pad["y"]) - hh, 0.0)
    return math.hypot(dx, dy)


def _seg_pad_dist(seg, pad) -> float:
    # sample the segment; exact enough at 0.1mm steps for DRC-lite
    length = math.hypot(seg["x2"] - seg["x1"], seg["y2"] - seg["y1"])
    steps = max(2, int(length / 0.1) + 1)
    return min(_pt_pad_dist(seg["x1"] + (seg["x2"] - seg["x1"]) * i / steps,
                            seg["y1"] + (seg["y2"] - seg["y1"]) * i / steps, pad)
               for i in range(steps + 1))


def _pad_pad_dist(a, b) -> float:
    ahw, ahh = _pad_half(a)
    bhw, bhh = _pad_half(b)
    dx = max(abs(a["x"] - b["x"]) - ahw - bhw, 0.0)
    dy = max(abs(a["y"] - b["y"]) - ahh - bhh, 0.0)
    return math.hypot(dx, dy)


def _point_in_polygon(px, py, pts) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            x_at = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_at:
                inside = not inside
    return inside


class _UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, i, j):
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.parent[rj] = ri


# ------------------------------------------------------------ connectivity

def connectivity(pcb_path: Path) -> dict:
    """True airwires: union pads/segments/vias/zones per net by geometry."""
    model = board_model(pcb_path)
    by_net: dict[str, dict] = {}
    for kind in ("pads", "segments", "vias", "zones"):
        for item in model[kind]:
            if item["net"]:
                by_net.setdefault(item["net"], {"pads": [], "segments": [],
                                                "vias": [], "zones": []})[kind].append(item)
    nets_out, total_airwires = [], 0
    for net in sorted(by_net):
        items = by_net[net]
        pads, segs, vias, zones = (items["pads"], items["segments"],
                                   items["vias"], items["zones"])
        elements = ([("pad", p) for p in pads] + [("seg", s) for s in segs]
                    + [("via", v) for v in vias] + [("zone", z) for z in zones])
        uf = _UnionFind(len(elements))
        for i, (kind_a, a) in enumerate(elements):
            for j in range(i + 1, len(elements)):
                kind_b, b = elements[j]
                if _touch(kind_a, a, kind_b, b):
                    uf.union(i, j)
        groups: dict[int, list[str]] = {}
        for i, pad in enumerate(pads):
            groups.setdefault(uf.find(i), []).append(pad["id"])
        islands = sorted(groups.values(), key=len, reverse=True)
        airwires = max(0, len(islands) - 1) if pads else 0
        total_airwires += airwires
        length = sum(math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) for s in segs)
        nets_out.append({
            "net": net, "pads": len(pads), "segments": len(segs),
            "vias": len(vias), "zones": len(zones),
            "islands": len(islands), "airwires": airwires,
            "routed": airwires == 0 and len(pads) > 1,
            "track_length_mm": round(length, 2),
            "unconnected_groups": islands[1:] if airwires else [],
        })
    return {
        "nets": nets_out,
        "total_airwires": total_airwires,
        "unrouted_nets": [n["net"] for n in nets_out if n["airwires"] > 0],
        "fully_routed": total_airwires == 0,
        "model": "pads/segments/vias/zones unioned by geometric touch per net; "
                 "zone polygon counts as connecting pads inside it (fill assumed)",
    }


def _touch(kind_a, a, kind_b, b) -> bool:
    kinds = tuple(sorted((kind_a, kind_b)))
    if kinds == ("pad", "pad"):
        return bool(set(a["layers"]) & set(b["layers"])) and _pad_pad_dist(a, b) <= EPS
    if kinds == ("pad", "seg"):
        pad, seg = (a, b) if kind_a == "pad" else (b, a)
        return seg["layer"] in pad["layers"] and \
            _seg_pad_dist(seg, pad) <= seg["width"] / 2 + EPS
    if kinds == ("seg", "seg"):
        return a["layer"] == b["layer"] and \
            _seg_seg_dist(a, b) <= (a["width"] + b["width"]) / 2 + EPS
    if kinds == ("pad", "via"):
        pad, via = (a, b) if kind_a == "pad" else (b, a)
        return _pt_pad_dist(via["x"], via["y"], pad) <= via["size"] / 2 + EPS
    if kinds == ("seg", "via"):
        seg, via = (a, b) if kind_a == "seg" else (b, a)
        return _pt_seg_dist(via["x"], via["y"], seg["x1"], seg["y1"],
                            seg["x2"], seg["y2"]) <= (seg["width"] + via["size"]) / 2 + EPS
    if kinds == ("via", "via"):
        return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) <= \
            (a["size"] + b["size"]) / 2 + EPS
    if "zone" in kinds:
        zone = a if kind_a == "zone" else b
        other_kind, other = (kind_b, b) if kind_a == "zone" else (kind_a, a)
        if other_kind == "zone":
            return True  # same-net zones: assume stitched by pads/vias
        if other_kind == "pad":
            return zone["layer"] in other["layers"] and \
                _point_in_polygon(other["x"], other["y"], zone["pts"])
        if other_kind == "via":
            return _point_in_polygon(other["x"], other["y"], zone["pts"])
        if other_kind == "seg":
            return other["layer"] == zone["layer"] and (
                _point_in_polygon(other["x1"], other["y1"], zone["pts"])
                or _point_in_polygon(other["x2"], other["y2"], zone["pts"]))
    return False


# --------------------------------------------------------------- clearance

def clearance_check(pcb_path: Path, clearance_mm: float = 0.2,
                    max_report: int = 100) -> dict:
    """DRC-lite: different-net copper closer than clearance on same layer."""
    model = board_model(pcb_path)
    shapes = []
    for pad in model["pads"]:
        if pad["net"]:
            shapes.append(("pad", pad, pad["layers"]))
    for seg in model["segments"]:
        if seg["net"]:
            shapes.append(("seg", seg, [seg["layer"]]))
    for via in model["vias"]:
        if via["net"]:
            shapes.append(("via", via, ["F.Cu", "B.Cu"]))
    violations = []
    # spatial grid on shape centers, cell = clearance + max reach
    cell = max(2.0, clearance_mm + 2.0)
    grid: dict[tuple[int, int], list[int]] = {}
    centers = [_shape_center(kind, s) for kind, s, _ in shapes]
    for idx, (cx, cy) in enumerate(centers):
        grid.setdefault((int(cx // cell), int(cy // cell)), []).append(idx)
    seen = set()
    for idx, (kind_a, a, layers_a) in enumerate(shapes):
        cx, cy = centers[idx]
        reach = _shape_reach(kind_a, a) + clearance_mm + 2.0
        span = int(reach // cell) + 1
        for gx in range(int(cx // cell) - span, int(cx // cell) + span + 1):
            for gy in range(int(cy // cell) - span, int(cy // cell) + span + 1):
                for jdx in grid.get((gx, gy), []):
                    if jdx <= idx or (idx, jdx) in seen:
                        continue
                    seen.add((idx, jdx))
                    kind_b, b, layers_b = shapes[jdx]
                    if a["net"] == b["net"]:
                        continue
                    common = set(layers_a) & set(layers_b)
                    if not common:
                        continue
                    gap = _shape_gap(kind_a, a, kind_b, b)
                    if gap < clearance_mm - 1e-9:
                        violations.append({
                            "a": _shape_label(kind_a, a), "b": _shape_label(kind_b, b),
                            "nets": [a["net"], b["net"]],
                            "layer": sorted(common)[0],
                            "gap_mm": round(max(gap, 0.0), 3),
                            "required_mm": clearance_mm,
                        })
    violations.sort(key=lambda v: v["gap_mm"])
    return {
        "clearance_mm": clearance_mm,
        "violations": violations[:max_report],
        "violation_count": len(violations),
        "passed": not violations,
        "model": "DRC-lite approximation (rect pads, capsule tracks, circle vias; "
                 "zones not checked) — run KiCad DRC for the authoritative result",
    }


def _shape_center(kind, s):
    if kind == "seg":
        return (s["x1"] + s["x2"]) / 2, (s["y1"] + s["y2"]) / 2
    return s["x"], s["y"]


def _shape_reach(kind, s) -> float:
    if kind == "seg":
        return math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) / 2 + s["width"] / 2
    if kind == "via":
        return s["size"] / 2
    hw, hh = _pad_half(s)
    return math.hypot(hw, hh)


def _shape_label(kind, s) -> str:
    if kind == "pad":
        return f"pad {s['id']}"
    if kind == "via":
        return f"via ({s['x']:.1f},{s['y']:.1f})"
    return f"track {s['layer']} ({s['x1']:.1f},{s['y1']:.1f})-({s['x2']:.1f},{s['y2']:.1f})"


def _shape_gap(kind_a, a, kind_b, b) -> float:
    kinds = tuple(sorted((kind_a, kind_b)))
    if kinds == ("pad", "pad"):
        return _pad_pad_dist(a, b)
    if kinds == ("pad", "seg"):
        pad, seg = (a, b) if kind_a == "pad" else (b, a)
        return _seg_pad_dist(seg, pad) - seg["width"] / 2
    if kinds == ("seg", "seg"):
        return _seg_seg_dist(a, b) - (a["width"] + b["width"]) / 2
    if kinds == ("pad", "via"):
        pad, via = (a, b) if kind_a == "pad" else (b, a)
        return _pt_pad_dist(via["x"], via["y"], pad) - via["size"] / 2
    if kinds == ("seg", "via"):
        seg, via = (a, b) if kind_a == "seg" else (b, a)
        return _pt_seg_dist(via["x"], via["y"], seg["x1"], seg["y1"],
                            seg["x2"], seg["y2"]) - (seg["width"] + via["size"]) / 2
    if kinds == ("via", "via"):
        return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) - (a["size"] + b["size"]) / 2
    return 999.0


# ------------------------------------------------------------ auto-placement

def _wirelength_estimate(model: dict, positions: dict[str, tuple[float, float]]) -> float:
    """Sum over nets of MST length between pad positions (placement metric)."""
    by_net: dict[str, list[tuple[float, float]]] = {}
    fp_pos = {f["reference"]: (f["x"], f["y"]) for f in model["summary"]["footprints"]}
    for pad in model["pads"]:
        if not pad["net"]:
            continue
        ref = pad["reference"]
        if ref in positions:
            ox, oy = fp_pos[ref]
            nx, ny = positions[ref]
            by_net.setdefault(pad["net"], []).append(
                (pad["x"] + nx - ox, pad["y"] + ny - oy))
        else:
            by_net.setdefault(pad["net"], []).append((pad["x"], pad["y"]))
    total = 0.0
    for pts in by_net.values():
        if len(pts) < 2:
            continue
        in_tree = [pts[0]]
        rest = pts[1:]
        while rest:
            best = min(((math.hypot(px - qx, py - qy), i)
                        for i, (px, py) in enumerate(rest) for qx, qy in in_tree))
            total += best[0]
            in_tree.append(rest.pop(best[1]))
    return round(total, 1)


def auto_place(pcb_path: Path, *, fix_references: list[str] | None = None,
               iterations: int = 300, margin_mm: float = 6.0) -> dict:
    """Force-directed placement: net springs + footprint repulsion,
    deterministic. Returns proposed positions (caller applies them)."""
    model = board_model(pcb_path)
    summary = model["summary"]
    outline = summary["board_outline"]
    if not outline.get("present"):
        raise ValueError("auto_place needs a board outline (Edge.Cuts)")
    fixed = set(fix_references or [])
    fps = [f for f in summary["footprints"]
           if "MountingHole" not in f["lib_id"]]
    pos = {f["reference"]: [f["x"], f["y"]] for f in fps}
    # footprint radius from pad extents
    radius = {}
    for f in fps:
        pads = [p for p in model["pads"] if p["reference"] == f["reference"]]
        radius[f["reference"]] = max(
            [2.0] + [math.hypot(p["x"] - f["x"], p["y"] - f["y"]) + 1.0 for p in pads])
    # net -> references (spring between every pair on a net, weighted 1/(n-1))
    net_refs: dict[str, set[str]] = {}
    for pad in model["pads"]:
        if pad["net"] and pad["reference"] in pos:
            net_refs.setdefault(pad["net"], set()).add(pad["reference"])
    springs = []
    for refs in net_refs.values():
        refs = sorted(refs)
        if len(refs) < 2:
            continue
        weight = 1.0 / (len(refs) - 1)
        for i, a in enumerate(refs):
            for b in refs[i + 1:]:
                springs.append((a, b, weight))
    before = _wirelength_estimate(model, {k: tuple(v) for k, v in pos.items()})
    movable = [r for r in pos if r not in fixed]
    for step in range(iterations):
        cooling = 1.0 - step / max(iterations, 1)
        force = {r: [0.0, 0.0] for r in pos}
        for a, b, weight in springs:
            dx, dy = pos[b][0] - pos[a][0], pos[b][1] - pos[a][1]
            dist = max(math.hypot(dx, dy), 0.1)
            ideal = radius[a] + radius[b] + 2.0
            f = weight * (dist - ideal) / dist * 0.08
            force[a][0] += dx * f
            force[a][1] += dy * f
            force[b][0] -= dx * f
            force[b][1] -= dy * f
        refs = list(pos)
        for i, a in enumerate(refs):
            for b in refs[i + 1:]:
                dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
                dist = max(math.hypot(dx, dy), 0.1)
                min_dist = radius[a] + radius[b] + 1.0
                if dist < min_dist:
                    f = (min_dist - dist) / dist * 0.5
                    force[a][0] += dx * f
                    force[a][1] += dy * f
                    force[b][0] -= dx * f
                    force[b][1] -= dy * f
        for ref in movable:
            pos[ref][0] += force[ref][0] * (0.3 + cooling)
            pos[ref][1] += force[ref][1] * (0.3 + cooling)
            pos[ref][0] = min(max(pos[ref][0], outline["min_x"] + margin_mm),
                              outline["max_x"] - margin_mm)
            pos[ref][1] = min(max(pos[ref][1], outline["min_y"] + margin_mm),
                              outline["max_y"] - margin_mm)
    proposed = {r: (round(x * 2) / 2, round(y * 2) / 2) for r, (x, y) in pos.items()}
    after = _wirelength_estimate(model, proposed)
    return {
        "positions": {r: list(p) for r, p in proposed.items() if r in movable},
        "fixed": sorted(fixed),
        "wirelength_before_mm": before, "wirelength_after_mm": after,
        "improvement_pct": round(100 * (before - after) / before, 1) if before else 0,
        "note": "force-directed estimate (MST wirelength); review placement "
                "for connectors/thermal/mechanical constraints before routing",
    }


# ---------------------------------------------------------------- SVG render

def render_svg(pcb_path: Path, *, width_px: int = 1100) -> str:
    model = board_model(pcb_path)
    o = model["summary"]["board_outline"]
    if not o.get("present"):
        xs = [p["x"] for p in model["pads"]] or [0, 100]
        ys = [p["y"] for p in model["pads"]] or [0, 80]
        o = {"min_x": min(xs) - 5, "min_y": min(ys) - 5,
             "max_x": max(xs) + 5, "max_y": max(ys) + 5}
        o["width_mm"], o["height_mm"] = o["max_x"] - o["min_x"], o["max_y"] - o["min_y"]
    scale = (width_px - 80) / max(o["width_mm"], 1)
    height_px = int(o["height_mm"] * scale) + 110

    def X(x): return 40 + (x - o["min_x"]) * scale
    def Y(y): return 55 + (y - o["min_y"]) * scale

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" '
             f'height="{height_px}" font-family="sans-serif">',
             f'<rect width="{width_px}" height="{height_px}" fill="#122620"/>',
             f'<text x="40" y="30" fill="#fff" font-size="18" font-weight="bold">'
             f'{pcb_path.stem} — {o["width_mm"]:.0f} x {o["height_mm"]:.0f} mm</text>']
    for zone in model["zones"]:
        if zone["pts"]:
            pts = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in zone["pts"])
            parts.append(f'<polygon points="{pts}" fill="#1e5a3c" opacity="0.45"/>')
    for layer, color in (("B.Cu", "#4682ff"), ("F.Cu", "#ff5a46")):
        for seg in model["segments"]:
            if seg["layer"] == layer:
                parts.append(
                    f'<line x1="{X(seg["x1"]):.1f}" y1="{Y(seg["y1"]):.1f}" '
                    f'x2="{X(seg["x2"]):.1f}" y2="{Y(seg["y2"]):.1f}" '
                    f'stroke="{color}" stroke-width="{max(1.5, seg["width"] * scale):.1f}" '
                    f'stroke-linecap="round"/>')
    for via in model["vias"]:
        parts.append(f'<circle cx="{X(via["x"]):.1f}" cy="{Y(via["y"]):.1f}" '
                     f'r="{max(2.5, via["size"] * scale / 2):.1f}" fill="#ffd250"/>')
    for pad in model["pads"]:
        hw, hh = _pad_half(pad)
        parts.append(f'<rect x="{X(pad["x"] - hw):.1f}" y="{Y(pad["y"] - hh):.1f}" '
                     f'width="{2 * hw * scale:.1f}" height="{2 * hh * scale:.1f}" '
                     f'fill="#dcdcdc"/>')
    for fp in model["summary"]["footprints"]:
        parts.append(f'<text x="{X(fp["x"]):.1f}" y="{Y(fp["y"]) - 8:.1f}" '
                     f'fill="#fff" font-size="12" text-anchor="middle">'
                     f'{fp["reference"]}</text>')
    parts.append(f'<rect x="{X(o["min_x"]):.1f}" y="{Y(o["min_y"]):.1f}" '
                 f'width="{o["width_mm"] * scale:.1f}" height="{o["height_mm"] * scale:.1f}" '
                 f'fill="none" stroke="#fff" stroke-width="2.5"/>')
    parts.append(f'<text x="40" y="{height_px - 18}" fill="#c8dcd2" font-size="13">'
                 f'red = F.Cu · blue = B.Cu · yellow = via · green = zone/pour</text>')
    parts.append("</svg>")
    return "\n".join(parts)
