"""Checks on the published data: shape, consistency and that nothing non-numeric slipped in."""

import json
import math
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "site/data"
pytestmark = pytest.mark.skipif(not (DATA / "wells.json").exists(), reason="site data not built")


def test_index_and_chunks_agree():
    idx = json.loads((DATA / "wells.json").read_text())
    cols = idx["columns"]
    assert all(len(r) == len(cols) for r in idx["rows"])
    c = cols.index("chunk")
    sample = idx["rows"][:: max(len(idx["rows"]) // 200, 1)]
    for r in sample:
        chunk = json.loads((DATA / f"wells/{r[c]}.json").read_text())
        w = chunk[r[0]]
        assert len(w["months"]) == len(w["oil"]) == len(w["gas"]) == len(w["water"]) == len(w["uptime"])
        assert all(0 <= u <= 1.0001 for u in w["uptime"])


def test_locations_are_in_alberta():
    idx = json.loads((DATA / "wells.json").read_text())
    la, lo = idx["columns"].index("lat"), idx["columns"].index("lon")
    for r in idx["rows"]:
        assert 48.9 < r[la] < 60.1 and -120.2 < r[lo] < -109.9


def test_model_beats_baseline_and_reports_honestly():
    ml = json.loads((DATA / "summary.json").read_text())["ml"]
    assert ml["test_wells"] > 500
    assert ml["model"]["median_abs_pct_error"] < ml["arps"]["median_abs_pct_error"]
    assert 0 < ml["p90_p10_coverage_pct"] <= 100


def test_type_curves_are_ordered():
    for tc in json.loads((DATA / "typecurves.json").read_text()).values():
        for p10, p50, p90 in zip(tc["p10"], tc["p50"], tc["p90"]):
            assert p90 <= p50 <= p10 and not math.isnan(p50)
