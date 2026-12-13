import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from leduc.mlops import conformal, drift, synthetic
from leduc.mlops.features import FEATURES, FeatureSpec, early_features, encode, well_frame
from leduc.mlops.model import ForecastModel
from leduc.mlops.pipeline import shift, split


# ---------------------------------------------------------------------------- conformal
def test_conformal_brings_a_too_narrow_range_up_to_its_promise():
    rng = np.random.default_rng(0)
    y = rng.normal(0, 1, 6000)
    low, high = np.full_like(y, -0.8), np.full_like(y, 0.8)    # a "80%" range that really covers ~58%
    assert conformal.coverage(y, low, high) < 0.62
    cal = conformal.calibrate(y[:3000], low[:3000], high[:3000], alpha=0.2)
    lo, hi = conformal.widen(low[3000:], high[3000:], cal)
    assert 0.78 <= conformal.coverage(y[3000:], lo, hi) <= 0.83


def test_conformal_also_narrows_a_range_that_is_too_wide():
    rng = np.random.default_rng(1)
    y = rng.normal(0, 1, 4000)
    cal = conformal.calibrate(y[:2000], np.full(2000, -3.0), np.full(2000, 3.0), alpha=0.2)
    assert cal["q"] < 0
    lo, hi = conformal.widen(np.full(2000, -3.0), np.full(2000, 3.0), cal)
    assert conformal.coverage(y[2000:], lo, hi) == pytest.approx(0.8, abs=0.03)


def test_conformal_groups_get_their_own_width_and_small_groups_fall_back():
    y = np.r_[np.zeros(200), np.full(200, 2.0), np.zeros(10)]
    g = np.r_[np.zeros(200), np.ones(200), np.full(10, 2)]
    cal = conformal.calibrate(y, np.full(410, -0.5), np.full(410, 0.5), alpha=0.2, groups=g)
    assert set(cal["groups"]) == {"0.0", "1.0"}
    assert cal["groups"]["1.0"] > cal["groups"]["0.0"]
    lo, hi = conformal.widen(np.zeros(1), np.zeros(1), cal, groups=np.array([2.0]))
    assert hi[0] == cal["q"]


def test_conformal_quantile_with_too_few_points_uses_the_largest_score():
    assert conformal.quantile(np.array([0.1, 0.5, 0.2]), alpha=0.1) == 0.5


# -------------------------------------------------------------------------------- drift
def test_psi_is_small_for_the_same_population_and_large_for_a_shifted_one():
    rng = np.random.default_rng(2)
    ref = rng.lognormal(3, 0.5, 5000)
    assert drift.psi_numeric(ref, rng.lognormal(3, 0.5, 800)) < drift.STABLE
    assert drift.psi_numeric(ref, rng.lognormal(3.6, 0.5, 800)) > drift.WATCH
    assert drift.level(0.05) == "stable" and drift.level(0.2) == "watch" and drift.level(0.4) == "drift"


def test_psi_counts_a_jump_in_missing_values_as_drift():
    rng = np.random.default_rng(3)
    ref = rng.normal(0, 1, 3000)
    new = rng.normal(0, 1, 500)
    new[:200] = np.nan
    assert drift.psi_numeric(ref, new) > drift.WATCH


def test_categorical_psi_sees_a_change_in_play_mix():
    ref = ["Montney"] * 500 + ["Clearwater"] * 500
    assert drift.psi_categorical(ref, ["Montney"] * 50 + ["Clearwater"] * 50) < 0.01
    assert drift.psi_categorical(ref, ["Montney"] * 90 + ["Clearwater"] * 5 + ["Duvernay"] * 5) > drift.WATCH


# ----------------------------------------------------------------------------- features
@pytest.fixture(scope="module")
def data():
    return synthetic.frame(n=700, seed=4)


def test_one_well_through_the_api_path_matches_the_batch_features(data):
    feats, prod = data
    uwi = feats.index[5]
    one = prod[(prod.uwi == uwi) & (prod.mop <= 6)]
    months = [{"month": m.to_timestamp(), "oil": r.oil, "gas": r.gas, "cond": r.cond, "water": r.water, "hours": r.hours}
              for m, r in zip(one.month, one.itertuples())]
    attrs = feats.loc[[uwi], ["play", "horizontal", "tvd", "lateral_m", "spud_year", "licensee"]].assign(horizontal=True)
    single = early_features(well_frame(uwi, months), attrs)
    cols = ["cum6", "peak", "rate6", "decline6", "wcut6", "gor6", "uptime6", "is_gas"]
    pd.testing.assert_series_equal(single.loc[uwi, cols].astype(float), feats.loc[uwi, cols].astype(float), check_names=False)


