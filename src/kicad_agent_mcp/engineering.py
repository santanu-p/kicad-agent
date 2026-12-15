"""Engineering calculators: worst-case corners, thermal estimates,
creepage/clearance (IEC 60664 approximation), via checks.

All values are design-exploration estimates with stated assumptions —
safety insulation distances in particular must be verified against
the applicable standard and certification requirements.
"""
from __future__ import annotations

import copy
import itertools
import math
from pathlib import Path

from . import spice

# ---------------------------------------------------------- worst case

def worst_case(sch_path: Path, sources: dict | None, probe: str,
               tolerance_pct: float = 5.0, tolerances: dict | None = None,
               max_corners: int = 256) -> dict:
    """Extreme-corner analysis: every R/C/L at +/- tolerance.

    Full 2^n corners when n is small; otherwise sensitivity-directed
    (each part perturbed alone, sign chosen to push probe min/max,
    then combined) — stated in the result.
    """
    elements, warnings = spice.circuit_from_schematic(sch_path, sources)
    variable = [el for el in elements if el.ref[0].upper() in "RCL"
                and el.value]

    def tol_of(el):
        if tolerances:
            if el.ref in tolerances:
                return float(tolerances[el.ref]) / 100
            prefix = el.ref[0].upper()
            if prefix in tolerances:
                return float(tolerances[prefix]) / 100
        return tolerance_pct / 100

    def run(factors: dict) -> float:
        els = copy.deepcopy(elements)
        for el in els:
            if el.ref in factors:
                el.value *= factors[el.ref]
        voltages, _ = spice._MNA(els).solve()
        return voltages.get(probe, 0.0)

    nominal = run({})
    results = []
    if len(variable) <= 8 and 2 ** len(variable) <= max_corners:
        method = f"full {2 ** len(variable)} corners"
        for signs in itertools.product([1, -1], repeat=len(variable)):
            factors = {el.ref: 1 + s * tol_of(el)
                       for el, s in zip(variable, signs)}
            results.append((run(factors), factors))
    else:
        method = "sensitivity-directed corners (too many parts for full 2^n)"
        for direction in (1, -1):
            factors = {}
            for el in variable:
                hi = run({el.ref: 1 + tol_of(el)})
                lo = run({el.ref: 1 - tol_of(el)})
                # choose extreme pushing probe in `direction`
                pick_hi = (hi - lo) * direction > 0
                factors[el.ref] = 1 + (tol_of(el) if pick_hi else -tol_of(el))
            results.append((run(factors), factors))
    lo_val, lo_corner = min(results, key=lambda r: r[0])
    hi_val, hi_corner = max(results, key=lambda r: r[0])
    return {
        "probe": probe, "nominal": round(nominal, 6),
        "worst_low": round(lo_val, 6), "worst_high": round(hi_val, 6),
        "spread_pct": round(100 * (hi_val - lo_val) / abs(nominal), 2)
        if nominal else None,
        "low_corner": {k: round(v, 4) for k, v in lo_corner.items()},
        "high_corner": {k: round(v, 4) for k, v in hi_corner.items()},
        "method": method, "parts_varied": [el.ref for el in variable],
        "warnings": warnings,
        "note": "component tolerance corners only; tempco/aging not included",
    }


# ---------------------------------------------------------- thermal

# package keyword -> thetaJA (C/W, still air, typical small board)
PACKAGE_THETA_JA = {
    "0603": 200, "0805": 150, "1206": 120, "1210": 100,
    "SOT-23": 200, "SOT23": 200, "SOT-223": 90, "SOT223": 90,
    "TO-220": 50, "TO220": 50, "TO-263": 40, "TO263": 40, "D2PAK": 40,
    "SOIC": 120, "SO-8": 120, "QFN": 60, "DFN": 60, "LQFP": 70,
    "DIP": 100, "SMA": 120, "SMB": 90, "SMC": 60, "DO-214": 90,
}


