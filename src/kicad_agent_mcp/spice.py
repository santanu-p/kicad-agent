"""SPICE export + simulation.

Export: schematic -> SPICE netlist (R/C/L/D/Q/M/V/I + X subcircuits).
Simulation: if ngspice is installed it is used; otherwise a built-in
zero-dependency MNA engine runs op / dc sweep / transient / AC for
R, C, L, V, I, diodes (Shockley + series R), zeners, LEDs, BJTs
(Ebers-Moll), MOSFETs (level-1) and behavioral opamps/comparators.
Other ICs need ngspice + models — reported honestly, never faked.

Opamp/comparator pin order (schematic pin numbers, SPICE .subckt
convention): 1=IN+, 2=IN-, 3=V+, 4=V-, 5=OUT. The component value
(or Spice_Model field) must name a built-in model, e.g. LM358,
GENERIC_OPAMP, LM393, GENERIC_COMPARATOR. The behavioral model is a
saturating voltage source: open-loop gain, input offset, output
headroom from each rail, output resistance + soft current limit,
single-pole GBW rolloff (AC + transient) and slew-rate limit
(transient). Comparators add optional input hysteresis; LM393/LM339
are open-collector (need an external pull-up). Not modeled: input
common-mode range limits, noise, CMRR/PSRR, phase margin beyond the
single pole, supply-current variation, temperature drift.

Built-in models are approximate textbook parameters, flagged in
results; replace with manufacturer models for production decisions.
"""
from __future__ import annotations

import cmath
import copy
import math
import random
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# name -> (Is, N, Rs, BV or None)  approximate, for design exploration
DIODE_MODELS = {
    "1N4148": (2.52e-9, 1.752, 0.568, 100),
    "1N4007": (7.02e-9, 1.0, 0.034, 1000),
    "SS34": (1.0e-5, 1.05, 0.012, 40),      # Schottky approx
    "1N5822": (3.0e-5, 1.05, 0.008, 40),
    "BAT54": (2.0e-7, 1.0, 2.0, 30),
    "LED_RED": (1.0e-18, 2.2, 2.0, 5),
    "LED_GREEN": (1.0e-20, 2.4, 2.0, 5),
    "LED_BLUE": (1.0e-22, 2.6, 2.0, 5),
    "BZX84C5V1": (1.0e-12, 1.0, 1.0, 5.1),  # zener, BV = Vz
    "GENERIC_D": (1.0e-14, 1.0, 0.1, 100),
}
VT = 0.02585  # 300K
TEMP_C = 25.0  # simulation temperature (diode Vf tempco)

# name -> dict; BJT pin order C,B,E ; MOSFET pin order D,G,S (approx params)
BJT_MODELS = {
    "2N2222": {"type": "npn", "Is": 14.34e-15, "BF": 255.9, "BR": 6.092, "VAF": 74.03},
    "2N3904": {"type": "npn", "Is": 6.734e-15, "BF": 416.4, "BR": 0.7371, "VAF": 74.03},
    "BC547": {"type": "npn", "Is": 1.8e-14, "BF": 400, "BR": 5, "VAF": 80},
    "2N3906": {"type": "pnp", "Is": 1.41e-15, "BF": 180.7, "BR": 4.977, "VAF": 18.7},
    "BC557": {"type": "pnp", "Is": 1.8e-14, "BF": 400, "BR": 5, "VAF": 80},
    "GENERIC_NPN": {"type": "npn", "Is": 1e-14, "BF": 200, "BR": 5, "VAF": 100},
    "GENERIC_PNP": {"type": "pnp", "Is": 1e-14, "BF": 200, "BR": 5, "VAF": 100},
}
MOSFET_MODELS = {
    "2N7000": {"type": "n", "VTO": 2.1, "KP": 0.02, "LAMBDA": 0.01},
    "AO3400": {"type": "n", "VTO": 1.4, "KP": 2.0, "LAMBDA": 0.005},
    "IRF540": {"type": "n", "VTO": 3.5, "KP": 8.0, "LAMBDA": 0.002},
    "AO3401": {"type": "p", "VTO": -1.3, "KP": 1.0, "LAMBDA": 0.005},
    "GENERIC_NMOS": {"type": "n", "VTO": 2.0, "KP": 0.05, "LAMBDA": 0.01},
    "GENERIC_PMOS": {"type": "p", "VTO": -2.0, "KP": 0.05, "LAMBDA": 0.01},
}


