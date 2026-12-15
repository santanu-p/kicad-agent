"""Specctra DSN export / SES import — the Freerouting interchange format.

DSN (design): what KiCad's File > Export > Specctra DSN produces, written
headless from our .kicad_pcb model. Coordinates in micrometres, y negated
(Specctra y points up, KiCad y points down), (resolution um 10).

SES (session): Freerouting's routing result. Values are counted in
resolution steps (with um/10, a value of 1114100 is 111410 um), y negated
back on import. Wires may be path / polyline_path / polygon_path / qarc;
via drill size is read from KiCad-style padstack names
(Via[0-1]_800:400_um = 800um diameter, 400um drill).

Reference: format as KiCad and Freerouting read/write it
(https://fileformats.org/3d/cad/dsn/ and .../ses/).
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from . import kicad_files as kf
from .sexpr import child, children, num

UM = 1000.0  # micrometres per mm


def _um(mm: float) -> str:
    v = mm * UM
    return str(int(round(v))) if abs(v - round(v)) < 1e-6 else f"{v:.1f}"


def _q(name: str) -> str:
    """Quote a Specctra name when it contains anything non-trivial."""
    if re.fullmatch(r"[A-Za-z0-9_.]+", name or ""):
        return name
    return '"' + str(name).replace('"', "") + '"'


def _pin_ref(ref: str, pad: str) -> str:
    return f"{_q(ref)}-{_q(pad)}"


def copper_layers_in_use(root: list, summary: dict) -> list[str]:
    """F.Cu/B.Cu always; inner layers only when something uses them."""
    used = {"F.Cu", "B.Cu"}
    for fp in summary["footprints"]:
        used.add(fp["layer"])
    for seg in children(root, "segment"):
        layer = child(seg, "layer")
        if layer and len(layer) > 1:
            used.add(str(layer[1]))
    for zone in children(root, "zone"):
        layer = child(zone, "layer")
        if layer and len(layer) > 1:
            used.add(str(layer[1]))
    ordered = [l["name"] for l in summary["layers"]
               if l["name"].endswith(".Cu") and l["name"] in used]
    return ordered or ["F.Cu", "B.Cu"]


def export_dsn(pcb_path: Path, *, track_width_mm: float = 0.25,
               clearance_mm: float = 0.2, via_diameter_mm: float = 0.8,
               via_drill_mm: float = 0.4, ignore_nets: list[str] | None = None,
               include_existing_wiring: bool = True,
               layers: list[str] | None = None) -> tuple[str, dict]:
    """Return (dsn_text, report). One library image per footprint instance
    so pad geometry is exact even for generated/generic footprints."""
    root = kf.read_sexpr(pcb_path)
    summary = kf.pcb_summary(pcb_path, include_pads=True)
    ignore = set(ignore_nets or [])
    copper = layers or copper_layers_in_use(root, summary)
    warnings: list[str] = []

    outline = summary["board_outline"]
    if outline.get("present"):
        ox, oy = outline["min_x"], outline["min_y"]
        ox2, oy2 = outline["max_x"], outline["max_y"]
    else:
        xs = [f["x"] for f in summary["footprints"]] or [100]
        ys = [f["y"] for f in summary["footprints"]] or [100]
        ox, oy, ox2, oy2 = min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5
        warnings.append("no Edge.Cuts outline — DSN boundary is footprint bbox + 5mm")

    via_name = (f"Via[0-{len(copper) - 1}]_"
                f"{int(round(via_diameter_mm * UM))}:{int(round(via_drill_mm * UM))}_um")

    # ---- padstacks + images
    padstacks: dict[str, str] = {}
    images: list[str] = []
    placements: list[str] = []
    net_pins: dict[str, list[str]] = {}

    def padstack_for(pad: dict, fp_layer: str) -> str:
        w, h = pad["w"], pad["h"]
        if pad.get("angle") in (90, 270):
            w, h = h, w
        if pad["type"] == "thru_hole":
            shape_layers = copper
            dia = max(w, h)
            name = f"RoundPad_{int(round(dia * UM))}_um"
            shapes = " ".join(f"(shape (circle {l} {_um(dia)}))" for l in shape_layers)
        else:
            layer = fp_layer if fp_layer in copper else "F.Cu"
            name = (f"RectPad_{int(round(w * UM))}x{int(round(h * UM))}_"
                    f"{layer.replace('.', '_')}")
            shapes = (f"(shape (rect {layer} {_um(-w / 2)} {_um(-h / 2)} "
                      f"{_um(w / 2)} {_um(h / 2)}))")
        if name not in padstacks:
            padstacks[name] = f'    (padstack {_q(name)} {shapes} (attach off))'
        return name

    for fp in summary["footprints"]:
        ref = fp["reference"]
        image_name = f"{fp['lib_id']}#{ref}" if fp["lib_id"] else f"Agent#{ref}"
        pin_lines = []
        pad_xs, pad_ys = [], []
        for i, pad in enumerate(fp["pads"]):
            pad_name = pad["number"] or f"NP{i + 1}"
            stack = padstack_for(pad, fp["layer"])
            pin_lines.append(f"      (pin {_q(stack)} {_q(pad_name)} "
                             f"{_um(pad['x'])} {_um(-pad['y'])})")
            pad_xs.append(pad["x"])
            pad_ys.append(pad["y"])
            if pad["net"] and pad["net"] not in ignore:
                net_pins.setdefault(pad["net"], []).append(_pin_ref(ref, pad_name))
        if pad_xs:
            hw = max(abs(min(pad_xs)), abs(max(pad_xs))) + 0.5
            hh = max(abs(min(pad_ys)), abs(max(pad_ys))) + 0.5
        else:
            hw = hh = 1.0
        images.append(
            f"    (image {_q(image_name)}\n"
            f"      (outline (path signal 100 {_um(-hw)} {_um(-hh)} {_um(hw)} {_um(-hh)} "
            f"{_um(hw)} {_um(hh)} {_um(-hw)} {_um(hh)} {_um(-hw)} {_um(-hh)}))\n"
            + "\n".join(pin_lines) + "\n    )")
        side = "back" if fp["layer"] == "B.Cu" else "front"
        rotation = fp["angle"] - 180 if side == "back" else fp["angle"]
        placements.append(
            f"    (component {_q(image_name)}\n"
            f"      (place {_q(ref)} {_um(fp['x'])} {_um(-fp['y'])} {side} "
            f"{rotation:g} (PN {_q(fp['value'] or ref)}))\n    )")

    # via padstack
    via_shapes = " ".join(f"(shape (circle {l} {_um(via_diameter_mm)}))" for l in copper)
    padstacks[via_name] = f"    (padstack {_q(via_name)} {via_shapes} (attach off))"

    # ---- zones as planes
    planes = []
    for zone in children(root, "zone"):
        net_name_node = child(zone, "net_name")
        layer_node = child(zone, "layer")
        polygon = child(zone, "polygon")
        if not net_name_node or not layer_node or not polygon:
            continue
        net_name = str(net_name_node[1])
        layer = str(layer_node[1])
        if layer not in copper:
            continue
        pts = child(polygon, "pts")
        coords = []
        if pts:
            for xy in children(pts, "xy"):
                coords.append(f"{_um(num(xy[1]))} {_um(-num(xy[2]))}")
        if coords:
            planes.append(f"    (plane {_q(net_name)} (polygon {layer} 0 "
                          + " ".join(coords) + "))")

    # ---- existing wiring (protected)
    wiring: list[str] = []
    if include_existing_wiring:
        nets = kf.pcb_nets(root)
        for seg in children(root, "segment"):
            s, e = child(seg, "start"), child(seg, "end")
            w, layer, net_node = child(seg, "width"), child(seg, "layer"), child(seg, "net")
            net_name = nets.get(int(num(net_node[1])), "") if net_node else ""
            if not s or not e or not net_name or net_name in ignore:
                continue
            wiring.append(
                f"    (wire (path {layer[1]} {_um(num(w[1], track_width_mm))} "
                f"{_um(num(s[1]))} {_um(-num(s[2]))} {_um(num(e[1]))} {_um(-num(e[2]))}) "
                f"(net {_q(net_name)}) (type protect))")
        for via in children(root, "via"):
            at, net_node = child(via, "at"), child(via, "net")
            net_name = nets.get(int(num(net_node[1])), "") if net_node else ""
            if not at or not net_name or net_name in ignore:
                continue
            wiring.append(f"    (via {_q(via_name)} {_um(num(at[1]))} {_um(-num(at[2]))} "
                          f"(net {_q(net_name)}) (type protect))")

    # ---- net classes (from sibling .kicad_pro) -> per-class DSN rules
    from . import netclasses as _nc
    classes = _nc.classes_for_pcb(pcb_path)
    class_of_net = {net: _nc.resolve(net, classes) for net in net_pins}
    nets_by_class: dict[str, list[str]] = {}
    for net, cls in class_of_net.items():
        nets_by_class.setdefault(cls["name"], []).append(net)
    class_lines = []
    for cls in classes:
        members = sorted(nets_by_class.get(cls["name"], []))
        if not members:
            continue
        cls_via = (f"Via[0-{len(copper) - 1}]_"
                   f"{int(round(cls['via_diameter_mm'] * UM))}:"
                   f"{int(round(cls['via_drill_mm'] * UM))}_um")
        if cls_via not in padstacks:
            shapes = " ".join(
                f"(shape (circle {l} {_um(cls['via_diameter_mm'])}))" for l in copper)
            padstacks[cls_via] = f"    (padstack {_q(cls_via)} {shapes} (attach off))"
        class_lines.append(
            f"    (class {_q(cls['name'])} " + " ".join(_q(n) for n in members) + "\n"
            f"      (circuit (use_via {_q(cls_via)}))\n"
            f"      (rule (width {_um(cls['track_width_mm'])}) "
            f"(clearance {_um(cls['clearance_mm'])}))\n    )")
    if not class_lines:
        class_nets = " ".join(_q(n) for n in sorted(net_pins))
        class_lines = [
            f"    (class kicad_default {class_nets}\n"
            f"      (circuit (use_via {_q(via_name)}))\n"
            f"      (rule (width {_um(track_width_mm)}) (clearance {_um(clearance_mm)}))\n    )"]
    plane_layers = {str(child(z, "layer")[1]) for z in children(root, "zone")
                    if child(z, "layer") and str(child(z, "layer")[1]).startswith("In")}
    layer_lines = "\n".join(
        f"    (layer {name} (type {'power' if name in plane_layers else 'signal'}) "
        f"(property (index {i})))"
        for i, name in enumerate(copper))
    net_lines = "\n".join(
        f"    (net {_q(name)} (pins {' '.join(pins)}))"
        for name, pins in sorted(net_pins.items()))
    class_nets = " ".join(_q(n) for n in sorted(net_pins))

    dsn = f"""(pcb {_q(pcb_path.name)}
  (parser
    (string_quote ")
    (space_in_quoted_tokens on)
    (host_cad "kicad-agent-mcp")
    (host_version "0.5.0")
  )
  (resolution um 10)
  (unit um)
  (structure
{layer_lines}
    (boundary (path pcb 0 {_um(ox)} {_um(-oy)} {_um(ox2)} {_um(-oy)} {_um(ox2)} {_um(-oy2)} {_um(ox)} {_um(-oy2)} {_um(ox)} {_um(-oy)}))
{chr(10).join(planes)}
    (via {_q(via_name)})
    (rule (width {_um(track_width_mm)}) (clearance {_um(clearance_mm)}) (clearance {_um(clearance_mm)} (type default_smd)) (clearance 50 (type smd_smd)))
  )
  (placement
{chr(10).join(placements)}
  )
  (library
{chr(10).join(images)}
{chr(10).join(padstacks.values())}
  )
  (network
{net_lines}
{chr(10).join(class_lines)}
  )
  (wiring
{chr(10).join(wiring)}
  )
)
"""
    report = {
        "layers": copper, "footprints": len(summary["footprints"]),
        "nets": len(net_pins), "ignored_nets": sorted(ignore),
        "existing_wires_protected": len(wiring), "planes": len(planes),
        "via_padstack": via_name, "warnings": warnings,
        "net_classes": {name: sorted(nets) for name, nets in nets_by_class.items()},
    }
    return dsn, report


# ---------------------------------------------------------------- SES import

_UNIT_TO_MM = {"um": 0.001, "mm": 1.0, "cm": 10.0, "inch": 25.4, "mil": 0.0254}


def _resolution_scale(routes: list) -> float:
    """mm per SES unit value, from (resolution unit n) inside routes."""
    res = child(routes, "resolution")
    if res and len(res) >= 3:
        unit, n = str(res[1]), num(res[2], 1) or 1
        return _UNIT_TO_MM.get(unit, 0.001) / n
    return 0.001 / 10  # KiCad/Freerouting default um/10


def parse_ses(text: str) -> dict:
    """Parse a Specctra session into tracks/vias in mm (KiCad coords)."""
    from . import sexpr
    root = sexpr.parse(text)
    if not root or str(root[0]) != "session":
        raise ValueError("not a Specctra session file (expected (session ...))")
    routes = child(root, "routes")
    if routes is None:
        raise ValueError("session has no (routes ...) — nothing was routed?")
    scale = _resolution_scale(routes)

    def mm(v) -> float:
        return round(num(v) * scale, 4)

    # via padstacks: diameter from circle shape, drill from KiCad name
    padstacks: dict[str, dict] = {}
    library_out = child(routes, "library_out")
    if library_out:
        for stack in children(library_out, "padstack"):
            if len(stack) < 2:
                continue
            name = str(stack[1])
            diameter = None
            for shape in children(stack, "shape"):
                for circ in children(shape, "circle"):
                    if len(circ) >= 3:
                        diameter = mm(circ[2])
                        break
            drill = None
            m = re.search(r"_(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)_um", name)
            if m:
                diameter = diameter or float(m.group(1)) / UM
                drill = float(m.group(2)) / UM
            padstacks[name] = {"diameter_mm": diameter or 0.8,
                               "drill_mm": drill or 0.4}

    tracks: list[dict] = []
    vias: list[dict] = []
    network_out = child(routes, "network_out")
    if network_out:
        for net in network_out[1:]:
            if not isinstance(net, list) or str(net[0]).lower() != "net" or len(net) < 2:
                continue
            net_name = str(net[1])
            for item in net[2:]:
                if not isinstance(item, list):
                    continue
                kind = str(item[0])
                if kind == "wire":
                    tracks.extend(_ses_wire(item, net_name, mm))
                elif kind == "via" and len(item) >= 4:
                    stack = padstacks.get(str(item[1]),
                                          {"diameter_mm": 0.8, "drill_mm": 0.4})
                    vias.append({"net": net_name, "x": mm(item[2]), "y": -mm(item[3]),
                                 "size": stack["diameter_mm"],
                                 "drill": stack["drill_mm"],
                                 "padstack": str(item[1])})
    return {"tracks": tracks, "vias": vias, "padstacks": padstacks,
            "nets": sorted({t["net"] for t in tracks} | {v["net"] for v in vias})}


def _ses_wire(wire: list, net_name: str, mm) -> list[dict]:
    out = []
    for shape in wire[1:]:
        if not isinstance(shape, list):
            continue
        kind = str(shape[0])
        if kind in ("path", "polygon_path") and len(shape) >= 7:
            layer, width = str(shape[1]), mm(shape[2])
            pts = [(mm(shape[i]), -mm(shape[i + 1]))
                   for i in range(3, len(shape) - 1, 2)
                   if not isinstance(shape[i], list)]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                if (x1, y1) != (x2, y2):
                    out.append({"net": net_name, "layer": layer, "width": width,
                                "start": [x1, y1], "end": [x2, y2]})
        elif kind == "polyline_path" and len(shape) >= 11:
            # Lines (ax ay bx by)*; corners are line intersections. KiCad
            # reads it as a plain path through the line endpoints' joins;
            # we approximate corners as midpoints of consecutive line ends,
            # which is exact for the axis-aligned joins Freerouting emits
            # in compatibility-off mode only approximately — prefer path.
            layer, width = str(shape[1]), mm(shape[2])
            nums = [mm(v) for v in shape[3:] if not isinstance(v, list)]
            lines = [(nums[i], -nums[i + 1], nums[i + 2], -nums[i + 3])
                     for i in range(0, len(nums) - 3, 4)]
            pts = []
            if lines:
                pts.append((lines[0][0], lines[0][1]))
                for (ax, ay, bx, by), (cx, cy, dx, dy) in zip(lines, lines[1:]):
                    pts.append(_line_intersection(ax, ay, bx, by, cx, cy, dx, dy)
                               or (bx, by))
                pts.append((lines[-1][2], lines[-1][3]))
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                if (x1, y1) != (x2, y2):
                    out.append({"net": net_name, "layer": layer, "width": width,
                                "start": [round(x1, 4), round(y1, 4)],
                                "end": [round(x2, 4), round(y2, 4)]})
        elif kind == "qarc" and len(shape) >= 9:
            layer, width = str(shape[1]), mm(shape[2])
            x1, y1 = mm(shape[3]), -mm(shape[4])
            x2, y2 = mm(shape[5]), -mm(shape[6])
            cx, cy = mm(shape[7]), -mm(shape[8])
            pts = _arc_points(x1, y1, x2, y2, cx, cy)
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                out.append({"net": net_name, "layer": layer, "width": width,
                            "start": [ax, ay], "end": [bx, by]})
        # polygon (copper area) intentionally skipped: KiCad keeps its zones
    return out


def _line_intersection(ax, ay, bx, by, cx, cy, dx, dy):
    denom = (bx - ax) * (dy - cy) - (by - ay) * (dx - cx)
    if abs(denom) < 1e-12:
        return None
    t = ((cx - ax) * (dy - cy) - (cy - ay) * (dx - cx)) / denom
    return (ax + t * (bx - ax), ay + t * (by - ay))


def _arc_points(x1, y1, x2, y2, cx, cy, segments: int = 8):
    r = math.hypot(x1 - cx, y1 - cy)
    a1, a2 = math.atan2(y1 - cy, x1 - cx), math.atan2(y2 - cy, x2 - cx)
    while a2 - a1 > math.pi:
        a2 -= 2 * math.pi
    while a2 - a1 < -math.pi:
        a2 += 2 * math.pi
    return [(round(cx + r * math.cos(a1 + (a2 - a1) * i / segments), 4),
             round(cy + r * math.sin(a1 + (a2 - a1) * i / segments), 4))
            for i in range(segments + 1)]


def import_ses(pcb_path: Path, ses_text: str, *, replace_existing: bool = True,
               backup: bool = True, dry_run: bool = False) -> dict:
    """Merge SES routing into a .kicad_pcb (KiCad-import semantics:
    unlocked existing tracks/vias are removed when replace_existing)."""
    from . import templates as tpl
    from .sexpr import q
    parsed = parse_ses(ses_text)
    root = kf.read_sexpr(pcb_path)
    nets = kf.pcb_nets(root)
    net_ids = {name: nid for nid, name in nets.items() if name}

    def ensure_net(name: str) -> int:
        if name not in net_ids:
            new_id = (max(net_ids.values()) + 1) if net_ids else 1
            idx = max((i for i, c in enumerate(root)
                       if isinstance(c, list) and c and c[0] == "net"),
                      default=len(root) - 1)
            root.insert(idx + 1, ["net", new_id, q(name)])
            net_ids[name] = new_id
        return net_ids[name]

    removed = {"segments": 0, "vias": 0}
    if replace_existing:
        for kind, key in (("segment", "segments"), ("via", "vias")):
            for node_ in list(children(root, kind)):
                locked = child(node_, "locked")
                if locked is not None:
                    continue
                root.remove(node_)
                removed[key] += 1
    known_layers = {l["name"] for l in kf.pcb_summary(pcb_path)["layers"]}
    layer_warnings = set()
    for t in parsed["tracks"]:
        layer = t["layer"]
        if layer not in known_layers:
            layer_warnings.add(layer)
            layer = "F.Cu"
        root.append(tpl.segment(t["start"][0], t["start"][1],
                                t["end"][0], t["end"][1],
                                width=t["width"] or 0.25, layer=layer,
                                net=ensure_net(t["net"])))
    for v in parsed["vias"]:
        root.append(tpl.via(v["x"], v["y"], net=ensure_net(v["net"]),
                            size=v["size"], drill=v["drill"]))
    result = {
        "tracks_imported": len(parsed["tracks"]),
        "vias_imported": len(parsed["vias"]),
        "nets_routed": parsed["nets"],
        "removed_existing": removed,
        "unknown_layers_mapped_to_f_cu": sorted(layer_warnings),
    }
    if dry_run:
        return {"dry_run": True, "would_write": str(pcb_path), **result}
    return {**result, **kf.write_sexpr(pcb_path, root, backup=backup)}
