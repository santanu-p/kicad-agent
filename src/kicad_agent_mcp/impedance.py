"""Transmission-line impedance calculator (approximate, closed-form).

Microstrip: Hammerstad-Jensen effective permittivity + Wheeler/HJ
characteristic impedance, with a first-order copper-thickness width
correction. Stripline (symmetric): IPC-2141 closed form.
Differential microstrip: IPC-2141 coupling correction on the
single-ended Z0.

These are design-exploration estimates, typically within a few ohms
of a field solver for ordinary FR4 geometries. They ignore solder
mask, surface roughness, dispersion, etch profile (trapezoid),
resin/glass weave variation and frequency-dependent er. For
controlled-impedance orders, use the fab's stackup table / impedance
calculator and say so — never present these numbers as fab-verified.
"""
from __future__ import annotations

import math

C_MM_PER_PS = 0.299792458  # speed of light, mm/ps


def _microstrip_z0(width_mm: float, height_mm: float, er: float,
                   thickness_mm: float) -> tuple[float, float]:
    """(Z0 ohm, eps_eff) for microstrip over a ground plane."""
    # thickness correction: effective width grows with copper thickness
    # (Hammerstad): dw = (t/pi) * ln(4*pi*w/t + 1), capped for sanity
    if thickness_mm > 0:
        dw = (thickness_mm / math.pi) * math.log(
            4 * math.pi * width_mm / thickness_mm + 1)
        w = width_mm + min(dw, 0.5 * width_mm)
    else:
        w = width_mm
    u = w / height_mm
    eps_eff = (er + 1) / 2 + (er - 1) / 2 * (1 + 12 / u) ** -0.5
    if u < 1:
        eps_eff += (er - 1) / 2 * 0.04 * (1 - u) ** 2
        z0 = 60 / math.sqrt(eps_eff) * math.log(8 / u + u / 4)
    else:
        z0 = (120 * math.pi / (math.sqrt(eps_eff)
                               * (u + 1.393 + 0.667 * math.log(u + 1.444))))
    return z0, eps_eff


def _stripline_z0(width_mm: float, plane_sep_mm: float, er: float,
                  thickness_mm: float) -> tuple[float, float]:
    """(Z0, eps_eff=er) symmetric stripline, IPC-2141 form.

    plane_sep_mm is the full plane-to-plane separation (trace centered).
    """
    b = plane_sep_mm
    z0 = (60 / math.sqrt(er)) * math.log(
        4 * b / (0.67 * math.pi * (0.8 * width_mm + thickness_mm)))
    return z0, er


_STRUCTURES = ("microstrip", "stripline")


def _z0(structure, width_mm, height_mm, er, thickness_mm):
    if structure == "microstrip":
        return _microstrip_z0(width_mm, height_mm, er, thickness_mm)
    return _stripline_z0(width_mm, height_mm, er, thickness_mm)


def _diff_z0(z0_single: float, spacing_mm: float, height_mm: float,
             structure: str) -> float:
    """Differential impedance from single-ended Z0 (IPC-2141 coupling).

    spacing_mm is edge-to-edge gap. For stripline the coupling term
    uses half the plane separation as the effective height.
    """
    h = height_mm if structure == "microstrip" else height_mm / 2
    return 2 * z0_single * (1 - 0.48 * math.exp(-0.96 * spacing_mm / h))


