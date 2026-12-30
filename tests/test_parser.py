import pytest

from src.parser import SimulationError, decode_log, parse_log, parse_measurements

NGSPICE_LOG = """
Doing analysis at TEMP = 25.000000 and TNOM = 27.000000
No. of Data Rows : 86112
  Measurements for Transient Analysis

vout_avg            =  4.98864e+00 from=  3.00000e-04 to=  4.00000e-04
vout_ripple         =  7.25127e-03 from=  3.00000e-04 to=  4.00000e-04
pin                 =  5.23269e+00 from=  3.00000e-04 to=  4.00000e-04
pout                =  4.97732e+00 from=  3.00000e-04 to=  4.00000e-04
efficiency          =  9.51196e+01
vout_pre            =  4.98830e+00 from=  2.50000e-04 to=  3.00000e-04

Total analysis time (seconds) = 0.353399
"""

LTSPICE_LOG = """Circuit: * 12V-to-5V synchronous buck converter
vout_avg: AVG(v(vload))=4.98864 FROM 0.0003 TO 0.0004
vout_ripple: PP(v(vload))=0.00725127 FROM 0.0003 TO 0.0004
pin: AVG(v(pin_i))=5.23269 FROM 0.0003 TO 0.0004
pout: AVG(v(pout_i))=4.97732 FROM 0.0003 TO 0.0004
efficiency: 100*POUT/PIN=95.1196
vout_pre: AVG(v(vload))=4.9883 FROM 0.00025 TO 0.0003
"""

EXPECTED = {
    "vout_avg": 4.98864, "vout_ripple": 7.25127e-3, "pin": 5.23269,
    "pout": 4.97732, "efficiency": 95.1196, "vout_pre": 4.9883,
}


@pytest.mark.parametrize("log", [NGSPICE_LOG, LTSPICE_LOG], ids=["ngspice", "ltspice"])
def test_parses_both_log_formats(log):
    assert parse_measurements(log) == pytest.approx(EXPECTED)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le"])
def test_log_encodings(tmp_path, encoding):
    path = tmp_path / "run.log"
    path.write_bytes(LTSPICE_LOG.encode(encoding))
    assert parse_log(path) == pytest.approx(EXPECTED)


def test_failed_measurement_is_reported_by_name():
    log = NGSPICE_LOG.replace("pin                 =  5.23269e+00", "pin                 =  failed")
    with pytest.raises(SimulationError, match="missing measurements: pin$"):
        parse_measurements(log)


def test_simulator_error_text_is_included():
    with pytest.raises(SimulationError, match="Timestep too small"):
        parse_measurements("Error: Timestep too small\n")


def test_non_utf8_bytes_do_not_crash():
    assert "ok" in decode_log(b"\xb5 ok")
