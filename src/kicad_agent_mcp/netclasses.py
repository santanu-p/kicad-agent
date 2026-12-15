"""Net classes: .kicad_pro net_settings read/write + net resolution.

A net class bundles routing rules (track width, clearance, via size,
diff-pair geometry) for a set of nets. Spec format:

  "net_classes": [
    {"name": "Power", "nets": ["VIN", "VOUT_5V"], "track_width_mm": 0.6,
     "clearance_mm": 0.25, "via_diameter_mm": 0.9, "via_drill_mm": 0.5},
    {"name": "Diff", "patterns": ["USB_*"], "track_width_mm": 0.2,
     "clearance_mm": 0.15, "diff_pair_width_mm": 0.2, "diff_pair_gap_mm": 0.15}
  ]

Written into the project as KiCad net_settings classes +
netclass_assignments (explicit nets) + netclass_patterns (wildcards),
and emitted into Specctra DSN as per-class rules so Freerouting routes
power nets fat and diff pairs tight in the same run.
"""
from __future__ import annotations

import fnmatch
import json
from pathlib import Path

DEFAULT_CLASS = {
    "name": "Default", "track_width_mm": 0.25, "clearance_mm": 0.2,
    "via_diameter_mm": 0.8, "via_drill_mm": 0.4,
    "diff_pair_width_mm": 0.2, "diff_pair_gap_mm": 0.25,
    "nets": [], "patterns": [],
}


def normalize(classes: list[dict] | None) -> list[dict]:
    out = []
    for cls in classes or []:
        cls = dict(cls)
        if "track_width_mm" not in cls and "width_mm" in cls:
            cls["track_width_mm"] = cls.pop("width_mm")  # documented alias
        merged = {**DEFAULT_CLASS, **cls}
        merged["nets"] = list(cls.get("nets") or [])
        merged["patterns"] = list(cls.get("patterns") or [])
        out.append(merged)
    return out


def resolve(net_name: str, classes: list[dict]) -> dict:
    """Class governing a net: explicit assignment > pattern > Default."""
    for cls in classes:
        if net_name in cls.get("nets", []):
            return cls
    for cls in classes:
        if any(fnmatch.fnmatch(net_name, pat) for pat in cls.get("patterns", [])):
            return cls
    for cls in classes:
        if cls["name"] == "Default":
            return cls
    return dict(DEFAULT_CLASS)


def _kicad_class(cls: dict, priority: int) -> dict:
    return {
        "bus_width": 12,
        "clearance": cls["clearance_mm"],
        "diff_pair_gap": cls["diff_pair_gap_mm"],
        "diff_pair_via_gap": 0.25,
        "diff_pair_width": cls["diff_pair_width_mm"],
        "line_style": 0,
        "microvia_diameter": 0.3,
        "microvia_drill": 0.1,
        "name": cls["name"],
        "pcb_color": "rgba(0, 0, 0, 0.000)",
        "priority": priority,
        "schematic_color": "rgba(0, 0, 0, 0.000)",
        "track_width": cls["track_width_mm"],
        "via_diameter": cls["via_diameter_mm"],
        "via_drill": cls["via_drill_mm"],
        "wire_width": 6,
    }


def apply_to_project_data(data: dict, classes: list[dict]) -> dict:
    classes = normalize(classes)
    if not any(c["name"] == "Default" for c in classes):
        classes = [dict(DEFAULT_CLASS)] + classes
    settings = data.setdefault("net_settings", {})
    settings["classes"] = [
        _kicad_class(cls, 2147483647 if cls["name"] == "Default" else i)
        for i, cls in enumerate(classes)]
    assignments = {}
    patterns = []
    for cls in classes:
        for net in cls["nets"]:
            assignments[net] = cls["name"]
        for pat in cls["patterns"]:
            patterns.append({"netclass": cls["name"], "pattern": pat})
    settings["netclass_assignments"] = assignments or None
    settings["netclass_patterns"] = patterns
    settings.setdefault("meta", {"version": 4})
    return data


def read_project_classes(pro_path: Path) -> list[dict]:
    try:
        data = json.loads(Path(pro_path).read_text())
    except Exception:
        return [dict(DEFAULT_CLASS)]
    settings = data.get("net_settings") or {}
    assignments = settings.get("netclass_assignments") or {}
    patterns = settings.get("netclass_patterns") or []
    classes = []
    for cls in settings.get("classes") or []:
        classes.append({
            "name": cls.get("name", "Default"),
            "track_width_mm": cls.get("track_width", 0.25),
            "clearance_mm": cls.get("clearance", 0.2),
            "via_diameter_mm": cls.get("via_diameter", 0.8),
            "via_drill_mm": cls.get("via_drill", 0.4),
            "diff_pair_width_mm": cls.get("diff_pair_width", 0.2),
            "diff_pair_gap_mm": cls.get("diff_pair_gap", 0.25),
            "nets": sorted(n for n, c in assignments.items() if c == cls.get("name")),
            "patterns": [p["pattern"] for p in patterns
                         if p.get("netclass") == cls.get("name")],
        })
    return classes or [dict(DEFAULT_CLASS)]


def write_project_classes(pro_path: Path, classes: list[dict]) -> list[dict]:
    pro_path = Path(pro_path)
    data = json.loads(pro_path.read_text()) if pro_path.exists() else {}
    apply_to_project_data(data, classes)
    backup = None
    if pro_path.exists():
        from . import kicad_files as kf
        backup = kf.write_text(pro_path, json.dumps(data, indent=2) + "\n",
                               backup=True).get("backup")
    else:
        pro_path.write_text(json.dumps(data, indent=2) + "\n")
    return {"classes": read_project_classes(pro_path), "backup": backup,
            "project": str(pro_path)}


def classes_for_pcb(pcb_path: Path) -> list[dict]:
    """Net classes from the sibling .kicad_pro, if any."""
    pro = Path(pcb_path).with_suffix(".kicad_pro")
    if pro.exists():
        return read_project_classes(pro)
    return [dict(DEFAULT_CLASS)]
