"""PVT and Monte Carlo sweeps, plus line/load regulation."""

from __future__ import annotations

import itertools
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .netlist import NETLIST_PATH, ROOT, OperatingPoint, render_netlist
from .parser import SimulationError
from .simulator import SimulatorBackend
from .specs import ERROR, Limits, build_limits, evaluate

BUILD_DIR = ROOT / "build"
Row = dict[str, Any]


def pvt_points(config: dict[str, Any]) -> list[OperatingPoint]:
    nominal, axes = OperatingPoint(**config["nominal"]), config["pvt"]
    return [
        replace(nominal, vin=v, rload=r, temp_c=t)
        for t, v, r in itertools.product(axes["temp_c"], axes["vin"], axes["rload"])
    ]


def monte_carlo_points(config: dict[str, Any]) -> list[OperatingPoint]:
    nominal, mc = OperatingPoint(**config["nominal"]), config["monte_carlo"]
    rng, tol = np.random.default_rng(mc["seed"]), mc["tolerance"]
    shape = (mc["trials"], len(mc["parameters"]))
    if mc["distribution"] == "uniform":
        deviations = rng.uniform(-tol, tol, shape)
    elif mc["distribution"] == "gaussian":
        deviations = np.clip(rng.normal(0, tol / 3, shape), -tol, tol)
    else:
        raise ValueError(f"unknown distribution: {mc['distribution']}")
    return [
        replace(
            nominal,
            **{p: getattr(nominal, p) * (1 + float(d)) for p, d in zip(mc["parameters"], row)},
        )
        for row in deviations
    ]


def simulate(
    points: Sequence[OperatingPoint],
    backend: SimulatorBackend,
    limits: Limits,
    *,
    tag: str,
    settle_tolerance_v: float,
    jobs: int | None = None,
    build_dir: Path = BUILD_DIR,
) -> list[Row]:
    """Run every point in parallel, preserving order.

    A point that fails to simulate becomes an ERROR row; it does not abort the sweep.
    """
    template = NETLIST_PATH.read_text()

    def run_one(item: tuple[int, OperatingPoint]) -> Row:
        index, point = item
        row: Row = {"id": index, **asdict(point)}
        try:
            m = backend.run(render_netlist(template, point), build_dir, f"{tag}_{index:03d}")
            drift = abs(m["vout_avg"] - m["vout_pre"])
            if drift > settle_tolerance_v:
                raise SimulationError(f"not settled: VOUT drifted {drift * 1e3:.2f} mV")
        except SimulationError as exc:
            return row | {"status": ERROR, "violations": str(exc)}
        row |= {
            "iout_a": m["vout_avg"] / point.rload,
            "vout_avg_v": m["vout_avg"],
            "vout_ripple_mv": m["vout_ripple"] * 1e3,
            "pin_w": m["pin"],
            "pout_w": m["pout"],
            "efficiency_pct": m["efficiency"],
        }
        status, violations = evaluate(row, limits)
        return row | {"status": status, "violations": "; ".join(violations)}

    # Each worker only waits on one single-threaded simulator process.
    workers = jobs or max(1, (os.cpu_count() or 2) - 2)
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(run_one, enumerate(points, start=1)))


def run_pvt(config: dict[str, Any], backend: SimulatorBackend, jobs: int | None = None) -> list[Row]:
    return simulate(
        pvt_points(config), backend, build_limits(config["limits"]), tag="pvt", jobs=jobs,
        settle_tolerance_v=config["simulation"]["settle_tolerance_v"],
    )


def run_monte_carlo(
    config: dict[str, Any], backend: SimulatorBackend, jobs: int | None = None
) -> list[Row]:
    limits = build_limits(config["limits"] | config["monte_carlo_limits"])
    return simulate(
        monte_carlo_points(config), backend, limits, tag="mc", jobs=jobs,
        settle_tolerance_v=config["simulation"]["settle_tolerance_v"],
    )


def compute_regulation(rows: Sequence[Row], config: dict[str, Any]) -> list[Row]:
    """Box-method regulation: (max - min) VOUT over the swept axis, % of mean.

    The reference is the mean VOUT of the group. Groups that
    contain an ERROR row are reported as ERROR, as the spread would be understated.
    """
    limits = build_limits(config["regulation_limits"])
    results: list[Row] = []
    for metric, fixed, label in (
        ("line_regulation_pct", "rload", "RLOAD={:g} Ω"),
        ("load_regulation_pct", "vin", "VIN={:g} V"),
    ):
        groups: dict[tuple[float, float], list[Row]] = defaultdict(list)
        for row in rows:
            groups[row["temp_c"], row[fixed]].append(row)
        for (temp_c, value), members in groups.items():
            entry: Row = {"metric": metric, "temp_c": temp_c, "condition": label.format(value)}
            if any(m["status"] == ERROR for m in members):
                results.append(entry | {"value": None, "status": ERROR})
                continue
            vouts = [m["vout_avg_v"] for m in members]
            pct = 100 * (max(vouts) - min(vouts)) / (sum(vouts) / len(vouts))
            status, _ = evaluate({metric: pct}, {metric: limits[metric]})
            results.append(entry | {"value": pct, "status": status})
    return results
