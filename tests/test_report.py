import csv
import re

from src.report import PLOTS, generate_report
from src.runner import compute_regulation


def make_rows(config):
    rows = []
    for t in config["pvt"]["temp_c"]:
        for v in config["pvt"]["vin"]:
            for r in config["pvt"]["rload"]:
                rows.append({"id": len(rows) + 1, "vin": v, "rload": r, "temp_c": t, "status": "PASS",
                             "violations": "", "iout_a": 5 / r, "vout_avg_v": 5.0,
                             "vout_ripple_mv": 8.0, "efficiency_pct": 95.5})
    rows[0] |= {"status": "FAIL", "vout_ripple_mv": 30.0, "violations": "Output ripple 30 mV > 18 mV"}
    rows[-1] = {k: rows[-1][k] for k in ("id", "vin", "rload", "temp_c")} | {
        "status": "ERROR", "violations": "<no convergence>"}
    return rows


def test_report_artefacts(tmp_path, config):
    pvt = make_rows(config)
    bench = [{"vin": 12, "rload": 5, "vout_avg_v": 5.0, "vout_ripple_mv": 8.0, "efficiency_pct": 95.0,
              "spice_vout_avg_v": 5.0, "spice_efficiency_pct": 95.0, "status": "PASS"}]
    summary = generate_report(config, "fake", pvt, pvt[1:31], compute_regulation(pvt, config), bench, tmp_path)

    assert summary["counts"] == {"PASS": 58, "FAIL": 1, "ERROR": 1}
    ripple = next(w for w in summary["worst"] if w["limit"].metric == "vout_ripple_mv")
    assert ripple["row"] is pvt[0] and ripple["margin"] == -12

    with (tmp_path / "validation_report.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 60 and rows[0]["status"] == "FAIL"

    for name in PLOTS:
        assert (tmp_path / name).read_bytes().startswith(b"\x89PNG")

    html = (tmp_path / "validation_report.html").read_text(encoding="utf-8")
    assert html.count("data:image/png;base64,") == 3
    assert "&lt;no convergence&gt;" in html
    assert not re.search(r'(?:src|href)="(?!data:)', html), "report must be self-contained"
