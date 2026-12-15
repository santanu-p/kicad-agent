"""Structured design spec (IR) -> KiCad schematic + PCB.

The agent writes JSON, never S-expressions:

{
  "name": "led_blink",
  "board": {"width_mm": 50, "height_mm": 40},
  "components": [
    {"reference": "U1", "lib_id": "MCU:ATtiny85", "value": "ATtiny85",
     "footprint": "Package_DIP:DIP-8", "pins": [{"number":"1","name":"PB5"}, ...],
     "fields": {"MPN": "ATTINY85-20PU"}},
    {"reference": "R1", "value": "330", "footprint": "Resistor_SMD:R_0603",
     "pins": [{"number":"1"},{"number":"2"}]}
  ],
  "nets": [
    {"name": "VCC", "connections": ["U1.8", "R1.1"]},
    {"name": "GND", "connections": ["U1.4"]}
  ]
}

Schematic: components on a grid, each pin gets a stub wire + net label
(label-based connectivity — valid KiCad, ERC-checkable, no spaghetti).
PCB: footprints placed in rows inside the outline, pads carry net
assignments, optional GND zone. Routing is left to the agent/human/
autorouter; unrouted nets are reported, never hidden.
"""
from __future__ import annotations

import math
from pathlib import Path

from . import kicad_files as kf
from . import templates as tpl
from .sexpr import child, children, q


def pads_from_footprint_file(path) -> list[dict]:
    """Real pad geometry from a .kicad_mod library footprint."""
    from .sexpr import num as _num
    root = kf.read_sexpr(kf.resolve_path(str(path)))
    pads = []
    for pad in children(root, "pad"):
        if len(pad) < 4:
            continue
        at, size = child(pad, "at"), child(pad, "size")
        drill = child(pad, "drill")
        pads.append({
            "number": str(pad[1]), "type": str(pad[2]), "shape": str(pad[3]),
            "x": _num(at[1]) if at else 0, "y": _num(at[2]) if at else 0,
            "w": _num(size[1], 0.9) if size else 0.9,
            "h": _num(size[2], 0.9) if size and len(size) > 2 else 0.9,
            "drill": _num(drill[1], 0.8) if drill and len(drill) > 1 else 0.8,
        })
    return pads


def _component_pads(comp: dict) -> tuple[list[dict] | None, str]:
    """(pads, source) — explicit spec pads, .kicad_mod file, or None=generic."""
    if comp.get("pads"):
        return comp["pads"], "spec"
    if comp.get("footprint_file"):
        try:
            return pads_from_footprint_file(comp["footprint_file"]), "footprint_file"
        except Exception:
            return None, "footprint_file_unreadable"
    return None, "generic"


def validate_spec(spec: dict) -> dict:
    errors, warnings = [], []
    if not isinstance(spec, dict):
        return {"valid": False, "errors": ["spec must be a JSON object"], "warnings": []}
    comps = spec.get("components") or []
    if not comps:
        errors.append("components: at least one component is required")
    refs = []
    pin_keys = set()
    for i, c in enumerate(comps):
        ref = c.get("reference")
        if not ref:
            errors.append(f"components[{i}]: reference is required")
            continue
        if ref in refs:
            errors.append(f"duplicate reference {ref}")
        refs.append(ref)
        pins = c.get("pins") or [{"number": "1"}, {"number": "2"}]
        for p in pins:
            pin_keys.add(f"{ref}.{p.get('number')}")
        if not c.get("footprint"):
            warnings.append(f"{ref}: no footprint — PCB placement will use a generic one")
        if not c.get("value"):
            warnings.append(f"{ref}: no value")
        pads, source = _component_pads(c)
        if source == "footprint_file_unreadable":
            errors.append(f"{ref}: footprint_file not readable: {c.get('footprint_file')}")
        elif pads:
            pad_numbers = {str(p.get("number")) for p in pads}
            pin_numbers = {str(p.get("number")) for p in pins}
            missing = pin_numbers - pad_numbers
            if missing:
                errors.append(f"{ref}: pins {sorted(missing)} have no pad in "
                              f"{source} geometry {sorted(pad_numbers)}")
    seen_conn: dict[str, str] = {}
    for net in spec.get("nets") or []:
        name = net.get("name")
        if not name:
            errors.append("every net needs a name")
            continue
        for conn in net.get("connections") or []:
            if conn not in pin_keys:
                errors.append(f"net {name}: connection {conn} is not a declared pin")
            if conn in seen_conn and seen_conn[conn] != name:
                errors.append(f"pin {conn} is on two nets: {seen_conn[conn]} and {name}")
            seen_conn[conn] = name
    net_names = {n.get("name") for n in spec.get("nets") or []}
    for cls in spec.get("net_classes") or []:
        if not cls.get("name"):
            errors.append("every net class needs a name")
        for net in cls.get("nets") or []:
            if net not in net_names:
                warnings.append(f"net class {cls.get('name')}: net {net} not in spec nets")
    unconnected = sorted(pin_keys - set(seen_conn))
    if unconnected:
        warnings.append(f"pins on no net (will get no-connect flags): {unconnected}")
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "component_count": len(comps), "net_count": len(spec.get("nets") or []),
            "unconnected_pins": unconnected}


