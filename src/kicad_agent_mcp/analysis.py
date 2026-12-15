"""Higher-level analysis: net lengths/diff pairs, board statistics,
schematic netlist extraction, ERC-lite and power-tree.

Schematic netlist extraction works geometrically: lib-symbol pin
positions + instance placement -> pin points; wires/labels/no-connects
unioned by coincident points. It handles generated label-connectivity
schematics and simple hand-drawn ones; hierarchical sheets are listed
but not flattened (stated in the result).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import geometry, kicad_files as kf
from .sexpr import child, children, num

# ---------------------------------------------------------- net lengths

_DIFF_SUFFIXES = [("_P", "_N"), ("_DP", "_DN"), ("+", "-"), ("_H", "_L")]


def net_length_report(pcb_path: Path, skew_warn_mm: float = 1.0) -> dict:
    conn = geometry.connectivity(pcb_path)
    nets = {n["net"]: n for n in conn["nets"]}
    pairs = []
    seen = set()
    for name in nets:
        for pos_suf, neg_suf in _DIFF_SUFFIXES:
            if name.endswith(pos_suf):
                partner = name[: -len(pos_suf)] + neg_suf
                if partner in nets and name not in seen:
                    seen.add(name)
                    seen.add(partner)
                    skew = abs(nets[name]["track_length_mm"]
                               - nets[partner]["track_length_mm"])
                    pairs.append({
                        "pair": [name, partner],
                        "lengths_mm": [nets[name]["track_length_mm"],
                                       nets[partner]["track_length_mm"]],
                        "skew_mm": round(skew, 2),
                        "skew_ps_est": round(skew * 6.7, 1),  # FR4 ~6.7ps/mm
                        "within_budget": skew <= skew_warn_mm,
                    })
    return {
        "nets": sorted(
            ({"net": n["net"], "length_mm": n["track_length_mm"],
              "vias": n["vias"], "pads": n["pads"], "airwires": n["airwires"]}
             for n in conn["nets"]),
            key=lambda n: -n["length_mm"]),
        "diff_pairs": pairs,
        "skew_budget_mm": skew_warn_mm,
        "note": "length = summed track centerlines; delay estimate 6.7ps/mm (FR4 stripline-ish)",
    }


def board_statistics(pcb_path: Path) -> dict:
    model = geometry.board_model(pcb_path)
    summary = model["summary"]
    o = summary["board_outline"]
    area = o["width_mm"] * o["height_mm"] if o.get("present") else None
    copper = {"F.Cu": 0.0, "B.Cu": 0.0}
    for seg in model["segments"]:
        length = math.hypot(seg["x2"] - seg["x1"], seg["y2"] - seg["y1"])
        copper[seg["layer"]] = copper.get(seg["layer"], 0.0) + length * seg["width"]
    for pad in model["pads"]:
        for layer in pad["layers"]:
            copper[layer] = copper.get(layer, 0.0) + pad["w"] * pad["h"]
    conn = geometry.connectivity(pcb_path)
    return {
        "board_mm": [o.get("width_mm"), o.get("height_mm")] if o.get("present") else None,
        "area_mm2": round(area, 1) if area else None,
        "footprints": len(summary["footprints"]),
        "pads": len(model["pads"]),
        "segments": len(model["segments"]),
        "vias": len(model["vias"]),
        "zones": len(model["zones"]),
        "nets": len(conn["nets"]),
        "airwires": conn["total_airwires"],
        "total_track_length_mm": round(
            sum(n["track_length_mm"] for n in conn["nets"]), 1),
        "copper_area_mm2_by_layer": {k: round(v, 1) for k, v in sorted(copper.items())},
        "copper_coverage_pct": ({k: round(100 * v / area, 1)
                                 for k, v in sorted(copper.items())} if area else None),
        "layers_used": sorted({s["layer"] for s in model["segments"]}),
    }


# ------------------------------------------------------- schematic netlist

def _lib_symbol_pins(root: list) -> dict[str, dict[str, dict]]:
    """lib_id -> pin number -> {name,type,x,y} from embedded lib_symbols."""
    out: dict[str, dict[str, dict]] = {}
    lib = child(root, "lib_symbols")
    if lib is None:
        return out
    for sym in children(lib, "symbol"):
        if len(sym) < 2:
            continue
        lib_id = str(sym[1])
        pins: dict[str, dict] = {}
        for sub in children(sym, "symbol"):
            for pin in children(sub, "pin"):
                if len(pin) < 3:
                    continue
                at = child(pin, "at")
                name_node, number_node = child(pin, "name"), child(pin, "number")
                number = str(number_node[1]) if number_node and len(number_node) > 1 else "?"
                pins[number] = {
                    "name": str(name_node[1]) if name_node and len(name_node) > 1 else "~",
                    "type": str(pin[1]),
                    "x": num(at[1]) if at else 0, "y": num(at[2]) if at else 0,
                }
        out[lib_id] = pins
    return out


def schematic_netlist(sch_path: Path) -> dict:
    root = kf.read_sexpr(sch_path)
    lib_pins = _lib_symbol_pins(root)
    comps = kf.schematic_components(root)
    # points graph: rounded coords -> index
    points: list[tuple[float, float]] = []
    index: dict[tuple[float, float], int] = {}

    def point_id(x, y):
        key = (round(x, 2), round(y, 2))
        if key not in index:
            index[key] = len(points)
            points.append(key)
        return index[key]

    unions: list[tuple[int, int]] = []
    pin_points: dict[str, int] = {}   # REF.PIN -> point id
    pin_info: dict[str, dict] = {}
    for comp in comps:
        pins = lib_pins.get(comp["lib_id"], {})
        for number, pin in pins.items():
            # schematic Y grows downward; lib pin y grows upward
            px, py = comp["x"] + pin["x"], comp["y"] - pin["y"]
            if comp["angle"] == 180:
                px, py = comp["x"] - pin["x"], comp["y"] + pin["y"]
            key = f"{comp['reference']}.{number}"
            pin_points[key] = point_id(px, py)
            pin_info[key] = {"reference": comp["reference"], "number": number,
                             "name": pin["name"], "type": pin["type"],
                             "lib_id": comp["lib_id"], "value": comp["value"]}
    wire_segments = []
    for wire in children(root, "wire"):
        pts = child(wire, "pts")
        coords = [(num(xy[1]), num(xy[2])) for xy in children(pts, "xy")] if pts else []
        for a, b in zip(coords, coords[1:]):
            wire_segments.append((a, b))
            unions.append((point_id(*a), point_id(*b)))
    labels = []
    for kind in ("label", "global_label", "hierarchical_label"):
        for lab in children(root, kind):
            x, y, _ = kf.at_xy(lab)
            labels.append({"net": str(lab[1]) if len(lab) > 1 else "",
                           "kind": kind, "point": point_id(x, y)})
    no_connects = set()
    for nc in children(root, "no_connect"):
        x, y, _ = kf.at_xy(nc)
        no_connects.add(point_id(x, y))
    # union points lying on wire segments (pin stubs, junctions, labels)
    for pid, (px, py) in enumerate(points):
        for (ax, ay), (bx, by) in wire_segments:
            if geometry._pt_seg_dist(px, py, ax, ay, bx, by) < 0.02:
                unions.append((pid, point_id(ax, ay)))
    uf = geometry._UnionFind(len(points))
    for a, b in unions:
        uf.union(a, b)
    net_of_root: dict[int, str] = {}
    for lab in labels:
        net_of_root.setdefault(uf.find(lab["point"]), lab["net"])
    # power symbols name their net by value
    for comp in comps:
        if comp["reference"].startswith("#PWR"):
            for key, pid in pin_points.items():
                if key.startswith(comp["reference"] + "."):
                    net_of_root.setdefault(uf.find(pid), comp["value"])
    nets: dict[str, list[str]] = defaultdict(list)
    pin_net: dict[str, str | None] = {}
    for key, pid in pin_points.items():
        net = net_of_root.get(uf.find(pid))
        pin_net[key] = net
        if net:
            nets[net].append(key)
    unconnected = [k for k, pid in pin_points.items()
                   if pin_net[k] is None and pid not in no_connects
                   and not k.startswith("#")]
    return {
        "components": [{"reference": c["reference"], "value": c["value"],
                        "lib_id": c["lib_id"], "footprint": c["footprint"]}
                       for c in comps if not c["reference"].startswith("#")],
        "nets": {net: sorted(pins) for net, pins in sorted(nets.items())},
        "pin_types": {k: v["type"] for k, v in pin_info.items()},
        "pin_names": {k: v["name"] for k, v in pin_info.items()},
        "unconnected_pins": sorted(unconnected),
        "hierarchical_sheets": kf.schematic_summary(sch_path)["hierarchical_sheets"],
        "note": "geometric extraction; hierarchical sheets listed, not flattened",
    }


_POWER_RE = re.compile(r"^(GND|AGND|DGND|PGND|VCC|VDD|VBUS|VIN|VOUT|VSS|"
                       r"\+?\d+(\.\d+)?V\d*|3V3|5V|12V)", re.I)


def erc_lite(sch_path: Path) -> dict:
    netlist = schematic_netlist(sch_path)
    findings = []
    for net, pins in netlist["nets"].items():
        types = Counter(netlist["pin_types"].get(p, "passive") for p in pins)
        outputs = [p for p in pins if netlist["pin_types"].get(p) == "output"]
        power_outs = [p for p in pins if netlist["pin_types"].get(p) == "power_out"]
        power_ins = [p for p in pins if netlist["pin_types"].get(p) == "power_in"]
        if len(outputs) > 1:
            findings.append({"rule": "ERC-001", "severity": "error",
                             "message": f"net {net}: {len(outputs)} outputs shorted {outputs}",
                             "net": net, "pins": outputs})
        if len(power_outs) > 1:
            findings.append({"rule": "ERC-002", "severity": "error",
                             "message": f"net {net}: multiple power outputs {power_outs}",
                             "net": net, "pins": power_outs})
        if power_ins and not power_outs and not _POWER_RE.match(net):
            findings.append({"rule": "ERC-003", "severity": "warning",
                             "message": f"net {net}: power_in pins {power_ins} with no power_out/PWR_FLAG",
                             "net": net, "pins": power_ins})
        if len(pins) == 1 and not pins[0].startswith("#"):
            findings.append({"rule": "ERC-004", "severity": "warning",
                             "message": f"net {net}: single pin {pins} (dangling label?)",
                             "net": net, "pins": pins})
    if netlist["unconnected_pins"]:
        findings.append({"rule": "ERC-005", "severity": "warning",
                         "message": f"unconnected pins (no net, no no-connect flag): "
                                    f"{netlist['unconnected_pins']}",
                         "pins": netlist["unconnected_pins"]})
    counts = Counter(f["severity"] for f in findings)
    return {
        "verdict": "fail" if counts.get("error") else
                   ("warning" if counts.get("warning") else "pass"),
        "counts": {"error": counts.get("error", 0), "warning": counts.get("warning", 0)},
        "findings": findings,
        "nets_checked": len(netlist["nets"]),
        "note": "ERC-lite on extracted netlist + pin types; KiCad ERC is authoritative",
    }


def power_tree(sch_path: Path) -> dict:
    netlist = schematic_netlist(sch_path)
    rails = []
    for net, pins in netlist["nets"].items():
        if _POWER_RE.match(net):
            rails.append({
                "rail": net, "pins": pins,
                "sources": [p for p in pins
                            if netlist["pin_types"].get(p) in ("power_out", "output")],
                "loads": [p for p in pins
                          if netlist["pin_types"].get(p) in ("power_in", "input")],
            })
    return {"rails": rails, "rail_count": len(rails),
            "note": "rails inferred from net names + pin types; verify against schematic intent"}


def drc_lite(pcb_path: Path, clearance_mm: float = 0.2) -> dict:
    """Combined headless DRC: airwires + clearance + outline + review."""
    from . import review
    conn = geometry.connectivity(pcb_path)
    clearance = geometry.clearance_check(pcb_path, clearance_mm)
    findings = review.review_pcb(pcb_path)
    errors = [f for f in findings if f["severity"] == "error"]
    return {
        "passed": conn["total_airwires"] == 0 and clearance["passed"] and not errors,
        "airwires": conn["total_airwires"],
        "unrouted_nets": conn["unrouted_nets"],
        "clearance_violations": clearance["violation_count"],
        "review_errors": errors,
        "review_warnings": [f for f in findings if f["severity"] == "warning"],
        "note": "DRC-lite headless gate; run KiCad DRC (drc_run) before ordering",
    }
