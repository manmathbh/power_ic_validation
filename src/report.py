"""CSV export, plots and the self-contained HTML report."""

from __future__ import annotations

import base64
import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from jinja2 import Environment, FileSystemLoader

from .runner import Row
from .specs import ERROR, FAIL, PASS, Limits, build_limits

TEMPLATES = Path(__file__).parent / "templates"
PLOTS = {
    "efficiency_vs_load.png": "Efficiency versus load current at 25 °C, one curve per input voltage",
    "ripple_vs_temp.png": "Output ripple versus temperature, one curve per input voltage",
    "monte_carlo_efficiency.png": "Histogram of Monte Carlo efficiency with the lower spec limit",
}

INK, MUTED, GRID, LIMIT = "#191919", "#666666", "#e6e6e6", "#c62828"
SERIES = ("#257de0", "#f47230", "#00b894")  # colour-blind-safe in this order
MARKERS = ("o", "s", "^")

STYLE = {
    "figure.figsize": (7.5, 4.5),
    "savefig.dpi": 200,
    "font.size": 10,
    "text.color": INK,
    "axes.labelcolor": INK,
    "axes.edgecolor": MUTED,
    "axes.titlesize": 12,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": GRID,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "lines.linewidth": 2,
    "lines.markersize": 6,
    "legend.frameon": False,
}


def write_csv(rows: Sequence[Row], path: Path) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fields, restval="")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {k: f"{v:.6g}" if isinstance(v, float) else v for k, v in row.items()}
            )


def _valid(rows: Sequence[Row]) -> list[Row]:
    return [row for row in rows if row["status"] != ERROR]


def _save(fig: plt.Figure, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _plot_by_vin(ax: plt.Axes, rows: Sequence[Row], x: str, y: str) -> None:
    for index, vin in enumerate(sorted({row["vin"] for row in rows})):
        curve = sorted((r[x], r[y]) for r in rows if r["vin"] == vin)
        ax.plot(
            *zip(*curve),
            color=SERIES[index % len(SERIES)],
            marker=MARKERS[index % len(MARKERS)],
            label=f"VIN = {vin:g} V",
        )


def _limit_line(ax: plt.Axes, value: float, text: str) -> None:
    ax.axhline(value, color=LIMIT, linestyle="--", linewidth=1.5, label=text)


def _legend_below(ax: plt.Axes) -> None:
    """Keep the legend outside the axes, where limit lines cannot cross it."""
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncols=4)


def plot_efficiency(rows: Sequence[Row], limits: Limits, path: Path) -> None:
    fig, ax = plt.subplots()
    _plot_by_vin(ax, [r for r in _valid(rows) if r["temp_c"] == 25], "iout_a", "efficiency_pct")
    limit = limits["efficiency_pct"].min
    _limit_line(ax, limit, f"Spec min {limit:g} %")
    ax.set_xscale("log")
    ticks = [0.1, 0.2, 0.5, 1, 2]
    ax.set_xticks(ticks, [f"{t:g}" for t in ticks])
    ax.minorticks_off()
    ax.set(title="Efficiency vs load current (25 °C)", xlabel="Load current (A)", ylabel="Efficiency (%)")
    _legend_below(ax)
    _save(fig, path)


def plot_ripple(rows: Sequence[Row], limits: Limits, rload: float, path: Path) -> None:
    fig, ax = plt.subplots()
    _plot_by_vin(ax, [r for r in _valid(rows) if r["rload"] == rload], "temp_c", "vout_ripple_mv")
    limit = limits["vout_ripple_mv"].max
    _limit_line(ax, limit, f"Spec max {limit:g} mV")
    ax.set_xticks(sorted({r["temp_c"] for r in rows}))
    ax.set_ylim(bottom=0)
    ax.set(
        title=f"Output ripple vs temperature (RLOAD = {rload:g} Ω)",
        xlabel="Temperature (°C)",
        ylabel="Output ripple, peak-to-peak (mV)",
    )
    _legend_below(ax)
    _save(fig, path)


