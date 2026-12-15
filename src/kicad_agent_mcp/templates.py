"""Deterministic KiCad file generators (KiCad 8 format, readable by 8/9/10).

Design rule borrowed from the best reference projects: the AI agent only
supplies structured intent (reference, value, pins, nets, coordinates);
this module owns file syntax, UUIDs and grid rules. That keeps generated
files valid and reproducible instead of hoping a model writes S-exprs.
"""
from __future__ import annotations

import json
import uuid as _uuid

from .sexpr import Q, node, q

SCH_VERSION = "20231120"
PCB_VERSION = "20240108"
GRID = 1.27  # schematic grid, mm


def new_uuid() -> str:
    return str(_uuid.uuid4())


def snap(v: float) -> float:
    return round(round(v / GRID) * GRID, 2)


# ---------------------------------------------------------------- project

def project_json(name: str, sheet_uuid: str, net_classes: list | None = None,
                 sheets: list | None = None) -> str:
    data = {
        "board": {
            "3dviewports": [],
            "design_settings": {
                "defaults": {},
                "diff_pair_dimensions": [],
                "drc_exclusions": [],
                "meta": {"version": 2},
                "rule_severities": {},
                "rules": {},
                "teardrop_options": [],
                "teardrop_parameters": [],
                "track_widths": [0.0, 0.25, 0.5],
                "via_dimensions": [{"diameter": 0.0, "drill": 0.0}],
                "zone_45_only": False,
            },
            "ipc2581": {"dist": "", "distpn": "", "internal_id": "", "mfg": "", "mpn": ""},
            "layer_presets": [],
            "viewports": [],
        },
        "boards": [],
        "cvpcb": {"equivalence_files": []},
        "erc": {"erc_exclusions": [], "meta": {"version": 0}, "pin_map": [], "rule_severities": {}},
        "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
        "meta": {"filename": f"{name}.kicad_pro", "version": 1},
        "net_settings": {
            "classes": [
                {
                    "bus_width": 12,
                    "clearance": 0.2,
                    "diff_pair_gap": 0.25,
                    "diff_pair_via_gap": 0.25,
                    "diff_pair_width": 0.2,
                    "line_style": 0,
                    "microvia_diameter": 0.3,
                    "microvia_drill": 0.1,
                    "name": "Default",
                    "pcb_color": "rgba(0, 0, 0, 0.000)",
                    "priority": 2147483647,
                    "schematic_color": "rgba(0, 0, 0, 0.000)",
                    "track_width": 0.25,
                    "via_diameter": 0.8,
                    "via_drill": 0.4,
                    "wire_width": 6,
                }
            ],
            "meta": {"version": 4},
            "net_colors": None,
            "netclass_assignments": None,
            "netclass_patterns": [],
        },
        "pcbnew": {"last_paths": {"gencad": "", "idf": "", "netlist": "", "plot": "", "pos_files": "", "specctra_dsn": "", "step": "", "vrml": ""}, "page_layout_descr_file": ""},
        "schematic": {
            "annotate_start_num": 0,
            "bom_fmt_presets": [],
            "bom_fmt_settings": {},
            "bom_presets": [],
            "drawing": {"default_line_thickness": 6.0, "default_text_size": 1.5, "field_names": [], "intersheets_ref_own_page": False, "intersheets_ref_prefix": "", "intersheets_ref_short": False, "intersheets_ref_show": False, "intersheets_ref_suffix": "", "junction_size_choice": 3, "label_size_ratio": 0.375, "operating_point_overlay_i_range": "~A", "operating_point_overlay_v_range": "~V", "overbar_offset_ratio": 1.23, "pin_symbol_size": 25.0, "text_offset_ratio": 0.08},
            "legacy_lib_dir": "",
            "legacy_lib_list": [],
            "meta": {"version": 1},
            "net_format_name": "",
            "page_layout_descr_file": "",
            "plot_directory": "",
            "spice_adjust_passive_values": False,
            "spice_current_sheet_as_root": True,
            "spice_external_command": "spice \"%I\"",
            "subpart_first_id": 65,
            "subpart_id_separator": 0,
        },
        "sheets": [list(s) for s in (sheets or [[sheet_uuid, ""]])],
        "text_variables": {},
    }
    if net_classes:
        from . import netclasses as _nc
        _nc.apply_to_project_data(data, net_classes)
    return json.dumps(data, indent=2) + "\n"