def thermal_estimate(sch_path: Path, sources: dict | None,
                     ambient_c: float = 40.0) -> dict:
    """Per-component dissipation from DC operating point + Tj estimate."""
    from . import kicad_files as kf
    elements, warnings = spice.circuit_from_schematic(sch_path, sources)
    voltages, _ = spice._MNA(elements).solve()
    summary = kf.schematic_summary(sch_path)
    footprints = {c["reference"]: c["footprint"] for c in summary["components"]}
    rows = []
    for el in elements:
        if el.source is not None:
            continue
        v = [voltages.get(n, 0.0) for n in el.nodes]
        prefix = el.ref[0].upper()
        power = None
        if prefix == "R" and el.value:
            power = (v[0] - v[1]) ** 2 / el.value
        elif prefix in "DQMU" and el.model:
            currents = spice.device_currents(el, v)
            power = sum(vv * ii for vv, ii in zip(v, currents))
        if power is None:
            continue
        fp = footprints.get(el.ref, "")
        theta = next((t for key, t in PACKAGE_THETA_JA.items()
                      if key in fp.upper()), 150)
        rows.append({
            "reference": el.ref, "footprint": fp,
            "power_w": round(abs(power), 6),
            "theta_ja_c_per_w": theta,
            "temp_rise_c": round(abs(power) * theta, 1),
            "junction_c_est": round(ambient_c + abs(power) * theta, 1),
        })
    rows.sort(key=lambda r: -r["power_w"])
    return {"ambient_c": ambient_c, "components": rows,
            "total_power_w": round(sum(r["power_w"] for r in rows), 6),
            "hottest": rows[0]["reference"] if rows else None,
            "warnings": warnings,
            "note": "thetaJA typical still-air values by package keyword; "
                    "copper area/airflow change results a lot — verify hot parts"}


# ------------------------------------------------- creepage / clearance

# IEC 60664-1 creepage approx (mm), pollution degree 2, material group III,
# basic insulation. (voltage V RMS/DC -> mm) Simplified interpolation table.
_CREEPAGE_PD2_III = [(50, 0.6), (100, 1.0), (125, 1.25), (160, 1.6),
                     (200, 2.0), (250, 2.5), (320, 3.2), (400, 4.0),
                     (500, 5.0), (630, 6.3), (800, 8.0), (1000, 10.0)]
# Clearance approx (mm) by impulse voltage, inhomogeneous field, PD2.
_CLEARANCE_IMPULSE = [(330, 0.2), (500, 0.5), (800, 0.8), (1500, 1.5),
                      (2500, 3.0), (4000, 5.5), (6000, 8.0), (8000, 11.0)]


def _interp(table, x):
    if x <= table[0][0]:
        return table[0][1] * x / table[0][0] if table[0][0] else table[0][1]
    for (x1, y1), (x2, y2) in zip(table, table[1:]):
        if x <= x2:
            return y1 + (y2 - y1) * (x - x1) / (x2 - x1)
    return table[-1][1] * x / table[-1][0]


def creepage_clearance(voltage_v: float, pollution_degree: int = 2,
                       insulation: str = "basic",
                       impulse_v: float | None = None) -> dict:
    creep = _interp(_CREEPAGE_PD2_III, voltage_v)
    pd_factor = {1: 0.6, 2: 1.0, 3: 1.6}.get(pollution_degree, 1.0)
    ins_factor = {"functional": 0.6, "basic": 1.0,
                  "supplementary": 1.0, "reinforced": 2.0}.get(insulation, 1.0)
    creep *= pd_factor * ins_factor
    impulse = impulse_v or voltage_v * 4  # rough mains overvoltage guess
    clearance = _interp(_CLEARANCE_IMPULSE, impulse)
    if insulation == "reinforced":
        clearance *= 1.6
    return {
        "working_voltage_v": voltage_v,
        "pollution_degree": pollution_degree,
        "insulation": insulation,
        "creepage_mm": round(creep, 2),
        "clearance_mm": round(clearance, 2),
        "assumed_impulse_v": impulse,
        "note": "IEC 60664-1 simplified approximation (material group III); "
                "safety distances MUST be verified against the applicable "
                "standard/product certification — do not design mains "
                "isolation from this estimate alone",
    }


# ---------------------------------------------------------- via check

