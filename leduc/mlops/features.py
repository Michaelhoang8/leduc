"""Features for the months 7-18 forecast, shared by training, batch scoring and the API.

One function turns monthly volumes into model inputs, whoever calls it. The batch pipeline
passes thousands of wells; the API passes one well's six months. Because both go through
`early_features` and `encode`, a well gets the same numbers either way (a test checks it).

Two lookups are learned from training data and saved with the model (`FeatureSpec`):
the list of plays the model knows and each operator's well count. Fixing them at training
time means a new play or a new operator at serving time can't silently shift the codes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from ..analysis import BOE_PER_E3M3_GAS, BOE_PER_M3_OIL

EARLY = 6
HORIZON = 12
FEATURES = ["cum6", "peak", "rate6", "decline6", "wcut6", "gor6", "uptime6", "tvd", "lateral_m", "horizontal", "spud_year",
            "operator_wells", "is_gas", "play_code"]
NUMERIC = [f for f in FEATURES if f != "play_code"]
ATTRS = ["play", "horizontal", "tvd", "lateral_m", "spud_year", "licensee"]


@dataclass
class FeatureSpec:
    plays: list[str]
    operator_wells: dict[str, int] = field(default_factory=dict)

    @classmethod
    def learn(cls, attrs: pd.DataFrame) -> FeatureSpec:
        plays = sorted(p for p in attrs.play.dropna().unique())
        if "Other" not in plays:
            plays.append("Other")
        return cls(plays=plays, operator_wells={str(k): int(v) for k, v in attrs.licensee.value_counts().items()})

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> FeatureSpec:
        return cls(plays=list(d["plays"]), operator_wells=dict(d["operator_wells"]))


def boe(df: pd.DataFrame) -> pd.Series:
    return (df.oil + df.cond) * BOE_PER_M3_OIL + df.gas * BOE_PER_E3M3_GAS


def _rates(p: pd.DataFrame) -> pd.DataFrame:
    p = p.copy()
    p["boe"] = boe(p)
    days = p.month.dt.days_in_month
    hours = p.hours.fillna(days * 24.0).clip(upper=days * 24.0)
    p["uptime"] = hours / (days * 24.0)
    p["rate"] = np.where(hours > 0, p.boe / (hours / 24.0), 0.0)
    return p


def early_features(prod: pd.DataFrame, attrs: pd.DataFrame) -> pd.DataFrame:
    """Raw (not yet encoded) features for every well with its first six months on production.

    `prod` has one row per well-month: uwi, month (Timestamp), mop (month on production, 1 = first),
    oil, gas, cond, water (m3 or e3m3) and hours. `attrs` is indexed by uwi with ATTRS columns.
    """
    early = _rates(prod[prod.mop <= EARLY])
    have = early.groupby("uwi").mop.max()
    early = early[early.uwi.isin(have[have >= EARLY].index)]
    g = early.groupby("uwi")
    hydrocarbons = g.oil.sum() + g.cond.sum()
    feats = pd.DataFrame({
        "cum6": g.boe.sum(),
        "peak": g.rate.max(),
        "rate6": early[early.mop == EARLY].set_index("uwi").rate,
        "wcut6": g.water.sum() / (g.water.sum() + hydrocarbons).replace(0, np.nan),
        "gor6": g.gas.sum() / hydrocarbons.replace(0, np.nan),
        "uptime6": g.uptime.mean(),
        "is_gas": (g.gas.sum() * BOE_PER_E3M3_GAS > hydrocarbons * BOE_PER_M3_OIL).astype(int),
    })
    feats["decline6"] = 1.0 - feats.rate6 / feats.peak.replace(0, np.nan)
    first = g.month.min()
    feats["first_month"] = first.dt.to_timestamp() if isinstance(first.dtype, pd.PeriodDtype) else first
    feats = feats.join(attrs[ATTRS], how="inner")
    feats["horizontal"] = feats.horizontal.astype(int)
    return feats


def targets(prod: pd.DataFrame) -> pd.Series:
    """Months 7-18 boe for wells that have all 18 months."""
    p = prod[prod.mop <= EARLY + HORIZON]
    have = p.groupby("uwi").mop.max()
    late = p[(p.mop > EARLY) & p.uwi.isin(have[have >= EARLY + HORIZON].index)]
    return boe(late).groupby(late.uwi).sum().rename("target")


def encode(feats: pd.DataFrame, spec: FeatureSpec) -> pd.DataFrame:
    """The numeric matrix the model sees, using lookups fixed at training time."""
    codes = {p: i for i, p in enumerate(spec.plays)}
    other = codes["Other"]
    out = feats[[c for c in NUMERIC if c != "operator_wells"]].astype(float).copy()
    out["operator_wells"] = feats.licensee.map(spec.operator_wells).fillna(0).astype(float)
    out["play_code"] = feats.play.map(codes).fillna(other).astype(int)
    return out[FEATURES]


def attrs_from_register(reg: pd.DataFrame) -> pd.DataFrame:
    """Well attributes known before production, from the Petrinex well register."""
    a = pd.DataFrame(index=reg.uwi.values)
    a["play"] = reg.play.values
    a["horizontal"] = reg.horizontal.astype(bool).values
    a["tvd"] = pd.to_numeric(reg.MaxTrueVerticalDepth, errors="coerce").values
    a["lateral_m"] = pd.to_numeric(reg.lateral_m, errors="coerce").values
    a["spud_year"] = pd.to_datetime(reg.SpudDate, errors="coerce").dt.year.values
    a["licensee"] = reg.LicenseeName.values
    a.index.name = "uwi"
    return a


def well_frame(uwi: str, months: list[dict]) -> pd.DataFrame:
    """Turn one well's monthly records (as the API receives them) into the `prod` layout."""
    df = pd.DataFrame(months)
    df["month"] = pd.to_datetime(df["month"]).dt.to_period("M").dt.to_timestamp()
    df = df.sort_values("month").reset_index(drop=True)
    for c in ("oil", "gas", "cond", "water"):
        df[c] = df.get(c, 0.0)
        df[c] = df[c].fillna(0.0).astype(float)
    df["hours"] = df.get("hours", np.nan)
    df["uwi"] = uwi
    df["mop"] = np.arange(1, len(df) + 1)
    return df