def plot_monte_carlo(rows: Sequence[Row], limits: Limits, path: Path) -> None:
    values = [r["efficiency_pct"] for r in _valid(rows)]
    limit = limits["efficiency_pct"].min
    fig, ax = plt.subplots()
    ax.hist(values, bins=10, color=SERIES[0], edgecolor="white", linewidth=1.5)
    ax.axvline(limit, color=LIMIT, linestyle="--", linewidth=1.5, label=f"Spec min {limit:g} %")
    ax.axvline(
        np.mean(values), color=INK, linestyle=":", linewidth=1.5, label=f"Mean {np.mean(values):.2f} %"
    )
    ax.yaxis.get_major_locator().set_params(integer=True)
    ax.ticklabel_format(axis="x", useOffset=False)
    ax.set(
        title=f"Monte Carlo efficiency at nominal conditions (n = {len(values)})",
        xlabel="Efficiency (%)",
        ylabel="Trials",
    )
    _legend_below(ax)
    _save(fig, path)


def summarize(pvt: Sequence[Row], regulation: Sequence[Row], limits: Limits) -> dict[str, Any]:
    """Counts, plus the corner with the least margin for each limited metric."""
    counts = {s: sum(r["status"] == s for r in pvt) for s in (PASS, FAIL, ERROR)}
    valid = _valid(pvt)
    worst = []
    if valid:
        for name, limit in limits.items():
            row = min(valid, key=lambda r: limit.margin(r[name]))
            worst.append({"limit": limit, "row": row, "value": row[name], "margin": limit.margin(row[name])})
    worst_regulation = {
        metric: max((r for r in regulation if r["metric"] == metric and r["value"] is not None),
                    key=lambda r: r["value"], default=None)
        for metric in ("line_regulation_pct", "load_regulation_pct")
    }
    return {
        "counts": counts,
        "total": len(pvt),
        "pass_rate": 100 * counts[PASS] / len(pvt),
        "worst": worst,
        "worst_regulation": worst_regulation,
    }


def monte_carlo_stats(rows: Sequence[Row], limits: Limits) -> list[dict[str, Any]]:
    stats = []
    for name, limit in limits.items():
        values = np.array([r[name] for r in _valid(rows)])
        stats.append({
            "limit": limit, "mean": values.mean(), "std": values.std(ddof=1),
            "min": values.min(), "max": values.max(),
        })
    return stats


def generate_report(
    config: dict[str, Any],
    backend_name: str,
    pvt: Sequence[Row],
    monte_carlo: Sequence[Row],
    regulation: Sequence[Row],
    bench: Sequence[Row],
    outdir: Path,
) -> dict[str, Any]:
    """Write every artefact to ``outdir`` and return the summary."""
    outdir.mkdir(parents=True, exist_ok=True)
    limits = build_limits(config["limits"])
    mc_limits = build_limits(config["limits"] | config["monte_carlo_limits"])

    write_csv(pvt, outdir / "validation_report.csv")
    write_csv(monte_carlo, outdir / "monte_carlo.csv")
    write_csv(regulation, outdir / "regulation.csv")
    write_csv(bench, outdir / "bench_validation.csv")

    with plt.rc_context(STYLE):
        plot_efficiency(pvt, limits, outdir / "efficiency_vs_load.png")
        plot_ripple(pvt, limits, config["nominal"]["rload"], outdir / "ripple_vs_temp.png")
        plot_monte_carlo(monte_carlo, mc_limits, outdir / "monte_carlo_efficiency.png")

    summary = summarize(pvt, regulation, limits)
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True)
    html = env.get_template("report.html").render(
        config=config,
        backend=backend_name,
        generated=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
        summary=summary,
        limits=limits,
        regulation_limits=build_limits(config["regulation_limits"]),
        regulation=regulation,
        pvt=pvt,
        monte_carlo=monte_carlo,
        mc_passed=sum(r["status"] == PASS for r in monte_carlo),
        mc_stats=monte_carlo_stats(monte_carlo, mc_limits),
        bench=bench,
        plots=[
            {"alt": alt, "data": base64.b64encode((outdir / name).read_bytes()).decode()}
            for name, alt in PLOTS.items()
        ],
    )
    (outdir / "validation_report.html").write_text(html, encoding="utf-8")
    return summary
