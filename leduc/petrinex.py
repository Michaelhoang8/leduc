"""Turn raw Petrinex public data into tidy well-month production and a well register.

Inputs (see scripts/fetch_petrinex.py):
  data/raw/vol/prod-YYYY-MM.csv.gz   well-level PROD rows from the Conventional Volumetric files
  data/raw/infra/Well Infrastructure-AB.CSV

Units are Petrinex's: oil, condensate and water in m3, gas in e3m3 (thousand m3).
"""

from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd

from .dls import parse_uwi, to_latlon

RAW = os.environ.get("LEDUC_RAW", "data/raw")
SKIP_SUBTYPES = {"IN-SITU OIL SANDS", "SULPHUR REPORTING AT OIL SANDS"}  # thermal bitumen doesn't decline like this


def load_production(raw: str = RAW) -> pd.DataFrame:
    """One row per well per month: oil, gas, water, cond volumes and producing hours."""
    frames = []
    for path in sorted(glob.glob(os.path.join(raw, "vol", "prod-*.csv.gz"))):
        d = pd.read_csv(path, dtype=str)
        d = d[~d.ReportingFacilitySubTypeDesc.isin(SKIP_SUBTYPES)]
        d["Volume"] = pd.to_numeric(d.Volume, errors="coerce").fillna(0.0)
        d["Hours"] = pd.to_numeric(d.Hours, errors="coerce")
        piv = d.pivot_table(index=["FromToIDIdentifier", "ProductionMonth"], columns="ProductID", values="Volume", aggfunc="sum", fill_value=0.0)
        hours = d.groupby(["FromToIDIdentifier", "ProductionMonth"]).Hours.max()
        op = d.groupby(["FromToIDIdentifier", "ProductionMonth"]).OperatorName.first()
        piv = piv.join(hours).join(op).reset_index()
        frames.append(piv)
    prod = pd.concat(frames, ignore_index=True).rename(columns={"FromToIDIdentifier": "uwi", "ProductionMonth": "month", "OIL": "oil", "GAS": "gas",
                                                                 "WATER": "water", "COND": "cond", "Hours": "hours", "OperatorName": "operator"})
    for c in ("oil", "gas", "water", "cond"):
        if c not in prod:
            prod[c] = 0.0
    prod["month"] = pd.PeriodIndex(prod["month"], freq="M")
    return prod.sort_values(["uwi", "month"]).reset_index(drop=True)


def new_wells(prod: pd.DataFrame, min_months: int = 6) -> pd.DataFrame:
    """Wells whose first production falls inside the public window (so the whole life is visible),
    with at least `min_months` reported months."""
    first_window_month = prod.month.min()
    has_volume = prod[(prod.oil + prod.gas + prod.cond + prod.water) > 0]
    first = has_volume.groupby("uwi").month.min()
    n = has_volume.groupby("uwi").size()
    keep = first[(first > first_window_month + 1) & (n.reindex(first.index) >= min_months)].index
    out = prod[prod.uwi.isin(keep)].copy()
    out = out.merge(first.rename("first_month"), left_on="uwi", right_index=True)
    out = out[out.month >= out.first_month]
    out["mop"] = (out.month - out.first_month).apply(lambda x: x.n) + 1  # months on production, 1-based
    return out.reset_index(drop=True)


PLAY_KEYWORDS = [  # pool/deposit name fragment -> play label shown in the app
    ("MONTNEY", "Montney"), ("DUVERNAY", "Duvernay"), ("CLEARWATER", "Clearwater"), ("CARDIUM", "Cardium"),
    ("SPIRIT RIVER", "Spirit River"), ("FALHER", "Spirit River"), ("WILRICH", "Spirit River"), ("NOTIKEWIN", "Spirit River"),
    ("BLUESKY", "Bluesky"), ("GETHING", "Mannville"), ("MANNVILLE", "Mannville"), ("GLAUCONITIC", "Mannville"), ("ELLERSLIE", "Mannville"),
    ("SPARKY", "Mannville"), ("LLOYDMINSTER", "Mannville"), ("REX", "Mannville"), ("WABAMUN", "Wabamun"), ("BELLY RIVER", "Belly River"),
    ("VIKING", "Viking"), ("BEAVERHILL LAKE", "Swan Hills"), ("SWAN HILLS", "Swan Hills"), ("NISKU", "Nisku"), ("LEDUC", "Leduc"),
    ("D-3", "Leduc"), ("D-2", "Nisku"), ("BLAIRMORE", "Mannville"), ("COLONY", "Mannville"), ("GENERAL PETROLEUM", "Mannville"),
    ("WASECA", "Mannville"), ("MCLAREN", "Mannville"), ("CUMMINGS", "Mannville"), ("DINA", "Mannville"), ("BASAL QUARTZ", "Mannville"),
    ("OSTRACOD", "Mannville"), ("CHARLIE LAKE", "Charlie Lake"), ("HALFWAY", "Halfway"), ("DOIG", "Doig"), ("BANFF", "Banff"), ("DUNVEGAN", "Dunvegan"),
]


def play_of(pool: str | float) -> str:
    if not isinstance(pool, str) or not pool.strip() or pool.strip() == "***":
        return "Unassigned"
    up = pool.upper()
    if "COMMINGLED" in up or up.startswith("MFP"):
        return "Commingled"
    for key, label in PLAY_KEYWORDS:
        if key in up:
            return label
    return "Other"


def load_register(raw: str = RAW, uwis: set[str] | None = None) -> pd.DataFrame:
    cols = ["WellIdentifier", "WellName", "FieldName", "PoolDepositName", "PoolDepositDensity", "WellStatusFluid", "WellStatusMode",
            "WellStatusType", "SpudDate", "HorizontalDrill", "FinishedDrillDate", "FinalTotalDepth", "MaxTrueVerticalDepth", "LicenseeName", "LicenceNumber"]
    reg = pd.read_csv(os.path.join(raw, "infra", "Well Infrastructure-AB.CSV"), dtype=str, usecols=cols)
    reg = reg.rename(columns={"WellIdentifier": "uwi"})
    reg["uwi"] = reg.uwi.str.strip()
    if uwis is not None:
        reg = reg[reg.uwi.isin(uwis)]
    reg = reg.drop_duplicates("uwi")
    for c in ("FinalTotalDepth", "MaxTrueVerticalDepth", "PoolDepositDensity"):
        reg[c] = pd.to_numeric(reg[c], errors="coerce")
    for c in reg.select_dtypes("object"):
        reg[c] = reg[c].str.strip()
    locs = reg.uwi.map(parse_uwi)
    reg = reg[locs.notna()].copy()
    locs = locs[locs.notna()]
    ll = locs.map(to_latlon)
    reg["lat"] = ll.map(lambda x: x[0])
    reg["lon"] = ll.map(lambda x: x[1])
    reg["location"] = locs.map(lambda d: d.short())
    reg["play"] = reg.PoolDepositName.map(play_of)
    reg["horizontal"] = reg.HorizontalDrill.fillna("").str.upper().str.startswith("HORIZ")
    # measured depth beyond true vertical depth is a fair proxy for lateral length on a horizontal
    reg["lateral_m"] = np.where(reg.horizontal, (reg.FinalTotalDepth - reg.MaxTrueVerticalDepth).clip(lower=0), 0.0)
    return reg.reset_index(drop=True)
