"""Is this month's batch of young wells still like the wells the model learned from?

Population stability index (PSI) per input. The reference (training) values are cut into
ten equal-count bins; the new batch is counted into the same bins:

    PSI = sum over bins of (new% - ref%) * ln(new% / ref%)

Common rule of thumb, used here: under 0.1 is stable, 0.1-0.25 is worth a look, over 0.25 means
the inputs have moved enough that the model's track record may not carry over.
Categorical inputs (play) use one bin per category instead.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

STABLE, WATCH = 0.10, 0.25
RARE = 0.03
EPS = 1e-4


def _psi(ref_frac: np.ndarray, new_frac: np.ndarray) -> float:
    r = np.clip(ref_frac, EPS, None)
    n = np.clip(new_frac, EPS, None)
    return float(np.sum((n - r) * np.log(n / r)))


def numeric_bins(ref: np.ndarray, bins: int = 10) -> np.ndarray:
    ref = ref[np.isfinite(ref)]
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    edges[0], edges[-1] = -np.inf, np.inf
    return edges


def psi_numeric(ref: np.ndarray, new: np.ndarray, edges: np.ndarray | None = None) -> float:
    ref = np.asarray(ref, dtype=float)
    new = np.asarray(new, dtype=float)
    edges = numeric_bins(ref) if edges is None else edges
    # missing values get their own bin, so a sudden rise in blanks shows up as drift too
    def frac(v):
        counts = np.histogram(v[np.isfinite(v)], bins=edges)[0].astype(float)
        counts = np.append(counts, np.sum(~np.isfinite(v)))
        return counts / max(len(v), 1)
    return _psi(frac(ref), frac(new))


def psi_categorical(ref, new) -> float:
    ref, new = pd.Series(ref).astype(str), pd.Series(new).astype(str)
    cats = sorted(set(ref) | set(new))
    rf = ref.value_counts(normalize=True).reindex(cats, fill_value=0).to_numpy()
    nf = new.value_counts(normalize=True).reindex(cats, fill_value=0).to_numpy()
    return _psi(rf, nf)


def level(psi: float) -> str:
    return "stable" if psi < STABLE else "watch" if psi < WATCH else "drift"


class Reference:
    """Training-time snapshot of each input, saved with the model so serving can compare against it."""

    def __init__(self, frame: pd.DataFrame, numeric: list[str], categorical: list[str]):
        self.numeric = {c: numeric_bins(frame[c].to_numpy(dtype=float)) for c in numeric}
        self.ref_numeric = {c: frame[c].to_numpy(dtype=float) for c in numeric}
        # Categories under 3% of the reference are pooled: a monthly batch of ~200 wells can't
        # estimate a 0.5% share, and empty bins would read as drift that isn't there.
        self.keep = {}
        for c in categorical:
            share = frame[c].astype(str).value_counts(normalize=True)
            self.keep[c] = set(share[share >= RARE].index)
        self.ref_categorical = {c: self._pool(c, frame[c]) for c in categorical}

    def _pool(self, c, values) -> np.ndarray:
        v = pd.Series(values).astype(str)
        return v.where(v.isin(self.keep[c]), "(rare)").to_numpy()

    def report(self, batch: pd.DataFrame) -> dict[str, float]:
        out = {c: psi_numeric(self.ref_numeric[c], batch[c].to_numpy(dtype=float), e) for c, e in self.numeric.items()}
        out.update({c: psi_categorical(r, self._pool(c, batch[c])) for c, r in self.ref_categorical.items()})
        return out