def _pins_of(comp: dict) -> list[dict]:
    return comp.get("pins") or [{"number": "1", "name": "~"}, {"number": "2", "name": "~"}]


def generate(spec: dict, out_dir: Path, overwrite: bool = False) -> dict:
    check = validate_spec(spec)
    if not check["valid"]:
        return {"ok": False, "stage": "validate_spec", **check}
    name = "".join(c if c.isalnum() or c in "_.-" else "_"
                   for c in str(spec.get("name") or "design")).strip(".") or "design"
    out_dir.mkdir(parents=True, exist_ok=True)
    pro = out_dir / f"{name}.kicad_pro"
    sch_path = out_dir / f"{name}.kicad_sch"
    pcb_path = out_dir / f"{name}.kicad_pcb"
    for p in (pro, sch_path, pcb_path):
        if p.exists() and not overwrite:
            return {"ok": False, "stage": "exists",
                    "error": f"{p} exists — pass overwrite=true to replace (a .bak is kept)"}

    comps = spec["components"]
    nets = spec.get("nets") or []
    pin_net: dict[str, str] = {}
    for net in nets:
        for conn in net.get("connections") or []:
            pin_net[conn] = net["name"]

    from .analysis import _POWER_RE
    power_nets = [n["name"] for n in nets if _POWER_RE.match(n["name"])]
    sheet_uuid = tpl.new_uuid()

    # ---- hierarchy partition (spec.sheets: [{name, components:[refs]}])
    sheet_defs = spec.get("sheets") or []
    ref_sheet: dict[str, str] = {}
    for sheet_def in sheet_defs:
        for ref in sheet_def.get("components") or []:
            ref_sheet[ref] = sheet_def["name"]
    net_partitions: dict[str, set] = {}
    for net in nets:
        parts = {ref_sheet.get(c.rsplit(".", 1)[0], "") for c in net.get("connections") or []}
        net_partitions[net["name"]] = parts
    crossing = {n for n, parts in net_partitions.items()
                if len(parts) > 1 and n not in power_nets}

    def build_sheet(subset, uuid, sheet_name=""):
        sch = tpl.empty_schematic(uuid)
        lib_symbols = child(sch, "lib_symbols")
        cols = max(1, math.ceil(math.sqrt(len(subset)))) if subset else 1
        for i, comp in enumerate(subset):
            ref = comp["reference"]
            lib_id = comp.get("lib_id") or f"Agent:{ref.rstrip('0123456789') or 'U'}"
            pins = _pins_of(comp)
            if lib_id not in [str(s[1]) for s in children(lib_symbols, "symbol") if len(s) > 1]:
                lib_symbols.append(tpl.generic_lib_symbol(
                    lib_id, pins, comp.get("value", ""), comp.get("footprint", "")))
            x = 50.8 + (i % cols) * 76.2
            y = 50.8 + (i // cols) * 63.5
            sch.append(tpl.symbol_instance(
                lib_id, ref, comp.get("value", ""), comp.get("footprint", ""),
                x, y, pins=pins, project=name, sheet_path=f"/{uuid}",
                extra_fields=comp.get("fields") or {},
                dnp=bool(comp.get("dnp"))))
            offsets = tpl.pin_offsets(pins)
            for pin in pins:
                key = f"{ref}.{pin.get('number')}"
                dx, dy = offsets.get(str(pin.get("number")), (0, 0))
                px, py = x + dx, y + dy
                net_name = pin_net.get(key)
                if net_name:
                    stub = 5.08 if dx >= 0 else -5.08
                    sch.append(tpl.wire(px, py, px + stub, py))
                    angle = 0 if dx >= 0 else 180
                    if sheet_name and net_name in crossing:
                        kind = "hierarchical_label"
                    elif sheet_name and net_name in power_nets:
                        kind = "global_label"
                    else:
                        kind = "label"
                    sch.append(tpl.label(net_name, px + stub, py, angle=angle, kind=kind))
                else:
                    sch.append(tpl.no_connect(px, py))
        return sch, lib_symbols

    root_comps = [c for c in comps if c["reference"] not in ref_sheet]
    sch, lib_symbols = build_sheet(root_comps, sheet_uuid)
    if spec.get("title"):
        sch.append(tpl.sch_text(str(spec["title"]), 25.4, 25.4, size=2.54))

    # ---- power symbols on root (ERC-visible, like KiCad practice)
    for i, net_name in enumerate(power_nets):
        lib_id = f"power:{net_name}"
        if lib_id not in [str(s[1]) for s in children(lib_symbols, "symbol") if len(s) > 1]:
            lib_symbols.append(tpl.power_lib_symbol(net_name))
        px, py = 25.4 + i * 25.4, 25.4
        sch.append(tpl.symbol_instance(
            lib_id, f"#PWR{i + 1:02d}", net_name, "", px, py,
            pins=[{"number": "1"}], project=name, sheet_path=f"/{sheet_uuid}",
            in_bom=False, on_board=False))
        sch.append(tpl.wire(px, py, px + 5.08, py))
        sch.append(tpl.label(net_name, px + 5.08, py, angle=0,
                             kind="global_label" if sheet_defs else "label"))

    # ---- sub-sheets + sheet symbols on root
    sub_sheets = []  # (path, root_node, uuid, sheet_name)
    for si, sheet_def in enumerate(sheet_defs):
        sname = sheet_def["name"]
        subset = [c for c in comps if ref_sheet.get(c["reference"]) == sname]
        sub_uuid = tpl.new_uuid()
        sub_sch, _ = build_sheet(subset, sub_uuid, sheet_name=sname)
        safe_sname = "".join(c if c.isalnum() or c in "_.-" else "_"
                             for c in str(sname)).strip(".") or "sheet"
        sub_path = kf.resolve_path(
            str(out_dir / f"{name}_{safe_sname}.kicad_sch"),
            must_exist=False)
        sub_sheets.append((sub_path, sub_sch, sub_uuid, sname))
        sheet_nets = sorted(n for n in crossing if sname in net_partitions[n])
        sx, sy = 50.8 + si * 101.6, 190.5
        sw, sh = 76.2, max(25.4, 12.7 + len(sheet_nets) * 7.62)
        sch.append(tpl.sheet_symbol(sname, sub_path.name, sx, sy, sw, sh,
                                    sheet_nets, name, sheet_uuid))
        for pi, net_name in enumerate(sheet_nets):
            pin_y = sy + 12.7 + pi * 7.62
            sch.append(tpl.wire(sx + sw, pin_y, sx + sw + 5.08, pin_y))
            sch.append(tpl.label(net_name, sx + sw + 5.08, pin_y, angle=0))

    # ---- PCB
    board = spec.get("board") or {}
    width = float(board.get("width_mm", 80))
    height = float(board.get("height_mm", 60))
    origin_x, origin_y = 100.0, 100.0
    copper_layers = int(board.get('layers', 2))
    pcb = tpl.empty_pcb(copper_layers, float(board.get('thickness_mm', 1.6)))
    net_ids: dict[str, int] = {}
    for i, net in enumerate(nets, start=1):
        net_ids[net["name"]] = i
        pcb.append(["net", i, q(net["name"])])
    pcb.append(tpl.board_outline(origin_x, origin_y, width, height))
    pcb.append(tpl.gr_text(f"{name} rev {spec.get('revision', 'A')}",
                           origin_x + width / 2, origin_y + 4, size=1.5))

    margin = 8.0
    usable_w = max(width - 2 * margin, 10)
    usable_h = max(height - 2 * margin, 10)
    pcb_cols = max(1, math.ceil(math.sqrt(len(comps) * width / max(height, 1))))
    pcb_rows = max(1, math.ceil(len(comps) / pcb_cols))
    spacing_x = usable_w / pcb_cols
    spacing_y = usable_h / pcb_rows
    pad_sources: dict[str, str] = {}
    for i, comp in enumerate(comps):
        ref = comp["reference"]
        pins = _pins_of(comp)
        real_pads, pad_source = _component_pads(comp)
        pads = real_pads or tpl.default_pads(
            len(pins), thru_hole=bool(comp.get("thru_hole")))
        pad_sources[ref] = pad_source
        pad_nets: dict[str, tuple[int, str]] = {}
        for pin in pins:
            net_name = pin_net.get(f"{ref}.{pin.get('number')}")
            if net_name:
                pad_nets[str(pin.get("number"))] = (net_ids[net_name], net_name)
        fx = origin_x + margin + (i % pcb_cols + 0.5) * spacing_x
        fy = origin_y + margin + (i // pcb_cols + 0.5) * spacing_y
        if comp.get("pcb_x") is not None:
            fx = origin_x + float(comp["pcb_x"])
        if comp.get("pcb_y") is not None:
            fy = origin_y + float(comp["pcb_y"])
        pcb.append(tpl.footprint_node(
            comp.get("footprint") or "Agent:Generic", ref, comp.get("value", ""),
            round(fx, 2), round(fy, 2), pads,
            angle=float(comp.get("pcb_angle", 0)),
            layer=comp.get("layer", "F.Cu"), nets=pad_nets,
            attr="through_hole" if comp.get("thru_hole") else "smd",
        ))
    if board.get("mounting_holes", True):
        for j, (hx, hy) in enumerate([
                (origin_x + 4, origin_y + 4), (origin_x + width - 4, origin_y + 4),
                (origin_x + 4, origin_y + height - 4),
                (origin_x + width - 4, origin_y + height - 4)], start=1):
            pcb.append(tpl.mounting_hole(hx, hy, ref=f"H{j}"))
    gnd = next((n for n in net_ids if n.upper() in ("GND", "AGND", "DGND")), None)
    if gnd and board.get("ground_pour", True):
        pour_layers = ["F.Cu", "B.Cu"]
        if copper_layers >= 4:
            pour_layers.append("In1.Cu")  # solid inner GND plane
        if copper_layers >= 6:
            pour_layers.append("In4.Cu")
        for pour_layer in pour_layers:
            pcb.append(tpl.zone(net_ids[gnd], gnd, [
                (origin_x + 0.5, origin_y + 0.5), (origin_x + width - 0.5, origin_y + 0.5),
                (origin_x + width - 0.5, origin_y + height - 0.5),
                (origin_x + 0.5, origin_y + height - 0.5)], layer=pour_layer))

    power_plane = board.get("power_plane_net")
    if power_plane and copper_layers >= 4 and power_plane in net_ids:
        pcb.append(tpl.zone(net_ids[power_plane], power_plane, [
            (origin_x + 0.5, origin_y + 0.5), (origin_x + width - 0.5, origin_y + 0.5),
            (origin_x + width - 0.5, origin_y + height - 0.5),
            (origin_x + 0.5, origin_y + height - 0.5)], layer="In2.Cu"))
    kf.write_text(pro, tpl.project_json(
        name, sheet_uuid, spec.get("net_classes"),
        sheets=[(sheet_uuid, "")] + [(u, n) for _, _, u, n in sub_sheets]))
    kf.write_sexpr(sch_path, sch)
    for sub_path, sub_sch, _u, _n in sub_sheets:
        kf.write_sexpr(sub_path, sub_sch)
    kf.write_sexpr(pcb_path, pcb)
    return {
        "ok": True, "name": name, "directory": str(out_dir),
        "project": str(pro), "schematic": str(sch_path), "pcb": str(pcb_path),
        "components": len(comps), "nets": len(nets),
        "sheets": [n for _, _, _, n in sub_sheets],
        "crossing_nets": sorted(crossing),
        "board_mm": [width, height], "copper_layers": copper_layers,
        "validation": check,
        "next_steps": [
            "run design_review, then ERC/DRC via kicad-cli if installed",
            "route the board (add_track/add_via tools, KiCad GUI, or an autorouter)",
            "export manufacturing package once DRC passes",
        ],
        "pad_geometry": pad_sources,
        "honest_limits": [
            "Footprints are generic pad layouts for components marked 'generic' in "
            "pad_geometry — supply spec 'pads' or a 'footprint_file' (.kicad_mod) "
            "for real land patterns, and verify before ordering.",
            "Placement is a starting grid (auto_place can improve it); "
            "route with route_autorouter or manually.",
            "Ground pour is on F.Cu+B.Cu; zone fill is computed by KiCad on open/DRC.",
        ],
    }