def _solve_width(structure, target_ohm, height_mm, er, thickness_mm,
                 spacing_mm=None):
    """Bisect width for target (differential if spacing given)."""
    lo, hi = 0.01, 20.0

    def value(w):
        z0, _ = _z0(structure, w, height_mm, er, thickness_mm)
        return _diff_z0(z0, spacing_mm, height_mm, structure) \
            if spacing_mm else z0

    if not (value(hi) < target_ohm < value(lo)):
        raise ValueError(
            f"target {target_ohm} ohm not reachable with width "
            f"0.01-20mm at height {height_mm}mm er {er} "
            f"(range {value(hi):.1f}-{value(lo):.1f} ohm)")
    for _ in range(80):
        mid = (lo + hi) / 2
        if value(mid) > target_ohm:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def impedance(structure: str = "microstrip", width_mm: float | None = None,
              height_mm: float = 0.2, er: float = 4.4,
              thickness_mm: float = 0.035, target_ohm: float | None = None,
              spacing_mm: float | None = None,
              target_diff_ohm: float | None = None) -> dict:
    """Characteristic (and optionally differential) impedance.

    height_mm: microstrip = dielectric thickness trace-to-plane;
    stripline = plane-to-plane separation (trace centered).
    Give width_mm to compute Z0, and/or target_ohm / target_diff_ohm
    to solve for the required width (spacing_mm required for diff).
    """
    structure = str(structure).lower()
    if structure not in _STRUCTURES:
        raise ValueError(f"structure must be one of {_STRUCTURES}")
    if height_mm <= 0 or er <= 1 or thickness_mm < 0:
        raise ValueError("height_mm>0, er>1, thickness_mm>=0 required")
    if width_mm is None and target_ohm is None and target_diff_ohm is None:
        raise ValueError("give width_mm and/or target_ohm/target_diff_ohm")
    if target_diff_ohm is not None and not spacing_mm:
        raise ValueError("target_diff_ohm needs spacing_mm (edge-to-edge gap)")

    warnings = []
    result = {"structure": structure, "height_mm": height_mm, "er": er,
              "copper_thickness_mm": thickness_mm,
              "method": ("Hammerstad-Jensen microstrip" if structure == "microstrip"
                         else "IPC-2141 stripline")
              + (" + IPC-2141 differential coupling" if spacing_mm else ""),
              "accuracy_note": "closed-form estimate, typically within a few "
                               "ohms of a field solver; ignores solder mask, "
                               "roughness, etch profile and er dispersion — "
                               "confirm controlled impedance with the fab stackup"}

    def describe(w, label):
        z0, eps_eff = _z0(structure, w, height_mm, er, thickness_mm)
        entry = {"width_mm": round(w, 4), "z0_ohm": round(z0, 2),
                 "eps_eff": round(eps_eff, 3),
                 "delay_ps_per_mm": round(math.sqrt(eps_eff) / C_MM_PER_PS, 2),
                 "capacitance_pf_per_m": round(
                     math.sqrt(eps_eff) / (C_MM_PER_PS * z0) * 1000, 1)}
        if spacing_mm:
            entry["spacing_mm"] = spacing_mm
            entry["z_diff_ohm"] = round(
                _diff_z0(z0, spacing_mm, height_mm, structure), 2)
        result[label] = entry
        ratio = w / height_mm
        if structure == "microstrip" and not (0.05 <= ratio <= 20):
            warnings.append(f"w/h={ratio:.2f} outside the comfortable "
                            "Hammerstad-Jensen range (0.05-20)")
        if w < 0.1:
            warnings.append(f"width {w:.3f}mm is below most fabs' standard "
                            "minimum trace width — check fab capability")

    if width_mm is not None:
        if width_mm <= 0:
            raise ValueError("width_mm must be > 0")
        describe(width_mm, "given_width")
    if target_ohm is not None:
        w = _solve_width(structure, float(target_ohm), height_mm, er,
                         thickness_mm)
        describe(w, "for_target_ohm")
        result["for_target_ohm"]["target_ohm"] = target_ohm
    if target_diff_ohm is not None:
        w = _solve_width(structure, float(target_diff_ohm), height_mm, er,
                         thickness_mm, spacing_mm=spacing_mm)
        describe(w, "for_target_diff_ohm")
        result["for_target_diff_ohm"]["target_diff_ohm"] = target_diff_ohm
    if warnings:
        result["warnings"] = warnings
    return result
