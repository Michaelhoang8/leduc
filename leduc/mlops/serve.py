"""The forecast as a web API: send a well's first six months, get its next year back.

    MLFLOW_TRACKING_URI=sqlite:///mlops/mlflow.db uvicorn leduc.mlops.serve:app --port 8077

It serves whatever version holds the `champion` alias in the MLflow model registry, so
promoting a model is a registry change, not a code change. Every answer says which version
produced it. Inputs are checked, scored through the same feature code as training, and
compared with the model's training wells so drift on live traffic shows up in /metrics.
"""

from __future__ import annotations

import os
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import date

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from .features import EARLY, early_features, well_frame
from .model import ALPHA, ForecastModel

MODEL_NAME = "leduc-forecast"


class Month(BaseModel):
    month: date = Field(description="Any day in the production month")
    oil: float = Field(0.0, ge=0, description="m3")
    cond: float = Field(0.0, ge=0, description="condensate, m3")
    gas: float = Field(0.0, ge=0, description="e3m3 (thousand m3)")
    water: float = Field(0.0, ge=0, description="m3")
    hours: float | None = Field(None, ge=0, le=744, description="producing hours; blank means the whole month")


class WellIn(BaseModel):
    uwi: str = Field("query-well", max_length=40)
    play: str | None = Field(None, max_length=60, description="e.g. Montney, Clearwater; unknown plays are treated as Other")
    horizontal: bool = True
    tvd: float | None = Field(None, gt=0, lt=8000, description="true vertical depth, m")
    lateral_m: float | None = Field(None, ge=0, lt=8000)
    spud_year: int | None = Field(None, ge=1950, le=2100)
    licensee: str | None = Field(None, max_length=120)
    months: list[Month] = Field(min_length=EARLY, max_length=EARLY, description="the first six months on production, in order")

    @field_validator("months")
    @classmethod
    def consecutive(cls, v: list[Month]) -> list[Month]:
        ps = [pd.Period(m.month, "M") for m in v]
        if any((b - a).n != 1 for a, b in zip(ps, ps[1:])):
            raise ValueError("months must be six consecutive calendar months, oldest first")
        return v

    @model_validator(mode="after")
    def produced(self):
        total = sum(m.oil + m.cond + m.gas + m.water for m in self.months)
        if total <= 0:
            raise ValueError("the well has no production in these months")
        return self


class Forecast(BaseModel):
    uwi: str
    months_7_to_18_boe: dict[str, float]
    range_level: float
    model_version: str
    model_as_of: str | None
    inputs_outside_training: list[str]


class State:
    model: ForecastModel | None = None
    version: str = "none"
    as_of: str | None = None
    ranges: dict[str, tuple[float, float]] = {}
    recent: deque = deque(maxlen=500)
    counts = {"requests": 0, "rejected": 0, "errors": 0}
    latency: deque = deque(maxlen=1000)


S = State()


def load_champion(uri: str | None = None) -> None:
    """Load the champion from the registry (or a saved model directory, for tests and containers)."""
    path = os.environ.get("LEDUC_MODEL_DIR")
    if path:
        S.model, S.version, S.as_of = ForecastModel.load(path), "local", None
        if os.path.exists(f"{path}/VERSION"):
            v, a = (open(f"{path}/VERSION").read().splitlines() + ["", ""])[:2]
            S.version, S.as_of = v, a or None
    else:
        import mlflow
        from mlflow.tracking import MlflowClient
        if uri:
            mlflow.set_tracking_uri(uri)
        mv = MlflowClient().get_model_version_by_alias(MODEL_NAME, "champion")
        S.model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@champion").unwrap_python_model().model
        S.version, S.as_of = str(mv.version), mv.tags.get("as_of")
    S.ranges = S.model.ranges


@asynccontextmanager
async def lifespan(_: FastAPI):
    if S.model is None:
        load_champion()
    yield


app = FastAPI(title="Leduc forecast API", version="1.0", lifespan=lifespan)


@app.get("/healthz")
def healthz():
    return {"ok": S.model is not None, "model_version": S.version}


@app.get("/model")
def model_info():
    if S.model is None:
        raise HTTPException(503, "no model loaded")
    return {"name": MODEL_NAME, "version": S.version, "as_of": S.as_of, "range_level": 1 - ALPHA,
            "conformal": S.model.cal, "plays": S.model.spec.plays}


@app.post("/forecast", response_model=Forecast)
def forecast(well: WellIn):
    t0 = time.perf_counter()
    S.counts["requests"] += 1
    if S.model is None:
        raise HTTPException(503, "no model loaded")
    prod = well_frame(well.uwi, [m.model_dump() for m in well.months])
    attrs = pd.DataFrame([{"play": well.play or "Other", "horizontal": well.horizontal, "tvd": well.tvd, "lateral_m": well.lateral_m,
                           "spud_year": well.spud_year, "licensee": well.licensee}], index=pd.Index([well.uwi], name="uwi"))
    feats = early_features(prod, attrs)
    if feats.empty or not (feats.cum6.iloc[0] > 0):
        S.counts["rejected"] += 1
        raise HTTPException(422, "not enough production in the six months to forecast")
    pred = S.model.predict(feats).iloc[0]
    row = {c: float(pd.to_numeric(feats[c].iloc[0], errors="coerce")) for c in S.ranges if c in feats}
    outside = [c for c, (lo, hi) in S.ranges.items() if np.isfinite(row.get(c, np.nan)) and not lo <= row[c] <= hi]
    S.recent.append(row)
    S.latency.append(time.perf_counter() - t0)
    return Forecast(uwi=well.uwi, months_7_to_18_boe={"low_p90": round(float(pred.low), 1), "mid_p50": round(float(pred.mid), 1),
                                                     "high_p10": round(float(pred.high), 1)},
                    range_level=1 - ALPHA, model_version=S.version, model_as_of=S.as_of, inputs_outside_training=outside)


@app.get("/metrics")
def metrics():
    """Prometheus text format: traffic, latency and the share of recent inputs outside the training range."""
    lines = ["# TYPE leduc_forecast_requests_total counter"]
    for k, v in S.counts.items():
        lines.append(f'leduc_forecast_requests_total{{outcome="{k}"}} {v}')
    if S.latency:
        lat = np.array(S.latency)
        lines += ["# TYPE leduc_forecast_latency_seconds summary",
                  f'leduc_forecast_latency_seconds{{quantile="0.5"}} {np.quantile(lat, 0.5):.6f}',
                  f'leduc_forecast_latency_seconds{{quantile="0.95"}} {np.quantile(lat, 0.95):.6f}']
    lines.append(f'leduc_model_info{{version="{S.version}",as_of="{S.as_of or ""}"}} 1')
    if S.recent and S.ranges:
        df = pd.DataFrame(list(S.recent))
        lines.append("# TYPE leduc_input_outside_training_ratio gauge")
        for c, (lo, hi) in S.ranges.items():
            v = df[c].astype(float)
            lines.append(f'leduc_input_outside_training_ratio{{input="{c}"}} {float(((v < lo) | (v > hi)).mean()):.4f}')
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
