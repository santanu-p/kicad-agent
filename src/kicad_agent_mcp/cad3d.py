"""3D design: board STL, parametric enclosure generation, fit checks.

Interoperates with the open parametric CAD ecosystem rather than
reimplementing a B-rep kernel:
- STL meshes (import into SolidCraft, FreeCAD, any slicer)
- OpenSCAD parametric script (edit parameters, re-render)
- FreeCAD Python script (Part workbench solids, STEP export)
- SolidCraft handoff JSON (parameters + MCP modeling instructions;
  SolidCraft imports STL/STEP and exposes its own MCP server)

Meshes are unions of box/cylinder primitives — watertight per
primitive, intersecting where they overlap. Good for 3D printing
slicers and fit checks; use the parametric scripts for production CAD.
"""
from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

from . import geometry, kicad_files as kf

# component height (mm) by footprint keyword, typical values
HEIGHT_MAP = {
    "0603": 0.8, "0805": 1.0, "1206": 1.1, "1210": 1.3,
    "SOT-23": 1.1, "SOT23": 1.1, "SOT-223": 1.8, "TO-220": 15.0,
    "TO220": 15.0, "TO-263": 4.5, "D2PAK": 4.5, "SOIC": 1.75,
    "QFN": 1.0, "DFN": 1.0, "LQFP": 1.6, "DIP": 4.0,
    "SMA": 2.3, "SMB": 2.3, "SMC": 2.3, "LED": 1.1,
    "CP_ELEC": 10.0, "ELEC": 10.0, "CAP": 2.0, "IND": 5.0,
    "CONN": 8.0, "TERMINAL": 10.0, "USB": 3.2, "PINHEADER": 8.5,
    "MOUNTINGHOLE": 0.0,
}


def component_height(footprint: str) -> float:
    upper = footprint.upper()
    for key, height in HEIGHT_MAP.items():
        if key in upper:
            return height
    return 2.0


class Mesh:
    def __init__(self):
        self.triangles: list[tuple] = []

    def _quad(self, a, b, c, d):
        self.triangles.append((a, b, c))
        self.triangles.append((a, c, d))

    def box(self, x, y, z, dx, dy, dz):
        x2, y2, z2 = x + dx, y + dy, z + dz
        v = [(x, y, z), (x2, y, z), (x2, y2, z), (x, y2, z),
             (x, y, z2), (x2, y, z2), (x2, y2, z2), (x, y2, z2)]
        for a, b, c, d in [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                           (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]:
            self._quad(v[a], v[b], v[c], v[d])

    def cylinder(self, cx, cy, z, radius, height, segments=24):
        pts_b = [(cx + radius * math.cos(2 * math.pi * i / segments),
                  cy + radius * math.sin(2 * math.pi * i / segments), z)
                 for i in range(segments)]
        pts_t = [(x, y, z + height) for x, y, _ in pts_b]
        for i in range(segments):
            j = (i + 1) % segments
            self._quad(pts_b[i], pts_b[j], pts_t[j], pts_t[i])
            self.triangles.append(((cx, cy, z), pts_b[j], pts_b[i]))
            self.triangles.append(((cx, cy, z + height), pts_t[i], pts_t[j]))

    def write_stl(self, path: Path, name: str = "kicad-agent"):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(name.encode()[:80].ljust(80, b" "))
            fh.write(struct.pack("<I", len(self.triangles)))
            for a, b, c in self.triangles:
                ux, uy, uz = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                vx, vy, vz = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz,
                              ux * vy - uy * vx)
                norm = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
                fh.write(struct.pack("<3f", nx / norm, ny / norm, nz / norm))
                for p in (a, b, c):
                    fh.write(struct.pack("<3f", *p))
                fh.write(struct.pack("<H", 0))
        return {"path": str(path), "triangles": len(self.triangles),
                "bytes": path.stat().st_size}