def via_check(pcb_path: Path, current_a: float | None = None) -> dict:
    """Annular ring + rough via current capacity for vias on the board."""
    from . import geometry
    model = geometry.board_model(pcb_path)
    from . import kicad_files as kf
    from .sexpr import child, children, num
    root = kf.read_sexpr(pcb_path)
    vias = []
    for via in children(root, "via"):
        size = num(child(via, "size")[1], 0.8) if child(via, "size") else 0.8
        drill = num(child(via, "drill")[1], 0.4) if child(via, "drill") else 0.4
        annular = (size - drill) / 2
        # rough empirical capacity (25um plating, ~10C rise): I ~ 2.5*d^1.2
        capacity = 2.5 * drill ** 1.2
        vias.append({"diameter_mm": size, "drill_mm": drill,
                     "annular_ring_mm": round(annular, 3),
                     "capacity_a_est": round(capacity, 2)})
    unique = {}
    for v in vias:
        unique[(v["diameter_mm"], v["drill_mm"])] = v
    rows = sorted(unique.values(), key=lambda v: v["diameter_mm"])
    result = {"via_types": rows, "total_vias": len(vias),
              "min_annular_ring_mm": min((v["annular_ring_mm"] for v in rows),
                                         default=None),
              "note": "capacity is a rough IPC-2152-style estimate for 25um "
                      "plating, 10C rise class; use parallel vias for power"}
    if current_a:
        result["vias_needed_for_current"] = {
            f"{v['diameter_mm']}/{v['drill_mm']}mm":
                max(1, math.ceil(current_a / v["capacity_a_est"]))
            for v in rows}
    return result


# ------------------------------------------------- temperature / sensitivity

def temperature_sweep(sch_path: Path, sources: dict | None, probe: str,
                      temps_c: list[float] | None = None,
                      resistor_tempco_ppm: float = 100.0) -> dict:
    """Probe voltage vs temperature: Vt(T), diode Is temp scaling (~-2mV/C Vf),
    resistor tempco. Restores engine state afterwards."""
    temps = temps_c or [-40, -20, 0, 25, 50, 75, 100, 125]
    elements, warnings = spice.circuit_from_schematic(sch_path, sources)
    orig_vt = spice.VT
    orig_is = {k: v[0] for k, v in spice.DIODE_MODELS.items()}
    series = []
    base_values = {el.ref: el.value for el in elements}
    mna = spice._MNA(elements)
    try:
        current_temp = 25.0
        spice.TEMP_C = 25.0
        mna.solve()  # warm start at room temperature
        for temp in temps:
            # walk temperature in <=15C steps so Newton warm-starts
            steps = max(1, int(abs(temp - current_temp) / 15) + 1)
            for i in range(1, steps + 1):
                walk = current_temp + (temp - current_temp) * i / steps
                spice.VT = 8.617333e-5 * (walk + 273.15)
                spice.TEMP_C = walk
                for name, model in spice.DIODE_MODELS.items():
                    isat, n_emit, rs, bv = model
                    spice.DIODE_MODELS[name] = (
                        orig_is[name] * ((walk + 273.15) / 298.15) ** 3 *
                        __import__('math').exp(1.4 / 8.617333e-5 *
                                              (1 / 298.15 - 1 / (walk + 273.15))),
                        n_emit, rs, bv)
                for el in elements:
                    if el.ref[0].upper() == "R" and base_values[el.ref]:
                        el.value = base_values[el.ref] * (
                            1 + resistor_tempco_ppm * 1e-6 * (walk - 25))
                voltages, _ = mna.solve()
            current_temp = temp
            series.append({"temp_c": temp,
                           "probe_v": round(voltages.get(probe, 0.0), 6)})
    finally:
        spice.VT = orig_vt
        spice.TEMP_C = 25.0
        for name, model in spice.DIODE_MODELS.items():
            spice.DIODE_MODELS[name] = (orig_is[name], model[1], model[2], model[3])
    drift = series[-1]["probe_v"] - series[0]["probe_v"]
    return {"probe": probe, "series": series,
            "drift_v": round(drift, 6),
            "drift_ppm_per_c": round(
                drift / (series[3]["probe_v"] * (temps[-1] - temps[0])) * 1e6, 1)
            if len(series) > 3 and series[3]["probe_v"] else None,
            "resistor_tempco_ppm": resistor_tempco_ppm,
            "warnings": warnings,
            "note": "Vt(T) + diode Is temp scaling (~-2mV/C Vf) + resistor tempco; "
                    "opamp Vos drift and capacitor tempco not modeled"}


