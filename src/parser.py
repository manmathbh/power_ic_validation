"""Extract .meas results from ngspice and LTspice logs."""

from __future__ import annotations

import math
import re
from pathlib import Path

REQUIRED = ("vout_avg", "vout_ripple", "pin", "pout", "efficiency", "vout_pre")

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
# ngspice:  vout_avg            =  4.98864e+00 from=  3.0e-04 to=  4.0e-04
_NGSPICE = re.compile(rf"^\s*(\w+)\s*=\s*({_NUMBER})(?=\s|$)", re.MULTILINE)
# LTspice:  vout_avg: AVG(v(vload))=4.98864 FROM 0.0003 TO 0.0004
_LTSPICE = re.compile(rf"^\s*(\w+):\s*.*?=\s*({_NUMBER})(?=\s|$)", re.MULTILINE)


class SimulationError(RuntimeError):
    """The simulator failed or did not produce usable measurements."""


def decode_log(raw: bytes) -> str:
    """Decode a log; some LTspice versions write UTF-16 with or without a BOM."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if b"\x00" in raw[:200]:
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def parse_measurements(text: str) -> dict[str, float]:
    """Return the required measurements, keyed in lower case."""
    found: dict[str, float] = {}
    for pattern in (_NGSPICE, _LTSPICE):
        for name, value in pattern.findall(text):
            if name.lower() in REQUIRED:
                found[name.lower()] = float(value)

    missing = [name for name in REQUIRED if not math.isfinite(found.get(name, math.nan))]
    if missing:
        errors = [ln.strip() for ln in text.splitlines() if "error" in ln.lower()][:3]
        detail = f" ({'; '.join(errors)})" if errors else ""
        raise SimulationError(f"missing measurements: {', '.join(missing)}{detail}")
    return found


def parse_log(path: Path) -> dict[str, float]:
    return parse_measurements(decode_log(path.read_bytes()))