def board_geometry(pcb_path: Path) -> dict:
    model = geometry.board_model(pcb_path)
    summary = kf.pcb_summary(pcb_path, include_pads=True)
    outline = summary.get("board_outline") or {}
    if outline.get("present"):
        bbox = (outline["min_x"], outline["min_y"],
                outline["max_x"], outline["max_y"])
    else:
        bbox = (0, 0, 50, 50)
    components = []
    holes = []
    for fp in summary["footprints"]:
        height = component_height(fp.get("lib_id", ""))
        pads = fp["pads"]
        if pads:
            px = [p["x"] for p in pads]
            py = [p["y"] for p in pads]
            w = max(max(px) - min(px) + 1.0, 1.0)
            d = max(max(py) - min(py) + 1.0, 1.0)
        else:
            w = d = 2.0
        entry = {"reference": fp["reference"], "footprint": fp.get("lib_id", ""),
                 "x": fp["x"], "y": fp["y"], "width_mm": round(w, 2),
                 "depth_mm": round(d, 2), "height_mm": height,
                 "layer": fp.get("layer", "F.Cu")}
        components.append(entry)
        if "MOUNTINGHOLE" in fp.get("lib_id", "").upper() or \
                fp["reference"].upper().startswith(("H", "MH")):
            holes.append({"x": fp["x"], "y": fp["y"]})
    return {"bbox": bbox, "width_mm": round(bbox[2] - bbox[0], 2),
            "height_mm": round(bbox[3] - bbox[1], 2),
            "components": components, "mounting_holes": holes,
            "max_component_height_mm": max(
                (c["height_mm"] for c in components), default=0)}


def export_board_stl(pcb_path: Path, output: Path,
                     board_thickness_mm: float = 1.6) -> dict:
    geo = board_geometry(pcb_path)
    x0, y0, x1, y1 = geo["bbox"]
    mesh = Mesh()
    # KiCad y grows down; flip so STL matches board viewed from top
    mesh.box(0, 0, 0, geo["width_mm"], geo["height_mm"], board_thickness_mm)
    for comp in geo["components"]:
        if comp["height_mm"] <= 0:
            continue
        cx = comp["x"] - x0
        cy = geo["height_mm"] - (comp["y"] - y0)
        mesh.box(cx - comp["width_mm"] / 2, cy - comp["depth_mm"] / 2,
                 board_thickness_mm, comp["width_mm"], comp["depth_mm"],
                 comp["height_mm"])
    result = mesh.write_stl(output, "pcb")
    return {**result, "board_mm": [geo["width_mm"], geo["height_mm"]],
            "components": len(geo["components"]),
            "max_height_mm": geo["max_component_height_mm"],
            "note": "component boxes use typical heights by footprint; "
                    "import into SolidCraft/FreeCAD/slicer for fit checks"}


def detect_cutouts(geo: dict, edge_mm: float = 8.0) -> list[dict]:
    """Connectors near a board edge need a wall cutout."""
    x0, y0, x1, y1 = geo["bbox"]
    cutouts = []
    for comp in geo["components"]:
        if comp["reference"][0].upper() not in "JP":
            continue
        dists = {"left": comp["x"] - x0, "right": x1 - comp["x"],
                  "front": y1 - comp["y"], "back": comp["y"] - y0}
        edge, dist = min(dists.items(), key=lambda kv: kv[1])
        if dist <= edge_mm:
            along = (comp["y"] - y0) if edge in ("left", "right") \
                else (comp["x"] - x0)
            if edge in ("left", "right"):
                along = geo["height_mm"] - along
            cutouts.append({
                "reference": comp["reference"], "edge": edge,
                "along_mm": round(along, 2),
                "width_mm": round(max(comp["width_mm"], comp["depth_mm"]) + 2, 2),
                "height_mm": round(comp["height_mm"] + 1, 2)})
    return cutouts