def sensitivity_analysis(sch_path: Path, sources: dict | None, probe: str,
                         perturbation_pct: float = 1.0) -> dict:
    """Rank R/C/L by probe sensitivity to a +/- perturbation."""
    elements, warnings = spice.circuit_from_schematic(sch_path, sources)

    def run(factors):
        els = copy.deepcopy(elements)
        for el in els:
            if el.ref in factors:
                el.value *= factors[el.ref]
        voltages, _ = spice._MNA(els).solve()
        return voltages.get(probe, 0.0)

    nominal = run({})
    rows = []
    p = perturbation_pct / 100
    for el in elements:
        if el.ref[0].upper() in "RCL" and el.value:
            hi = run({el.ref: 1 + p})
            lo = run({el.ref: 1 - p})
            sens = (hi - lo) / (2 * p)  # dV per fractional change
            rows.append({"reference": el.ref,
                         "sensitivity_v_per_frac": round(sens, 6),
                         "delta_for_1pct_mv": round(sens * 0.01 * 1000, 3),
                         "relative": round(abs(sens) / abs(nominal), 4)
                         if nominal else None})
    rows.sort(key=lambda r: -abs(r["sensitivity_v_per_frac"]))
    return {"probe": probe, "nominal_v": round(nominal, 6),
            "ranking": rows, "warnings": warnings,
            "note": "spend tolerance budget on the top-ranked parts first"}


# ---------------------------------------------------------- power budget

def power_budget(sch_path: Path, sources: dict | None,
                 battery_mah: float | None = None,
                 battery_v: float | None = None) -> dict:
    """Source currents/power from operating point + battery life estimate."""
    elements, warnings = spice.circuit_from_schematic(sch_path, sources)
    mna = spice._MNA(elements)
    voltages, x = mna.solve()
    rails = []
    total_w = 0.0
    for el in mna.vsources:
        k = len(mna.nodes) + mna.vsources.index(el)
        current = x[k]  # branch current a->b through source; supply = -current
        va, vb = voltages.get(el.nodes[0], 0), voltages.get(el.nodes[1], 0)
        power = -(va - vb) * current
        total_w += power
        rails.append({"source": el.ref, "net": el.nodes[0],
                      "voltage_v": round(va - vb, 3),
                      "current_ma": round(-current * 1000, 3),
                      "power_w": round(power, 4)})
    result = {"rails": rails, "total_power_w": round(total_w, 4),
              "warnings": warnings}
    if battery_mah and battery_v and total_w > 0:
        wh = battery_mah / 1000 * battery_v
        result["battery"] = {"capacity_mah": battery_mah, "voltage_v": battery_v,
                             "energy_wh": round(wh, 3),
                             "runtime_h_est": round(wh / total_w, 2),
                             "note": "ideal, no converter efficiency/self-discharge"}
    return result


# ----------------------------------------------------- connector checker

def connector_check(directory: Path) -> dict:
    """Sanity-check connectors (J/P refs): unconnected pins, missing
    ground/power, sch<->pcb pin-count parity."""
    from . import analysis, kicad_files as kf
    sch = next(iter(sorted(Path(directory).glob("*.kicad_sch"))), None)
    pcb = next(iter(sorted(Path(directory).glob("*.kicad_pcb"))), None)
    if not sch:
        raise ValueError("no schematic in directory")
    netlist = analysis.schematic_netlist(sch)
    pin_net = {}
    for net, pins in netlist["nets"].items():
        for pin in pins:
            pin_net[pin] = net
    pcb_pads = {}
    if pcb:
        summary = kf.pcb_summary(pcb, include_pads=True)
        pcb_pads = {fp["reference"]: len([p for p in fp["pads"] if p["number"]])
                    for fp in summary["footprints"]}
    connectors = []
    for comp in netlist["components"]:
        ref = comp["reference"]
        if ref[0].upper() not in "JP":
            continue
        pins = sorted([p for p in pin_net if p.rsplit(".", 1)[0] == ref],
                      key=lambda p: int(p.rsplit(".", 1)[1])
                      if p.rsplit(".", 1)[1].isdigit() else 99)
        nets = [pin_net[p] for p in pins]
        issues = []
        unconnected = [p for p in netlist["unconnected_pins"]
                       if p.rsplit(".", 1)[0] == ref]
        if unconnected:
            issues.append(f"unconnected pins: {unconnected}")
        if not any(n.upper() in ("GND", "AGND", "DGND", "VSS") for n in nets):
            issues.append("no ground pin — check return path / shield")
        if ref in pcb_pads and pcb_pads[ref] != len(pins):
            issues.append(f"pin count mismatch: schematic {len(pins)} vs "
                          f"PCB pads {pcb_pads[ref]}")
        connectors.append({"reference": ref, "value": comp["value"],
                           "pinout": {p.rsplit(".", 1)[1]: pin_net[p]
                                      for p in pins},
                           "issues": issues})
    return {"connectors": connectors,
            "connector_count": len(connectors),
            "issues_total": sum(len(c["issues"]) for c in connectors)}
