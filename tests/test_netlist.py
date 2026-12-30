import pytest

from src.netlist import NETLIST_PATH, OperatingPoint, render_netlist

TEMPLATE = NETLIST_PATH.read_text()


def test_overrides_every_configurable_value():
    point = OperatingPoint(vin=14, rload=2.5, temp_c=-40, l=9.5e-6, c=49e-6, r_on=0.063)
    lines = render_netlist(TEMPLATE, point).splitlines()
    for expected in (
        ".param VIN=14", ".param RLOAD=2.5", ".param TEMP_C=-40", ".param L=9.5e-06",
        ".param C=4.9e-05", ".param R_ON=0.063", ".temp -40",
    ):
        assert lines.count(expected) == 1


def test_leaves_the_rest_of_the_circuit_untouched():
    rendered = render_netlist(TEMPLATE, OperatingPoint(14, 2.5, -40)).splitlines()
    original = TEMPLATE.splitlines()
    assert len(rendered) == len(original)
    changed = [old for old, new in zip(original, rendered) if old != new]
    assert all(line.startswith((".param", ".temp")) for line in changed)


def test_similar_parameter_names_are_not_confused():
    rendered = render_netlist(TEMPLATE, OperatingPoint(12, 5, 25))
    assert ".param RON_T={R_ON*(1+4.5m*DT)}" in rendered
    assert ".param C_T={C*(1+0.8m*DT)}" in rendered


@pytest.mark.parametrize("line", [".param VIN=12", ".temp 25"])
def test_missing_or_duplicate_line_is_rejected(line):
    point = OperatingPoint(12, 5, 25)
    with pytest.raises(ValueError, match="found 0"):
        render_netlist(TEMPLATE.replace(line, "* removed", 1), point)
    with pytest.raises(ValueError, match="found 2"):
        render_netlist(TEMPLATE + f"\n{line}\n", point)


def test_netlist_declares_required_measurements():
    for name in ("VOUT_AVG", "VOUT_RIPPLE", "PIN", "POUT", "EFFICIENCY"):
        assert f".meas tran {name} " in TEMPLATE
