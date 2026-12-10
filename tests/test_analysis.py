import numpy as np
import pandas as pd

from leduc.analysis import analyse_well, classify
from leduc.decline import Arps
from leduc.petrinex import new_wells, play_of


def make_well(n=30, oil=True, shut=None, uplift=None, downtime=None, gor_growth=1.0):
    months = pd.period_range("2022-03", periods=n, freq="M")
    t = np.arange(n) / 12
    q = Arps(qi=50, di=1.2, b=0.7).rate(t) * months.days_in_month
    hours = months.days_in_month.to_numpy() * 24.0
    q = np.array(q, float)
    if shut is not None:
        q[shut] = 0
        hours[shut] = 0
    if downtime is not None:
        hours[downtime] *= 0.3
        q[downtime] *= 0.3
    if uplift is not None:
        q[uplift:] *= 2.5
    gor = np.linspace(0.2, 0.2 * gor_growth, n)
    df = pd.DataFrame({"uwi": "100010101501W400", "month": months, "oil": q if oil else 0.0, "gas": q * gor if oil else q, "water": q * 0.1,
                       "cond": 0.0, "hours": hours, "mop": np.arange(1, n + 1)})
    return df


def kinds(res):
    return {e["kind"] for e in res["events"]}


def test_clean_decline_fits_without_events():
    res = analyse_well(make_well())
    assert res["fluid"] == "oil"
    assert res["fit"]["r2"] > 0.99
    assert kinds(res) == set()
    assert res["fit"]["eur"] > res["fit"]["cum"]


def test_flags_shut_in_downtime_uplift_and_gor():
    res = analyse_well(make_well(n=36, shut=8, downtime=15, uplift=24, gor_growth=4.0))
    assert {"shut-in", "downtime", "uplift", "gor-rise"} <= kinds(res)
    shut = [e for e in res["events"] if e["kind"] == "shut-in"][0]
    assert shut["i"] == 8


def test_gas_wells_are_classified_as_gas():
    assert classify(make_well(oil=False)) == "gas"


def test_play_names():
    assert play_of("MONTNEY A") == "Montney"
    assert play_of("COMMINGLED POOL 001") == "Commingled"
    assert play_of(None) == "Unassigned"
    assert play_of("D-3 A") == "Leduc"


def test_new_wells_keeps_only_wells_born_in_the_window():
    months = pd.period_range("2022-01", periods=12, freq="M")
    rows = []
    for m in months:
        rows.append({"uwi": "OLD", "month": m, "oil": 10.0, "gas": 0.0, "water": 0.0, "cond": 0.0, "hours": 700})
        if m >= pd.Period("2022-04", "M"):
            rows.append({"uwi": "NEW", "month": m, "oil": 10.0, "gas": 0.0, "water": 0.0, "cond": 0.0, "hours": 700})
    out = new_wells(pd.DataFrame(rows))
    assert set(out.uwi) == {"NEW"}
    assert out.mop.min() == 1 and out.mop.max() == 9


def test_no_forecast_for_a_well_still_ramping_up():
    w = make_well(n=14)
    ramp = np.linspace(0.3, 1.0, 14)
    w["oil"] = 1500.0 * ramp
    res = analyse_well(w)
    assert res["fit"] is None
    assert res["fit_note"] == "still ramping up or too early in its decline"
