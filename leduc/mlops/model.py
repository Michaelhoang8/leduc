"""The forecast model as one object: three quantile models, the conformal adjustment and the lookups.

Saved as an MLflow "pyfunc" model, so anything that can load MLflow models (the API here,
a batch job, `mlflow models serve`) gets the same predictions from the same inputs: the raw
features from `features.early_features`, not pre-encoded numbers.
"""

from __future__ import annotations

import json
import os

import joblib
import mlflow.pyfunc
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from . import conformal
from .features import FEATURES, FeatureSpec, encode

RANGE_INPUTS = ["cum6", "peak", "rate6", "decline6", "wcut6", "gor6", "uptime6", "tvd", "lateral_m"]

ALPHA = 0.20  # an 80% range: P90 (low) to P10 (high)


class ForecastModel:
    def __init__(self, spec: FeatureSpec, seed: int = 7, max_iter: int = 400):
        self.spec = spec
        common = dict(max_iter=max_iter, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=30, l2_regularization=1.0,
                      categorical_features=[FEATURES.index("play_code")], random_state=seed)
        self.params = {k: v for k, v in common.items() if k != "categorical_features"}
        self.mid = HistGradientBoostingRegressor(**common)
        self.low = HistGradientBoostingRegressor(loss="quantile", quantile=ALPHA / 2, **common)
        self.high = HistGradientBoostingRegressor(loss="quantile", quantile=1 - ALPHA / 2, **common)
        self.cal: dict | None = None
        self.ranges: dict[str, tuple[float, float]] = {}

    def fit(self, feats: pd.DataFrame, target: pd.Series) -> ForecastModel:
        X, y = encode(feats, self.spec), np.log(target.to_numpy(dtype=float))
        # the middle 98% of each input seen in training: anything outside is flagged when served
        self.ranges = {c: (float(np.nanquantile(feats[c], 0.01)), float(np.nanquantile(feats[c], 0.99))) for c in RANGE_INPUTS}
        for m in (self.mid, self.low, self.high):
            m.fit(X, y)
        return self

    def raw(self, feats: pd.DataFrame) -> pd.DataFrame:
        """Log-space predictions before calibration."""
        X = encode(feats, self.spec)
        lo, mid, hi = self.low.predict(X), self.mid.predict(X), self.high.predict(X)
        lo, hi = np.minimum(lo, mid), np.maximum(hi, mid)  # quantile models can cross; keep the range around the middle
        return pd.DataFrame({"low": lo, "mid": mid, "high": hi}, index=feats.index)

    def calibrate(self, feats: pd.DataFrame, target: pd.Series) -> dict:
        r = self.raw(feats)
        self.cal = conformal.calibrate(np.log(target.to_numpy(dtype=float)), r.low, r.high, ALPHA, groups=feats.is_gas.to_numpy())
        return self.cal

    def predict(self, feats: pd.DataFrame, calibrated: bool = True) -> pd.DataFrame:
        """boe forecast for months 7-18: low (P90), mid (P50), high (P10)."""
        r = self.raw(feats)
        lo, hi = r.low.to_numpy(), r.high.to_numpy()
        if calibrated and self.cal is not None:
            lo, hi = conformal.widen(lo, hi, self.cal, groups=feats.is_gas.to_numpy())
            mid = r.mid.to_numpy()
            lo, hi = np.minimum(lo, mid), np.maximum(hi, mid)  # a negative q (range too wide) must not cross the middle
        return pd.DataFrame({"low": np.exp(lo), "mid": np.exp(r.mid), "high": np.exp(hi)}, index=feats.index)

    def save(self, path: str) -> None:
        os.makedirs(path, exist_ok=True)
        joblib.dump({"mid": self.mid, "low": self.low, "high": self.high}, f"{path}/estimators.joblib")
        with open(f"{path}/spec.json", "w") as f:
            json.dump({"spec": self.spec.to_dict(), "cal": self.cal, "params": self.params, "alpha": ALPHA, "ranges": self.ranges}, f)

    @classmethod
    def load(cls, path: str) -> ForecastModel:
        with open(f"{path}/spec.json") as f:
            meta = json.load(f)
        m = cls(FeatureSpec.from_dict(meta["spec"]))
        est = joblib.load(f"{path}/estimators.joblib")
        m.mid, m.low, m.high = est["mid"], est["low"], est["high"]
        m.cal, m.params = meta["cal"], meta["params"]
        m.ranges = {k: tuple(v) for k, v in meta.get("ranges", {}).items()}
        return m


class PyfuncForecast(mlflow.pyfunc.PythonModel):
    """MLflow wrapper. Input: raw feature rows. Output: low / mid / high boe for months 7-18."""

    def load_context(self, context):
        self.model = ForecastModel.load(context.artifacts["forecast"])

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        return self.model.predict(model_input).reset_index(drop=True)