def enclosure_params(pcb_path: Path, wall_mm: float = 2.0,
                     clearance_mm: float = 1.0, lid: bool = True,
                     standoff_mm: float = 3.0, vents: bool = False,
                     lid_style: str = "screw") -> dict:
    geo = board_geometry(pcb_path)
    inner_h = standoff_mm + 1.6 + geo["max_component_height_mm"] + clearance_mm
    return {
        "board_width_mm": geo["width_mm"], "board_depth_mm": geo["height_mm"],
        "wall_mm": wall_mm, "clearance_mm": clearance_mm,
        "standoff_mm": standoff_mm, "lid": lid,
        "outer_width_mm": round(geo["width_mm"] + 2 * (wall_mm + clearance_mm), 2),
        "outer_depth_mm": round(geo["height_mm"] + 2 * (wall_mm + clearance_mm), 2),
        "inner_height_mm": round(inner_h, 2),
        "outer_height_mm": round(inner_h + wall_mm + (wall_mm if lid else 0), 2),
        "mounting_holes": geo["mounting_holes"],
        "bbox_origin": geo["bbox"][:2],
        "max_component_height_mm": geo["max_component_height_mm"],
        "cutouts": detect_cutouts(geo),
        "vents": vents, "lid_style": lid_style,
    }


def generate_enclosure(pcb_path: Path, output_dir: Path, **kwargs) -> dict:
    params = enclosure_params(pcb_path, **kwargs)
    output_dir.mkdir(parents=True, exist_ok=True)
    wall = params["wall_mm"]
    ow, od = params["outer_width_mm"], params["outer_depth_mm"]
    inner_h = params["inner_height_mm"]
    # base: floor + 4 walls (split around connector cutouts) + standoffs
    base = Mesh()
    base.box(0, 0, 0, ow, od, wall)
    offset = wall + params["clearance_mm"]
    z_base = wall + params["standoff_mm"]

    def wall_run(edge, length, place):
        """place(start, span, z, height) adds one wall segment."""
        cuts = sorted([c for c in params["cutouts"] if c["edge"] == edge],
                      key=lambda c: c["along_mm"])
        cursor = 0.0
        for cut in cuts:
            center = offset + cut["along_mm"]
            start, end = center - cut["width_mm"] / 2, center + cut["width_mm"] / 2
            if start > cursor:
                place(cursor, start - cursor, wall, inner_h)
            # below and above the cutout opening
            below = z_base - wall
            if below > 0:
                place(start, cut["width_mm"], wall, below)
            above_z = z_base + cut["height_mm"]
            if wall + inner_h > above_z:
                place(start, cut["width_mm"], above_z,
                      wall + inner_h - above_z)
            cursor = end
        if cursor < length:
            place(cursor, length - cursor, wall, inner_h)

    wall_run("front", ow, lambda s, w, z, h: base.box(s, 0, z, w, wall, h))
    wall_run("back", ow, lambda s, w, z, h: base.box(s, od - wall, z, w, wall, h))
    wall_run("left", od - 2 * wall,
             lambda s, w, z, h: base.box(0, wall + s, z, wall, w, h))
    wall_run("right", od - 2 * wall,
             lambda s, w, z, h: base.box(ow - wall, wall + s, z, wall, w, h))
    # corner screw bosses (M3) or snap-fit clips
    inset = wall + 3.5
    for cx, cy in [(inset, inset), (ow - inset, inset),
                    (inset, od - inset), (ow - inset, od - inset)]:
        if params.get("lid_style") == "snap":
            base.box(cx - 3, cy - 1.5, wall + inner_h - 6, 6, 3, 6)
        else:
            base.cylinder(cx, cy, wall, 3.5, inner_h)
    ox, oy = params["bbox_origin"]
    for hole in params["mounting_holes"]:
        hx = wall + params["clearance_mm"] + (hole["x"] - ox)
        hy = wall + params["clearance_mm"] + (params["board_depth_mm"]
                                              - (hole["y"] - oy))
        base.cylinder(hx, hy, wall, 3.0, params["standoff_mm"])
    files = {"base_stl": base.write_stl(output_dir / "enclosure_base.stl",
                                        "enclosure_base")}
    if params["lid"]:
        lid_mesh = Mesh()
        if params.get("vents"):
            slot_w, gap = 3.0, 3.0
            margin = 8.0
            lid_mesh.box(0, 0, 0, ow, margin, wall)
            lid_mesh.box(0, od - margin, 0, ow, margin, wall)
            x = margin
            while x + slot_w < ow - margin:
                lid_mesh.box(x, margin, 0, slot_w, od - 2 * margin, wall)
                x += slot_w + gap
            lid_mesh.box(0, margin, 0, margin, od - 2 * margin, wall)
            lid_mesh.box(ow - margin, margin, 0, margin, od - 2 * margin, wall)
        else:
            lid_mesh.box(0, 0, 0, ow, od, wall)
        lid_mesh.box(wall * 0.5, wall * 0.5, -1.5, ow - wall, od - wall, 1.5)
        files["lid_stl"] = lid_mesh.write_stl(output_dir / "enclosure_lid.stl",
                                              "enclosure_lid")
    (output_dir / "enclosure.scad").write_text(_openscad(params))
    (output_dir / "enclosure_freecad.py").write_text(_freecad_script(params))
    (output_dir / "enclosure_solidcraft.json").write_text(json.dumps({
        "generator": "kicad-agent",
        "target": "SolidCraft (tangency-labs/solidcraft)",
        "parameters": params,
        "workflow": [
            "Option A: open enclosure_base.stl / enclosure_lid.stl in "
            "SolidCraft (it imports STL/STEP as a new design), then refine "
            "with its plastic-enclosure tools",
            "Option B: run `solidcraft-cli mcp` and have the agent model "
            "the enclosure parametrically from the parameters above "
            "(sketch outer rectangle, extrude, shell to wall_mm, add "
            "standoff bosses at mounting_holes, lid as second body)",
            "Option C: FreeCAD — run enclosure_freecad.py, export STEP",
        ],
    }, indent=2))
    files["openscad"] = str(output_dir / "enclosure.scad")
    files["freecad_script"] = str(output_dir / "enclosure_freecad.py")
    files["solidcraft_handoff"] = str(output_dir / "enclosure_solidcraft.json")
    return {"parameters": params, "files": files,
            "note": "STL is print-ready geometry; .scad/.py are parametric "
                    "sources — edit parameters there for production CAD"}


