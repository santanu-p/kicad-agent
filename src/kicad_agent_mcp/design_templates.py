"""Starter design templates: parameterized specs for common boards."""
from __future__ import annotations

import copy


def _pins(n):
    return [{"number": str(i + 1)} for i in range(n)]


TEMPLATES = {
    "led_indicator": {
        "description": "Power LED with series resistor from a DC rail",
        "params": {"voltage_v": 5, "resistor": "330"},
        "spec": {
            "name": "led_indicator", "board": {"width_mm": 40, "height_mm": 30},
            "components": [
                {"reference": "J1", "value": "PWR", "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm", "pins": _pins(2)},
                {"reference": "R1", "value": "{resistor}", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
                {"reference": "D1", "value": "LED_RED", "footprint": "LED_SMD:LED_0805", "pins": _pins(2)},
            ],
            "nets": [
                {"name": "VCC", "connections": ["J1.1", "R1.1"]},
                {"name": "GND", "connections": ["J1.2", "D1.2"]},
                {"name": "LED_A", "connections": ["R1.2", "D1.1"]},
            ],
        },
    },
    "ldo_3v3": {
        "description": "AMS1117-3.3 LDO regulator board with input/output caps",
        "params": {},
        "spec": {
            "name": "ldo_3v3", "board": {"width_mm": 50, "height_mm": 35},
            "net_classes": [{"name": "Power", "track_width_mm": 0.6, "nets": ["VIN", "VOUT_3V3"]}],
            "components": [
                {"reference": "J1", "value": "VIN", "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm", "pins": _pins(2)},
                {"reference": "U1", "value": "AMS1117-3.3", "footprint": "Package_TO_SOT_SMD:SOT-223-3_TabPin2", "pins": _pins(3)},
                {"reference": "C1", "value": "10u", "footprint": "Capacitor_SMD:C_1206", "pins": _pins(2)},
                {"reference": "C2", "value": "22u", "footprint": "Capacitor_SMD:C_1206", "pins": _pins(2)},
                {"reference": "J2", "value": "VOUT", "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm", "pins": _pins(2)},
            ],
            "nets": [
                {"name": "VIN", "connections": ["J1.1", "U1.3", "C1.1"]},
                {"name": "GND", "connections": ["J1.2", "U1.1", "C1.2", "C2.2", "J2.2"]},
                {"name": "VOUT_3V3", "connections": ["U1.2", "C2.1", "J2.1"]},
            ],
        },
    },
    "sensor_divider": {
        "description": "Resistive sensor divider into an ADC input with RC filter",
        "params": {"r_top": "10k", "r_bottom": "10k"},
        "spec": {
            "name": "sensor_divider", "board": {"width_mm": 45, "height_mm": 30},
            "components": [
                {"reference": "J1", "value": "SENSOR", "footprint": "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", "pins": _pins(3)},
                {"reference": "R1", "value": "{r_top}", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
                {"reference": "R2", "value": "{r_bottom}", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
                {"reference": "C1", "value": "100n", "footprint": "Capacitor_SMD:C_0805", "pins": _pins(2)},
            ],
            "nets": [
                {"name": "VCC", "connections": ["J1.1", "R1.1"]},
                {"name": "GND", "connections": ["J1.3", "R2.2", "C1.2"]},
                {"name": "ADC_IN", "connections": ["R1.2", "R2.1", "C1.1", "J1.2"]},
            ],
        },
    },
    "mosfet_switch": {
        "description": "Logic-level N-MOSFET low-side switch with gate resistor and flyback diode",
        "params": {},
        "spec": {
            "name": "mosfet_switch", "board": {"width_mm": 50, "height_mm": 35},
            "net_classes": [{"name": "Power", "track_width_mm": 0.8, "nets": ["LOAD_P", "LOAD_N"]}],
            "components": [
                {"reference": "J1", "value": "LOAD", "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm", "pins": _pins(2)},
                {"reference": "Q1", "value": "AO3400", "footprint": "Package_TO_SOT_SMD:SOT-23", "pins": _pins(3)},
                {"reference": "R1", "value": "100", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
                {"reference": "R2", "value": "10k", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
                {"reference": "D1", "value": "SS34", "footprint": "Diode_SMD:D_SMA", "pins": _pins(2)},
                {"reference": "J2", "value": "CTRL", "footprint": "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", "pins": _pins(2)},
            ],
            "nets": [
                {"name": "LOAD_P", "connections": ["J1.1", "D1.2"]},
                {"name": "LOAD_N", "connections": ["J1.2", "Q1.3", "D1.1"]},
                {"name": "GATE", "connections": ["Q1.1", "R1.2", "R2.1"]},
                {"name": "CTRL", "connections": ["J2.1", "R1.1"]},
                {"name": "GND", "connections": ["Q1.2", "R2.2", "J2.2"]},
            ],
        },
    },
}

TEMPLATES["buck_converter"] = {
    "description": "LM2596 buck converter 12V -> 5V/2A (feedback divider, inductor, catch diode)",
    "params": {"r_top": "3.09k", "r_bottom": "1k"},
    "spec": {
        "name": "buck_converter", "board": {"width_mm": 70, "height_mm": 45},
        "net_classes": [{"name": "Power", "track_width_mm": 0.6,
                         "nets": ["VIN", "SW", "VOUT_5V"]}],
        "components": [
            {"reference": "J1", "value": "VIN_12V", "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm", "pins": _pins(2)},
            {"reference": "U1", "value": "LM2596", "footprint": "Package_TO_SOT_SMD:TO-263-5_TabPin3", "pins": _pins(5)},
            {"reference": "C1", "value": "470u", "footprint": "Capacitor_THT:CP_Radial_D10.0mm_P5.00mm", "pins": _pins(2)},
            {"reference": "L1", "value": "68u", "footprint": "Inductor_SMD:L_12x12mm_H8mm", "pins": _pins(2)},
            {"reference": "D1", "value": "SS34", "footprint": "Diode_SMD:D_SMB", "pins": _pins(2)},
            {"reference": "C2", "value": "220u", "footprint": "Capacitor_THT:CP_Radial_D10.0mm_P5.00mm", "pins": _pins(2)},
            {"reference": "R1", "value": "{r_top}", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
            {"reference": "R2", "value": "{r_bottom}", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
            {"reference": "J2", "value": "VOUT_5V", "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm", "pins": _pins(2)},
        ],
        "nets": [
            {"name": "VIN", "connections": ["J1.1", "U1.1", "C1.1"]},
            {"name": "SW", "connections": ["U1.2", "L1.1", "D1.2"]},
            {"name": "GND", "connections": ["J1.2", "U1.3", "U1.5", "C1.2", "D1.1", "C2.2", "R2.2", "J2.2"]},
            {"name": "VOUT_5V", "connections": ["L1.2", "C2.1", "R1.1", "J2.1"]},
            {"name": "FB", "connections": ["U1.4", "R1.2", "R2.1"]},
        ],
    },
}

TEMPLATES["esp32_breakout"] = {
    "description": "ESP32-WROOM breakout with 3.3V LDO, USB power input and GPIO headers",
    "params": {},
    "spec": {
        "name": "esp32_breakout", "board": {"width_mm": 65, "height_mm": 45},
        "net_classes": [{"name": "Power", "track_width_mm": 0.5, "nets": ["VIN_5V", "VOUT_3V3"]}],
        "components": [
            {"reference": "J1", "value": "USB_5V", "footprint": "Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal", "pins": _pins(4)},
            {"reference": "U1", "value": "AMS1117-3.3", "footprint": "Package_TO_SOT_SMD:SOT-223-3_TabPin2", "pins": _pins(3)},
            {"reference": "C1", "value": "10u", "footprint": "Capacitor_SMD:C_1206", "pins": _pins(2)},
            {"reference": "C2", "value": "22u", "footprint": "Capacitor_SMD:C_1206", "pins": _pins(2)},
            {"reference": "U2", "value": "ESP32-WROOM-32", "footprint": "RF_Module:ESP32-WROOM-32", "pins": _pins(8)},
            {"reference": "J2", "value": "GPIO_L", "footprint": "Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical", "pins": _pins(8)},
            {"reference": "J3", "value": "GPIO_R", "footprint": "Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical", "pins": _pins(8)},
            {"reference": "R1", "value": "10k", "footprint": "Resistor_SMD:R_0805", "pins": _pins(2)},
            {"reference": "C3", "value": "100n", "footprint": "Capacitor_SMD:C_0805", "pins": _pins(2)},
        ],
        "nets": [
            {"name": "VIN_5V", "connections": ["J1.1", "U1.3", "C1.1"]},
            {"name": "GND", "connections": ["J1.4", "U1.1", "C1.2", "C2.2", "U2.2", "C3.2", "J2.8", "J3.8"]},
            {"name": "VOUT_3V3", "connections": ["U1.2", "C2.1", "U2.1", "R1.1", "C3.1", "J2.1", "J3.1"]},
            {"name": "EN", "connections": ["U2.3", "R1.2"]},
            {"name": "GPIO0", "connections": ["U2.4", "J2.2"]},
            {"name": "GPIO2", "connections": ["U2.5", "J2.3"]},
            {"name": "TXD0", "connections": ["U2.6", "J3.2"]},
            {"name": "RXD0", "connections": ["U2.7", "J3.3"]},
            {"name": "GPIO21", "connections": ["U2.8", "J3.4"]},
        ],
    },
}


def list_templates() -> dict:
    return {"templates": [
        {"name": name, "description": t["description"],
         "params": t["params"],
         "components": len(t["spec"]["components"])}
        for name, t in TEMPLATES.items()]}


def template_spec(name: str, params: dict | None = None) -> dict:
    if name not in TEMPLATES:
        raise ValueError(f"unknown template {name}; "
                         f"available: {sorted(TEMPLATES)}")
    template = TEMPLATES[name]
    merged = {**template["params"], **(params or {})}
    spec = copy.deepcopy(template["spec"])
    for comp in spec["components"]:
        for key, value in merged.items():
            comp["value"] = comp["value"].replace("{" + key + "}", str(value))
    return spec