# ---------------------------------------------------------------- schematic

def empty_schematic(sheet_uuid: str | None = None) -> list:
    return [
        "kicad_sch",
        node("version", SCH_VERSION),
        node("generator", q("eeschema")),
        node("generator_version", q("8.0")),
        node("uuid", q(sheet_uuid or new_uuid())),
        node("paper", q("A4")),
        node("lib_symbols"),
        node("sheet_instances", node("path", q("/"), node("page", q("1")))),
        node("embedded_fonts", "no"),
    ]


def _prop(name: str, value: str, x: float, y: float, hide: bool = False, justify: str | None = None) -> list:
    effects = ["effects", node("font", node("size", 1.27, 1.27))]
    if justify:
        effects.append(node("justify", justify))
    if hide:
        effects.append(node("hide", "yes"))
    return ["property", q(name), q(value), node("at", x, y, 0), effects]


def generic_lib_symbol(lib_id: str, pins: list[dict], value: str = "", footprint: str = "") -> list:
    """Embedded library symbol: a box with pins split left/right.

    pins: [{"number": "1", "name": "VCC", "type": "power_in"}, ...]
    Pin positions are on the 1.27mm grid, 2.54mm apart vertically.
    """
    name = lib_id.split(":", 1)[-1]
    left = pins[::2] or pins
    right = pins[1::2]
    rows = max(len(left), len(right), 1)
    half_h = round((rows * 2.54) / 2 + 1.27, 2)
    half_w = 7.62 if max((len(str(p.get("name", ""))) for p in pins), default=0) > 3 else 5.08

    graphics = [
        f"{name}_0_1",
        ["rectangle", node("start", -half_w, half_h), node("end", half_w, -half_h),
         node("stroke", node("width", 0.254), node("type", "default")),
         node("fill", node("type", "background"))],
    ]
    pin_nodes = [f"{name}_1_1"]
    for side, group in (("left", left), ("right", right)):
        for i, p in enumerate(group):
            y = round(half_h - 2.54 - i * 2.54, 2)
            if side == "left":
                x, angle = -half_w - 2.54, 0
            else:
                x, angle = half_w + 2.54, 180
            pin_nodes.append([
                "pin", p.get("type", "passive"), "line",
                node("at", x, y, angle), node("length", 2.54),
                node("name", q(p.get("name", "~")), node("effects", node("font", node("size", 1.27, 1.27)))),
                node("number", q(p.get("number", str(i + 1))), node("effects", node("font", node("size", 1.27, 1.27)))),
            ])
    return [
        "symbol", q(lib_id),
        node("pin_names", node("offset", 0.508)),
        node("exclude_from_sim", "no"),
        node("in_bom", "yes"),
        node("on_board", "yes"),
        _prop("Reference", "U", 0, half_h + 1.27),
        _prop("Value", value or name, 0, -half_h - 1.27),
        _prop("Footprint", footprint, 0, 0, hide=True),
        _prop("Datasheet", "~", 0, 0, hide=True),
        node("embedded_fonts", "no"),
        ["symbol", q(graphics[0]), graphics[1]],
        ["symbol", q(pin_nodes[0]), *pin_nodes[1:]],
    ]