def _openscad(p: dict) -> str:
    holes = ", ".join(f"[{h['x'] - p['bbox_origin'][0]:.2f}, "
                      f"{p['board_depth_mm'] - (h['y'] - p['bbox_origin'][1]):.2f}]"
                      for h in p["mounting_holes"])
    return f"""// Parametric PCB enclosure — generated by kicad-agent
board_w = {p['board_width_mm']}; board_d = {p['board_depth_mm']};
wall = {p['wall_mm']}; clearance = {p['clearance_mm']};
standoff = {p['standoff_mm']}; inner_h = {p['inner_height_mm']};
outer_w = board_w + 2*(wall+clearance);
outer_d = board_d + 2*(wall+clearance);
mounting_holes = [{holes}];  // board coordinates

cutouts = {[[c['reference'], c['edge'], c['along_mm'], c['width_mm'], c['height_mm']] for c in p.get('cutouts', [])]!r};  // edge/along/width/height per connector
module cutout(c) {{
  z = wall + standoff;
  if (c[1] == "left") translate([-1, wall + clearance + c[2] - c[3]/2, z])
    cube([wall + 2, c[3], c[4]]);
  if (c[1] == "right") translate([outer_w - wall - 1, wall + clearance + c[2] - c[3]/2, z])
    cube([wall + 2, c[3], c[4]]);
  if (c[1] == "front") translate([wall + clearance + c[2] - c[3]/2, -1, z])
    cube([c[3], wall + 2, c[4]]);
  if (c[1] == "back") translate([wall + clearance + c[2] - c[3]/2, outer_d - wall - 1, z])
    cube([c[3], wall + 2, c[4]]);
}}
module base() {{
  difference() {{
    cube([outer_w, outer_d, wall + inner_h]);
    translate([wall, wall, wall])
      cube([outer_w - 2*wall, outer_d - 2*wall, inner_h + 1]);
    for (c = cutouts) cutout(c);
  }}
  for (h = mounting_holes)
    translate([wall + clearance + h[0], wall + clearance + h[1], wall])
      difference() {{
        cylinder(h = standoff, r = 3, $fn = 32);
        cylinder(h = standoff + 1, r = 1.6, $fn = 32);  // M3 pilot
      }}
}}
module lid() {{
  difference() {{
    cube([outer_w, outer_d, wall]);
    if ({str(p.get("vents", False)).lower()})
      for (x = [11 : 6 : outer_w - 11])
        translate([x, 8, -1]) cube([3, outer_d - 16, wall + 2]);
  }}
  translate([wall/2, wall/2, -1.5])
    cube([outer_w - wall, outer_d - wall, 1.5]);
}}
base();
translate([outer_w + 10, 0, wall]) lid();
"""


