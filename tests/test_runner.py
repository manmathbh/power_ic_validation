import os

import pytest

from src.netlist import NETLIST_PATH, OperatingPoint, render_netlist
from src.parser import SimulationError
from src.runner import monte_carlo_points, pvt_points, simulate
from src.simulator import LTspiceBackend, NgspiceBackend, SimulatorBackend, detect_backend
from src.specs import build_limits

needs_ngspice = pytest.mark.skipif(NgspiceBackend.find() is None, reason="ngspice not installed")


class FakeBackend(SimulatorBackend):
    """Returns canned measurements; fails at VIN=14."""

    name = "fake"

    def __init__(self, vout_pre=5.0):
        super().__init__("fake")
        self.vout_pre = vout_pre

    @classmethod
    def find(cls):
        return "fake"

    def command(self, deck, log):
        return []

    def run(self, netlist, workdir, stem):
        if ".param VIN=14\n" in netlist:
            raise SimulationError("no convergence")
        return {"vout_avg": 5.0, "vout_ripple": 0.01, "pin": 5.4, "pout": 5.0,
                "efficiency": 92.6, "vout_pre": self.vout_pre}


def run_fake(config, points, backend):
    return simulate(points, backend, build_limits(config["limits"]), tag="t",
                    settle_tolerance_v=0.002, jobs=2)


def test_pvt_grid_is_complete_and_unique(config):
    points = pvt_points(config)
    assert len(points) == len(set(points)) == 60
    assert {p.temp_c for p in points} == {-40, 25, 85, 125}


@pytest.mark.parametrize("distribution", ["uniform", "gaussian"])
def test_monte_carlo_is_bounded_and_reproducible(config, distribution):
    config["monte_carlo"]["distribution"] = distribution
    points = monte_carlo_points(config)
    assert points == monte_carlo_points(config)
    assert len(set(points)) == 30
    for p in points:
        for name in ("l", "c", "r_on"):
            assert abs(getattr(p, name) / config["nominal"][name] - 1) <= 0.05 + 1e-12
        assert (p.vin, p.rload, p.temp_c) == (12, 5, 25)


def test_failed_point_becomes_error_row_without_aborting(config):
    rows = run_fake(config, [OperatingPoint(v, 5, 25) for v in (14, 12)], FakeBackend())
    assert [r["status"] for r in rows] == ["ERROR", "PASS"]
    assert rows[0]["violations"] == "no convergence"


def test_unsettled_point_is_an_error(config):
    rows = run_fake(config, [OperatingPoint(12, 5, 25)], FakeBackend(vout_pre=4.9))
    assert rows[0]["status"] == "ERROR" and "not settled" in rows[0]["violations"]


def test_detect_backend(monkeypatch):
    monkeypatch.setattr(LTspiceBackend, "find", classmethod(lambda cls: None))
    monkeypatch.setattr(NgspiceBackend, "find", classmethod(lambda cls: "/bin/ngspice"))
    assert detect_backend().name == "ngspice"
    with pytest.raises(SimulationError, match="no SPICE simulator"):
        detect_backend("ltspice")


def test_ltspice_dialect_conversion():
    deck = LTspiceBackend("LTspice").prepare(NETLIST_PATH.read_text())
    assert ".meas tran EFFICIENCY PARAM 100*POUT/PIN" in deck
    assert ".meas tran VOUT_AVG AVG v(vload) FROM {TMEAS} TO {TSTOP}" in deck


def test_missing_executable_is_a_simulation_error(tmp_path):
    with pytest.raises(SimulationError, match="could not start"):
        NgspiceBackend(str(tmp_path / "nope")).run("* x", tmp_path, "x")


@needs_ngspice
def test_ngspice_end_to_end_with_relative_workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    netlist = render_netlist(NETLIST_PATH.read_text(), OperatingPoint(12, 5, 25))
    m = detect_backend("ngspice").run(netlist, type(tmp_path)("scratch"), "nominal")
    assert m["vout_avg"] == pytest.approx(5.0, rel=0.01)
    assert m["pout"] == pytest.approx(m["vout_avg"] ** 2 / 5, rel=1e-3)
    assert m["efficiency"] == pytest.approx(100 * m["pout"] / m["pin"], rel=1e-4)
    # First-order check: inductor ripple current (0.58 A p-p) times ESR (12 mohm).
    assert m["vout_ripple"] == pytest.approx(7e-3, rel=0.15)
    assert os.path.exists("scratch/nominal.log")


@needs_ngspice
def test_ngspice_broken_deck_is_a_simulation_error(tmp_path):
    with pytest.raises(SimulationError):
        detect_backend("ngspice").run("* broken\nR1 a 0\n.end\n", tmp_path, "broken")