# Behavioral opamps. Pins: 1=IN+, 2=IN-, 3=V+, 4=V-, 5=OUT.
# Aol: open-loop gain; Vos: input offset (V); GBW: gain-bandwidth (Hz);
# slew: V/s; headroom_hi/lo: output saturation distance from V+/V- (V);
# Rout: output resistance; Ilim: soft output current limit (A);
# Rin: differential input resistance; Ib: input bias current into each
# input (A); Iq: quiescent supply current V+ -> V- (A).
# Approximate typical datasheet values, for design exploration.
OPAMP_MODELS = {
    "GENERIC_OPAMP": {"Aol": 1e5, "Vos": 0.0, "GBW": 1e6, "slew": 1e6,
                      "headroom_hi": 0.1, "headroom_lo": 0.1, "Rout": 50,
                      "Ilim": 0.02, "Rin": 1e9, "Ib": 0.0, "Iq": 0.001},
    "LM358": {"Aol": 1e5, "Vos": 0.002, "GBW": 1e6, "slew": 0.5e6,
              "headroom_hi": 1.5, "headroom_lo": 0.05, "Rout": 100,
              "Ilim": 0.02, "Rin": 1e9, "Ib": 45e-9, "Iq": 0.0007},
    "LM741": {"Aol": 2e5, "Vos": 0.001, "GBW": 1e6, "slew": 0.5e6,
              "headroom_hi": 2.0, "headroom_lo": 2.0, "Rout": 75,
              "Ilim": 0.025, "Rin": 2e6, "Ib": 80e-9, "Iq": 0.0017},
    "TL072": {"Aol": 2e5, "Vos": 0.003, "GBW": 3e6, "slew": 13e6,
              "headroom_hi": 1.5, "headroom_lo": 1.5, "Rout": 100,
              "Ilim": 0.02, "Rin": 1e12, "Ib": 65e-12, "Iq": 0.0014},
    "NE5532": {"Aol": 1e5, "Vos": 0.0005, "GBW": 10e6, "slew": 9e6,
               "headroom_hi": 2.0, "headroom_lo": 2.0, "Rout": 50,
               "Ilim": 0.038, "Rin": 3e5, "Ib": 200e-9, "Iq": 0.008},
    "MCP6002": {"Aol": 1e5, "Vos": 0.002, "GBW": 1e6, "slew": 0.6e6,
                "headroom_hi": 0.025, "headroom_lo": 0.025, "Rout": 100,
                "Ilim": 0.02, "Rin": 1e13, "Ib": 1e-12, "Iq": 0.0001},
}
# Behavioral comparators, same pin order. output: "push_pull" or
# "open_collector" (sinks to V- when low, high-Z when high; needs an
# external pull-up). hysteresis: total input hysteresis band (V),
# stateful across dc/tran steps. delay is not modeled.
COMPARATOR_MODELS = {
    "GENERIC_COMPARATOR": {"Aol": 1e4, "Vos": 0.0, "hysteresis": 0.0,
                           "headroom_hi": 0.1, "headroom_lo": 0.1,
                           "Rout": 50, "Ilim": 0.02, "Rin": 1e9,
                           "Ib": 0.0, "Iq": 0.001, "output": "push_pull"},
    "LM393": {"Aol": 2e5, "Vos": 0.002, "hysteresis": 0.0,
              "headroom_hi": 0.0, "headroom_lo": 0.15,
              "Rout": 25, "Ilim": 0.016, "Rin": 1e9,
              "Ib": 25e-9, "Iq": 0.0004, "output": "open_collector"},
    "LM339": {"Aol": 2e5, "Vos": 0.002, "hysteresis": 0.0,
              "headroom_hi": 0.0, "headroom_lo": 0.15,
              "Rout": 25, "Ilim": 0.016, "Rin": 1e9,
              "Ib": 25e-9, "Iq": 0.0008, "output": "open_collector"},
    "TLV3501": {"Aol": 1e4, "Vos": 0.001, "hysteresis": 0.006,
                "headroom_hi": 0.05, "headroom_lo": 0.05,
                "Rout": 25, "Ilim": 0.05, "Rin": 1e12,
                "Ib": 1e-12, "Iq": 0.0032, "output": "push_pull"},
}
# aliases people actually write in the value field
_MODEL_ALIASES = {"OPAMP": "GENERIC_OPAMP", "IDEAL_OPAMP": "GENERIC_OPAMP",
                  "COMPARATOR": "GENERIC_COMPARATOR",
                  "LM358N": "LM358", "LM393N": "LM393", "TL072CP": "TL072"}


def _exp_lim(x):
    return math.exp(max(min(x, 80), -80))


def _sat(s):
    """Algebraic saturation s/sqrt(1+s^2): slope 1 at 0, asymptotes
    +-1, derivative decays polynomially (never vanishes like tanh),
    which keeps Newton alive in saturated high-gain feedback."""
    return s / math.sqrt(1 + s * s)


def opamp_target(el, vin_p, vin_m, vcc, vee, gain_scale=1.0, dyn=None):
    """Saturating output target voltage for opamp/push-pull comparator.

    dyn (transient/hysteresis state): {"dt", "prev_out", "cmp_state"}.
    Opamp transient: single-pole GBW dynamics (backward Euler,
    dy/dt = 2*pi*GBW*vd - wp*y with y=Vout-mid, wp=2*pi*GBW/Aol)
    plus slew-rate limiting. Comparator: smoothly-saturated switching
    with stateful hysteresis.
    """
    dyn = dyn or {}
    if el.kind == "comparator":
        m = COMPARATOR_MODELS[el.model]
        diff = (vin_p - vin_m - m["Vos"]
                + dyn.get("cmp_state", 0) * m["hysteresis"] / 2)
        hi, lo = vcc - m["headroom_hi"], vee + m["headroom_lo"]
        span = max(hi - lo, 0.1)
        mid = (hi + lo) / 2
        a_eff = m["Aol"] * gain_scale
        return mid + (span / 2) * _sat(2 * a_eff * diff / span)
    m = OPAMP_MODELS[el.model]
    vd = vin_p - vin_m - m["Vos"]
    hi, lo = vcc - m["headroom_hi"], vee + m["headroom_lo"]
    span = max(hi - lo, 0.1)
    mid = (hi + lo) / 2
    if dyn.get("dt"):
        dt = dyn["dt"]
        wp = 2 * math.pi * m["GBW"] / m["Aol"]
        prev = dyn.get("prev_out", mid)
        y = ((prev - mid) + dt * 2 * math.pi * m["GBW"] * vd) / (1 + dt * wp)
        target = mid + y
        slew_step = m["slew"] * dt
        target = max(prev - slew_step, min(prev + slew_step, target))
        return max(lo, min(hi, target))
    a_eff = m["Aol"] * gain_scale
    # smooth saturation: slope Aol at vd=0, asymptotes at the rails
    return mid + (span / 2) * _sat(2 * a_eff * vd / span)