def pin_offsets(pins: list[dict]) -> dict[str, tuple[float, float]]:
    """Pin number -> (dx, dy) from symbol origin, matching generic_lib_symbol."""
    left = pins[::2] or pins
    right = pins[1::2]
    rows = max(len(left), len(right), 1)
    half_h = round((rows * 2.54) / 2 + 1.27, 2)
    half_w = 7.62 if max((len(str(p.get("name", ""))) for p in pins), default=0) > 3 else 5.08
    out: dict[str, tuple[float, float]] = {}
    for side, group in (("left", left), ("right", right)):
        for i, p in enumerate(group):
            y = round(half_h - 2.54 - i * 2.54, 2)
            x = -half_w - 2.54 if side == "left" else half_w + 2.54
            out[str(p.get("number", i + 1))] = (x, -y)  # schematic Y grows downward
    return out


def symbol_instance(lib_id: str, ref: str, value: str, footprint: str,
                    x: float, y: float, angle: float = 0,
                    pins: list[dict] | None = None, project: str = "",
                    sheet_path: str = "/", extra_fields: dict | None = None,
                    in_bom: bool = True, on_board: bool = True, dnp: bool = False) -> list:
    sym = [
        "symbol",
        node("lib_id", q(lib_id)),
        node("at", snap(x), snap(y), angle),
        node("unit", 1),
        node("exclude_from_sim", "no"),
        node("in_bom", "yes" if in_bom else "no"),
        node("on_board", "yes" if on_board else "no"),
        node("dnp", "yes" if dnp else "no"),
        node("fields_autoplaced", "yes"),
        node("uuid", q(new_uuid())),
        _prop("Reference", ref, snap(x), snap(y) - 5.08),
        _prop("Value", value, snap(x), snap(y) + 5.08),
        _prop("Footprint", footprint, snap(x), snap(y), hide=True),
        _prop("Datasheet", str((extra_fields or {}).get("Datasheet", "~")),
              snap(x), snap(y), hide=True),
    ]
    for k, v in (extra_fields or {}).items():
        if k == "Datasheet":
            continue
        sym.append(_prop(str(k), str(v), snap(x), snap(y), hide=True))
    for p in pins or []:
        sym.append(node("pin", q(p.get("number", "1")), node("uuid", q(new_uuid()))))
    sym.append([
        "instances",
        ["project", q(project),
         node("path", q(sheet_path), node("reference", q(ref)), node("unit", 1))],
    ])
    return sym


def wire(x1: float, y1: float, x2: float, y2: float) -> list:
    return ["wire", node("pts", node("xy", snap(x1), snap(y1)), node("xy", snap(x2), snap(y2))),
            node("stroke", node("width", 0), node("type", "default")),
            node("uuid", q(new_uuid()))]


def junction(x: float, y: float) -> list:
    return ["junction", node("at", snap(x), snap(y)), node("diameter", 0),
            node("color", 0, 0, 0, 0), node("uuid", q(new_uuid()))]


def label(text: str, x: float, y: float, angle: float = 0, kind: str = "label") -> list:
    justify = "left bottom" if angle in (0, 90) else "right bottom"
    node_items: list = [kind, q(text)]
    if kind in ("global_label", "hierarchical_label"):
        node_items.append(node("shape", "bidirectional"))
    node_items += [
        node("at", snap(x), snap(y), angle),
        node("fields_autoplaced", "yes"),
        ["effects", node("font", node("size", 1.27, 1.27)),
         ["justify"] + justify.split()],
        node("uuid", q(new_uuid())),
    ]
    if kind == "global_label":
        node_items.append(_prop("Intersheetrefs", "${INTERSHEET_REFS}", snap(x), snap(y), hide=True))
    return node_items


def no_connect(x: float, y: float) -> list:
    return ["no_connect", node("at", snap(x), snap(y)), node("uuid", q(new_uuid()))]


def sch_text(text: str, x: float, y: float, size: float = 1.27) -> list:
    return ["text", q(text), node("exclude_from_sim", "no"), node("at", snap(x), snap(y), 0),
            ["effects", node("font", node("size", size, size)), node("justify", "left", "bottom")],
            node("uuid", q(new_uuid()))]


