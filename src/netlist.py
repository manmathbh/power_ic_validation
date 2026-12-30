"""Netlist parameterisation: turn the template plus an operating point into a deck."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NETLIST_PATH = ROOT / "circuits" / "buck_converter.cir"


@dataclass(frozen=True)
class OperatingPoint:
    """One simulation condition, in SI units and degrees Celsius."""

    vin: float
    rload: float
    temp_c: float
    l: float = 10e-6
    c: float = 47e-6
    r_on: float = 60e-3

    def spice_params(self) -> dict[str, float]:
        return {
            "VIN": self.vin,
            "RLOAD": self.rload,
            "TEMP_C": self.temp_c,
            "L": self.l,
            "C": self.c,
            "R_ON": self.r_on,
        }

    def __str__(self) -> str:
        return f"VIN={self.vin:g}V RLOAD={self.rload:g}ohm T={self.temp_c:g}C"


def render_netlist(template: str, point: OperatingPoint) -> str:
    """Override the configurable ``.param`` lines and the ``.temp`` card.

    Raises ValueError unless each one appears exactly once, so a renamed
    parameter cannot silently leave a sweep running at its default value.
    """
    substitutions = {
        rf"^\.param[ \t]+{name}[ \t]*=.*$": f".param {name}={value:.9g}"
        for name, value in point.spice_params().items()
    }
    substitutions[r"^\.temp[ \t]+.*$"] = f".temp {point.temp_c:.9g}"

    for pattern, replacement in substitutions.items():
        template, count = re.subn(
            pattern, replacement, template, flags=re.MULTILINE | re.IGNORECASE
        )
        if count != 1:
            raise ValueError(f"expected one line for '{replacement}', found {count}")
    return template
