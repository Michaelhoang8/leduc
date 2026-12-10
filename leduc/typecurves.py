"""Type curves: how a typical new well in a play performs, month by month.

Wells are lined up by month on production (so a 2022 well's month 3 sits next to a 2024
well's month 3), and each month's calendar-day rate is summarised as P10/P50/P90. A
decline curve fitted to the P50 gives the play's "type well".
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .decline import fit_arps


def build(rates: pd.DataFrame, max_months: int = 36, min_wells: int = 25) -> dict:
    """rates: columns uwi, play, fluid, mop, cal_rate (horizontal wells only is typical)."""
    out = {}
    for (play, fluid), g in rates.groupby(["play", "fluid"]):
        n_wells = g.uwi.nunique()
        if n_wells < min_wells or play in ("Other", "Unassigned", "Commingled"):
            continue
        piv = g.pivot_table(index="uwi", columns="mop", values="cal_rate").reindex(columns=range(1, max_months + 1))
        counts = piv.notna().sum()
        months = [m for m in piv.columns if counts[m] >= max(10, min_wells // 3)]
        if len(months) < 6:
            continue
        p = piv[months]
        # P10 is the optimistic case (10 % of wells beat it), as reserves engineers use it
        p10 = p.quantile(0.9).to_numpy()
        p50 = p.quantile(0.5).to_numpy()
        p90 = p.quantile(0.1).to_numpy()
        t = (np.array(months) - 1) / 12.0
        fit = fit_arps(t, p50)
        first12 = g[g.mop <= 12].groupby("uwi").cal_rate.apply(lambda r: r.sum() * 30.4)
        out[f"{play}|{fluid}"] = {
            "play": play, "fluid": fluid, "wells": int(n_wells), "months": [int(m) for m in months],
            "n": [int(counts[m]) for m in months],
            "p10": np.round(p10, 3).tolist(), "p50": np.round(p50, 3).tolist(), "p90": np.round(p90, 3).tolist(),
            "fit": None if fit is None else {**fit.model.to_dict(), "start_mop": int(months[fit.start_index]), "r2": round(fit.r2_log, 4)},
            "first12_p50": round(float(first12.median()), 1) if len(first12) else None,
        }
    return out