# ---------------------------------------------------------------- PCB

COPPER_STACKS = {
    2: [(0, "F.Cu", "signal"), (31, "B.Cu", "signal")],
    4: [(0, "F.Cu", "signal"), (1, "In1.Cu", "power"),
        (2, "In2.Cu", "power"), (31, "B.Cu", "signal")],
    6: [(0, "F.Cu", "signal"), (1, "In1.Cu", "power"), (2, "In2.Cu", "signal"),
        (3, "In3.Cu", "signal"), (4, "In4.Cu", "power"), (31, "B.Cu", "signal")],
}

_LAYERS = [
    (0, "F.Cu", "signal"), (1, "In1.Cu", "signal"), (2, "In2.Cu", "signal"),
    (31, "B.Cu", "signal"), (32, "B.Adhes", "user", "B.Adhesive"),
    (33, "F.Adhes", "user", "F.Adhesive"), (34, "B.Paste", "user"),
    (35, "F.Paste", "user"), (36, "B.SilkS", "user", "B.Silkscreen"),
    (37, "F.SilkS", "user", "F.Silkscreen"), (38, "B.Mask", "user"),
    (39, "F.Mask", "user"), (40, "Dwgs.User", "user", "User.Drawings"),
    (41, "Cmts.User", "user", "User.Comments"), (42, "Eco1.User", "user", "User.Eco1"),
    (43, "Eco2.User", "user", "User.Eco2"), (44, "Edge.Cuts", "user"),
    (45, "Margin", "user"), (46, "B.CrtYd", "user", "B.Courtyard"),
    (47, "F.CrtYd", "user", "F.Courtyard"), (48, "B.Fab", "user"),
    (49, "F.Fab", "user"),
]


def stackup_node(copper_layers: int = 2, thickness: float = 1.6) -> list:
    """KiCad (setup (stackup ...)) for common 2/4/6-layer FR4 boards."""
    names = [name for _, name, _ in COPPER_STACKS.get(copper_layers, COPPER_STACKS[2])]
    # dielectric thicknesses summing roughly to board thickness
    core = max((thickness - 0.07 * len(names)) / max(len(names) - 1, 1), 0.1)
    items = ["stackup"]
    for i, name in enumerate(names):
        items.append(["layer", q(name), node("type", q("copper")),
                      node("thickness", 0.035)])
        if i < len(names) - 1:
            items.append(["layer", q(f"dielectric {i + 1}"),
                          node("type", q("core" if i % 2 == 0 else "prepreg")),
                          node("thickness", round(core, 3)),
                          node("material", q("FR4")),
                          node("epsilon_r", 4.5), node("loss_tangent", 0.02)])
    items.append(node("copper_finish", q("ENIG")))
    items.append(node("dielectric_constraints", "no"))
    return items


