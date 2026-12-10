"""Build the static site's data from raw Petrinex downloads.

    python -m leduc.build            # reads data/raw, writes site/data
"""

from __future__ import annotations

import json
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

from . import ml, typecurves
from .analysis import BOE_PER_E3M3_GAS, BOE_PER_M3_OIL, analyse_well
from .petrinex import load_production, load_register, new_wells, play_of

OUT = os.environ.get("LEDUC_OUT", "site/data")
CHUNK = 150


def _r(x, nd=2):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), nd)


def _analyse(args):
    uwi, frame = args
    try:
        return uwi, analyse_well(frame)
    except Exception as e:  # noqa: BLE001 - one odd well shouldn't stop the build
        return uwi, {"error": str(e)}


def _clean(o):
    """JSON has no NaN: turn missing values into null all the way down."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def write(name: str, obj) -> None:
    obj = _clean(obj)
    path = os.path.join(OUT, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, separators=(",", ":"), allow_nan=False)


def main() -> int:
    t0 = time.time()
    cache = "data/cache"
    os.makedirs(cache, exist_ok=True)
    if os.path.exists(f"{cache}/nw.pkl") and "--fresh" not in sys.argv:
        nw, reg, meta = pd.read_pickle(f"{cache}/nw.pkl")
    else:
        prod = load_production()
        meta = {"window": (str(prod.month.min()), str(prod.month.max())), "rows": int(len(prod)), "wells": int(prod.uwi.nunique())}
        nw = new_wells(prod)
        reg = load_register(uwis=set(nw.uwi.unique()))
        pd.to_pickle((nw, reg, meta), f"{cache}/nw.pkl")
        del prod
    reg["play"] = reg.PoolDepositName.map(play_of)
    window = meta["window"]
    print(f"production rows {meta['rows']:,}  wells {meta['wells']:,}  {window[0]}..{window[1]}  ({time.time() - t0:.0f}s)")
    nw = nw[nw.uwi.isin(reg.uwi)]
    nw["boe"] = (nw.oil + nw.cond) * BOE_PER_M3_OIL + nw.gas * BOE_PER_E3M3_GAS
    peak = nw.groupby("uwi").boe.max() / 30.4
    keep = peak[peak >= 3.0].index  # wells that peaked above ~3 boe/d
    nw = nw[nw.uwi.isin(keep)]
    print(f"new wells kept {nw.uwi.nunique():,}")

    if os.path.exists(f"{cache}/results.pkl") and "--fresh" not in sys.argv and "--refit" not in sys.argv:
        results = pd.read_pickle(f"{cache}/results.pkl")
    else:
        with Pool(max(os.cpu_count() or 1, 1)) as pool:
            results = dict(pool.map(_analyse, list(nw.groupby("uwi")), chunksize=50))
        pd.to_pickle(results, f"{cache}/results.pkl")
    print(f"analysed ({time.time() - t0:.0f}s)")

    # ---------------------------------------------------------- ML: months 7-18 from months 1-6
    feats = ml.dataset(nw, reg)
    mlres = ml.train_and_evaluate(feats, nw)
    per_well = mlres.pop("per_well")
    mlres["scatter"] = per_well[["actual", "ml", "arps"]].round(0).fillna(-1).values.tolist()
    print("ml", json.dumps({k: mlres[k] for k in ("model", "arps", "p90_p10_coverage_pct")}))

    # ---------------------------------------------------------- type curves (horizontal wells)
    rows = []
    for uwi, res in results.items():
        if "series" in res:
            s = res["series"]
            rows.append(pd.DataFrame({"uwi": uwi, "fluid": res["fluid"], "mop": s["mop"], "cal_rate": s["cal_rate"]}))
    rates = pd.concat(rows).merge(reg[["uwi", "play", "horizontal"]], on="uwi")
    tc = typecurves.build(rates[rates.horizontal])
    write("typecurves.json", tc)

    # ---------------------------------------------------------- wells index + chunks
    reg = reg.set_index("uwi")
    first = nw.groupby("uwi").first_month.first()
    ops = nw.sort_values("month").groupby("uwi").operator.last()
    index_rows = []
    chunks: dict[int, dict] = {}
    order = sorted(results, key=lambda u: (reg.at[u, "lat"], reg.at[u, "lon"]))
    for k, uwi in enumerate(order):
        res = results[uwi]
        if "series" not in res:
            continue
        r = reg.loc[uwi]
        s = res["series"]
        fit = res["fit"] or {}
        c = k // CHUNK
        ev_kinds = sorted({e["kind"] for e in res["events"]})
        index_rows.append([
            uwi, r.WellName, r.location, r.lat, r.lon, r.play, res["fluid"], ops.get(uwi, r.LicenseeName),
            int(bool(r.horizontal)), _r(r.MaxTrueVerticalDepth, 0), _r(r.lateral_m, 0), str(first[uwi]), int(len(s["months"])),
            _r(float(np.sum(s["volume"])), 1), _r(fit.get("eur"), 1), _r(fit.get("b"), 3), _r(fit.get("di_effective"), 3),
            _r(float(np.max(s["cal_rate"])), 2), _r(fit.get("r2"), 3), ev_kinds, c, int(uwi in per_well.index),
        ])
        ml_row = per_well.loc[uwi].to_dict() if uwi in per_well.index else None
        chunks.setdefault(c, {})[uwi] = {
            "months": s["months"], "oil": np.round(s["oil"], 1).tolist(), "gas": np.round(s["gas"], 1).tolist(),
            "water": np.round(s["water"], 1).tolist(), "uptime": np.round(s["uptime"], 3).tolist(), "fit": res["fit"],
            "events": res["events"], "fit_note": res.get("fit_note"), "field": r.FieldName, "pool": r.PoolDepositName, "licensee": r.LicenseeName,
            "spud": r.SpudDate, "licence": r.LicenceNumber, "status": " ".join(x for x in (r.WellStatusFluid, r.WellStatusMode, r.WellStatusType) if isinstance(x, str)),
            "ml": ml_row,
        }
    for c, wells in chunks.items():
        write(f"wells/{c}.json", wells)
    write("wells.json", {
        "columns": ["uwi", "name", "location", "lat", "lon", "play", "fluid", "operator", "horizontal", "tvd", "lateral", "first", "months",
                    "cum", "eur", "b", "di", "peak", "r2", "events", "chunk", "ml"],
        "rows": index_rows,
    })
    plays = pd.Series([r[5] for r in index_rows]).value_counts()
    write("summary.json", {
        "window": window, "wells": len(index_rows), "plays": plays.to_dict(), "built": time.strftime("%Y-%m-%d"),
        "production_rows": meta["rows"], "all_producing_wells": meta["wells"], "ml": mlres,
        "source": "Contains data from Petrinex Alberta Public Data (www.petrinex.gov.ab.ca), with analysis added.",
    })
    print(f"wrote {len(index_rows):,} wells in {len(chunks)} chunks to {OUT} ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
