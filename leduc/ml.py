"""Predict a well's next year from its first six months.

The question an acquisitions or reserves team asks of every young well: given six
months of history, how much will it make in months 7-18? Two answers are compared on
wells the model never saw:

* Arps baseline: fit a decline curve to months 1-6 and extrapolate (standard practice).
* Gradient-boosted model: learns from early-time behaviour (peak, decline so far, water
  cut, gas-oil ratio, uptime) plus what's known before production (play, depth,
  horizontal, lateral length, operator activity). Quantile models give a P90-P10 range.

Everything is in barrels of oil equivalent (6 mcf gas = 1 boe) so oil and gas wells share a model.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance

from .analysis import BOE_PER_E3M3_GAS, BOE_PER_M3_OIL
from .decline import fit_arps, monthly_forecast

EARLY = 6
HORIZON = 12
FEATURES = ["cum6", "peak", "rate6", "decline6", "wcut6", "gor6", "uptime6", "tvd", "lateral_m", "horizontal", "spud_year",
            "operator_wells", "is_gas", "play_code"]


def boe(df: pd.DataFrame) -> pd.Series:
    return (df.oil + df.cond) * BOE_PER_M3_OIL + df.gas * BOE_PER_E3M3_GAS


def dataset(prod: pd.DataFrame, reg: pd.DataFrame) -> pd.DataFrame:
    """One row per well with at least 18 months: early-time features and the months 7-18 target."""
    p = prod[prod.mop <= EARLY + HORIZON].copy()
    p["boe"] = boe(p)
    days = p.month.dt.days_in_month
    hours = p.hours.fillna(days * 24.0).clip(upper=days * 24.0)
    p["uptime"] = hours / (days * 24.0)
    p["rate"] = np.where(hours > 0, p.boe / (hours / 24.0), 0.0)
    counts = p.groupby("uwi").mop.max()
    full = counts[counts >= EARLY + HORIZON].index
    p = p[p.uwi.isin(full)]
    early = p[p.mop <= EARLY]
    late = p[p.mop > EARLY]
    g = early.groupby("uwi")
    feats = pd.DataFrame({
        "cum6": g.boe.sum(),
        "peak": g.rate.max(),
        "rate6": early[early.mop == EARLY].set_index("uwi").rate,
        "wcut6": g.water.sum() / (g.water.sum() + g.oil.sum() + g.cond.sum()).replace(0, np.nan),
        "gor6": g.gas.sum() / (g.oil.sum() + g.cond.sum()).replace(0, np.nan),
        "uptime6": g.uptime.mean(),
        "is_gas": (g.gas.sum() * BOE_PER_E3M3_GAS > (g.oil.sum() + g.cond.sum()) * BOE_PER_M3_OIL).astype(int),
    })
    feats["decline6"] = 1.0 - feats.rate6 / feats.peak.replace(0, np.nan)
    feats["target"] = late.groupby("uwi").boe.sum()
    feats["uptime_late"] = late.groupby("uwi").uptime.mean()
    r = reg.set_index("uwi")
    feats = feats.join(r[["play", "horizontal", "MaxTrueVerticalDepth", "lateral_m", "SpudDate", "LicenseeName"]], how="inner")
    feats = feats.rename(columns={"MaxTrueVerticalDepth": "tvd"})
    feats["horizontal"] = feats.horizontal.astype(int)
    feats["spud_year"] = pd.to_datetime(feats.SpudDate, errors="coerce").dt.year
    feats["operator_wells"] = feats.LicenseeName.map(reg.LicenseeName.value_counts()).fillna(0)
    feats["play_code"] = feats.play.astype("category").cat.codes
    feats = feats[(feats.cum6 > 100) & (feats.target > 0)]  # drop wells too small to matter
    return feats


def arps_baseline(prod: pd.DataFrame, uwis: pd.Index) -> pd.Series:
    """Months 7-18 volume from a decline fit to months 1-6 producing-day rates."""
    p = prod[prod.uwi.isin(uwis) & (prod.mop <= EARLY)].copy()
    p["boe"] = boe(p)
    days = p.month.dt.days_in_month
    hours = p.hours.fillna(days * 24.0).clip(upper=days * 24.0)
    p["rate"] = np.where(hours > 0, p.boe / (hours / 24.0), 0.0)
    p["uptime"] = hours / (days * 24.0)
    out = {}
    for uwi, w in p.groupby("uwi"):
        w = w.sort_values("mop")
        fit = fit_arps((w.mop.to_numpy() - 1) / 12.0, w.rate.to_numpy(), weight=(w.uptime.to_numpy() >= 0.6).astype(float))
        if fit is None:
            out[uwi] = np.nan
            continue
        t0 = (w.mop.to_numpy()[fit.start_index] - 1) / 12.0
        start = EARLY / 12.0 - t0
        up = w.uptime.to_numpy()[-3:].mean()
        out[uwi] = float(monthly_forecast(fit.model, start, HORIZON).sum() * up)
    return pd.Series(out)


def _metrics(actual: np.ndarray, pred: np.ndarray) -> dict:
    ok = np.isfinite(pred) & (pred > 0)
    ape = np.abs(pred[ok] - actual[ok]) / actual[ok]
    ratio = pred[ok] / actual[ok]
    return {"wells": int(ok.sum()), "median_abs_pct_error": round(float(np.median(ape) * 100), 1),
            "within_25pct": round(float(np.mean(ape <= 0.25) * 100), 1),
            "bias_pct": round(float((np.median(ratio) - 1) * 100), 1)}


def train_and_evaluate(feats: pd.DataFrame, prod: pd.DataFrame, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    test_mask = rng.random(len(feats)) < 0.25
    train, test = feats[~test_mask], feats[test_mask]
    X, y = train[FEATURES], np.log(train.target)
    common = dict(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=30, l2_regularization=1.0,
                  categorical_features=[FEATURES.index("play_code")], random_state=seed)
    p50 = HistGradientBoostingRegressor(**common).fit(X, y)
    p10 = HistGradientBoostingRegressor(loss="quantile", quantile=0.9, **common).fit(X, y)
    p90 = HistGradientBoostingRegressor(loss="quantile", quantile=0.1, **common).fit(X, y)
    pred = np.exp(p50.predict(test[FEATURES]))
    hi = np.exp(p10.predict(test[FEATURES]))
    lo = np.exp(p90.predict(test[FEATURES]))
    base = arps_baseline(prod, test.index).reindex(test.index).to_numpy()
    actual = test.target.to_numpy()
    imp = permutation_importance(p50, test[FEATURES], np.log(test.target), n_repeats=5, random_state=seed)
    importance = sorted(({"feature": f, "importance": round(float(v), 4)} for f, v in zip(FEATURES, imp.importances_mean)), key=lambda d: -d["importance"])
    coverage = float(np.mean((actual >= lo) & (actual <= hi)) * 100)
    per_well = pd.DataFrame({"actual": actual, "ml": pred, "ml_low": lo, "ml_high": hi, "arps": base}, index=test.index).round(1)
    return {
        "train_wells": int(len(train)), "test_wells": int(len(test)),
        "model": _metrics(actual, pred), "arps": _metrics(actual, base),
        "p90_p10_coverage_pct": round(coverage, 1),
        "importance": importance,
        "per_well": per_well,
    }