def _freecad_script(p: dict) -> str:
    return f'''"""Parametric PCB enclosure for FreeCAD — generated by kicad-agent.
Run: freecadcmd enclosure_freecad.py   (or paste into FreeCAD console)
Exports enclosure.step beside this script.
"""
import FreeCAD
import Part

board_w, board_d = {p['board_width_mm']}, {p['board_depth_mm']}
wall, clearance = {p['wall_mm']}, {p['clearance_mm']}
standoff, inner_h = {p['standoff_mm']}, {p['inner_height_mm']}
outer_w = board_w + 2 * (wall + clearance)
outer_d = board_d + 2 * (wall + clearance)
mounting_holes = {[(round(h['x'] - p['bbox_origin'][0], 2),
                    round(p['board_depth_mm'] - (h['y'] - p['bbox_origin'][1]), 2))
                   for h in p['mounting_holes']]}

doc = FreeCAD.newDocument("enclosure")
outer = Part.makeBox(outer_w, outer_d, wall + inner_h)
cavity = Part.makeBox(outer_w - 2 * wall, outer_d - 2 * wall, inner_h + 1,
                      FreeCAD.Vector(wall, wall, wall))
base = outer.cut(cavity)
for ref, edge, along, width, height in {[[c['reference'], c['edge'], c['along_mm'], c['width_mm'], c['height_mm']] for c in p.get('cutouts', [])]!r}:
    z = wall + standoff
    if edge == "left":
        tool = Part.makeBox(wall + 2, width, height,
                            FreeCAD.Vector(-1, wall + clearance + along - width / 2, z))
    elif edge == "right":
        tool = Part.makeBox(wall + 2, width, height,
                            FreeCAD.Vector(outer_w - wall - 1, wall + clearance + along - width / 2, z))
    elif edge == "front":
        tool = Part.makeBox(width, wall + 2, height,
                            FreeCAD.Vector(wall + clearance + along - width / 2, -1, z))
    else:
        tool = Part.makeBox(width, wall + 2, height,
                            FreeCAD.Vector(wall + clearance + along - width / 2, outer_d - wall - 1, z))
    base = base.cut(tool)
for hx, hy in mounting_holes:
    boss = Part.makeCylinder(3.0, standoff,
                             FreeCAD.Vector(wall + clearance + hx,
                                            wall + clearance + hy, wall))
    pilot = Part.makeCylinder(1.6, standoff + 1,
                              FreeCAD.Vector(wall + clearance + hx,
                                             wall + clearance + hy, wall))
    base = base.fuse(boss).cut(pilot)
lid = Part.makeBox(outer_w, outer_d, wall,
                   FreeCAD.Vector(outer_w + 10, 0, 0))
lip = Part.makeBox(outer_w - wall, outer_d - wall, 1.5,
                   FreeCAD.Vector(outer_w + 10 + wall / 2, wall / 2, -1.5))
lid = lid.fuse(lip)
Part.show(base, "EnclosureBase")
Part.show(lid, "EnclosureLid")
doc.recompute()
Part.export([doc.EnclosureBase, doc.EnclosureLid], "enclosure.step")
print("enclosure.step written")
'''


