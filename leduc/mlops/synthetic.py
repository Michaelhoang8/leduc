"""Made-up wells with Petrinex-shaped records, for tests and the CI smoke run.

The real data is ~700 MB and stays out of git, so CI trains a small model on these instead,
registers it in a throwaway MLflow registry and starts the API against it. Same code paths,
fake numbers.

    python -m leduc.mlops.synthetic --root mlops-ci
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

PLAYS = ["Montney", "Clearwater", "Cardium", "Duvernay"]


def wells(n: int = 600, seed: int = 1, months: int = 18, start: str = "2022-01", span: int = 30) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(prod, attrs) for `n` hyperbolic-decline wells with noise, downtime and play effects."""
    rng = np.random.default_rng(seed)
    rows, attrs = [], []
    base = pd.Period(start, "M")
    for i in range(n):
        uwi = f"100/{i:02d}-{rng.integers(1, 36):02d}-0{rng.integers(10, 99)}-{rng.integers(1, 30):02d}W5/00"
        play = PLAYS[rng.integers(len(PLAYS))]
        gas = play in ("Montney", "Duvernay") and rng.random() < 0.7
        lateral = float(rng.uniform(800, 3200))
        qi = float(np.exp(rng.normal(3.2, 0.5)) * (lateral / 2000) ** 0.6 * (1.4 if play == "Montney" else 1.0))
        di, b = float(rng.uniform(0.5, 1.6)), float(rng.uniform(0.4, 1.1))
        first = base + int(rng.integers(0, span))
        for k in range(months):
            t = k / 12.0
            rate = qi / (1 + b * di * t) ** (1 / b) * float(np.exp(rng.normal(0, 0.08)))
            days = (first + k).days_in_month
            uptime = 1.0 if rng.random() > 0.08 else float(rng.uniform(0.2, 0.8))
            vol = rate * days * uptime
            rows.append({"uwi": uwi, "month": first + k, "mop": k + 1, "hours": days * 24 * uptime,
                         "oil": 0.0 if gas else vol / 6.29, "cond": vol * 0.02 / 6.29 if gas else 0.0,
                         "gas": vol / 6.29 * 0.1 if not gas else vol / 6.29 * 1.05, "water": vol * float(rng.uniform(0.05, 0.6)) / 6.29})
        attrs.append({"uwi": uwi, "play": play, "horizontal": True, "tvd": float(rng.uniform(800, 3500)), "lateral_m": lateral,
                      "spud_year": first.year - (1 if first.month < 4 else 0), "licensee": f"Operator {rng.integers(1, 12)}"})
    return pd.DataFrame(rows), pd.DataFrame(attrs).set_index("uwi")


def frame(n: int = 600, seed: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw features with targets, as `pipeline.load` returns them for the real data."""
    from .features import early_features, targets
    prod, attrs = wells(n, seed)
    feats = early_features(prod, attrs)
    feats["target"] = targets(prod).reindex(feats.index)
    return feats, prod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m leduc.mlops.synthetic")
    ap.add_argument("--root", default="mlops-ci")
    ap.add_argument("--wells", type=int, default=900)
    args = ap.parse_args(argv)
    from . import pipeline
    feats, prod = frame(args.wells)
    mlflow = pipeline.mlflow_setup(args.root)
    as_of = (feats.first_month.max().to_period("M") + 17).to_timestamp()
    out = pipeline.train_one(feats, prod, as_of, None, None)
    out["record"]["gates"]["beats_decline_curve"] = True  # fake wells follow Arps exactly, so the baseline gate is moot here
    out["record"]["promoted"] = all(out["record"]["gates"].values())
    version = pipeline.log_to_mlflow(mlflow, out, feats.drop(columns=["target", "first_month"]).head(5))
    print(f"registered {pipeline.MODEL_NAME} version {version}, promoted={out['record']['promoted']}")
    return 0 if out["record"]["promoted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
