"""SPICE backends behind one interface."""

from __future__ import annotations

import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path

from .parser import SimulationError, parse_log


class SimulatorBackend(ABC):
    """Runs a deck in batch mode and returns its measurements."""

    name: str

    def __init__(self, executable: str, timeout_s: float = 60):
        self.executable = executable
        self.timeout_s = timeout_s

    @classmethod
    @abstractmethod
    def find(cls) -> str | None:
        """Path to the installed executable, or None."""

    @abstractmethod
    def command(self, deck: Path, log: Path) -> list[str]:
        """Batch-mode command line."""

    def prepare(self, netlist: str) -> str:
        """Adapt the (ngspice-flavoured) netlist to this simulator's dialect."""
        return netlist

    def run(self, netlist: str, workdir: Path, stem: str) -> dict[str, float]:
        workdir = workdir.resolve()  # the simulator runs with cwd=workdir
        workdir.mkdir(parents=True, exist_ok=True)
        deck, log = workdir / f"{stem}.cir", workdir / f"{stem}.log"
        log.unlink(missing_ok=True)  # never parse a stale log
        deck.write_text(self.prepare(netlist))
        try:
            proc = subprocess.run(
                self.command(deck, log),
                cwd=workdir,
                capture_output=True,
                timeout=self.timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise SimulationError(f"{self.name} timed out after {self.timeout_s:g} s") from exc
        except OSError as exc:
            raise SimulationError(f"could not start {self.name}: {exc}") from exc
        if not log.exists():
            raise SimulationError(f"{self.name} wrote no log (exit code {proc.returncode})")
        measurements = parse_log(log)
        if proc.returncode != 0:
            raise SimulationError(f"{self.name} exited with code {proc.returncode}")
        return measurements


class NgspiceBackend(SimulatorBackend):
    name = "ngspice"

    @classmethod
    def find(cls) -> str | None:
        return shutil.which("ngspice")

    def command(self, deck: Path, log: Path) -> list[str]:
        return [self.executable, "-b", "-o", str(log), str(deck)]


class LTspiceBackend(SimulatorBackend):
    name = "ltspice"
    MACOS_PATH = Path("/Applications/LTspice.app/Contents/MacOS/LTspice")

    @classmethod
    def find(cls) -> str | None:
        return str(cls.MACOS_PATH) if cls.MACOS_PATH.exists() else shutil.which("ltspice")

    def command(self, deck: Path, log: Path) -> list[str]:
        return [self.executable, "-b", str(deck)]  # writes <deck>.log next to the deck

    def prepare(self, netlist: str) -> str:
        def convert(match: re.Match[str]) -> str:
            line = re.sub(r"\bparam='([^']*)'", r"PARAM \1", match[0])
            return re.sub(r"\b(from|to)=", lambda m: m[1].upper() + " ", line)

        return re.sub(r"^\.meas .*$", convert, netlist, flags=re.MULTILINE)


BACKENDS: dict[str, type[SimulatorBackend]] = {
    "ltspice": LTspiceBackend,
    "ngspice": NgspiceBackend,
}


def detect_backend(preferred: str = "auto", timeout_s: float = 60) -> SimulatorBackend:
    """Return the requested backend, or the first installed one for ``auto``."""
    names = list(BACKENDS) if preferred == "auto" else [preferred]
    for name in names:
        executable = BACKENDS[name].find()
        if executable:
            return BACKENDS[name](executable, timeout_s)
    raise SimulationError(
        f"no SPICE simulator found (looked for: {', '.join(names)}). "
        "Install one with: brew install ngspice"
    )
