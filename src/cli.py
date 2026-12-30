"""Command-line entry point: ``python -m src.cli run-all``."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .bench import run_bench
from .netlist import ROOT
from .parser import SimulationError
from .report import generate_report
from .runner import Row, compute_regulation, run_monte_carlo, run_pvt
from .simulator import BACKENDS, detect_backend
from .specs import ERROR, PASS, SPECS_PATH, load_config


def _count(rows: list[Row]) -> str:
    return f"{sum(r['status'] == PASS for r in rows)}/{len(rows)} pass"


def _print_bench(identities: list[str], rows: list[Row]) -> None:
    for identity in identities:
        print(f"  {identity}")
    print("  VIN(V) RLOAD(ohm)  VOUT(V)  ripple(mV)  eff(%)  result")
    for r in rows:
        print(
            f"  {r['vin']:6g} {r['rload']:10g} {r['vout_avg_v']:8.4f} "
            f"{r['vout_ripple_mv']:11.2f} {r['efficiency_pct']:7.2f}  {r['status']}"
        )


def cmd_run_all(args: argparse.Namespace) -> int:
    config = load_config(args.specs)
    backend = detect_backend(args.backend, config["simulation"]["timeout_s"])
    print(f"Simulator: {backend.name} ({backend.executable})")
    start = time.perf_counter()

    pvt = run_pvt(config, backend, args.jobs)
    print(f"PVT corners:  {_count(pvt)}")
    monte_carlo = run_monte_carlo(config, backend, args.jobs)
    print(f"Monte Carlo:  {_count(monte_carlo)}")
    regulation = compute_regulation(pvt, config)
    print(f"Regulation:   {_count(regulation)}")

    errors = [r for r in pvt + monte_carlo if r["status"] == ERROR]
    for r in errors:
        print(f"  ERROR VIN={r['vin']} RLOAD={r['rload']} T={r['temp_c']}: {r['violations']}", file=sys.stderr)
    if all(r["status"] == ERROR for r in pvt) or all(r["status"] == ERROR for r in monte_carlo):
        raise SimulationError("a whole sweep failed; no report written")

    print("Virtual bench:")
    identities, bench = run_bench(config, backend, args.jobs)
    _print_bench(identities, bench)

    summary = generate_report(config, backend.name, pvt, monte_carlo, regulation, bench, args.output)
    print(f"\nPVT pass rate: {summary['pass_rate']:.1f} %")
    for w in summary["worst"]:
        r = w["row"]
        print(
            f"  Worst {w['limit'].label.lower()}: {w['value']:.3f} {w['limit'].unit} "
            f"(limit {w['limit']}) at VIN={r['vin']} V, RLOAD={r['rload']} ohm, {r['temp_c']} C"
        )
    print(f"Report: {args.output / 'validation_report.html'} ({time.perf_counter() - start:.1f} s)")

    if errors:
        return 2
    failed = any(r["status"] != PASS for r in pvt + monte_carlo + regulation)
    return 1 if args.strict and failed else 0


def cmd_bench(args: argparse.Namespace) -> int:
    config = load_config(args.specs)
    backend = detect_backend(args.backend, config["simulation"]["timeout_s"])
    _print_bench(*run_bench(config, backend, args.jobs))
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--backend", choices=["auto", *BACKENDS], default="auto")
    common.add_argument("--specs", type=Path, default=SPECS_PATH, help="validation plan YAML")
    common.add_argument("--jobs", type=int, help="parallel simulations (default: CPU count - 2)")

    parser = argparse.ArgumentParser(prog="python -m src.cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run_all = commands.add_parser("run-all", parents=[common], help="full validation and report")
    run_all.add_argument("--output", type=Path, default=ROOT / "results")
    run_all.add_argument("--strict", action="store_true", help="exit 1 if any limit is violated")
    run_all.set_defaults(func=cmd_run_all)
    bench = commands.add_parser("bench", parents=[common], help="virtual SCPI bench sweep only")
    bench.set_defaults(func=cmd_bench)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SimulationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