def enclosure_fit_check(pcb_path: Path, inner_height_mm: float,
                        standoff_mm: float = 3.0) -> dict:
    geo = board_geometry(pcb_path)
    needed = standoff_mm + 1.6 + geo["max_component_height_mm"]
    tallest = sorted(geo["components"], key=lambda c: -c["height_mm"])[:5]
    return {"fits": needed <= inner_height_mm,
            "needed_inner_height_mm": round(needed, 2),
            "inner_height_mm": inner_height_mm,
            "margin_mm": round(inner_height_mm - needed, 2),
            "tallest_components": tallest,
            "note": "heights are typical by footprint keyword; verify tall parts"}


def cad3d_status() -> dict:
    tools = {}
    for name, binaries in {
            "freecad": ["freecad", "FreeCAD", "freecadcmd"],
            "openscad": ["openscad"],
            "solidcraft": ["solidcraft-cli", "solidcraft.cli", "solidcraft"],
            "blender": ["blender"],
            "kicad_cli": ["kicad-cli"]}.items():
        found = next((shutil.which(b) for b in binaries if shutil.which(b)),
                     None)
        tools[name] = {"installed": bool(found), "path": found}
    return {"tools": tools,
            "note": "STL/OpenSCAD/FreeCAD-script generation works without any "
                    "of these installed; install FreeCAD or SolidCraft for "
                    "parametric editing and STEP export"}


# ------------------------------------------------------------- Blender

