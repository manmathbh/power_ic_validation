import math

import pytest

from src.runner import compute_regulation
from src.specs import FAIL, PASS, Limit, build_limits, evaluate

GOOD = {"vout_avg_v": 5.0, "vout_ripple_mv": 10.0, "efficiency_pct": 92.0}


@pytest.fixture
def limits(config):
    return build_limits(config["limits"])


def test_good_point_passes(limits):
    assert evaluate(GOOD, limits) == (PASS, [])


@pytest.mark.parametrize(
    "metric, value",
    [("vout_avg_v", 4.90), ("vout_avg_v", 5.10), ("vout_ripple_mv", 25.0), ("efficiency_pct", 80.0)],
)
def test_each_violation_is_detected(limits, metric, value):
    status, violations = evaluate(GOOD | {metric: value}, limits)
    assert status == FAIL
    assert len(violations) == 1 and limits[metric].label in violations[0]


def test_all_violations_are_listed(limits):
    _, violations = evaluate(GOOD | {"vout_ripple_mv": 25, "efficiency_pct": 80}, limits)
    assert len(violations) == 2


def test_limits_are_inclusive():
    limit = Limit("x", "X", min=1, max=2)
    assert limit.violation(1) is None and limit.violation(2) is None


def test_nan_fails_and_missing_metric_raises(limits):
    assert evaluate(GOOD | {"efficiency_pct": math.nan}, limits)[0] == FAIL
    with pytest.raises(KeyError):
        evaluate({"vout_avg_v": 5.0}, limits)


def test_limit_requires_a_bound():
    with pytest.raises(ValueError):
        Limit("x", "X")


def test_margin_sign():
    limit = Limit("x", "X", min=1, max=3)
    assert limit.margin(1.5) == 0.5
    assert limit.margin(3.5) == -0.5


def _row(vin, rload, vout, status=PASS):
    return {"vin": vin, "rload": rload, "temp_c": 25, "vout_avg_v": vout, "status": status}


def test_regulation_values(config):
    rows = [_row(10, 5, 4.99), _row(14, 5, 5.01), _row(10, 50, 5.00), _row(14, 50, 5.02)]
    result = {(r["metric"], r["condition"]): r for r in compute_regulation(rows, config)}
    line = result["line_regulation_pct", "RLOAD=5 Ω"]
    load = result["load_regulation_pct", "VIN=10 V"]
    assert line["value"] == pytest.approx(0.4) and line["status"] == FAIL
    assert load["value"] == pytest.approx(100 * 0.01 / 4.995) and load["status"] == PASS


def test_regulation_is_not_computed_from_incomplete_groups(config):
    rows = [_row(10, 5, 4.99), {"vin": 14, "rload": 5, "temp_c": 25, "status": "ERROR"}]
    line = next(r for r in compute_regulation(rows, config) if r["metric"] == "line_regulation_pct")
    assert line["status"] == "ERROR" and line["value"] is None
