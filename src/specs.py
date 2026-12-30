"""Datasheet limits: loading and Pass/Fail evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from .netlist import ROOT

SPECS_PATH = ROOT / "config" / "specs.yaml"

PASS, FAIL, ERROR = "PASS", "FAIL", "ERROR"


@dataclass(frozen=True)
class Limit:
    metric: str
    label: str
    unit: str = ""
    min: float | None = None
    max: float | None = None

    def __post_init__(self) -> None:
        if self.min is None and self.max is None:
            raise ValueError(f"limit for {self.metric} needs a min or a max")

    def margin(self, value: float) -> float:
        """Distance to the nearest limit; negative when violated."""
        margins = []
        if self.min is not None:
            margins.append(value - self.min)
        if self.max is not None:
            margins.append(self.max - value)
        return min(margins)

    def violation(self, value: float) -> str | None:
        # "not >=" rather than "<" so that NaN counts as a violation.
        if self.min is not None and not value >= self.min:
            return f"{self.label} {value:.4g} {self.unit} < {self.min:g} {self.unit}"
        if self.max is not None and not value <= self.max:
            return f"{self.label} {value:.4g} {self.unit} > {self.max:g} {self.unit}"
        return None

    def __str__(self) -> str:
        if self.min is None:
            return f"≤ {self.max:g} {self.unit}"
        if self.max is None:
            return f"≥ {self.min:g} {self.unit}"
        return f"{self.min:g} to {self.max:g} {self.unit}"


Limits = dict[str, Limit]


def load_config(path: Path = SPECS_PATH) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text())


def build_limits(section: Mapping[str, Mapping[str, Any]]) -> Limits:
    return {metric: Limit(metric=metric, **spec) for metric, spec in section.items()}


def evaluate(metrics: Mapping[str, Any], limits: Limits) -> tuple[str, list[str]]:
    """Return (PASS|FAIL, violations). Every limited metric must be present."""
    violations = [v for name, lim in limits.items() if (v := lim.violation(metrics[name]))]
    return (FAIL if violations else PASS), violations