def blender_script(pcb_path: Path) -> str:
    """Standalone Blender (bpy) scene script built from scratch:
    board + components + enclosure, materials, camera, render.
    Run: blender --background --python enclosure_blender.py
    """
    geo = board_geometry(pcb_path)
    params = enclosure_params(pcb_path)
    x0, y0 = geo["bbox"][:2]
    comps = []
    for c in geo["components"]:
        if c["height_mm"] <= 0:
            continue
        comps.append((c["reference"],
                      round(c["x"] - x0, 2),
                      round(geo["height_mm"] - (c["y"] - y0), 2),
                      c["width_mm"], c["depth_mm"], c["height_mm"]))
    return f'''"""PCB + enclosure scene for Blender — generated by kicad-agent.
Run headless:  blender --background --python enclosure_blender.py
Renders enclosure_render.png and saves enclosure_scene.blend
beside this script. Units: millimetres (scene scaled to metres
internally by Blender conventions — values kept in mm for clarity,
camera framed accordingly).
"""
import bpy
import math
import os

OUT = os.path.dirname(os.path.abspath(__file__))
BOARD_W, BOARD_D, BOARD_T = {geo["width_mm"]}, {geo["height_mm"]}, 1.6
WALL, CLEARANCE, STANDOFF = {params["wall_mm"]}, {params["clearance_mm"]}, {params["standoff_mm"]}
INNER_H = {params["inner_height_mm"]}
COMPONENTS = {comps!r}  # (ref, x, y, w, d, h) board coordinates

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    return mat

MAT_PCB = material("PCB", (0.02, 0.35, 0.12))
MAT_COMP = material("Component", (0.08, 0.08, 0.1))
MAT_CASE = material("Enclosure", (0.75, 0.77, 0.8))

def box(name, x, y, z, dx, dy, dz, mat):
    bpy.ops.mesh.primitive_cube_add(location=(x + dx / 2, y + dy / 2, z + dz / 2))
    obj = bpy.context.active_object
    obj.name = name
    obj.dimensions = (dx, dy, dz)
    bpy.ops.object.transform_apply(scale=True)
    if mat:
        obj.data.materials.append(mat)
    return obj

# board sits on standoffs inside the enclosure
bx, by, bz = WALL + CLEARANCE, WALL + CLEARANCE, WALL + STANDOFF
box("PCB", bx, by, bz, BOARD_W, BOARD_D, BOARD_T, MAT_PCB)
for ref, x, y, w, d, h in COMPONENTS:
    box(ref, bx + x - w / 2, by + y - d / 2, bz + BOARD_T, w, d, h, MAT_COMP)

outer_w = BOARD_W + 2 * (WALL + CLEARANCE)
outer_d = BOARD_D + 2 * (WALL + CLEARANCE)
# enclosure base: floor + walls (lid placed beside for the render)
box("BaseFloor", 0, 0, 0, outer_w, outer_d, WALL, MAT_CASE)
box("WallFront", 0, 0, WALL, outer_w, WALL, INNER_H, MAT_CASE)
box("WallBack", 0, outer_d - WALL, WALL, outer_w, WALL, INNER_H, MAT_CASE)
box("WallLeft", 0, WALL, WALL, WALL, outer_d - 2 * WALL, INNER_H, MAT_CASE)
box("WallRight", outer_w - WALL, WALL, WALL, WALL, outer_d - 2 * WALL, INNER_H, MAT_CASE)
box("Lid", outer_w + 10, 0, 0, outer_w, outer_d, WALL, MAT_CASE)

# camera + light framed on the assembly
cx, cy = outer_w / 2, outer_d / 2
bpy.ops.object.camera_add(location=(cx + outer_w * 0.9, cy - outer_d * 1.1,
                                    INNER_H + outer_w * 0.8))
cam = bpy.context.active_object
direction = math.atan2(outer_w * 0.9, outer_d * 1.1)
cam.rotation_euler = (math.radians(55), 0, direction)
bpy.context.scene.camera = cam
bpy.ops.object.light_add(type="SUN", location=(cx, cy, 200))
bpy.context.active_object.data.energy = 3

scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE_NEXT"
scene.render.resolution_x, scene.render.resolution_y = 1280, 960
scene.render.filepath = os.path.join(OUT, "enclosure_render.png")
bpy.ops.render.render(write_still=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "enclosure_scene.blend"))
print("Blender scene + render written to", OUT)
'''


def export_blender_scene(pcb_path: Path, output_dir: Path,
                         render: bool = False) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    script = output_dir / "enclosure_blender.py"
    script.write_text(blender_script(pcb_path))
    result = {"script": str(script),
              "run_command": f"blender --background --python {script}",
              "rendered": False}
    blender = shutil.which("blender")
    if render:
        if not blender:
            result["note"] = ("Blender not installed on this machine; "
                              "script is ready to run where it is")
        else:
            import subprocess
            proc = subprocess.run(
                [blender, "--background", "--python", str(script)],
                capture_output=True, text=True, timeout=600)
            result["rendered"] = proc.returncode == 0
            result["render_png"] = str(output_dir / "enclosure_render.png")
            if proc.returncode != 0:
                result["error_tail"] = proc.stderr[-500:]
    return result


# ------------------------------------------------------------- STEP export

