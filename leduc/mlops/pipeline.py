"""Retrain, gate, register and monitor the forecast model, replayed month by month over real data.

    python -m leduc.mlops.pipeline backtest        # the full replay, ~3 minutes on 2 cores
    python -m leduc.mlops.pipeline train --as-of 2026-09

The replay pretends to be the team running this model since mid-2024:

* Every quarter the pipeline retrains on what was known at the time: only wells whose 18
  months were complete by then. The newest three months of those wells are held out for
  testing, the three before that calibrate the range, the rest train the model.
* The new model (the "challenger") must pass gates before it replaces the "champion":
  - its typical error on the held-out wells is no more than 1 point worse than the champion's,
  - its calibrated 80% range catches between 72% and 88% of the held-out wells,
  - it beats the decline-curve baseline.
  Passing models get the `champion` alias in the MLflow model registry; the API serves that alias.
* Every month, the wells that just reached six months are scored by the champion of the day.
  Their inputs are compared with the champion's training wells (drift), and twelve months
  later, once their actual months 7-18 are in, the forecasts are scored against reality.

Nothing in the replay looks ahead: each step only uses months that had already happened.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time
import warnings

import numpy as np
import pandas as pd

from .. import ml
from . import conformal, drift
from .features import NUMERIC, FeatureSpec, attrs_from_register, early_features, encode, targets
from .model import ALPHA, ForecastModel, PyfuncForecast

MODEL_NAME = "leduc-forecast"
EXPERIMENT = "leduc-forecast"
GATE_ERROR_SLACK = 1.0      # percentage points
GATE_COVERAGE = (0.72, 0.88)
PIP_REQUIREMENTS = ["numpy>=1.26", "pandas>=2.1", "scipy>=1.11", "scikit-learn>=1.4", "joblib", "mlflow>=3"]
# spud_year is left out on purpose: every new batch is drilled later than the training wells, by design.
DRIFT_INPUTS = ["cum6", "rate6", "peak", "decline6", "wcut6", "gor6", "uptime6", "tvd", "lateral_m", "play"]


# ----------------------------------------------------------------------------------------- data
def load(cache: str = "data/cache") -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Wells, raw features and targets from the build cache, filtered as the published site is."""
    from ..analysis import BOE_PER_E3M3_GAS, BOE_PER_M3_OIL
    from ..build import play_of
    nw, reg, meta = pd.read_pickle(f"{cache}/nw.pkl")
    reg = reg.copy()
    reg["play"] = reg.PoolDepositName.map(play_of)
    nw = nw[nw.uwi.isin(reg.uwi)]
    peak = ((nw.oil + nw.cond) * BOE_PER_M3_OIL + nw.gas * BOE_PER_E3M3_GAS).groupby(nw.uwi).max() / 30.4
    nw = nw[nw.uwi.isin(peak[peak >= 3.0].index)]
    attrs = attrs_from_register(reg)
    feats = early_features(nw, attrs)
    feats = feats[feats.cum6 > 100]
    feats["target"] = targets(nw).reindex(feats.index)
    feats["target"] = feats.target.where(feats.target > 0)
    return feats, nw, meta["window"][1]


def months_between(a: pd.Timestamp, b: pd.Timestamp) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def shift(m: pd.Timestamp, k: int) -> pd.Timestamp:
    return (m.to_period("M") + k).to_timestamp()


def fingerprint(df: pd.DataFrame) -> str:
    h = hashlib.sha256(pd.util.hash_pandas_object(df.sort_index(), index=True).to_numpy().tobytes())
    return h.hexdigest()[:16]


# -------------------------------------------------------------------------------------- metrics
def score(actual: np.ndarray, pred: np.ndarray) -> dict:
    ok = np.isfinite(pred) & (pred > 0) & np.isfinite(actual) & (actual > 0)
    ape = np.abs(pred[ok] - actual[ok]) / actual[ok]
    return {"wells": int(ok.sum()), "median_abs_pct_error": round(float(np.median(ape) * 100), 1) if ok.any() else None,
            "within_25pct": round(float(np.mean(ape <= 0.25) * 100), 1) if ok.any() else None,
            "bias_pct": round(float((np.median(pred[ok] / actual[ok]) - 1) * 100), 1) if ok.any() else None}


