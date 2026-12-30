# power-ic-validation-suite

Automated validation of a 12 V to 5 V, 2 A synchronous buck converter. It runs real SPICE
simulations over automotive PVT corners and component tolerances, checks the results against
datasheet limits, exercises a virtual SCPI bench, and writes an HTML report.

## Quickstart

```bash
brew install ngspice                      # skip if ngspice or LTspice is installed
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python -m src.cli run-all       # full validation, about 15 s on 10 cores
.venv/bin/python -m src.cli bench         # virtual SCPI bench sweep only
.venv/bin/python -m pytest                # tests
open results/validation_report.html
```

Options: `--backend {auto,ltspice,ngspice}`, `--jobs N`, `--specs FILE`; `run-all` also takes
`--output DIR` and `--strict`.
Exit codes: `0` completed, `1` limits violated (only with `--strict`), `2` simulation error.

## Architecture

```
 config/specs.yaml            circuits/buck_converter.cir
 (corners, limits)                (parameterised deck)
        |                                 |
        v                                 v
 +--------------+   deck per point  +------------------+
 |  runner.py   |------------------>|   simulator.py   |
 |  PVT + MC    |                   | ngspice/LTspice  |
 |  regulation  |<------------------|  -> parser.py    |
 +--------------+   measurements    +------------------+
        |      \
        |       \ SPICE rows        +------------------+  SCPI   +-------------------+
        |        +----------------->|     bench.py     |<------->|  instruments.py   |
        |                           |  VirtualDut      |         |  PSU, scope       |
        v                           +------------------+         |  (pyvisa-sim)     |
 +--------------+                            |                   +-------------------+
 |   specs.py   |                            |
 |  Pass/Fail   |                            |
 +--------------+                            |
        |                                    |
        v                                    v
 +----------------------------------------------------+
 |  report.py -> results/  (CSV, PNG, HTML)           |
 +----------------------------------------------------+
```

## Results

52 of 60 PVT corners pass (86.7 %). All 30 Monte Carlo trials and all 32 regulation checks pass.

| VIN (V) | RLOAD (Ω) | Temp (°C) | VOUT (V) | Ripple (mV) | Efficiency (%) | Result |
|--------:|----------:|----------:|---------:|------------:|---------------:|:-------|
| 12 | 5 | 25 | 4.989 | 7.3 | 95.3 | PASS |
| 10 | 2.5 | 125 | 4.956 | 2.9 | 93.2 | PASS |
| 12 | 50 | 25 | 4.996 | 7.1 | 86.3 | PASS |
| 14 | 2.5 | -40 | 4.970 | 18.7 | 94.8 | **FAIL** |
| 14 | 50 | -40 | 4.985 | 18.3 | 84.5 | **FAIL** |
| 14 | 50 | 125 | 4.971 | 3.6 | 84.2 | **FAIL** |

The failures have two causes:

- **Ripple at -40 °C, VIN = 14 V (all five loads).** Capacitor ESR rises when cold, and inductor
  ripple current is highest at maximum VIN.
- **Efficiency at 14 V, 50 Ω (all four temperatures).** At 0.1 A, fixed quiescent, gate-drive and
  ripple-current losses dominate. The converter has no light-load (pulse-skipping) mode.

| Regulation | Limit | Worst case | Condition |
|:-----------|------:|-----------:|:----------|
| Line (10 to 14 V) | 0.10 % | 0.003 % | RLOAD=2.5 Ω, -40 °C |
| Load (2.5 to 50 Ω) | 0.50 % | 0.312 % | VIN=14 V, 125 °C |

![Efficiency vs load](results/efficiency_vs_load.png)
![Ripple vs temperature](results/ripple_vs_temp.png)
![Monte Carlo efficiency](results/monte_carlo_efficiency.png)

## Model scope and limitations

- **Closed loop.** Voltage-mode PWM at 500 kHz with input feed-forward, a type-III compensator,
  dead time and body diodes. Component values are in the netlist.
- **Behavioural, not a real part.** Switches are resistive. Gate-charge, quiescent and switching
  overlap losses are lumped into one source. Temperature coefficients and limits are plausible
  values chosen for this demo; the limits were set so that some extreme corners fail.
- **Temperature is the only process-like axis in the PVT grid.** Component spread is covered by
  the Monte Carlo sweep, at nominal conditions only.
- **Settling is checked.** A point whose average VOUT is still drifting is reported as `ERROR`.
- **Bench data is derived from SPICE plus noise.** It validates the drivers and the sweep, not
  the converter. `SIM:*` commands in `config/sim_bench.yaml` are the simulation back door.
- **LTspice has not been run.** Its command line, dialect conversion and log parsing are
  implemented and unit-tested, but every result here comes from ngspice.

## Using real instruments

Pass a VISA library and addresses to `open_bench("@py", psu_address, scope_address)`. The drivers
use generic SCPI, so check each command against your instrument's programming manual first.
`VirtualDut` is only for simulation.

## Layout

| Path | Purpose |
|:-----|:--------|
| `circuits/buck_converter.cir` | Netlist with `.meas` statements |
| `config/specs.yaml` | Corners, Monte Carlo settings and limits |
| `config/sim_bench.yaml` | pyvisa-sim instrument definitions |
| `src/` | Package; `src/cli.py` is the entry point |
| `tests/` | Tests; those needing ngspice skip if it is missing |
| `results/` | Generated report, committed for reference |
| `build/` | Decks and logs from the last run (ignored by git) |