def device_currents(el, v, gain_scale=1.0, dyn=None):
    """Terminal currents INTO the device for Q/M elements.
    v: list of node voltages in el.nodes order."""
    if el.ref[0].upper() == "Q":
        m = BJT_MODELS[el.model]
        s = 1 if m["type"] == "npn" else -1
        vc, vb, ve = (s * x for x in v)
        vbe, vbc = vb - ve, vb - vc
        isat, bf, br, vaf = m["Is"], m["BF"], m["BR"], m["VAF"]
        ic = isat * (_exp_lim(vbe / VT) - _exp_lim(vbc / VT)) * (1 + max(vc - ve, 0) / vaf) \
            - isat / br * (_exp_lim(vbc / VT) - 1)
        ib = isat / bf * (_exp_lim(vbe / VT) - 1) + isat / br * (_exp_lim(vbc / VT) - 1)
        ie = -(ic + ib)
        return [s * ic, s * ib, s * ie]
    if el.ref[0].upper() == "M":
        m = MOSFET_MODELS[el.model]
        s = 1 if m["type"] == "n" else -1
        vd, vg, vs = (s * x for x in v)
        vgs, vds = vg - vs, vd - vs
        vto, kp, lam = abs(m["VTO"]), m["KP"], m["LAMBDA"]
        if vgs <= vto:
            id_ = 0.0
        elif vds < vgs - vto:  # linear
            id_ = kp * ((vgs - vto) * vds - vds * vds / 2) * (1 + lam * vds)
        else:  # saturation
            id_ = kp / 2 * (vgs - vto) ** 2 * (1 + lam * vds)
        if vds < 0:  # body diode-ish / reverse conduction approx
            id_ = -1e-3 * _exp_lim(-vds / VT) + id_
        return [s * id_, 0.0, -s * id_]
    if el.ref[0].upper() == "U":
        # Pins: IN+, IN-, V+, V-, OUT. dyn (transient/hysteresis state):
        # {"dt": s, "prev_out": V, "cmp_state": +1/-1}
        vin_p, vin_m, vcc, vee, vout = (v + [0.0] * 5)[:5]
        dyn = dyn or {}
        if el.kind == "comparator":
            m = COMPARATOR_MODELS[el.model]
            diff = vin_p - vin_m - m["Vos"] \
                + dyn.get("cmp_state", 0) * m["hysteresis"] / 2
            hi, lo = vcc - m["headroom_hi"], vee + m["headroom_lo"]
            span = max(hi - lo, 0.1)
            mid = (hi + lo) / 2
            if m["output"] == "open_collector":
                # smooth switch: sinks to lo when diff<0, high-Z when diff>0
                vsw = max(0.001, 1.0 / max(m["Aol"] * gain_scale, 1.0))
                s_on = 0.5 * (1.0 - _sat(diff / vsw))
                vsoft = 0.02
                arg = max(min((vout - lo) / vsoft, 60), -60)
                i_sink = s_on * (vsoft / m["Rout"]) * math.log1p(math.exp(arg))
                i_out = -i_sink  # negative = sinking into device
            else:
                a_eff = m["Aol"] * gain_scale
                target = mid + (span / 2) * _sat(2 * a_eff * diff / span)
                i_out = (target - vout) / m["Rout"]
        else:
            m = OPAMP_MODELS[el.model]
            vd = vin_p - vin_m - m["Vos"]
            hi, lo = vcc - m["headroom_hi"], vee + m["headroom_lo"]
            span = max(hi - lo, 0.1)
            mid = (hi + lo) / 2
            if dyn.get("dt"):
                # single-pole GBW dynamics (backward Euler) + slew limit:
                # dy/dt = 2*pi*GBW*vd - wp*y, y = Vout - mid, wp=2*pi*GBW/Aol
                dt = dyn["dt"]
                wp = 2 * math.pi * m["GBW"] / m["Aol"]
                y_prev = dyn.get("prev_out", mid) - mid
                y = (y_prev + dt * 2 * math.pi * m["GBW"] * vd) / (1 + dt * wp)
                target = mid + y
                slew_step = m["slew"] * dt
                prev = dyn.get("prev_out", mid)
                target = max(prev - slew_step, min(prev + slew_step, target))
                target = max(lo, min(hi, target))
            else:
                a_eff = m["Aol"] * gain_scale
                # smooth saturation: slope Aol at vd=0, asymptotes at rails
                target = mid + (span / 2) * _sat(2 * a_eff * vd / span)
            i_out = (target - vout) / m["Rout"]
        # soft current limit (asymptote Ilim, keeps Newton derivative alive)
        ilim = m["Ilim"]
        if ilim:
            i_out = ilim * _sat(i_out / ilim)
        i_in = (vin_p - vin_m) / m["Rin"]
        # currents INTO device; i_out>0 = sourcing out of OUT pin
        return [m["Ib"] + i_in, m["Ib"] - i_in,
                m["Iq"] + max(i_out, 0.0), -m["Iq"] + min(i_out, 0.0),
                -i_out]
    raise ValueError(el.ref)


def parse_value(text: str) -> float:
    """'10k', '4k7', '4.7u', '100nF', '330', '1M' (mega), '1m' (milli),
    '1e3' -> float. Case matters: M=mega, m=milli."""
    s = str(text).strip().replace("Ω", "").replace("ohm", "")
    # embedded decimal: 4k7 -> 4.7k, 2M2 -> 2.2M
    m = re.match(r"^([+-]?\d+)([kKMmunpfg])(\d+)$", s)
    if m:
        s = f"{m.group(1)}.{m.group(3)}{m.group(2)}"
    m = re.match(r"^([+-]?[\d.]+(?:[eE][+-]?\d+)?)\s*([a-zA-Zµ]*)$", s)
    if not m:
        raise ValueError(f"cannot parse value {text!r}")
    num, suffix = float(m.group(1)), m.group(2)
    mult = {"": 1, "f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6,
            "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "meg": 1e6,
            "g": 1e9, "G": 1e9, "t": 1e12, "T": 1e12}
    for unit in ("F", "H", "V", "A", "S"):
        if suffix.endswith(unit) and len(suffix) > 1:
            suffix = suffix[:-1]
            break
    if suffix in ("F", "H", "V", "A"):
        suffix = ""
    if suffix not in mult:
        raise ValueError(f"unknown value suffix in {text!r}")
    return num * mult[suffix]


# ------------------------------------------------------------------ circuit

class Element:
    def __init__(self, ref, nodes, value=None, model=None, source=None,
                 kind=None):
        self.ref, self.nodes, self.value = ref, nodes, value
        self.model, self.source = model, source  # source: dict for V/I
        self.kind = kind  # "opamp" | "comparator" | None


