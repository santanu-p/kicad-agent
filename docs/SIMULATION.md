# Simulation reference

Built-in zero-dependency SPICE engine (MNA + Newton with step
limiting). When ngspice is installed it can be used for
manufacturer models. **Models are approximate behavioral models —
simulation proves the model, not the board** (no layout parasitics,
thermal effects only where modeled).

## Tools

`spice_simulate`, `export_spice`, `spice_models`, `monte_carlo`,
`worst_case_analysis`, `temperature_sweep`, `sensitivity_analysis`,
`power_budget`.

`spice_simulate` takes `analysis` as an **object**:
`{"type": "op"}` | `{"type": "dc", ...}` | `{"type": "tran", ...}` |
`{"type": "ac", ...}`. Sources are per-net rails
(`"VCC": {"value": 5}`) or dc/pulse/sin/ac source objects.
Convergence is reported; unconverged numbers are never returned as
results. Unsupported devices are excluded with warnings.

## Value syntax

Case matters: `1M` = mega (1e6), `1m` = milli (1e-3). Also `10k`,
`4k7` (= 4.7k), `2M2`, `100nF`, `4.7u`, `1e3`, `330`.

## Built-in models & pin orders

| Device | Models | Pin order |
|---|---|---|
| Diode/LED/zener | Shockley, approximate | D = A, K |
| BJT | 2N2222, 2N3904, BC547, 2N3906, BC557 (Ebers-Moll) | Q = C, B, E |
| MOSFET | 2N7000, AO3400, IRF540, AO3401 (level-1) | M = D, G, S |
| Opamp | GENERIC_OPAMP, LM358, LM741, TL072, NE5532, MCP6002 | 1=IN+, 2=IN−, 3=V+, 4=V−, 5=OUT |
| Comparator | GENERIC_COMPARATOR, LM393, LM339 (open-collector), TLV3501 (push-pull + hysteresis) | same as opamp |

Opamp model: saturating VCVS with gain, offset, rail headroom,
output resistance, soft current limit, single-pole GBW, slew
limiting. Verified anchors: LM358 gain-11 amp, saturation, GBW and
slew behavior; LED Vf temperature direction; RC tau; AC −3 dB.

## Analyses

- `monte_carlo` — seeded R/C/L tolerance sampling; report mean/std
  and yield vs limits.
- `worst_case_analysis` — tolerance corners (full 2ⁿ or
  sensitivity-directed).
- `temperature_sweep` — −40…125 °C; diode Is(T) bandgap physics.
- `sensitivity_analysis` — rank parts by output influence; spend
  tolerance budget where it matters.
