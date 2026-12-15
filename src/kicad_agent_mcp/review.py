"""Deterministic design review, BOM and schematic<->PCB cross-checks.

These heuristics run headless on the files alone. They complement —
never replace — KiCad ERC/DRC. Every finding carries a stable rule id,
severity and evidence so an agent can act on it without guessing.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import kicad_files as kf

POWER_NET_RE = re.compile(r"^(\+?\d+(\.\d+)?V|VCC|VDD|VBUS|VIN|VOUT|3V3|5V|GND|AGND|DGND|PGND|VSS)", re.I)
GENERIC_VALUE_RE = re.compile(r"^(R|C|L|D|Q|U|LED|SW|J|TP|F|Y|X|FB|RV)\??$", re.I)


def _finding(rule: str, severity: str, message: str, evidence: dict | None = None) -> dict:
    return {"rule": rule, "severity": severity, "message": message, "evidence": evidence or {}}


def review_schematic(path: Path) -> list[dict]:
    root = kf.read_sexpr(path)
    comps = [c for c in kf.schematic_components(root)]
    real = [c for c in comps if not c["reference"].startswith("#")]
    findings: list[dict] = []

    refs = [c["reference"] for c in real]
    for ref, count in Counter(refs).items():
        if count > 1 and not ref.endswith("?"):
            units = [c for c in real if c["reference"] == ref]
            if len({c["unit"] for c in units}) != count:
                findings.append(_finding("SCH-001", "error",
                    f"Duplicate reference {ref} on {count} symbols (not distinct units)",
                    {"reference": ref, "count": count}))
    unannotated = [r for r in refs if r.endswith("?")]
    if unannotated:
        findings.append(_finding("SCH-002", "error",
            f"{len(unannotated)} unannotated component(s): {sorted(set(unannotated))} — run annotate",
            {"references": sorted(set(unannotated))}))
    no_fp = [c["reference"] for c in real if c["on_board"] and not c["footprint"]]
    if no_fp:
        findings.append(_finding("SCH-003", "error",
            f"On-board components without a footprint: {no_fp}", {"references": no_fp}))
    no_value = [c["reference"] for c in real
                if not c["value"] or GENERIC_VALUE_RE.match(c["value"].strip())]
    if no_value:
        findings.append(_finding("SCH-004", "warning",
            f"Components with missing/generic value: {no_value} — BOM will be ambiguous",
            {"references": no_value}))
    no_ds = [c["reference"] for c in real
             if c["reference"][:1].upper() in "UQ" and c["datasheet"] in ("", "~")]
    if no_ds:
        findings.append(_finding("SCH-005", "warning",
            f"ICs/transistors without a datasheet link: {no_ds}", {"references": no_ds}))
    labels = kf.schematic_summary(path)["labels"]
    label_counts = Counter(l["net"] for l in labels if l["net"])
    singletons = [n for n, c in label_counts.items() if c == 1 and not POWER_NET_RE.match(n)]
    if singletons:
        findings.append(_finding("SCH-006", "warning",
            f"Net labels used only once (possible typo / dangling net): {sorted(singletons)}",
            {"nets": sorted(singletons)}))
    caps = [c for c in real if c["reference"].upper().startswith("C")]
    ics = [c for c in real if c["reference"].upper().startswith("U")]
    if ics and not caps:
        findings.append(_finding("SCH-007", "warning",
            "ICs present but no capacitors at all — check decoupling", {}))
    dnp = [c["reference"] for c in real if c["dnp"]]
    if dnp:
        findings.append(_finding("SCH-008", "info", f"DNP components: {dnp}", {"references": dnp}))
    if not real:
        findings.append(_finding("SCH-000", "warning", "Schematic has no components", {}))
    return findings


def review_pcb(path: Path) -> list[dict]:
    root = kf.read_sexpr(path)
    summary = kf.pcb_summary(path, include_pads=True)
    findings: list[dict] = []
    fps = summary["footprints"]
    refs = [f["reference"] for f in fps if not f["reference"].startswith("#")]
    for ref, count in Counter(refs).items():
        if count > 1:
            findings.append(_finding("PCB-001", "error",
                f"Duplicate footprint reference {ref} x{count}", {"reference": ref}))
    if not summary["board_outline"].get("present"):
        findings.append(_finding("PCB-002", "error",
            "No board outline on Edge.Cuts — fab house cannot cut this board", {}))
    else:
        o = summary["board_outline"]
        outside = [f["reference"] for f in fps
                   if not (o["min_x"] <= f["x"] <= o["max_x"] and o["min_y"] <= f["y"] <= o["max_y"])]
        if outside:
            findings.append(_finding("PCB-003", "error",
                f"Footprints outside board outline: {outside}", {"references": outside}))
    # Overlapping footprint origins (courtyard check needs geometry; origin
    # proximity is a cheap, honest proxy flagged as such).
    for i, a in enumerate(fps):
        for b in fps[i + 1:]:
            if a["layer"] == b["layer"] and abs(a["x"] - b["x"]) < 1.0 and abs(a["y"] - b["y"]) < 1.0:
                findings.append(_finding("PCB-004", "warning",
                    f"{a['reference']} and {b['reference']} origins within 1mm on {a['layer']} — likely overlap",
                    {"a": a["reference"], "b": b["reference"]}))
    # Nets: pads per net, unrouted-ish nets (pads but no tracks/zones)
    pad_nets: Counter = Counter()
    for f in fps:
        for pad in f.get("pads", []):
            if pad["net"]:
                pad_nets[pad["net"]] += 1
    track_nets = {t["net"] for t in kf.tracks(root, limit=100000)}
    zone_nets = set()
    from .sexpr import child as _child, children as _children
    for z in _children(root, "zone"):
        nn = _child(z, "net_name")
        if nn and len(nn) > 1:
            zone_nets.add(str(nn[1]))
    single_pad = [n for n, c in pad_nets.items() if c == 1]
    if single_pad:
        findings.append(_finding("PCB-005", "warning",
            f"Nets connected to a single pad (unconnected?): {sorted(single_pad)}",
            {"nets": sorted(single_pad)}))
    # True airwires via geometric connectivity (islands per net)
    try:
        from . import geometry as _geometry
        conn = _geometry.connectivity(path)
        airwire_nets = {n["net"]: n for n in conn["nets"] if n["airwires"] > 0}
    except Exception as exc:  # fail closed: no evidence != pass
        airwire_nets = {}
        conn = None
        findings.append(_finding("PCB-006", "error",
            f"connectivity check could not run: {exc} — "
            "airwire status unverified", {}))
    if airwire_nets:
        findings.append(_finding("PCB-006", "error",
            f"{conn['total_airwires']} airwire(s) remaining on "
            f"{sorted(airwire_nets)} — nets are not fully connected",
            {"nets": sorted(airwire_nets),
             "airwires": {n: airwire_nets[n]["airwires"] for n in airwire_nets},
             "unconnected_groups": {n: airwire_nets[n]["unconnected_groups"]
                                    for n in airwire_nets}}))
    # Clearance DRC-lite (different-net copper too close / shorting)
    try:
        from . import geometry as _geometry
        clearance = _geometry.clearance_check(path, 0.2)
        shorts = [v for v in clearance["violations"] if v["gap_mm"] <= 0.001]
        if shorts:
            findings.append(_finding("PCB-010", "error",
                f"{len(shorts)} copper short(s) between different nets "
                f"(gap ~0mm): {[(v['a'], v['b']) for v in shorts[:5]]}",
                {"violations": shorts[:20]}))
        elif clearance["violations"]:
            findings.append(_finding("PCB-010", "warning",
                f"{clearance['violation_count']} clearance violation(s) < 0.2mm "
                f"(DRC-lite): {[(v['a'], v['b'], v['gap_mm']) for v in clearance['violations'][:5]]}",
                {"violations": clearance["violations"][:20]}))
    except Exception as exc:  # fail closed
        findings.append(_finding("PCB-010", "error",
            f"clearance check could not run: {exc} — "
            "clearance status unverified", {}))
    no_net_pads = sum(1 for f in fps for p in f.get("pads", [])
                      if not p["net"] and p["number"])
    if no_net_pads:
        findings.append(_finding("PCB-007", "info",
            f"{no_net_pads} pad(s) have no net assigned", {"count": no_net_pads}))
    if summary["zone_count"] == 0 and any(POWER_NET_RE.match(n) and "GND" in n.upper()
                                          for n in pad_nets):
        findings.append(_finding("PCB-008", "warning",
            "Ground net present but no copper zone — consider a GND pour", {}))
    if not summary["silkscreen_texts"]:
        findings.append(_finding("PCB-009", "info",
            "No silkscreen text (board name / revision / polarity marks)", {}))
    return findings


def cross_check(sch_path: Path, pcb_path: Path) -> list[dict]:
    sch = kf.schematic_components(kf.read_sexpr(sch_path))
    pcb = kf.pcb_footprints(kf.read_sexpr(pcb_path))
    findings: list[dict] = []
    sch_refs = {c["reference"]: c for c in sch
                if c["on_board"] and not c["reference"].startswith("#")}
    pcb_refs = {f["reference"]: f for f in pcb
                if not f["reference"].startswith("#")
                and "exclude_from_bom" not in f.get("attr", "")
                and "MountingHole" not in f.get("lib_id", "")}
    only_sch = sorted(set(sch_refs) - set(pcb_refs))
    only_pcb = sorted(set(pcb_refs) - set(sch_refs))
    if only_sch:
        findings.append(_finding("X-001", "error",
            f"In schematic, missing on PCB: {only_sch} — update PCB from schematic",
            {"references": only_sch}))
    if only_pcb:
        findings.append(_finding("X-002", "warning",
            f"On PCB, not in schematic: {only_pcb}", {"references": only_pcb}))
    for ref in sorted(set(sch_refs) & set(pcb_refs)):
        s, p = sch_refs[ref], pcb_refs[ref]
        if s["footprint"] and p["lib_id"] and s["footprint"] != p["lib_id"]:
            findings.append(_finding("X-003", "warning",
                f"{ref}: schematic footprint {s['footprint']} != PCB {p['lib_id']}",
                {"reference": ref}))
        if s["value"] and p["value"] and s["value"] != p["value"]:
            findings.append(_finding("X-004", "info",
                f"{ref}: value differs sch={s['value']} pcb={p['value']}", {"reference": ref}))
    return findings


def design_review(sch_path: Path | None, pcb_path: Path | None) -> dict:
    findings: list[dict] = []
    if sch_path:
        findings += review_schematic(sch_path)
    if pcb_path:
        findings += review_pcb(pcb_path)
    if sch_path and pcb_path:
        findings += cross_check(sch_path, pcb_path)
    counts = Counter(f["severity"] for f in findings)
    verdict = "fail" if counts.get("error") else ("warning" if counts.get("warning") else "pass")
    return {
        "verdict": verdict,
        "counts": {"error": counts.get("error", 0), "warning": counts.get("warning", 0),
                   "info": counts.get("info", 0)},
        "findings": findings,
        "note": "Headless heuristics only — run ERC/DRC (kicad-cli) for the authoritative check.",
    }


# ---------------------------------------------------------------- BOM

def bom_rows(sch_path: Path, group: bool = True) -> list[dict]:
    comps = [c for c in kf.schematic_components(kf.read_sexpr(sch_path))
             if c["in_bom"] and not c["reference"].startswith("#")]
    if not group:
        return [{
            "reference": c["reference"], "value": c["value"], "footprint": c["footprint"],
            "lib_id": c["lib_id"], "datasheet": c["datasheet"],
            "mpn": c["fields"].get("MPN", ""), "lcsc": c["fields"].get("LCSC", ""),
            "dnp": c["dnp"], "quantity": 1,
        } for c in sorted(comps, key=lambda c: c["reference"])]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for c in comps:
        key = (c["value"], c["footprint"], c["lib_id"], c["fields"].get("MPN", ""))
        groups[key].append(c)
    rows = []
    for (value, footprint, lib_id, mpn), members in sorted(groups.items()):
        rows.append({
            "references": ",".join(sorted(m["reference"] for m in members)),
            "value": value, "footprint": footprint, "lib_id": lib_id,
            "mpn": mpn, "lcsc": members[0]["fields"].get("LCSC", ""),
            "datasheet": members[0]["datasheet"],
            "dnp": any(m["dnp"] for m in members),
            "quantity": len(members),
        })
    return rows


def bom_csv(rows: list[dict]) -> str:
    if not rows:
        return "references,value,footprint,quantity\n"
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def bom_health(sch_path: Path) -> dict:
    rows = bom_rows(sch_path, group=False)
    issues = []
    for r in rows:
        if not r["footprint"]:
            issues.append({"reference": r["reference"], "issue": "no footprint"})
        if not r["value"] or GENERIC_VALUE_RE.match(r["value"].strip()):
            issues.append({"reference": r["reference"], "issue": "generic/missing value"})
        if not r["mpn"] and not r["lcsc"]:
            issues.append({"reference": r["reference"],
                           "issue": "no MPN/LCSC — not orderable as-is"})
    orderable = len(rows) - len({i["reference"] for i in issues
                                  if "not orderable" in i["issue"]})
    return {
        "line_items": len(bom_rows(sch_path)),
        "total_parts": len(rows),
        "orderable_parts": orderable,
        "issues": issues,
        "ready_to_order": bool(rows) and not issues,
    }
