"""SCPI instrument drivers on top of PyVISA.

The drivers contain nothing simulation-specific: point ``open_bench`` at another
VISA library and real addresses to talk to hardware that speaks these commands.
"""

from __future__ import annotations

from pathlib import Path
from types import TracebackType

import pyvisa
from pyvisa.resources import MessageBasedResource

from .netlist import ROOT

SIM_BENCH_PATH = ROOT / "config" / "sim_bench.yaml"
PSU_ADDRESS = "TCPIP0::192.168.0.10::inst0::INSTR"
SCOPE_ADDRESS = "TCPIP0::192.168.0.11::inst0::INSTR"


class InstrumentError(RuntimeError):
    """The instrument reported an error or a malformed response."""


class Instrument:
    """Shared SCPI plumbing. Every write is followed by an error-queue check."""

    MAX_QUEUED_ERRORS = 32

    def __init__(self, resource: MessageBasedResource):
        self.resource = resource
        resource.read_termination = resource.write_termination = "\n"
        resource.timeout = 2000

    def query(self, command: str) -> str:
        return self.resource.query(command).strip()

    def query_float(self, command: str) -> float:
        response = self.query(command)
        try:
            return float(response)
        except ValueError as exc:
            raise InstrumentError(f"{command!r} returned {response!r}") from exc

    def write(self, command: str) -> None:
        self.resource.write(command)
        errors = self.read_errors()
        if errors:
            raise InstrumentError(f"{command!r} rejected: {'; '.join(errors)}")

    def read_errors(self) -> list[str]:
        """Drain the SCPI error queue."""
        errors: list[str] = []
        for _ in range(self.MAX_QUEUED_ERRORS):
            response = self.query("SYST:ERR?")
            if int(response.split(",")[0]) == 0:
                break
            errors.append(response)
        return errors

    def identify(self) -> str:
        return self.query("*IDN?")

    def close(self) -> None:
        self.resource.close()


class PowerSupply(Instrument):
    @property
    def voltage(self) -> float:
        return self.query_float("VOLT?")

    @voltage.setter
    def voltage(self, volts: float) -> None:
        self.write(f"VOLT {volts:.4f}")

    @property
    def current_limit(self) -> float:
        return self.query_float("CURR?")

    @current_limit.setter
    def current_limit(self, amps: float) -> None:
        self.write(f"CURR {amps:.4f}")

    @property
    def output(self) -> bool:
        return self.query("OUTP?").upper() in ("ON", "1")

    @output.setter
    def output(self, enabled: bool) -> None:
        self.write(f"OUTP {'ON' if enabled else 'OFF'}")

    def measure_voltage(self) -> float:
        return self.query_float("MEAS:VOLT?")

    def measure_current(self) -> float:
        return self.query_float("MEAS:CURR?")


class Oscilloscope(Instrument):
    @property
    def timebase(self) -> float:
        """Horizontal scale in seconds per division."""
        return self.query_float("TIM:SCAL?")

    @timebase.setter
    def timebase(self, seconds: float) -> None:
        self.write(f"TIM:SCAL {seconds:.9f}")

    def measure_vavg(self) -> float:
        return self.query_float("MEAS:VAVG?")

    def measure_vpp(self) -> float:
        return self.query_float("MEAS:VPP?")


class Bench:
    """A power supply and an oscilloscope. Leaves the supply off on exit."""

    def __init__(self, visa_library: str, psu_address: str, scope_address: str):
        self.manager = pyvisa.ResourceManager(visa_library)
        try:
            self.psu = PowerSupply(self.manager.open_resource(psu_address))
            self.scope = Oscilloscope(self.manager.open_resource(scope_address))
        except Exception:
            self.manager.close()
            raise

    def __enter__(self) -> "Bench":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self.psu.output = False
        finally:
            self.psu.close()
            self.scope.close()
            self.manager.close()


def open_bench(
    visa_library: str | None = None,
    psu_address: str = PSU_ADDRESS,
    scope_address: str = SCOPE_ADDRESS,
    sim_definition: Path = SIM_BENCH_PATH,
) -> Bench:
    """Open the bench; defaults to the pyvisa-sim virtual instruments."""
    return Bench(visa_library or f"{sim_definition}@sim", psu_address, scope_address)