def write_step(mesh: Mesh, path: Path, name: str = "enclosure") -> dict:
    """Native STEP AP214 faceted B-rep export (no FreeCAD needed).
    Each triangle becomes a planar ADVANCED_FACE; importable by
    FreeCAD/SolidCraft/most MCAD. Faceted, not analytic surfaces."""
    lines = []
    counter = [0]

    def ent(text):
        counter[0] += 1
        lines.append(f"#{counter[0]}={text};")
        return counter[0]

    points = {}

    def point(p):
        key = tuple(round(v, 4) for v in p)
        if key not in points:
            points[key] = ent(
                f"CARTESIAN_POINT('',({key[0]},{key[1]},{key[2]}))")
        return points[key]

    faces = []
    for a, b, c in mesh.triangles:
        pa, pb, pc = point(a), point(b), point(c)
        loop = ent(f"POLY_LOOP('',(#{pa},#{pb},#{pc}))")
        bound = ent(f"FACE_OUTER_BOUND('',#{loop},.T.)")
        # plane from triangle
        ux, uy, uz = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        vx, vy, vz = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        norm = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
        direction = ent(f"DIRECTION('',({nx/norm:.6f},{ny/norm:.6f},{nz/norm:.6f}))")
        ref_dir = ent(f"DIRECTION('',({ux:.6f},{uy:.6f},{uz:.6f}))") \
            if (ux or uy or uz) else direction
        axis = ent(f"AXIS2_PLACEMENT_3D('',#{pa},#{direction},#{ref_dir})")
        plane = ent(f"PLANE('',#{axis})")
        faces.append(ent(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))
    shell = ent("CLOSED_SHELL('',(" + ",".join(f"#{f}" for f in faces) + "))")
    brep = ent(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")
    # units + representation scaffolding
    length_unit = ent("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    angle_unit = ent("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid_angle = ent("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    uncertainty = ent(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.01),"
                      f"#{length_unit},'DISTANCE_ACCURACY_VALUE','')")
    context = ent(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
                  f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{uncertainty}))"
                  f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{length_unit},"
                  f"#{angle_unit},#{solid_angle}))REPRESENTATION_CONTEXT"
                  f"('Context #1','3D Context with UNIT and UNCERTAINTY'))")
    origin = ent("CARTESIAN_POINT('',(0.,0.,0.))")
    zdir = ent("DIRECTION('',(0.,0.,1.))")
    xdir = ent("DIRECTION('',(1.,0.,0.))")
    placement = ent(f"AXIS2_PLACEMENT_3D('',#{origin},#{zdir},#{xdir})")
    representation = ent(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{name}',"
                         f"(#{placement},#{brep}),#{context})")
    product = ent(f"PRODUCT('{name}','{name}','',())")
    formation = ent(f"PRODUCT_FORMATION_WITH_SPECIFIED_SOURCE('','',#{product},.MADE.)")
    prop_def = ent(f"PROPERTY_DEFINITION('shape','',#{formation})")
    ent(f"SHAPE_DEFINITION_REPRESENTATION(#{prop_def},#{representation})")
    header = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('kicad-agent faceted B-rep'),'2;1');",
        f"FILE_NAME('{name}.step','2026-12-13T00:00:00',('kicad-agent'),"
        "('kicad-agent'),'kicad-agent','','');",
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(header + lines + ["ENDSEC;", "END-ISO-10303-21;", ""]))
    return {"path": str(path), "faces": len(faces),
            "bytes": path.stat().st_size,
            "note": "faceted B-rep (planar triangle faces); use the FreeCAD "
                    "script for analytic parametric solids"}


def export_enclosure_step(pcb_path: Path, output: Path, **kwargs) -> dict:
    """Generate enclosure geometry and write it as native STEP."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        result = generate_enclosure(pcb_path, Path(td), **kwargs)
        # rebuild base mesh via STL triangles is lossy; instead re-derive
        # from the generated STL file (binary) for exact same geometry
        stl = Path(result["files"]["base_stl"]["path"]).read_bytes()
        count = struct.unpack("<I", stl[80:84])[0]
        mesh = Mesh()
        offset = 84
        for _ in range(count):
            vals = struct.unpack("<12fH", stl[offset:offset + 50])
            mesh.triangles.append((vals[3:6], vals[6:9], vals[9:12]))
            offset += 50
        step = write_step(mesh, output, "enclosure_base")
        return {**step, "parameters": result["parameters"]}