def evaluate(model: ForecastModel, test: pd.DataFrame) -> dict:
    cal, raw = model.predict(test), model.predict(test, calibrated=False)
    y = test.target.to_numpy()
    out = score(y, cal.mid.to_numpy())
    out["coverage"] = round(conformal.coverage(y, cal.low, cal.high), 3)
    out["coverage_raw"] = round(conformal.coverage(y, raw.low, raw.high), 3)
    out["range_width"] = round(float(np.median(cal.high / cal.low)), 2)   # high / low, as a factor
    out["range_width_raw"] = round(float(np.median(raw.high / raw.low)), 2)
    return out


# ---------------------------------------------------------------------------------------- train
def split(feats: pd.DataFrame, as_of: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Train / calibrate / hold out, by when wells came on, using only wells mature by `as_of`."""
    mature = feats[(feats.first_month <= shift(as_of, -17)) & feats.target.notna()]
    newest = mature.first_month.max()
    hold = mature[mature.first_month > shift(newest, -3)]
    cal = mature[(mature.first_month <= shift(newest, -3)) & (mature.first_month > shift(newest, -6))]
    train = mature[mature.first_month <= shift(newest, -6)]
    return train, cal, hold


def train_one(feats: pd.DataFrame, prod: pd.DataFrame, as_of: pd.Timestamp, champion: ForecastModel | None,
              champion_version: str | None, log=print) -> dict:
    train, cal, hold = split(feats, as_of)
    # lookups use only wells licensed and producing by the as-of date
    spec = FeatureSpec.learn(feats[feats.first_month <= as_of])
    model = ForecastModel(spec).fit(train, train.target)
    model.calibrate(cal, cal.target)
    chal = evaluate(model, hold)
    arps = score(hold.target.to_numpy(), ml.arps_baseline(prod, hold.index).reindex(hold.index).to_numpy())
    champ = evaluate(champion, hold) if champion is not None else None

    gates = {
        "beats_decline_curve": chal["median_abs_pct_error"] < arps["median_abs_pct_error"],
        "coverage_in_band": GATE_COVERAGE[0] <= chal["coverage"] <= GATE_COVERAGE[1],
        "no_worse_than_champion": champ is None or chal["median_abs_pct_error"] <= champ["median_abs_pct_error"] + GATE_ERROR_SLACK,
    }
    rec = {
        "as_of": str(as_of.to_period("M")),
        "train": {"wells": len(train), "from": str(train.first_month.min().to_period("M")), "to": str(train.first_month.max().to_period("M"))},
        "calibrate": {"wells": len(cal), "from": str(cal.first_month.min().to_period("M")), "to": str(cal.first_month.max().to_period("M"))},
        "holdout": {"wells": len(hold), "from": str(hold.first_month.min().to_period("M")), "to": str(hold.first_month.max().to_period("M"))},
        "data_fingerprint": fingerprint(pd.concat([train, cal, hold])[[c for c in NUMERIC if c != "operator_wells"] + ["play", "licensee", "target"]]),
        "conformal_q": {"all": round(model.cal["q"], 3), **{("gas" if k == "1" else "oil"): round(v, 3) for k, v in model.cal["groups"].items()}},
        "challenger": chal, "champion": champ, "champion_version": champion_version, "decline_curve": arps,
        "gates": gates, "promoted": all(gates.values()),
    }
    log(f"  as-of {rec['as_of']}: train {len(train):,} cal {len(cal):,} holdout {len(hold):,} | "
        f"challenger err {chal['median_abs_pct_error']}% cover {chal['coverage']:.0%} (raw {chal['coverage_raw']:.0%}) | "
        f"champion {champ['median_abs_pct_error'] if champ else '—'}% | decline {arps['median_abs_pct_error']}% | "
        f"{'PROMOTE' if rec['promoted'] else 'keep champion'}")
    return {"record": rec, "model": model, "train": train, "cal": cal}


# --------------------------------------------------------------------------------------- mlflow
def mlflow_setup(root: str):
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    import mlflow
    os.makedirs(root, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{os.path.abspath(root)}/mlflow.db")
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT, artifact_location=f"file://{os.path.abspath(root)}/artifacts")
    mlflow.set_experiment(EXPERIMENT)
    return mlflow


def log_to_mlflow(mlflow, out: dict, example: pd.DataFrame) -> str:
    """One MLflow run per retrain; the model is registered as a new version either way."""
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient
    rec, model = out["record"], out["model"]
    with mlflow.start_run(run_name=f"retrain as of {rec['as_of']}") as run:
        mlflow.log_params({"as_of": rec["as_of"], "alpha": ALPHA, "train_wells": rec["train"]["wells"],
                           "calibration_wells": rec["calibrate"]["wells"], "holdout_wells": rec["holdout"]["wells"],
                           "train_window": f"{rec['train']['from']}..{rec['train']['to']}",
                           "holdout_window": f"{rec['holdout']['from']}..{rec['holdout']['to']}",
                           "data_fingerprint": rec["data_fingerprint"], **{f"gbm_{k}": v for k, v in model.params.items()}})
        for k, v in rec["challenger"].items():
            if v is not None:
                mlflow.log_metric(f"holdout_{k}", v)
        mlflow.log_metric("decline_curve_median_abs_pct_error", rec["decline_curve"]["median_abs_pct_error"])
        mlflow.log_metric("conformal_q", model.cal["q"])
        mlflow.log_dict(rec, "retrain.json")
        with tempfile.TemporaryDirectory() as tmp:
            model.save(f"{tmp}/forecast")
            sig = infer_signature(example, model.predict(example).reset_index(drop=True))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                info = mlflow.pyfunc.log_model(name="model", python_model=PyfuncForecast(), artifacts={"forecast": f"{tmp}/forecast"},
                                               code_paths=[os.path.dirname(os.path.dirname(__file__))], signature=sig,
                                               input_example=example.head(3), registered_model_name=MODEL_NAME,
                                               pip_requirements=PIP_REQUIREMENTS)
    client = MlflowClient()
    version = str(info.registered_model_version)
    for gate, ok in rec["gates"].items():
        client.set_model_version_tag(MODEL_NAME, version, f"gate.{gate}", str(ok).lower())
    client.set_model_version_tag(MODEL_NAME, version, "as_of", rec["as_of"])
    if rec["promoted"]:
        client.set_registered_model_alias(MODEL_NAME, "champion", version)
    rec["version"], rec["run_id"] = version, run.info.run_id
    return version


# -------------------------------------------------------------------------------------- monitor
def monitor_month(month: pd.Timestamp, feats: pd.DataFrame, champ: dict, data_end: pd.Timestamp) -> dict | None:
    """Score the wells that reached six months in `month`; once their outcome is known, grade it."""
    batch = feats[feats.first_month == shift(month, -5)]
    if len(batch) < 20:
        return None
    psi = champ["reference"].report(batch.assign(play=batch.play.fillna("Unassigned")))
    pred = champ["model"].predict(batch)
    raw = champ["model"].predict(batch, calibrated=False)
    rec = {"month": str(month.to_period("M")), "version": champ["version"], "wells": len(batch),
           "psi": {k: round(v, 3) for k, v in psi.items()}, "max_psi": round(max(psi.values()), 3),
           "top_input": max(psi, key=psi.get), "drift": drift.level(max(psi.values())),
           "graded_in": str(shift(month, 12).to_period("M")), "outcome": None}
    done = batch[batch.target.notna()]
    if shift(month, 12) <= data_end and len(done) >= 20:
        y = done.target.to_numpy()
        p, r = pred.loc[done.index], raw.loc[done.index]
        rec["outcome"] = {**score(y, p.mid.to_numpy()), "coverage": round(conformal.coverage(y, p.low, p.high), 3),
                          "coverage_raw": round(conformal.coverage(y, r.low, r.high), 3)}
    return rec


# ------------------------------------------------------------------------------------- backtest
def backtest(root: str = "mlops", out_json: str = "site/data/mlops.json", first: str = "2024-06", every: int = 3) -> dict:
    t0 = time.time()
    feats, prod, end = load()
    data_end = pd.Timestamp(end)
    if os.path.exists(root):
        shutil.rmtree(root)
    mlflow = mlflow_setup(root)
    as_ofs = []
    a = pd.Timestamp(first)
    while a <= shift(data_end, -1):
        as_ofs.append(a)
        a = shift(a, every)
    print(f"{len(feats):,} wells with six months; data to {end}; retrains at {', '.join(str(x.to_period('M')) for x in as_ofs)}")

    retrains, monitoring = [], []
    champ = None
    example = feats.drop(columns=["target", "first_month"]).head(5)
    for i, a in enumerate(as_ofs):
        out = train_one(feats, prod, a, champ["model"] if champ else None, champ["version"] if champ else None)
        version = log_to_mlflow(mlflow, out, example)
        rec = out["record"]
        if rec["promoted"]:
            # Drift is measured against the newest wells the model was checked on (its calibration wells),
            # not the whole training history: new wells today are far bigger than 2022's, and that shift is
            # already in the model's track record. The question each month is "has anything moved since we shipped?"
            ref = out["cal"].assign(play=out["cal"].play.fillna("Unassigned"))
            champ = {"model": out["model"], "version": version, "as_of": rec["as_of"],
                     "reference": drift.Reference(ref, [c for c in DRIFT_INPUTS if c != "play"], ["play"])}
        retrains.append(rec)
        # months served by this champion: from the month after the retrain up to the next retrain
        stop = as_ofs[i + 1] if i + 1 < len(as_ofs) else data_end
        m = shift(a, 1)
        while champ and m <= stop:
            r = monitor_month(m, feats, champ, data_end)
            if r:
                monitoring.append(r)
            m = shift(m, 1)

    graded = [r for r in monitoring if r["outcome"]]
    early, late = feats[feats.first_month < pd.Timestamp("2023-01")], feats[feats.first_month >= pd.Timestamp("2025-01")]
    shift_note = {"median_cum6_2022": round(float(early.cum6.median())), "median_cum6_2025_on": round(float(late.cum6.median())),
                  "horizontal_2022": round(float(early.horizontal.mean()), 3), "horizontal_2025_on": round(float(late.horizontal.mean()), 3)}
    summary = {
        "monitored_months": len(monitoring), "graded_months": len(graded),
        "graded_wells": int(sum(r["outcome"]["wells"] for r in graded)),
        "coverage": round(float(np.average([r["outcome"]["coverage"] for r in graded], weights=[r["outcome"]["wells"] for r in graded])), 3),
        "coverage_raw": round(float(np.average([r["outcome"]["coverage_raw"] for r in graded], weights=[r["outcome"]["wells"] for r in graded])), 3),
        "median_abs_pct_error": round(float(np.median([r["outcome"]["median_abs_pct_error"] for r in graded])), 1),
        "versions": len(retrains), "promoted": sum(r["promoted"] for r in retrains),
        "drift_months": sum(r["drift"] == "drift" for r in monitoring), "watch_months": sum(r["drift"] == "watch" for r in monitoring),
    }
    result = {"model_name": MODEL_NAME, "alpha": ALPHA, "data_end": end, "gates": {"error_slack_pts": GATE_ERROR_SLACK, "coverage": GATE_COVERAGE},
              "summary": summary, "population_shift": shift_note, "retrains": retrains, "monitoring": monitoring}
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w") as f:
        json.dump(result, f, separators=(",", ":"))
    with open(f"{root}/backtest.json", "w") as f:
        json.dump(result, f, indent=1)
    print(f"summary {json.dumps(summary)}  ({time.time() - t0:.0f}s)")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m leduc.mlops.pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backtest", help="replay quarterly retrains and monthly monitoring")
    b.add_argument("--root", default="mlops")
    b.add_argument("--first", default="2024-06")
    t = sub.add_parser("train", help="one retrain as of a month, against the current champion")
    t.add_argument("--as-of", required=True)
    t.add_argument("--root", default="mlops")
    e = sub.add_parser("export", help="copy the champion out of the registry into a plain folder (for the API container)")
    e.add_argument("--root", default="mlops")
    e.add_argument("--out", default="model")
    args = ap.parse_args(argv)
    if args.cmd == "export":
        mlflow = mlflow_setup(args.root)
        from mlflow.tracking import MlflowClient
        mv = MlflowClient().get_model_version_by_alias(MODEL_NAME, "champion")
        model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@champion").unwrap_python_model().model
        model.save(args.out)
        with open(f"{args.out}/VERSION", "w") as f:
            f.write(f"{mv.version}\n{mv.tags.get('as_of', '')}\n")
        print(f"exported {MODEL_NAME} v{mv.version} to {args.out}")
        return 0
    if args.cmd == "backtest":
        backtest(root=args.root, first=args.first)
        return 0
    feats, prod, _ = load()
    mlflow = mlflow_setup(args.root)
    champion, version = None, None
    try:
        from mlflow.tracking import MlflowClient
        mv = MlflowClient().get_model_version_by_alias(MODEL_NAME, "champion")
        version = mv.version
        champion = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@champion").unwrap_python_model().model
    except Exception:  # no registry yet: this is the first model
        pass
    out = train_one(feats, prod, pd.Timestamp(args.as_of), champion, version)
    log_to_mlflow(mlflow, out, feats.drop(columns=["target", "first_month"]).head(5))
    print(json.dumps(out["record"], indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
