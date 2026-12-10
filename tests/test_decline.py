import numpy as np
import pytest
from scipy.integrate import quad

from leduc.decline import DAYS_PER_YEAR, Arps, effective_to_nominal, eur, fit_arps, monthly_forecast, nominal_to_effective


def test_exponential_special_case():
    m = Arps(qi=100, di=0.5, b=0.0)
    assert m.rate(1.0) == pytest.approx(100 * np.exp(-0.5))
    assert m.cum(2.0) == pytest.approx(100 / 0.5 * (1 - np.exp(-1.0)) * DAYS_PER_YEAR)


@pytest.mark.parametrize("b", [0.3, 1.0, 1.4])
def test_cumulative_is_the_integral_of_rate(b):
    m = Arps(qi=80, di=1.2, b=b)
    for t in (0.5, 3.0, 20.0):  # 20 yrs is well past the switch to terminal decline
        num, _ = quad(lambda s: float(m.rate(s)), 0, t, limit=200)
        assert m.cum(t) == pytest.approx(num * DAYS_PER_YEAR, rel=1e-6)


def test_switches_to_terminal_decline_smoothly():
    m = Arps(qi=50, di=2.0, b=1.2)
    ts = m.t_switch
    assert 0 < ts < 50
    eps = 1e-6
    assert m.rate(ts - eps) == pytest.approx(m.rate(ts + eps), rel=1e-5)
    # after the switch, decline is exactly the terminal rate
    assert -np.log(m.rate(ts + 2) / m.rate(ts + 1)) == pytest.approx(m.dmin, rel=1e-6)


def test_effective_nominal_round_trip():
    assert nominal_to_effective(effective_to_nominal(0.08)) == pytest.approx(0.08)


def test_fit_recovers_known_curve_through_noise():
    true = Arps(qi=120, di=1.5, b=0.8)
    rng = np.random.default_rng(1)
    t = np.arange(36) / 12
    q = true.rate(t) * np.exp(rng.normal(0, 0.05, t.size))
    fit = fit_arps(t, q)
    assert fit.model.qi == pytest.approx(120, rel=0.1)
    assert fit.model.b == pytest.approx(0.8, abs=0.25)
    assert fit.r2_log > 0.97


def test_fit_starts_at_peak_and_skips_downtime():
    t = np.arange(24) / 12
    q = Arps(qi=60, di=1.0, b=0.5).rate(t)
    q = np.concatenate([[15.0, 35.0], q[:22]])  # two ramp-up months before the peak
    w = np.ones_like(q)
    q[10] = 2.0  # a month mostly shut in...
    w[10] = 0.0  # ...flagged as downtime
    fit = fit_arps(np.arange(24) / 12, q, weight=w)
    assert fit.start_index == 2
    assert not fit.used[10]
    assert fit.model.qi == pytest.approx(60, rel=0.05)


def test_too_little_history_returns_none():
    assert fit_arps(np.arange(3) / 12, np.array([10.0, 8.0, 7.0])) is None


def test_eur_stops_at_economic_limit():
    t = np.arange(24) / 12
    fit = fit_arps(t, Arps(qi=40, di=0.9, b=0.6).rate(t))
    res = eur(fit, t_now=2.0, cum_to_date=10_000, q_limit=1.0)
    assert res["eur"] > 10_000
    assert fit.model.rate(2.0 + res["years_to_limit"]) == pytest.approx(1.0, rel=0.01)
    assert monthly_forecast(fit.model, 2.0, 12).sum() == pytest.approx(fit.model.cum(3.0) - fit.model.cum(2.0))