def empty_pcb(copper_layers: int = 2, thickness: float = 1.6) -> list:
    copper = COPPER_STACKS.get(copper_layers, COPPER_STACKS[2])
    layers = ["layers"]
    for item in copper + [l for l in _LAYERS if not l[1].endswith(".Cu")]:
        entry: list = [item[0], q(item[1]), item[2]]
        if len(item) > 3:
            entry.append(q(item[3]))
        layers.append(entry)
    return [
        "kicad_pcb",
        node("version", PCB_VERSION),
        node("generator", q("pcbnew")),
        node("generator_version", q("8.0")),
        node("general", node("thickness", thickness), node("legacy_teardrops", "no")),
        node("paper", q("A4")),
        layers,
        ["setup",
         stackup_node(copper_layers, thickness),
         node("pad_to_mask_clearance", 0),
         node("allow_soldermask_bridges_in_footprints", "no"),
         node("aux_axis_origin", 0, 0),
         node("grid_origin", 0, 0),
         ["pcbplotparams",
          node("layerselection", "0x00010fc_ffffffff"), node("plot_on_all_layers_selection", "0x0000000_00000000"),
          node("disableapertmacros", "no"), node("usegerberextensions", "no"),
          node("usegerberattributes", "yes"), node("usegerberadvancedattributes", "yes"),
          node("creategerberjobfile", "yes"), node("dashed_line_dash_ratio", 12),
          node("dashed_line_gap_ratio", 3), node("svgprecision", 4), node("plotframeref", "no"),
          node("viasonmask", "no"), node("mode", 1), node("useauxorigin", "no"),
          node("hpglpennumber", 1), node("hpglpenspeed", 20), node("hpglpendiameter", 15),
          node("pdf_front_fp_property_popups", "yes"), node("pdf_back_fp_property_popups", "yes"),
          node("pdf_metadata", "yes"), node("pdf_single_document", "yes"),
          node("dxfpolygonmode", "yes"), node("dxfimperialunits", "yes"),
          node("dxfusepcbnewfont", "yes"), node("psnegative", "no"), node("psa4output", "no"),
          node("plot_black_and_white", "yes"), node("sketchpadsonfab", "no"),
          node("plotpadnumbers", "no"), node("hidednponfab", "no"),
          node("sketchdnponfab", "yes"), node("crossoutdnponfab", "yes"),
          node("subtractmaskfromsilk", "no"), node("outputformat", 1), node("mirror", "no"),
          node("drillshape", 1), node("scaleselection", 1), node("outputdirectory", q(""))]],
        node("net", 0, q("")),
    ]


def _fp_property(name: str, value: str, x: float, y: float, layer: str, angle: float = 0, hide: bool = False) -> list:
    effects: list = ["effects", node("font", node("size", 1, 1), node("thickness", 0.15))]
    if hide:
        effects.append(node("hide", "yes"))
    return ["property", q(name), q(value), node("at", x, y, angle), node("layer", q(layer)),
            node("uuid", q(new_uuid())), effects]


def footprint_node(lib_id: str, ref: str, value: str, x: float, y: float,
                   pads: list[dict], angle: float = 0, layer: str = "F.Cu",
                   nets: dict[str, tuple[int, str]] | None = None,
                   attr: str = "smd", descr: str = "") -> list:
    """pads: [{"number","x","y","w","h","type": smd|thru_hole,"drill","shape"}]"""
    nets = nets or {}
    silk = "F.SilkS" if layer == "F.Cu" else "B.SilkS"
    fab = "F.Fab" if layer == "F.Cu" else "B.Fab"
    crtyd = "F.CrtYd" if layer == "F.Cu" else "B.CrtYd"
    xs = [p.get("x", 0) for p in pads] or [0]
    ys = [p.get("y", 0) for p in pads] or [0]
    hw = max(abs(min(xs)), abs(max(xs))) + 1.0
    hh = max(abs(min(ys)), abs(max(ys))) + 1.0
    fp: list = [
        "footprint", q(lib_id),
        node("layer", q(layer)),
        node("uuid", q(new_uuid())),
        node("at", x, y, angle) if angle else node("at", x, y),
        node("descr", q(descr)),
        node("tags", q("")),
        _fp_property("Reference", ref, 0, -hh - 0.5, silk),
        _fp_property("Value", value, 0, hh + 0.5, fab),
        _fp_property("Datasheet", "~", 0, 0, fab, hide=True),
        _fp_property("Description", descr, 0, 0, fab, hide=True),
        node("attr", attr),
        ["fp_rect", node("start", -hw, -hh), node("end", hw, hh),
         node("stroke", node("width", 0.05), node("type", "default")),
         node("fill", "none"), node("layer", q(crtyd)), node("uuid", q(new_uuid()))],
        ["fp_rect", node("start", -hw + 0.25, -hh + 0.25), node("end", hw - 0.25, hh - 0.25),
         node("stroke", node("width", 0.12), node("type", "default")),
         node("fill", "none"), node("layer", q(silk)), node("uuid", q(new_uuid()))],
    ]
    for p in pads:
        ptype = p.get("type", "smd")
        pad: list = [
            "pad", q(p.get("number", "1")), ptype, p.get("shape", "roundrect" if ptype == "smd" else "circle"),
            node("at", p.get("x", 0), p.get("y", 0)),
            node("size", p.get("w", 0.9), p.get("h", 1.0)),
        ]
        if ptype == "thru_hole":
            pad.append(node("drill", p.get("drill", 0.8)))
            pad.append(node("layers", q("*.Cu"), q("*.Mask")))
        else:
            pad.append(node("layers", q(layer), q("F.Paste" if layer == "F.Cu" else "B.Paste"),
                            q("F.Mask" if layer == "F.Cu" else "B.Mask")))
            pad.append(node("roundrect_rratio", 0.25))
        net = nets.get(str(p.get("number", "1")))
        if net:
            pad.append(node("net", net[0], q(net[1])))
        pad.append(node("uuid", q(new_uuid())))
        fp.append(pad)
    fp.append(node("embedded_fonts", "no"))
    return fp


