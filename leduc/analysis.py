"""Per-well analysis: rates, decline fit, reserves and production events."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .decline import eur, fit_arps

BOE_PER_M3_OIL = 6.2898
BOE_PER_E3M3_GAS = 35.3147 / 6.0  # 6 mcf per boe
MAX_LIFE_YEARS = 30.0  # screening forecasts stop at 30 years of well life
ECON_LIMIT = {"oil": 0.5, "gas": 0.5}  # m3/d oil, e3m3/d gas: a small well that no longer pays its way


def classify(well: pd.DataFrame) -> str:
    liquids = (well.oil.sum() + well.cond.sum()) * BOE_PER_M3_OIL
    gas = well.gas.sum() * BOE_PER_E3M3_GAS
    return "oil" if liquids >= 0.3 * (liquids + gas) else "gas"


def month_hours(months: pd.Series) -> np.ndarray:
    return months.dt.days_in_month.to_numpy() * 24.0


def series(well: pd.DataFrame, fluid: str) -> dict:
    """Calendar-day and producing-day rates for the well's main fluid, oldest first."""
    w = well.sort_values("month")
    vol = (w.oil + w.cond).to_numpy() if fluid == "oil" else w.gas.to_numpy()
    hours_possible = month_hours(w.month)
    hours = w.hours.to_numpy(dtype=float)
    hours = np.where(np.isnan(hours), hours_possible, np.clip(hours, 0, hours_possible))
    uptime = np.divide(hours, hours_possible, out=np.zeros_like(hours), where=hours_possible > 0)
    days = hours_possible / 24.0
    cal_rate = vol / days
    prod_rate = np.divide(vol, hours / 24.0, out=np.zeros_like(vol, dtype=float), where=hours > 0)
    return {
        "months": [str(m) for m in w.month],
        "mop": w.mop.to_numpy(),
        "volume": vol,
        "oil": w.oil.to_numpy() + w.cond.to_numpy(),
        "gas": w.gas.to_numpy(),
        "water": w.water.to_numpy(),
        "uptime": uptime,
        "cal_rate": cal_rate,
        "prod_rate": prod_rate,
    }


def detect_events(s: dict, fitted: np.ndarray | None, fluid: str) -> list[dict]:
    """Patterns an engineer would circle in red on a production plot."""
    ev: list[dict] = []
    vol, up, rate, months = s["volume"], s["uptime"], s["prod_rate"], s["months"]
    n = len(vol)
    producing = np.where(vol > 0)[0]
    last_prod = producing.max() if len(producing) else -1
    for i in range(n):
        if vol[i] <= 0 and 0 < i < last_prod:
            ev.append({"i": i, "month": months[i], "kind": "shut-in", "note": "No production between producing months"})
        elif vol[i] > 0 and up[i] < 0.6 and i > 0:
            ev.append({"i": i, "month": months[i], "kind": "downtime", "note": f"On production {up[i] * 100:.0f}% of the month"})
    # uplifts: a jump well above both the recent trend and the decline fit (workover, re-frac, offset effect)
    for i in range(4, n):
        if rate[i] <= 0:
            continue
        prev = rate[max(0, i - 3):i]
        prev = prev[prev > 0]
        if len(prev) < 2:
            continue
        base = float(np.median(prev))
        above_fit = fitted is None or (fitted[i] > 0 and rate[i] > 1.4 * fitted[i])
        sustained = i + 1 < n and rate[i + 1] > 1.25 * base  # one good month isn't a workover
        if rate[i] > 1.6 * base and above_fit and sustained and not any(e["kind"] == "uplift" and i - e["i"] <= 3 for e in ev):
            ev.append({"i": i, "month": months[i], "kind": "uplift", "note": f"Rate jumped {rate[i] / base:.1f}x over the prior trend"})
    # fluid-ratio shifts
    if n >= 12:
        first, last = slice(0, 6), slice(n - 6, n)
        if fluid == "oil":
            oil = s["oil"]
            gor_a = s["gas"][first].sum() / max(oil[first].sum(), 1e-9)
            gor_b = s["gas"][last].sum() / max(oil[last].sum(), 1e-9)
            if oil[last].sum() > 0 and gor_b > 2.0 * gor_a and gor_b > 0.3:
                ev.append({"i": n - 1, "month": months[-1], "kind": "gor-rise",
                           "note": f"Gas-oil ratio up {gor_b / max(gor_a, 1e-9):.1f}x since the first six months"})
        liquid = s["oil"] + s["water"]
        wc_a = s["water"][first].sum() / max(liquid[first].sum(), 1e-9)
        wc_b = s["water"][last].sum() / max(liquid[last].sum(), 1e-9)
        if wc_b - wc_a > 0.25:
            ev.append({"i": n - 1, "month": months[-1], "kind": "water-rise", "note": f"Water cut up from {wc_a * 100:.0f}% to {wc_b * 100:.0f}%"})
    return ev


def analyse_well(well: pd.DataFrame) -> dict:
    fluid = classify(well)
    s = series(well, fluid)
    t = (s["mop"] - 1) / 12.0
    good = (s["uptime"] >= 0.6) & (s["volume"] > 0)
    fit = fit_arps(t, s["prod_rate"], weight=good.astype(float))
    out = {"fluid": fluid, "series": s, "fit": None, "events": [], "fit_note": None}
    # a forecast needs a real decline: enough months past the peak, a curve that explains them, and an actual drop
    # (a shallow decline seen over a few months is usually a well still cleaning up, so it needs a longer look)
    if fit is not None:
        di_eff = fit.model.to_dict()["di_effective"]
        too_early = fit.n_points < 9 or di_eff < 0.05 or (fit.n_points < 18 and di_eff < 0.3)
        if too_early or fit.r2_log < 0.3:
            out["fit_note"] = "still ramping up or too early in its decline" if too_early else "too erratic for a single decline curve"
            fit = None
    fitted = None
    if fit is not None:
        t0 = t[fit.start_index]
        fitted = np.where(t >= t0, fit.model.rate(np.clip(t - t0, 0, None)), np.nan)
        recent_up = s["uptime"][-6:]
        uptime = float(np.median(recent_up[recent_up > 0])) if (recent_up > 0).any() else 0.9
        cum = float(s["volume"].sum())
        t_now = t[-1] - t0 + 1 / 12.0
        res = eur(fit, t_now, cum, ECON_LIMIT[fluid] / max(uptime, 0.3), t_max=MAX_LIFE_YEARS - t0)
        res["remaining"] *= uptime
        res["eur"] = cum + res["remaining"]
        out["fit"] = {**fit.model.to_dict(), "start_mop": int(s["mop"][fit.start_index]), "r2": round(fit.r2_log, 4),
                      "n": fit.n_points, "uptime": round(uptime, 3), "cum": round(cum, 1), "eur": round(res["eur"], 1),
                      "remaining": round(res["remaining"], 1), "years_to_limit": round(res["years_to_limit"], 2)}
    out["events"] = detect_events(s, fitted, fluid)
    return out