def circuit_from_schematic(sch_path: Path, sources: dict | None = None):
    """(elements, warnings) from schematic netlist + user source specs.

    sources: {"V1": {"type": "dc", "value": 5} or {"type": "pulse", ...}
              or {"type": "sin", ...} or {"type": "ac", "mag": 1}}
    A component whose reference starts with V/I in the schematic is a
    source; sources dict can also inject/override by reference, and
    {"net": "VCC", "value": 5} style entries keyed by net name create a
    source from that net to GND.
    """
    from . import analysis, kicad_files as kf
    netlist = analysis.schematic_netlist(sch_path)
    summary = kf.schematic_summary(sch_path)
    fields = {c["reference"]: c.get("fields", {}) for c in summary["components"]}
    pin_net = {}
    for net, pins in netlist["nets"].items():
        for pin in pins:
            pin_net[pin] = "0" if net.upper() in ("GND", "AGND", "DGND", "VSS") else net
    elements, warnings = [], []
    sources = dict(sources or {})
    for comp in netlist["components"]:
        ref, value = comp["reference"], comp["value"]
        pins = sorted([p for p in pin_net if p.rsplit(".", 1)[0] == ref],
                      key=lambda p: int(p.rsplit(".", 1)[1])
                      if p.rsplit(".", 1)[1].isdigit() else 99)
        nodes = [pin_net[p] for p in pins]
        prefix = ref[0].upper()
        if ref in sources or prefix in "VI":
            spec = sources.pop(ref, {"type": "dc", "value": value})
            if len(nodes) >= 2:
                elements.append(Element(ref, nodes[:2], source=spec))
            continue
        try:
            if prefix in "RCL" and len(nodes) >= 2:
                elements.append(Element(ref, nodes[:2], value=parse_value(value)))
            elif prefix == "D" and len(nodes) >= 2:
                model = fields.get(ref, {}).get("Spice_Model", value).upper()
                model = model if model in DIODE_MODELS else "GENERIC_D"
                if model == "GENERIC_D":
                    warnings.append(f"{ref}: no built-in model for {value!r}, using GENERIC_D")
                elements.append(Element(ref, nodes[:2], model=model))
            elif prefix == "Q" and len(nodes) >= 3:
                model = fields.get(ref, {}).get("Spice_Model", value).upper()
                if model not in BJT_MODELS:
                    model = "GENERIC_PNP" if "PNP" in value.upper() else "GENERIC_NPN"
                    warnings.append(f"{ref}: no built-in BJT model for {value!r}, using {model} (pins C,B,E)")
                elements.append(Element(ref, nodes[:3], model=model))
            elif prefix == "M" and len(nodes) >= 3:
                model = fields.get(ref, {}).get("Spice_Model", value).upper()
                if model not in MOSFET_MODELS:
                    model = "GENERIC_PMOS" if "PMOS" in value.upper() or value.upper().startswith("P") else "GENERIC_NMOS"
                    warnings.append(f"{ref}: no built-in MOSFET model for {value!r}, using {model} (pins D,G,S)")
                elements.append(Element(ref, nodes[:3], model=model))
            elif prefix == "U" and len(nodes) >= 5:
                model = fields.get(ref, {}).get("Spice_Model", value).upper()
                model = _MODEL_ALIASES.get(model, model)
                if model in COMPARATOR_MODELS:
                    elements.append(Element(ref, nodes[:5], model=model,
                                            kind="comparator"))
                elif model in OPAMP_MODELS:
                    elements.append(Element(ref, nodes[:5], model=model,
                                            kind="opamp"))
                else:
                    warnings.append(f"{ref}: no built-in opamp model for {value!r}, "
                                    f"using GENERIC_OPAMP (pins IN+,IN-,V+,V-,OUT)")
                    elements.append(Element(ref, nodes[:5],
                                            model="GENERIC_OPAMP", kind="opamp"))
            else:
                warnings.append(f"{ref} ({value}): not simulated by built-in engine "
                                f"(needs ngspice + model); excluded")
        except ValueError as exc:
            warnings.append(f"{ref}: {exc}; excluded")
    for key, spec in sources.items():
        # net-keyed source: {"VCC": {"value": 5}} drives net VCC to GND
        elements.append(Element(f"V_{key}", [key, "0"], source=spec))
    return elements, warnings


def _source_value(spec: dict, t: float = 0.0) -> float:
    kind = str(spec.get("type", "dc")).lower()
    if kind == "dc":
        return float(spec.get("value", 0))
    if kind == "pulse":
        v1, v2 = float(spec.get("v1", 0)), float(spec.get("v2", 5))
        td, tr, tf = (float(spec.get("td", 0)), float(spec.get("tr", 1e-9)),
                      float(spec.get("tf", 1e-9)))
        pw, per = float(spec.get("pw", 1e-3)), float(spec.get("per", 2e-3))
        tt = (t - td) % per if t >= td else -1
        if tt < 0:
            return v1
        if tt < tr:
            return v1 + (v2 - v1) * tt / max(tr, 1e-15)
        if tt < tr + pw:
            return v2
        if tt < tr + pw + tf:
            return v2 + (v1 - v2) * (tt - tr - pw) / max(tf, 1e-15)
        return v1
    if kind == "sin":
        voff, vamp = float(spec.get("voff", 0)), float(spec.get("vamp", 1))
        freq, phase = float(spec.get("freq", 1000)), float(spec.get("phase", 0))
        return voff + vamp * math.sin(2 * math.pi * freq * t + math.radians(phase))
    if kind == "ac":
        return float(spec.get("dc", 0))
    return float(spec.get("value", 0))


# ------------------------------------------------------------------ MNA core