def default_pads(count: int, pitch: float = 2.54, thru_hole: bool = False) -> list[dict]:
    """Two-row DIP-style pad layout for generated footprints."""
    pads = []
    per_row = (count + 1) // 2
    for i in range(count):
        row = 0 if i < per_row else 1
        idx = i if row == 0 else i - per_row
        x = (idx - (per_row - 1) / 2) * pitch
        y = -pitch * 1.5 if row == 0 else pitch * 1.5
        if count <= 3:
            x, y = (i - (count - 1) / 2) * pitch, 0.0
        pads.append({
            "number": str(i + 1), "x": round(x, 3), "y": round(y, 3),
            "w": 1.6 if thru_hole else 1.0, "h": 1.6 if thru_hole else 1.4,
            "type": "thru_hole" if thru_hole else "smd", "drill": 0.8,
        })
    return pads


def segment(x1, y1, x2, y2, width: float = 0.25, layer: str = "F.Cu", net: int = 0) -> list:
    return ["segment", node("start", x1, y1), node("end", x2, y2), node("width", width),
            node("layer", q(layer)), node("net", net), node("uuid", q(new_uuid()))]


def via(x, y, net: int = 0, size: float = 0.8, drill: float = 0.4) -> list:
    return ["via", node("at", x, y), node("size", size), node("drill", drill),
            node("layers", q("F.Cu"), q("B.Cu")), node("net", net), node("uuid", q(new_uuid()))]


def zone(net_id: int, net_name: str, points: list[tuple[float, float]], layer: str = "F.Cu",
         clearance: float = 0.5, min_thickness: float = 0.25) -> list:
    return ["zone", node("net", net_id), node("net_name", q(net_name)), node("layer", q(layer)),
            node("uuid", q(new_uuid())), node("hatch", "edge", 0.5),
            node("connect_pads", node("clearance", clearance)),
            node("min_thickness", min_thickness), node("filled_areas_thickness", "no"),
            ["fill", "yes", node("thermal_gap", 0.5), node("thermal_bridge_width", 0.5)],
            ["polygon", ["pts"] + [node("xy", x, y) for x, y in points]]]


def board_outline(x: float, y: float, w: float, h: float, radius: float = 0) -> list:
    if radius and radius > 0:
        # Rounded rectangle approximated with 4 lines + 4 arcs is complex;
        # emit a plain rect and let the agent/user fillet in KiCad.
        pass
    return ["gr_rect", node("start", x, y), node("end", x + w, y + h),
            node("stroke", node("width", 0.1), node("type", "default")),
            node("fill", "none"), node("layer", q("Edge.Cuts")), node("uuid", q(new_uuid()))]


