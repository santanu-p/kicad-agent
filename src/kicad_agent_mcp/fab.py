"""Fab design-rule presets (JLCPCB / PCBWay / generic).

Values are conservative standard-process capabilities of the kind the
fabs publish in their capability / design-rule pages (accessed from
memory of those published tables, 2025-2026 era), rounded to sane
design values rather than absolute process minima. Fabs revise
capabilities and charge extra below certain thresholds, and limits
depend on layers / copper weight / finish — ALWAYS verify against
the fab's current published capability page before ordering. The
preset is a starting point for net classes + board design rules,
not a guarantee of manufacturability.

Applying a preset writes:
- the Default net class in .kicad_pro net_settings (recommended
  track/clearance/via, not the bare minima), preserving other
  classes, assignments and patterns;
- board.design_settings.rules minima (min track/clearance/via/drill/
  annular/copper-edge) so KiCad DRC flags violations of fab limits;
- optionally a Power net class (only when requested).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

# min_* = published-ish standard-process capability floor (mm).
# recommended_* = what the Default net class is set to (comfortable,
# yield-friendly, not the floor). power_* = optional Power class.
PRESETS = {
    "jlcpcb_standard": {
        "fab": "JLCPCB",
        "description": "JLCPCB standard 1-2 layer, 1oz copper, HASL/ENIG. "
                       "Verify current limits at jlcpcb.com/capabilities.",
        "min_track_width_mm": 0.127,
        "min_clearance_mm": 0.127,
        "min_via_diameter_mm": 0.45,
        "min_via_drill_mm": 0.2,
        "min_annular_ring_mm": 0.13,
        "min_copper_edge_clearance_mm": 0.2,
        "min_hole_to_hole_mm": 0.5,
        "recommended_track_width_mm": 0.25,
        "recommended_clearance_mm": 0.2,
        "recommended_via_diameter_mm": 0.6,
        "recommended_via_drill_mm": 0.3,
        "power_track_width_mm": 0.6,
        "power_clearance_mm": 0.25,
    },
    "jlcpcb_4layer": {
        "fab": "JLCPCB",
        "description": "JLCPCB 4-layer standard (impedance stackups "
                       "available). Verify current limits/stackup at "
                       "jlcpcb.com/capabilities.",
        "min_track_width_mm": 0.09,
        "min_clearance_mm": 0.09,
        "min_via_diameter_mm": 0.4,
        "min_via_drill_mm": 0.2,
        "min_annular_ring_mm": 0.1,
        "min_copper_edge_clearance_mm": 0.2,
        "min_hole_to_hole_mm": 0.5,
        "recommended_track_width_mm": 0.2,
        "recommended_clearance_mm": 0.15,
        "recommended_via_diameter_mm": 0.5,
        "recommended_via_drill_mm": 0.25,
        "power_track_width_mm": 0.6,
        "power_clearance_mm": 0.25,
    },
    "pcbway_standard": {
        "fab": "PCBWay",
        "description": "PCBWay standard 1-2 layer, 1oz copper. Verify "
                       "current limits at pcbway.com (PCB capabilities).",
        "min_track_width_mm": 0.1,
        "min_clearance_mm": 0.1,
        "min_via_diameter_mm": 0.4,
        "min_via_drill_mm": 0.2,
        "min_annular_ring_mm": 0.1,
        "min_copper_edge_clearance_mm": 0.2,
        "min_hole_to_hole_mm": 0.5,
        "recommended_track_width_mm": 0.25,
        "recommended_clearance_mm": 0.2,
        "recommended_via_diameter_mm": 0.6,
        "recommended_via_drill_mm": 0.3,
        "power_track_width_mm": 0.6,
        "power_clearance_mm": 0.25,
    },
    "generic_conservative": {
        "fab": "generic",
        "description": "Conservative rules almost any fab can build "
                       "(0.2mm class). Use when the fab is undecided.",
        "min_track_width_mm": 0.2,
        "min_clearance_mm": 0.2,
        "min_via_diameter_mm": 0.6,
        "min_via_drill_mm": 0.3,
        "min_annular_ring_mm": 0.15,
        "min_copper_edge_clearance_mm": 0.3,
        "min_hole_to_hole_mm": 0.6,
        "recommended_track_width_mm": 0.3,
        "recommended_clearance_mm": 0.25,
        "recommended_via_diameter_mm": 0.8,
        "recommended_via_drill_mm": 0.4,
        "power_track_width_mm": 0.8,
        "power_clearance_mm": 0.3,
    },
}

CAVEAT = ("Preset values are conservative standard-process figures of the "
          "kind fabs publish; capabilities change and depend on layers/"
          "copper/finish. Verify against the fab's current capability "
          "page before ordering.")


def list_presets() -> dict:
    return {"presets": {name: dict(p) for name, p in PRESETS.items()},
            "caveat": CAVEAT}


def _preset(name: str) -> tuple[str, dict]:
    key = str(name).lower().replace("-", "_").replace(" ", "_")
    aliases = {"jlcpcb": "jlcpcb_standard", "jlc": "jlcpcb_standard",
               "pcbway": "pcbway_standard", "generic": "generic_conservative"}
    key = aliases.get(key, key)
    if key not in PRESETS:
        raise ValueError(f"unknown fab preset {name!r}; "
                         f"available: {sorted(PRESETS)}")
    return key, PRESETS[key]


def apply_preset(project_path: Path, preset_name: str, dry_run: bool = False,
                 add_power_class: bool = False) -> dict:
    """Write preset rules into a .kicad_pro (Default class + DRC minima).

    Other net classes / assignments / patterns are preserved.
    """
    from . import netclasses
    key, preset = _preset(preset_name)
    project_path = Path(project_path)
    data = json.loads(project_path.read_text()) if project_path.exists() else {}
    before_classes = netclasses.read_project_classes(project_path) \
        if project_path.exists() else []

    classes = copy.deepcopy(before_classes)
    default = next((c for c in classes if c["name"] == "Default"), None)
    if default is None:
        default = dict(netclasses.DEFAULT_CLASS)
        classes.insert(0, default)
    default.update({
        "track_width_mm": preset["recommended_track_width_mm"],
        "clearance_mm": preset["recommended_clearance_mm"],
        "via_diameter_mm": preset["recommended_via_diameter_mm"],
        "via_drill_mm": preset["recommended_via_drill_mm"],
    })
    if add_power_class:
        power = next((c for c in classes if c["name"] == "Power"), None)
        if power is None:
            power = {**netclasses.DEFAULT_CLASS, "name": "Power",
                     "nets": [], "patterns": []}
            classes.append(power)
        power.update({
            "track_width_mm": preset["power_track_width_mm"],
            "clearance_mm": preset["power_clearance_mm"],
            "via_diameter_mm": preset["recommended_via_diameter_mm"],
            "via_drill_mm": preset["recommended_via_drill_mm"],
        })

    rules = {
        "min_clearance": preset["min_clearance_mm"],
        "min_track_width": preset["min_track_width_mm"],
        "min_via_diameter": preset["min_via_diameter_mm"],
        "min_through_hole_diameter": preset["min_via_drill_mm"],
        "min_via_annular_width": preset["min_annular_ring_mm"],
        "min_copper_edge_clearance": preset["min_copper_edge_clearance_mm"],
        "min_hole_clearance": preset["min_hole_to_hole_mm"],
    }
    summary = {"preset": key, "fab": preset["fab"],
               "project": str(project_path),
               "default_class": {k: default[k] for k in
                                 ("track_width_mm", "clearance_mm",
                                  "via_diameter_mm", "via_drill_mm")},
               "board_rules_minima": rules,
               "preserved_classes": [c["name"] for c in classes
                                     if c["name"] != "Default"],
               "caveat": CAVEAT}
    if dry_run:
        return {"dry_run": True, "would_write": str(project_path), **summary}

    netclasses.apply_to_project_data(data, classes)
    design = data.setdefault("board", {}).setdefault("design_settings", {})
    design.setdefault("rules", {}).update(rules)
    from . import kicad_files as kf
    written = kf.write_text(project_path, json.dumps(data, indent=2) + "\n",
                            backup=project_path.exists())
    return {**summary, **written,
            "classes": netclasses.read_project_classes(project_path)}
