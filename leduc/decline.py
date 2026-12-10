"""Arps decline-curve analysis.

Rates are fitted with a modified hyperbolic: Arps hyperbolic decline that switches to
exponential once the instantaneous decline falls to a terminal rate (Dmin). That
switch keeps high-b unconventional fits from producing impossible reserves.

Time is in years, rates in volume per day, declines are nominal annual unless named
"effective".
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from scipy.optimize import least_squares

DAYS_PER_YEAR = 365.25


def effective_to_nominal(de: float) -> float:
    """Effective annual decline (e.g. 0.08 = 8 %/yr) to nominal exponential decline."""
    return -np.log(1.0 - de)


def nominal_to_effective(d: float) -> float:
    return 1.0 - np.exp(-d)


@dataclass
class Arps:
    qi: float  # rate at t=0 (per day)
    di: float  # initial nominal decline, 1/yr
    b: float  # hyperbolic exponent
    dmin: float = effective_to_nominal(0.08)  # terminal nominal decline, 1/yr

    # -- switch point from hyperbolic to exponential
    @property
    def t_switch(self) -> float:
        if self.b <= 1e-6 or self.di <= self.dmin:
            return 0.0 if self.di <= self.dmin else np.inf
        return (self.di / self.dmin - 1.0) / (self.b * self.di)

    def _hyp_rate(self, t):
        if self.b <= 1e-6:
            return self.qi * np.exp(-self.di * t)
        with np.errstate(over="ignore"):
            return self.qi / np.power(1.0 + self.b * self.di * t, 1.0 / self.b)

    def _hyp_cum(self, t):
        """Cumulative volume (rate-days x years -> multiply by 365.25 for volume)."""
        if self.b <= 1e-6:
            return self.qi / self.di * (1.0 - np.exp(-self.di * t))
        if abs(self.b - 1.0) < 1e-6:
            return self.qi / self.di * np.log1p(self.di * t)
        return self.qi / ((1.0 - self.b) * self.di) * (1.0 - np.power(1.0 + self.b * self.di * t, 1.0 - 1.0 / self.b))

    def rate(self, t):
        t = np.asarray(t, dtype=float)
        ts = self.t_switch
        if np.isinf(ts):
            return self._hyp_rate(t)
        if ts == 0.0:
            return self.qi * np.exp(-self.di * t)
        qs = self._hyp_rate(ts)
        return np.where(t < ts, self._hyp_rate(np.minimum(t, ts)), qs * np.exp(-self.dmin * np.maximum(t - ts, 0.0)))

    def cum(self, t):
        """Cumulative volume from 0 to t years (same volume unit as qi x days)."""
        t = np.asarray(t, dtype=float)
        ts = self.t_switch
        if np.isinf(ts):
            return self._hyp_cum(t) * DAYS_PER_YEAR
        if ts == 0.0:
            return self.qi / self.di * (1.0 - np.exp(-self.di * t)) * DAYS_PER_YEAR
        qs = self._hyp_rate(ts)
        before = self._hyp_cum(np.minimum(t, ts))
        after = np.where(t > ts, qs / self.dmin * (1.0 - np.exp(-self.dmin * (t - ts))), 0.0)
        return (before + after) * DAYS_PER_YEAR

    def time_to_rate(self, q_limit: float, t_max: float = 60.0) -> float:
        """Years until the rate falls to q_limit (economic limit), capped at t_max."""
        if self.qi <= q_limit:
            return 0.0
        lo, hi = 0.0, t_max
        if self.rate(hi) > q_limit:
            return t_max
        for _ in range(80):
            mid = (lo + hi) / 2
            if self.rate(mid) > q_limit:
                lo = mid
            else:
                hi = mid
        return hi

    def to_dict(self) -> dict:
        d = asdict(self)
        d["di_effective"] = float(nominal_to_effective(self.di))
        d["t_switch"] = None if np.isinf(self.t_switch) else float(self.t_switch)
        return {k: (round(float(v), 6) if isinstance(v, (float, np.floating)) else v) for k, v in d.items()}


@dataclass
class Fit:
    model: Arps
    start_index: int  # month index (into the input series) that t=0 corresponds to
    r2_log: float
    n_points: int
    used: list[bool]


def fit_arps(
    t_years: np.ndarray,
    rate: np.ndarray,
    weight: np.ndarray | None = None,
    b_bounds: tuple[float, float] = (0.0, 1.2),
    dmin_effective: float = 0.08,
    start_at_peak: bool = True,
) -> Fit | None:
    """Fit a modified hyperbolic to monthly rates.

    Fitting starts at the peak month (the ramp-up before it isn't decline) and is done
    on log-rate, so late low-rate months count as much as early high-rate ones. Months
    with zero/negative rate are skipped. Returns None if there's too little decline
    history (fewer than 4 usable points).
    """
    t_years = np.asarray(t_years, float)
    rate = np.asarray(rate, float)
    w = np.ones_like(rate) if weight is None else np.asarray(weight, float)
    ok = (rate > 0) & np.isfinite(rate) & (w > 0)
    if ok.sum() < 4:
        return None
    start = int(np.argmax(np.where(ok, rate, -np.inf))) if start_at_peak else int(np.argmax(ok))
    # don't let a peak in the last few months leave nothing to fit
    if ok[start:].sum() < 4:
        start = int(np.argmax(ok))
    mask = ok.copy()
    mask[:start] = False
    t = t_years[mask] - t_years[start]
    q = rate[mask]
    ww = np.sqrt(w[mask])
    dmin = effective_to_nominal(dmin_effective)

    def resid(p):
        qi, di, b = np.exp(p[0]), np.exp(p[1]), p[2]
        return (np.log(Arps(qi, di, b, dmin).rate(t)) - np.log(q)) * ww

    best = None
    for b0 in (0.3, 0.9, 1.3):
        for d0 in (0.3, 1.0, 3.0):
            p0 = [np.log(q[0]), np.log(d0), min(max(b0, b_bounds[0]), b_bounds[1])]
            try:
                r = least_squares(resid, p0, bounds=([np.log(q[0]) - 3, np.log(0.01), b_bounds[0]], [np.log(q[0]) + 3, np.log(60.0), b_bounds[1]]))
            except ValueError:
                continue
            if best is None or r.cost < best.cost:
                best = r
    if best is None:
        return None
    model = Arps(float(np.exp(best.x[0])), float(np.exp(best.x[1])), float(best.x[2]), float(dmin))
    lq = np.log(q)
    pred = np.log(model.rate(t))
    ss_res = float(np.sum((lq - pred) ** 2))
    ss_tot = float(np.sum((lq - lq.mean()) ** 2)) or 1e-9
    return Fit(model, start, 1.0 - ss_res / ss_tot, int(mask.sum()), mask.tolist())


def eur(fit: Fit, t_now: float, cum_to_date: float, q_limit: float, t_max: float = 50.0) -> dict:
    """Remaining and ultimate recovery from 'now' (years since fit start) to the economic limit."""
    m = fit.model
    t_end = m.time_to_rate(q_limit, t_max)
    remaining = max(float(m.cum(max(t_end, t_now)) - m.cum(t_now)), 0.0) if t_end > t_now else 0.0
    return {"remaining": remaining, "eur": cum_to_date + remaining, "years_to_limit": max(t_end - t_now, 0.0)}


def monthly_forecast(model: Arps, t0: float, months: int) -> np.ndarray:
    """Monthly volumes for the next `months` months starting at t0 (years)."""
    edges = t0 + np.arange(months + 1) / 12.0
    return np.diff(model.cum(edges))