def _solve_linear(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-14:
            raise ValueError("singular matrix (floating node or voltage-source loop?)")
        M[col], M[piv] = M[piv], M[col]
        for r in range(n):
            if r != col and M[r][col] != 0:
                factor = M[r][col] / M[col][col]
                for c in range(col, n + 1):
                    M[r][c] -= factor * M[col][c]
    return [M[i][n] / M[i][i] for i in range(n)]


class _MNA:
    """Modified nodal analysis with Newton iteration for diodes."""

    def __init__(self, elements):
        self.elements = elements
        nodes = []
        for el in elements:
            for node in el.nodes:
                if node != "0" and node not in nodes:
                    nodes.append(node)
        self.nodes = nodes
        self.idx = {n: i for i, n in enumerate(nodes)}
        self.vsources = [el for el in elements
                         if el.source is not None and el.ref[0].upper() == "V"]
        self.ubranches = [el for el in elements
                          if el.ref[0].upper() == "U" and el.model and
                          not (el.kind == "comparator" and
                               COMPARATOR_MODELS[el.model]["output"] == "open_collector")]
        self.size = len(nodes) + len(self.vsources) + len(self.ubranches)
        self._dyn = {}       # ref -> {prev_out, cmp_state} for U devices
        self._last_x = None  # warm start across dc/tran steps

    def _stamp_g(self, A, a, b, g):
        ia, ib = self.idx.get(a), self.idx.get(b)
        if ia is not None:
            A[ia][ia] += g
        if ib is not None:
            A[ib][ib] += g
        if ia is not None and ib is not None:
            A[ia][ib] -= g
            A[ib][ia] -= g

    def _stamp_i(self, rhs, a, b, current):
        # current flows a -> b
        if a in self.idx:
            rhs[self.idx[a]] -= current
        if b in self.idx:
            rhs[self.idx[b]] += current

    def solve(self, t=0.0, dt=None, state=None, source_override=None):
        """One DC/tran step. state: {ref: cap voltage / inductor current}."""
        has_u = any(el.ref[0].upper() == "U" for el in self.elements)
        x = list(self._last_x) if self._last_x else [0.0] * self.size
        # Gain-stepping homotopy for high-gain devices (opamps): ramp
        # Aol 0.1% -> 100%, warm-starting Newton each stage. Transient
        # steps warm-start from the previous timestep instead.
        scales = (0.0003, 0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0) \
            if has_u and dt is None else (1.0,)
        result = None
        for scale in scales:
            result = self._solve_newton(t, dt, state, source_override,
                                        x_init=x, gain_scale=scale, dt_dyn=dt)
            x = result[1]
        voltages, x, converged, delta = result
        if not converged:
            raise ValueError(
                f"Newton iteration did not converge (last step {delta:.3g}); "
                "check for floating nodes, output shorts or positive feedback")
        self._last_x = list(x)
        for el in self.elements:
            if el.ref[0].upper() == "U" and len(el.nodes) >= 5:
                dyn = self._dyn.setdefault(el.ref, {})
                dyn["prev_out"] = voltages.get(el.nodes[4], 0.0)
                if el.kind == "comparator":
                    m = COMPARATOR_MODELS[el.model]
                    diff = (voltages.get(el.nodes[0], 0.0)
                            - voltages.get(el.nodes[1], 0.0) - m["Vos"])
                    if diff > m["hysteresis"] / 2:
                        dyn["cmp_state"] = 1
                    elif diff < -m["hysteresis"] / 2:
                        dyn["cmp_state"] = -1
                    elif "cmp_state" not in dyn:
                        dyn["cmp_state"] = 1 if diff >= 0 else -1
        return voltages, x

    def _solve_newton(self, t=0.0, dt=None, state=None, source_override=None,
                      x_init=None, gain_scale=1.0, dt_dyn=None):
        state = state or {}
        x = list(x_init) if x_init else [0.0] * self.size
        delta = float("inf")
        for _ in range(300):
            A = [[0.0] * self.size for _ in range(self.size)]
            rhs = [0.0] * self.size
            for el in self.elements:
                a, b = el.nodes[0], el.nodes[1]
                prefix = el.ref[0].upper()
                if el.source is not None:
                    spec = (source_override or {}).get(el.ref, el.source)
                    value = _source_value(spec, t)
                    if prefix == "V":
                        k = len(self.nodes) + self.vsources.index(el)
                        ia, ib = self.idx.get(a), self.idx.get(b)
                        if ia is not None:
                            A[ia][k] += 1
                            A[k][ia] += 1
                        if ib is not None:
                            A[ib][k] -= 1
                            A[k][ib] -= 1
                        rhs[k] = value
                    else:
                        self._stamp_i(rhs, a, b, value)
                elif prefix == "R":
                    self._stamp_g(A, a, b, 1.0 / el.value)
                elif prefix == "C":
                    if dt:  # backward Euler companion
                        g = el.value / dt
                        self._stamp_g(A, a, b, g)
                        self._stamp_i(rhs, b, a, g * state.get(el.ref, 0.0))
                    # DC: open circuit
                elif prefix == "L":
                    if dt:
                        g = dt / el.value
                        self._stamp_g(A, a, b, g)
                        self._stamp_i(rhs, a, b, state.get(el.ref, 0.0))
                    else:  # DC: short (small resistance)
                        self._stamp_g(A, a, b, 1e6)
                elif prefix == "D":
                    isat, n_emit, rs, bv = DIODE_MODELS[el.model]
                    va = x[self.idx[a]] if a in self.idx else 0.0
                    vb = x[self.idx[b]] if b in self.idx else 0.0
                    vd_actual = va - vb
                    vd = vd_actual  # tempco via Is(T) physics in temperature_sweep
                    # limit exponent for Newton stability
                    arg = max(min(vd / (n_emit * VT), 80), -80)
                    i_d = isat * (math.exp(arg) - 1)
                    g_d = isat * math.exp(arg) / (n_emit * VT)
                    if bv and vd < -bv:  # zener breakdown (soft)
                        i_z = -0.01 * math.exp(min((-vd - bv) / 0.05, 50))
                        g_d += 0.01 * math.exp(min((-vd - bv) / 0.05, 50)) / 0.05
                        i_d += i_z
                    g_eq = 1.0 / (rs + 1.0 / max(g_d, 1e-12))
                    i_eq = i_d - g_d * vd_actual
                    # series Rs folded into equivalent conductance approx
                    self._stamp_g(A, a, b, g_eq)
                    self._stamp_i(rhs, a, b, i_eq * g_eq / max(g_d, 1e-12)
                                  if g_d > 0 else i_eq)
            for el in self.ubranches:
                # VCVS branch: Vout + Rout*Ibranch - target(vin) = 0
                k = len(self.nodes) + len(self.vsources) + self.ubranches.index(el)
                vin_p = x[self.idx[el.nodes[0]]] if el.nodes[0] in self.idx else 0.0
                vin_m = x[self.idx[el.nodes[1]]] if el.nodes[1] in self.idx else 0.0
                vcc = x[self.idx[el.nodes[2]]] if el.nodes[2] in self.idx else 0.0
                vee = x[self.idx[el.nodes[3]]] if el.nodes[3] in self.idx else 0.0
                m = (COMPARATOR_MODELS if el.kind == "comparator"
                     else OPAMP_MODELS)[el.model]
                dyn = {**self._dyn.get(el.ref, {}), "dt": dt_dyn}
                target = opamp_target(el, vin_p, vin_m, vcc, vee,
                                      gain_scale, dyn)
                dv = 1e-7
                d_p = (opamp_target(el, vin_p + dv, vin_m, vcc, vee,
                                    gain_scale, dyn) - target) / dv
                d_m = (opamp_target(el, vin_p, vin_m + dv, vcc, vee,
                                    gain_scale, dyn) - target) / dv
                out_node = el.nodes[4]
                if out_node in self.idx:
                    A[self.idx[out_node]][k] += 1
                    A[k][self.idx[out_node]] += 1
                # Vout - Rout*Ibranch - soft-current-limit drop = target;
                # Ibranch leaves OUT node, delivered current = -Ibranch.
                # Extra drop Rbig*(Ideliv - Ilim*sat(Ideliv/Ilim)) makes
                # the output stiffen sharply beyond Ilim.
                i_branch = x[k]
                r_big = 1000.0
                ilim = m["Ilim"]
                # h(ib) = -(Rout+Rbig)*ib + Rbig*Ilim*sat(ib/Ilim)
                ratio = i_branch / ilim
                h = (-(m["Rout"] + r_big) * i_branch
                     + r_big * ilim * _sat(ratio))
                h_deriv = (-(m["Rout"] + r_big)
                           + r_big / (1 + ratio * ratio) ** 1.5)
                A[k][k] += h_deriv
                if el.nodes[0] in self.idx:
                    A[k][self.idx[el.nodes[0]]] -= d_p
                if el.nodes[1] in self.idx:
                    A[k][self.idx[el.nodes[1]]] -= d_m
                rhs[k] = (target - d_p * vin_p - d_m * vin_m
                          + h_deriv * i_branch - h)
                # input bias / Rin / quiescent currents
                i_in = (vin_p - vin_m) / m["Rin"]
                self._stamp_i(rhs, el.nodes[0], "0", m["Ib"] + i_in)
                self._stamp_i(rhs, el.nodes[1], "0", m["Ib"] - i_in)
                self._stamp_i(rhs, el.nodes[2], el.nodes[3], m["Iq"])
            for el in self.elements:
                if el.ref[0].upper() in "QM" and el.model or \
                        (el.ref[0].upper() == "U" and el not in self.ubranches):
                    v = [x[self.idx[n]] if n in self.idx else 0.0 for n in el.nodes]
                    dyn = {**self._dyn.get(el.ref, {}), "dt": dt_dyn}
                    currents = device_currents(el, v, gain_scale, dyn)
                    for i, node_i in enumerate(el.nodes):
                        if node_i not in self.idx:
                            continue
                        # KCL: sum of currents leaving node = 0; device current
                        # into terminal i leaves the node
                        rhs[self.idx[node_i]] -= currents[i]
                        for j, node_j in enumerate(el.nodes):
                            dv = 1e-6
                            v2 = v[:]
                            v2[j] += dv
                            g = (device_currents(el, v2, gain_scale, dyn)[i] - currents[i]) / dv
                            if node_j in self.idx:
                                A[self.idx[node_i]][self.idx[node_j]] += g
                            rhs[self.idx[node_i]] += g * v[j]
            # gmin for convergence
            for i in range(len(self.nodes)):
                A[i][i] += 1e-12
            x_new = _solve_linear(A, rhs)
            # step limiting keeps Newton stable around exponential devices
            x_new = [x[i] + max(-0.25, min(0.25, x_new[i] - x[i]))
                     for i in range(self.size)]
            delta = max(abs(x_new[i] - x[i]) for i in range(self.size)) if self.size else 0
            x = x_new
            if delta < 1e-9:
                break
        voltages = {node: x[self.idx[node]] for node in self.nodes}
        voltages["0"] = 0.0
        return voltages, x, delta < 1e-7, delta

    def ac_solve(self, freq, op_voltages):
        """Small-signal AC at one frequency around the operating point."""
        w = 2 * math.pi * freq
        size = len(self.nodes) + len(self.vsources)  # no U branch rows in AC
        A = [[0j] * size for _ in range(size)]
        rhs = [0j] * size

        def stamp_g(a, b, g):
            ia, ib = self.idx.get(a), self.idx.get(b)
            if ia is not None:
                A[ia][ia] += g
            if ib is not None:
                A[ib][ib] += g
            if ia is not None and ib is not None:
                A[ia][ib] -= g
                A[ib][ia] -= g

        for el in self.elements:
            a, b = el.nodes[0], el.nodes[1]
            prefix = el.ref[0].upper()
            if el.source is not None:
                spec = el.source
                mag = float(spec.get("mag", 1 if spec.get("type") == "ac" else 0))
                phase = math.radians(float(spec.get("phase", 0)))
                phasor = mag * cmath.exp(1j * phase)
                if prefix == "V":
                    k = len(self.nodes) + self.vsources.index(el)
                    ia, ib = self.idx.get(a), self.idx.get(b)
                    if ia is not None:
                        A[ia][k] += 1
                        A[k][ia] += 1
                    if ib is not None:
                        A[ib][k] -= 1
                        A[k][ib] -= 1
                    rhs[k] = phasor
                else:
                    if a in self.idx:
                        rhs[self.idx[a]] -= phasor
                    if b in self.idx:
                        rhs[self.idx[b]] += phasor
            elif prefix == "R":
                stamp_g(a, b, 1.0 / el.value)
            elif prefix == "C":
                stamp_g(a, b, 1j * w * el.value)
            elif prefix == "L":
                stamp_g(a, b, 1.0 / (1j * w * el.value) if w else 1e6)
            elif prefix == "D":
                isat, n_emit, rs, bv = DIODE_MODELS[el.model]
                vd = op_voltages.get(a, 0) - op_voltages.get(b, 0)
                arg = max(min(vd / (n_emit * VT), 80), -80)
                g_d = isat * math.exp(arg) / (n_emit * VT)
                stamp_g(a, b, 1.0 / (rs + 1.0 / max(g_d, 1e-12)))
        for el in self.elements:
            if el.ref[0].upper() in "QMU" and el.model:
                if el.ref[0].upper() == "U":
                    # OUT pin index 4. Opamp: complex single-pole gain
                    # A(jf)=Aol/(1+jf/fp), zero when saturated at the OP.
                    # Comparator: output conductance only (switching is
                    # not a small-signal phenomenon).
                    if len(el.nodes) < 5:
                        continue
                    out_node = el.nodes[4]
                    if el.kind == "comparator":
                        m = COMPARATOR_MODELS[el.model]
                        diff = (op_voltages.get(el.nodes[0], 0.0)
                                - op_voltages.get(el.nodes[1], 0.0))
                        if m["output"] == "open_collector":
                            g = 1.0 / m["Rout"] if diff < 0 else 1e-9
                            stamp_g(out_node, el.nodes[3], g)
                        else:
                            stamp_g(out_node, "0", 1.0 / m["Rout"])
                    else:
                        m = OPAMP_MODELS[el.model]
                        fp = m["GBW"] / m["Aol"]
                        vd = (op_voltages.get(el.nodes[0], 0.0)
                              - op_voltages.get(el.nodes[1], 0.0) - m["Vos"])
                        span = max(op_voltages.get(el.nodes[2], 0.0)
                                   - op_voltages.get(el.nodes[3], 0.0), 0.1)
                        s_arg = 2 * m["Aol"] * vd / span
                        sat = 1.0 / (1 + s_arg * s_arg) ** 1.5
                        gain = sat * m["Aol"] / (1 + 1j * freq / fp)
                        if out_node in self.idx:
                            row = self.idx[out_node]
                            A[row][row] += 1.0 / m["Rout"]
                            if el.nodes[0] in self.idx:
                                A[row][self.idx[el.nodes[0]]] -= gain / m["Rout"]
                            if el.nodes[1] in self.idx:
                                A[row][self.idx[el.nodes[1]]] += gain / m["Rout"]
                    stamp_g(el.nodes[0], el.nodes[1], 1.0 / m["Rin"])
                    continue
                v = [op_voltages.get(n, 0.0) for n in el.nodes]
                base = device_currents(el, v)
                for i, node_i in enumerate(el.nodes):
                    if node_i not in self.idx:
                        continue
                    for j, node_j in enumerate(el.nodes):
                        if node_j not in self.idx:
                            continue
                        dv = 1e-6
                        v2 = v[:]
                        v2[j] += dv
                        A[self.idx[node_i]][self.idx[node_j]] += \
                            (device_currents(el, v2)[i] - base[i]) / dv
        for i in range(len(self.nodes)):
            A[i][i] += 1e-12
        x = _solve_linear(A, rhs)
        return {node: x[self.idx[node]] for node in self.nodes}


def simulate(elements, analysis: dict, probes: list[str] | None = None) -> dict:
    mna = _MNA(elements)
    probes = probes or mna.nodes
    kind = str(analysis.get("type", "op")).lower()
    if kind == "op":
        voltages, _ = mna.solve()
        return {"analysis": "op", "node_voltages": {k: round(v, 6)
                                                     for k, v in voltages.items()}}
    if kind == "dc":
        source = analysis["source"]
        start, stop = float(analysis["start"]), float(analysis["stop"])
        step = float(analysis.get("step", (stop - start) / 50))
        if step <= 0 or (stop - start) / step > 5000:
            raise ValueError("dc sweep step must be > 0 with <= 5000 points")
        series = {p: [] for p in probes}
        xs = []
        value = start
        while value <= stop + 1e-12:
            voltages, _ = mna.solve(source_override={
                source: {"type": "dc", "value": value}})
            xs.append(round(value, 6))
            for p in probes:
                series[p].append(round(voltages.get(p, 0.0), 6))
            value += step
        return {"analysis": "dc", "swept": source, "x": xs, "series": series}
    if kind == "tran":
        tstep, tstop = float(analysis["tstep"]), float(analysis["tstop"])
        if tstep <= 0 or tstop <= 0:
            raise ValueError("tstep and tstop must be > 0")
        state: dict[str, float] = {}
        series = {p: [] for p in probes}
        xs = []
        steps = int(tstop / tstep)
        if steps > 20000:
            raise ValueError("too many timesteps (>20000); increase tstep")
        for i in range(steps + 1):
            t = i * tstep
            voltages, _ = mna.solve(t=t, dt=tstep if i else None, state=state)
            xs.append(round(t, 9))
            for p in probes:
                series[p].append(round(voltages.get(p, 0.0), 6))
            for el in elements:
                a, b = el.nodes[0], el.nodes[1]
                if el.ref[0].upper() == "C":
                    state[el.ref] = voltages.get(a, 0) - voltages.get(b, 0)
                elif el.ref[0].upper() == "L":
                    i_prev = state.get(el.ref, 0.0)
                    state[el.ref] = i_prev + tstep / el.value * \
                        (voltages.get(a, 0) - voltages.get(b, 0))
        return {"analysis": "tran", "x": xs, "series": series,
                "final": {p: series[p][-1] for p in probes}}
    if kind == "ac":
        op_v, _ = mna.solve()
        fstart, fstop = float(analysis["fstart"]), float(analysis["fstop"])
        points = int(analysis.get("points_per_decade", 10))
        if fstart <= 0 or fstop <= fstart or not (1 <= points <= 200):
            raise ValueError("need 0 < fstart < fstop and "
                             "1 <= points_per_decade <= 200")
        decades = math.log10(fstop / fstart)
        count = max(int(decades * points), 2)
        freqs = [fstart * 10 ** (decades * i / count) for i in range(count + 1)]
        mag = {p: [] for p in probes}
        phase = {p: [] for p in probes}
        for freq in freqs:
            result = mna.ac_solve(freq, op_v)
            for p in probes:
                v = result.get(p, 0j)
                mag[p].append(round(20 * math.log10(abs(v)) if abs(v) > 0 else -300, 3))
                phase[p].append(round(math.degrees(cmath.phase(v)), 2))
        return {"analysis": "ac", "freq_hz": [round(f, 3) for f in freqs],
                "magnitude_db": mag, "phase_deg": phase}
    raise ValueError(f"unknown analysis type {kind!r} (op|dc|tran|ac)")


def ngspice_available() -> str | None:
    return shutil.which("ngspice")


def run_ngspice(netlist_text: str, timeout: int = 60) -> dict:
    """Run a full SPICE deck through ngspice batch mode when available."""
    exe = ngspice_available()
    if not exe:
        return {"ok": False, "error": "ngspice not installed"}
    with tempfile.TemporaryDirectory() as td:
        deck = Path(td) / "deck.cir"
        deck.write_text(netlist_text)
        proc = subprocess.run([exe, "-b", str(deck)], capture_output=True,
                              text=True, timeout=timeout)
        return {"ok": proc.returncode == 0, "stdout": proc.stdout[-8000:],
                "stderr": proc.stderr[-2000:]}


def _percentile(sorted_values, pct):
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = pct / 100 * (len(sorted_values) - 1)
    lo = int(math.floor(rank))
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (rank - lo)


def monte_carlo(elements, probe: str, tolerances: dict | None = None,
                default_pct: float = 5.0, runs: int = 200, seed: int = 1,
                distribution: str = "uniform", analysis: dict | None = None,
                limits: dict | None = None) -> dict:
    """Monte Carlo tolerance analysis over R/C/L values.

    tolerances: {ref_or_prefix: pct} e.g. {"R1": 1, "C": 10}; a ref
    entry beats a prefix entry, which beats default_pct. distribution
    "uniform": value uniform in +-pct. "gaussian": pct is the 3-sigma
    bound (sigma = pct/3), untruncated but floored at 1% of nominal.
    analysis: {"type":"op"} (default), {"type":"dc","source":"V1",
    "value":x} single swept point, or {"type":"tran","tstep","tstop"}
    taking the final probe value. Deterministic for a given seed.
    limits: {"min":..,"max":..} adds yield_pct within limits.
    """
    tolerances = {str(k).upper(): float(v)
                  for k, v in (tolerances or {}).items()}
    distribution = str(distribution).lower()
    if distribution not in ("uniform", "gaussian"):
        raise ValueError("distribution must be 'uniform' or 'gaussian'")
    runs = int(runs)
    if not (1 <= runs <= 5000):
        raise ValueError("runs must be 1-5000")
    analysis = analysis or {"type": "op"}
    kind = str(analysis.get("type", "op")).lower()
    if kind not in ("op", "dc", "tran"):
        raise ValueError("monte carlo analysis type must be op|dc|tran")
    if kind == "tran" and runs * int(float(analysis["tstop"])
                                     / float(analysis["tstep"])) > 200000:
        raise ValueError("runs x timesteps > 200000; reduce runs or tstop/tstep")

    varied = []
    for el in elements:
        if el.value is None or el.ref[0].upper() not in "RCL":
            continue
        pct = tolerances.get(el.ref.upper(),
                             tolerances.get(el.ref[0].upper(), default_pct))
        if pct:
            varied.append((el.ref, pct))
    if not varied:
        raise ValueError("nothing to vary: no R/C/L with nonzero tolerance")

    def run_once(els):
        if kind == "op":
            return simulate(els, {"type": "op"}, [probe])["node_voltages"][probe]
        if kind == "dc":
            result = simulate(els, {"type": "dc", "source": analysis["source"],
                                    "start": float(analysis["value"]),
                                    "stop": float(analysis["value"]),
                                    "step": 1.0}, [probe])
            return result["series"][probe][0]
        result = simulate(els, {"type": "tran",
                                "tstep": float(analysis["tstep"]),
                                "tstop": float(analysis["tstop"])}, [probe])
        return result["final"][probe]

    nominal = run_once(elements)
    rng = random.Random(seed)
    values, failures = [], 0
    for _ in range(runs):
        els = []
        for el in elements:
            clone = copy.copy(el)
            if clone.value is not None and clone.ref[0].upper() in "RCL":
                pct = tolerances.get(clone.ref.upper(), tolerances.get(
                    clone.ref[0].upper(), default_pct))
                if pct:
                    if distribution == "uniform":
                        factor = 1 + rng.uniform(-pct, pct) / 100
                    else:
                        factor = max(0.01, 1 + rng.gauss(0, pct / 3) / 100)
                    clone.value = el.value * factor
            els.append(clone)
        try:
            values.append(run_once(els))
        except Exception:
            failures += 1
    if not values:
        raise ValueError(f"all {runs} Monte Carlo runs failed to converge")
    values_sorted = sorted(values)
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    result = {
        "probe": probe, "analysis": kind, "runs": runs,
        "successful_runs": len(values), "failed_runs": failures,
        "seed": seed, "distribution": distribution,
        "varied_components": [{"reference": ref, "tolerance_pct": pct}
                              for ref, pct in varied],
        "nominal": round(nominal, 6),
        "mean": round(mean, 6), "std": round(math.sqrt(variance), 6),
        "min": round(values_sorted[0], 6), "max": round(values_sorted[-1], 6),
        "percentiles": {f"p{p}": round(_percentile(values_sorted, p), 6)
                        for p in (1, 5, 25, 50, 75, 95, 99)},
        "note": "component values only; temperature, aging, source and "
                "model-parameter variation are not included",
    }
    if limits:
        lo = float(limits.get("min", -math.inf))
        hi = float(limits.get("max", math.inf))
        inside = sum(1 for v in values if lo <= v <= hi)
        result["limits"] = {"min": limits.get("min"), "max": limits.get("max")}
        result["yield_pct"] = round(100 * inside / len(values), 2)
    return result