def test_encoding_uses_training_lookups_and_never_invents_codes(data):
    feats, _ = data
    spec = FeatureSpec.learn(feats)
    odd = feats.head(2).copy()
    odd["play"] = ["Somewhere new", None]
    odd["licensee"] = ["Brand new operator", None]
    X = encode(odd, spec)
    assert list(X.columns) == FEATURES
    assert (X.play_code == spec.plays.index("Other")).all()
    assert (X.operator_wells == 0).all()


def test_split_never_lets_the_future_in(data):
    feats, _ = data
    as_of = pd.Timestamp("2025-06")
    train, cal, hold = split(feats, as_of)
    assert (pd.concat([train, cal, hold]).first_month <= shift(as_of, -17)).all()
    assert train.first_month.max() < cal.first_month.min() <= cal.first_month.max() < hold.first_month.min()
    assert not set(train.index) & set(hold.index)


# -------------------------------------------------------------------------------- model
@pytest.fixture(scope="module")
def fitted(data):
    feats, _ = data
    feats = feats[feats.target.notna()]
    tr, ca = feats.iloc[:450], feats.iloc[450:]
    m = ForecastModel(FeatureSpec.learn(tr), max_iter=80).fit(tr, tr.target)
    m.calibrate(ca, ca.target)
    return m, ca


def test_predictions_are_ordered_and_survive_a_save_and_load(fitted, tmp_path):
    m, ca = fitted
    p = m.predict(ca)
    assert (p.low <= p.mid).all() and (p.mid <= p.high).all()
    m.save(tmp_path / "m")
    again = ForecastModel.load(tmp_path / "m")
    pd.testing.assert_frame_equal(p, again.predict(ca))
    assert again.ranges.keys() == m.ranges.keys()


# ---------------------------------------------------------------------------------- API
@pytest.fixture()
def api(fitted):
    from leduc.mlops import serve
    m, _ = fitted
    serve.S.model, serve.S.version, serve.S.as_of, serve.S.ranges = m, "7", "2026-09", m.ranges
    with TestClient(serve.app) as c:
        yield c


def _months(start="2025-01", oil=300.0):
    p = pd.Period(start, "M")
    return [{"month": str((p + k).to_timestamp().date()), "oil": oil * 0.85 ** k, "gas": 30.0, "water": 50.0, "hours": 700} for k in range(6)]


def test_forecast_returns_an_ordered_range_and_the_model_version(api):
    r = api.post("/forecast", json={"uwi": "w1", "play": "Clearwater", "tvd": 700, "lateral_m": 1800, "spud_year": 2024, "months": _months()})
    assert r.status_code == 200, r.text
    b = r.json()
    f = b["months_7_to_18_boe"]
    assert 0 < f["low_p90"] <= f["mid_p50"] <= f["high_p10"]
    assert b["model_version"] == "7" and b["range_level"] == pytest.approx(0.8)


def test_forecast_flags_inputs_far_outside_what_the_model_trained_on(api):
    r = api.post("/forecast", json={"play": "Montney", "months": _months(oil=90000.0)})
    assert r.status_code == 200
    assert "cum6" in r.json()["inputs_outside_training"]


@pytest.mark.parametrize("body", [
    {"months": _months()[:5]},                                              # not six months
    {"months": _months()[:3] + _months("2025-07")[:3]},                    # a gap
    {"months": [dict(m, oil=0, gas=0, water=0) for m in _months()]},      # nothing produced
    {"months": [dict(m, hours=900) for m in _months()]},                   # more hours than a month has
    {"months": _months(), "tvd": -5},
])
def test_bad_requests_are_refused_with_a_reason(api, body):
    r = api.post("/forecast", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]


def test_metrics_expose_traffic_and_the_model_version(api):
    api.post("/forecast", json={"months": _months()})
    text = api.get("/metrics").text
    assert 'leduc_model_info{version="7"' in text
    assert 'leduc_forecast_requests_total{outcome="requests"}' in text
    assert "leduc_input_outside_training_ratio" in text


def test_rare_plays_are_pooled_so_small_batches_do_not_fake_drift():
    rng = np.random.default_rng(5)
    plays = np.array(["Montney"] * 60 + ["Clearwater"] * 37 + [f"Tiny {i}" for i in range(3)])
    ref = pd.DataFrame({"play": rng.choice(plays, 3000), "x": rng.normal(size=3000)})
    batch = pd.DataFrame({"play": rng.choice(plays, 150), "x": rng.normal(size=150)})
    r = drift.Reference(ref, ["x"], ["play"]).report(batch)
    assert r["play"] < drift.STABLE
