"""Simulated hardware-in-the-loop sweep.

pyvisa-sim instruments only echo stored values, so ``VirtualDut`` closes the loop:
it reads what the supply is actually set to, looks up the SPICE result for that
condition, and presents the terminal voltages and currents (with noise) to the
instruments. The sweep itself then uses only the ordinary drivers. Bench-to-SPICE
agreement therefore checks the instrument path, not the converter model.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Sequence

import numpy as np

from .instruments import Bench, open_bench
from .netlist import OperatingPoint
from .runner import Row, simulate
from .simulator import SimulatorBackend
from .specs import ERROR, build_limits, evaluate


class VirtualDut:
    """The converter as seen by the bench, backed by SPICE rows."""

    def __init__(self, rows: Sequence[Row], noise: dict[str, float], seed: int):
        self._rows = {(r["vin"], r["rload"]): r for r in rows if r["status"] != ERROR}
        self._noise = noise
        self._rng = np.random.default_rng(seed)

    def settle(self, bench: Bench, rload: float) -> None:
        """Update instrument readings from the present supply settings and load."""
        volts = vavg = vpp = amps = 0.0
        if bench.psu.output:
            volts = bench.psu.voltage
            try:
                row = self._rows[volts, rload]
            except KeyError:
                raise LookupError(f"no SPICE data for VIN={volts:g} V, RLOAD={rload:g} Ω") from None
            amps = row["pin_w"] / volts
            if amps > bench.psu.current_limit:
                # Supply in constant current: the input sags and the converter drops out.
                volts, amps = 0.0, bench.psu.current_limit
            else:
                vavg = row["vout_avg_v"] + self._rng.normal(0, self._noise["vavg_v"])
                vpp = abs(row["vout_ripple_mv"] / 1e3 + self._rng.normal(0, self._noise["vpp_v"]))
                amps *= 1 + self._rng.normal(0, self._noise["iin_rel"])
        bench.psu.write(f"SIM:VOLT {volts:.6f}")
        bench.psu.write(f"SIM:CURR {amps:.6f}")
        bench.scope.write(f"SIM:VAVG {vavg:.6f}")
        bench.scope.write(f"SIM:VPP {vpp:.6f}")


def sweep(bench: Bench, dut: VirtualDut, config: dict[str, Any]) -> list[Row]:
    """Step the supply and load, measure, and judge against the datasheet limits."""
    limits, plan = build_limits(config["limits"]), config["bench"]
    bench.scope.timebase = 1e-6
    bench.psu.current_limit = plan["current_limit_a"]
    rows: list[Row] = []
    for rload in plan["rload"]:
        for vin in plan["vin"]:
            bench.psu.voltage = vin
            bench.psu.output = True
            dut.settle(bench, rload)
            vavg = bench.scope.measure_vavg()
            pin = bench.psu.measure_voltage() * bench.psu.measure_current()
            row: Row = {
                "vin": vin,
                "rload": rload,
                "vout_avg_v": vavg,
                "vout_ripple_mv": bench.scope.measure_vpp() * 1e3,
                "iin_a": bench.psu.measure_current(),
                "efficiency_pct": 100 * vavg**2 / rload / pin if pin else 0.0,
            }
            status, violations = evaluate(row, limits)
            rows.append(row | {"status": status, "violations": "; ".join(violations)})
            bench.psu.output = False
    return rows


def run_bench(
    config: dict[str, Any], backend: SimulatorBackend, jobs: int | None = None
) -> tuple[list[str], list[Row]]:
    """Simulate the DUT at the bench conditions, then run the SCPI sweep."""
    nominal, plan = OperatingPoint(**config["nominal"]), config["bench"]
    points = [replace(nominal, vin=v, rload=r) for r in plan["rload"] for v in plan["vin"]]
    truth = simulate(
        points, backend, build_limits(config["limits"]), tag="bench", jobs=jobs,
        settle_tolerance_v=config["simulation"]["settle_tolerance_v"],
    )
    dut = VirtualDut(truth, plan["noise"], plan["seed"])
    with open_bench() as bench:
        identities = [bench.psu.identify(), bench.scope.identify()]
        rows = sweep(bench, dut, config)
    for row, spice in zip(rows, truth):
        row["spice_vout_avg_v"] = spice["vout_avg_v"]
        row["spice_efficiency_pct"] = spice["efficiency_pct"]
    return identities, rows
