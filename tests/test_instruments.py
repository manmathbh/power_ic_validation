import pytest

from src.bench import VirtualDut, sweep
from src.instruments import InstrumentError, open_bench


@pytest.fixture
def bench():
    with open_bench() as opened:
        yield opened


def spice_row(vin, rload):
    return {"vin": vin, "rload": rload, "status": "PASS", "vout_avg_v": 5.0,
            "vout_ripple_mv": 8.0, "pin_w": 25 / rload / 0.95, "efficiency_pct": 95.0}


def make_dut(config, noise=0.0):
    plan = config["bench"]
    rows = [spice_row(v, r) for v in plan["vin"] for r in plan["rload"]]
    return VirtualDut(rows, {"vavg_v": noise, "vpp_v": noise, "iin_rel": noise}, seed=1)


def test_identification(bench):
    assert bench.psu.identify() == "VIRTUAL,PSU-3005,SN0001,1.0"
    assert bench.scope.identify() == "VIRTUAL,DSO-1104,SN0002,1.0"


def test_psu_settings_round_trip(bench):
    bench.psu.voltage = 13.5
    bench.psu.current_limit = 2.25
    assert bench.psu.voltage == 13.5
    assert bench.psu.current_limit == 2.25
    assert bench.psu.output is False
    bench.psu.output = True
    assert bench.psu.output is True


def test_scope_timebase_round_trip(bench):
    bench.scope.timebase = 2e-6
    assert bench.scope.timebase == pytest.approx(2e-6)


@pytest.mark.parametrize("command", ["VOLT 99", "CURR -1", "OUTP MAYBE", "BOGUS 1"])
def test_rejected_commands_raise_and_leave_state_unchanged(bench, command):
    bench.psu.voltage = 12
    with pytest.raises(InstrumentError, match="Command error"):
        bench.psu.write(command)
    assert bench.psu.voltage == 12
    assert bench.psu.read_errors() == []


def test_measurements_follow_the_dut(bench, config):
    dut = make_dut(config)
    bench.psu.voltage, bench.psu.current_limit = 12, 3
    dut.settle(bench, 5)
    assert bench.scope.measure_vavg() == 0  # output still off
    bench.psu.output = True
    dut.settle(bench, 5)
    assert bench.scope.measure_vavg() == pytest.approx(5.0)
    assert bench.scope.measure_vpp() == pytest.approx(0.008)
    assert bench.psu.measure_current() == pytest.approx(25 / 5 / 0.95 / 12, abs=1e-6)


def test_current_limit_drops_the_output(bench, config):
    bench.psu.voltage, bench.psu.current_limit, bench.psu.output = 12, 0.1, True
    make_dut(config).settle(bench, 2.5)
    assert bench.psu.measure_current() == pytest.approx(0.1)
    assert bench.scope.measure_vavg() == 0


def test_sweep_covers_plan_and_leaves_output_off(bench, config):
    rows = sweep(bench, make_dut(config), config)
    assert len(rows) == 9
    assert all(r["status"] == "PASS" for r in rows)
    assert all(r["efficiency_pct"] == pytest.approx(95.0, abs=0.01) for r in rows)
    assert bench.psu.output is False


def test_unknown_condition_is_an_error(bench, config):
    bench.psu.voltage, bench.psu.output = 11, True
    with pytest.raises(LookupError, match="no SPICE data"):
        make_dut(config).settle(bench, 5)
