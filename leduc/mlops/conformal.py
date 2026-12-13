"""Conformalized quantile regression: make an "80% range" actually catch 80%.

Quantile models give a P90-P10 range, but nothing promises it covers 80% of new wells; on the
held-out wells the first model's range caught only 71%. Conformal calibration fixes that with
one number learned on wells the model didn't train on (Romano, Patterson & Candès, 2019):

    score_i = max(low_i - y_i, y_i - high_i)        # how far outside the range each well fell
    q       = the ceil((n + 1)(1 - alpha)) / n quantile of the scores
    range   = [low - q, high + q]

If new wells look like the calibration wells (exchangeable), the widened range covers at
least 1 - alpha of them. Everything here works on log volume, so q stretches the range by a
factor, not a fixed number of barrels.

`by` gives each group (oil wells, gas wells) its own q ("Mondrian" conformal), so a group the
model is less sure about gets a wider range instead of borrowing the other group's.
"""

from __future__ import annotations

import math

import numpy as np


def scores(y: np.ndarray, low: np.ndarray, high: np.ndarray) -> np.ndarray:
    return np.maximum(low - y, y - high)


def quantile(s: np.ndarray, alpha: float) -> float:
    n = len(s)
    if n == 0:
        return 0.0
    k = math.ceil((n + 1) * (1 - alpha))
    if k > n:  # too few calibration points to promise this level: use the largest score
        return float(np.max(s))
    return float(np.sort(s)[k - 1])


def calibrate(y, low, high, alpha: float, groups=None, min_group: int = 50) -> dict:
    """q for everyone, plus a q per group with enough calibration wells."""
    y, low, high = (np.asarray(a, dtype=float) for a in (y, low, high))
    s = scores(y, low, high)
    out = {"alpha": alpha, "n": int(len(s)), "q": quantile(s, alpha), "groups": {}}
    if groups is not None:
        groups = np.asarray(groups)
        for gname in np.unique(groups):
            m = groups == gname
            if m.sum() >= min_group:
                out["groups"][str(gname)] = quantile(s[m], alpha)
    return out


def widen(low, high, cal: dict, groups=None) -> tuple[np.ndarray, np.ndarray]:
    low, high = np.asarray(low, dtype=float), np.asarray(high, dtype=float)
    if groups is None or not cal["groups"]:
        q = np.full(len(low), cal["q"])
    else:
        q = np.array([cal["groups"].get(str(g), cal["q"]) for g in np.asarray(groups)])
    return low - q, high + q


def coverage(y, low, high) -> float:
    y, low, high = (np.asarray(a, dtype=float) for a in (y, low, high))
    return float(np.mean((y >= low) & (y <= high)))
