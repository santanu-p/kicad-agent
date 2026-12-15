"""Visual verification: rasterize the PCB to PNG (stdlib only) and
run sanity checks an agent can act on without eyeballs."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

from . import geometry, kicad_files as kf

COLORS = {
    "bg": (24, 60, 36), "outline": (240, 240, 240),
    "F.Cu": (220, 60, 60), "B.Cu": (60, 90, 220),
    "pad": (230, 200, 90), "via": (200, 200, 200),
    "silk": (255, 255, 255), "zone": (40, 110, 60),
}


def _png(width: int, height: int, pixels: bytearray) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + bytes(pixels[y * width * 3:(y + 1) * width * 3])
                   for y in range(height))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6))
            + chunk(b"IEND", b""))


def render_pcb_png(pcb_path: Path, output: Path,
                   width_px: int = 1100) -> dict:
    if not (100 <= int(width_px) <= 4000):
        raise ValueError("width_px must be between 100 and 4000")
    model = geometry.board_model(pcb_path)
    summary = kf.pcb_summary(pcb_path, include_pads=True)
    outline = summary.get("board_outline") or {}
    if outline.get("present"):
        min_x, min_y = outline["min_x"], outline["min_y"]
        max_x, max_y = outline["max_x"], outline["max_y"]
    else:
        min_x, min_y, max_x, max_y = 0, 0, 50, 50
    margin = 4.0
    span_x = (max_x - min_x) + 2 * margin
    span_y = (max_y - min_y) + 2 * margin
    scale = width_px / span_x
    height_px = max(50, int(span_y * scale))
    pixels = bytearray(bytes(COLORS["bg"]) * width_px * height_px)

    def put(x_mm, y_mm, color, radius_px=0):
        cx = int((x_mm - min_x + margin) * scale)
        cy = int((y_mm - min_y + margin) * scale)
        for dy in range(-radius_px, radius_px + 1):
            for dx in range(-radius_px, radius_px + 1):
                if dx * dx + dy * dy > radius_px * radius_px + radius_px:
                    continue
                x, y = cx + dx, cy + dy
                if 0 <= x < width_px and 0 <= y < height_px:
                    i = (y * width_px + x) * 3
                    pixels[i:i + 3] = bytes(color)

    def line(x1, y1, x2, y2, color, width_mm=0.25):
        steps = max(2, int(max(abs(x2 - x1), abs(y2 - y1)) * scale * 2))
        radius = max(0, int(width_mm * scale / 2))
        for i in range(steps + 1):
            put(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps,
                color, radius)

    for zone in model.get("zones", []):
        pts = zone.get("pts") or []
        for a, b in zip(pts, pts[1:] + pts[:1]):
            line(a[0], a[1], b[0], b[1], COLORS["zone"], 0.3)
    for seg in model.get("segments", []):
        line(seg["x1"], seg["y1"], seg["x2"], seg["y2"],
             COLORS.get(seg["layer"], COLORS["F.Cu"]), seg.get("width", 0.25))
    for pad in model.get("pads", []):
        put(pad["x"], pad["y"], COLORS["pad"],
            max(1, int(min(pad.get("w", 1), pad.get("h", 1)) * scale / 2)))
    for via in model.get("vias", []):
        put(via["x"], via["y"], COLORS["via"],
            max(1, int(via.get("size", 0.8) * scale / 2)))
    for (x1, y1), (x2, y2) in [((min_x, min_y), (max_x, min_y)),
                               ((max_x, min_y), (max_x, max_y)),
                               ((max_x, max_y), (min_x, max_y)),
                               ((min_x, max_y), (min_x, min_y))]:
        line(x1, y1, x2, y2, COLORS["outline"], 0.2)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(_png(width_px, height_px, pixels))
    return {"path": str(output), "width_px": width_px,
            "height_px": height_px, "bytes": output.stat().st_size,
            "segments_drawn": len(model.get("segments", [])),
            "pads_drawn": len(model.get("pads", []))}


def visual_check(pcb_path: Path, output_dir: Path) -> dict:
    """Render PNG+SVG and run visual sanity checks."""
    output_dir.mkdir(parents=True, exist_ok=True)
    png = render_pcb_png(pcb_path, output_dir / "board.png")
    svg_path = output_dir / "board.svg"
    svg_path.write_text(geometry.render_svg(pcb_path))
    summary = kf.pcb_summary(pcb_path, include_pads=True)
    outline = summary.get("board_outline") or {}
    warnings = []
    if not outline.get("present"):
        warnings.append("no board outline — render used fallback bounds")
    if summary["track_segment_count"] == 0:
        warnings.append("no tracks routed yet")
    if outline.get("present"):
        for fp in summary["footprints"]:
            if not (outline["min_x"] - 2 <= fp["x"] <= outline["max_x"] + 2
                    and outline["min_y"] - 2 <= fp["y"] <= outline["max_y"] + 2):
                warnings.append(f"{fp['reference']} is outside the board outline")
    return {"png": png, "svg": str(svg_path),
            "board_mm": [outline.get("width_mm"), outline.get("height_mm")],
            "footprints": summary["footprint_count"],
            "tracks": summary["track_segment_count"],
            "warnings": warnings,
            "verdict": "pass" if not warnings else "review",
            "note": "open board.png/board.svg to eyeball placement, "
                    "routing and silkscreen before manufacturing"}