def gr_text(text: str, x: float, y: float, layer: str = "F.SilkS", size: float = 1.0, angle: float = 0) -> list:
    return ["gr_text", q(text), node("at", x, y, angle), node("layer", q(layer)),
            node("uuid", q(new_uuid())),
            ["effects", node("font", node("size", size, size), node("thickness", 0.15))]]


def mounting_hole(x: float, y: float, diameter: float = 3.2, ref: str = "H1") -> list:
    return footprint_node(
        "MountingHole:MountingHole", ref, "MountingHole", x, y,
        [{"number": "", "x": 0, "y": 0, "w": diameter, "h": diameter,
          "type": "thru_hole", "drill": diameter, "shape": "circle"}],
        attr="exclude_from_pos_files exclude_from_bom", descr="Mounting hole",
    )


# ---------------------------------------------------------------- libraries

def symbol_lib_file(symbols: list[list]) -> list:
    return ["kicad_symbol_lib", node("version", SCH_VERSION),
            node("generator", q("kicad_symbol_editor")), node("generator_version", q("8.0")),
            *symbols]


def footprint_lib_file(lib_id: str, pads: list[dict], descr: str = "") -> list:
    fp = footprint_node(lib_id, "REF**", lib_id.split(":")[-1], 0, 0, pads, descr=descr)
    # Library footprints carry version/generator and no placement nets.
    fp.insert(1, node("version", PCB_VERSION))
    fp.insert(2, node("generator", q("pcbnew")))
    fp.insert(3, node("generator_version", q("8.0")))
    return fp


def power_lib_symbol(net_name: str) -> list:
    """Embedded power symbol (like power:GND) with a power_out pin."""
    lib_id = f"power:{net_name}"
    return [
        "symbol", q(lib_id),
        node("power"),
        node("pin_names", node("offset", 0)),
        node("exclude_from_sim", "no"),
        node("in_bom", "yes"),
        node("on_board", "yes"),
        _prop("Reference", "#PWR", 0, -3.81, hide=True),
        _prop("Value", net_name, 0, 3.81),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "~", 0, 0, hide=True),
        node("embedded_fonts", "no"),
        ["symbol", q(f"{net_name}_0_1"),
         ["polyline", node("pts", node("xy", -1.27, 0), node("xy", 0, 2.54),
                           node("xy", 1.27, 0)),
          node("stroke", node("width", 0), node("type", "default")),
          node("fill", node("type", "none"))]],
        ["symbol", q(f"{net_name}_1_1"),
         ["pin", "power_out", "line", node("at", 0, 0, 90), node("length", 0),
          node("name", q(net_name), node("effects", node("font", node("size", 1.27, 1.27)))),
          node("number", q("1"), node("effects", node("font", node("size", 1.27, 1.27))))]],
    ]


def sheet_symbol(sheet_name: str, sheet_file: str, x: float, y: float,
                 w: float, h: float, pin_nets: list[str],
                 project: str, root_uuid: str) -> list:
    """Hierarchical sheet box with pins for crossing nets."""
    sym = [
        "sheet", node("at", snap(x), snap(y)), node("size", snap(w), snap(h)),
        node("fields_autoplaced", "yes"),
        ["stroke", node("width", 0.1524), node("type", "solid")],
        ["fill", node("color", 0, 0, 0, 0.0)],
        node("uuid", q(new_uuid())),
        _prop("Sheetname", sheet_name, snap(x), snap(y) - 1.27),
        _prop("Sheetfile", sheet_file, snap(x), snap(y) + h + 1.27),
    ]
    for i, net in enumerate(pin_nets):
        pin_y = y + 12.7 + i * 7.62
        sym.append([
            "pin", q(net), "bidirectional", node("at", snap(x + w), snap(pin_y), 0),
            ["effects", node("font", node("size", 1.27, 1.27)),
             ["justify", "left"]],
            node("uuid", q(new_uuid())),
        ])
    sym.append([
        "instances",
        ["project", q(project),
         node("path", q(f"/{root_uuid}"), node("page", q("2")))],
    ])
    return sym
