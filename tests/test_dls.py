import pytest

from leduc.dls import Dls, parse_uwi, to_latlon


def test_parse_petrinex_identifier():
    d = parse_uwi("100120105026W400")
    assert d == Dls(lsd=12, section=1, township=50, range=26, meridian=4, exception="00", event=0)
    assert d.short() == "12-01-050-26W4"
    assert parse_uwi("102141408606W602").event == 2


@pytest.mark.parametrize("bad", ["", "100000105026W400", "100120137026W400", "100120105026W900", "garbage"])
def test_rejects_impossible_locations(bad):
    assert parse_uwi(bad) is None


def test_leduc_no1_lands_near_devon():
    # Leduc No. 1 (1947) was drilled at 12-01-050-26W4, just south of Devon, Alberta (about 53.33 N, 113.73 W)
    lat, lon = to_latlon(parse_uwi("100120105026W400"))
    assert lat == pytest.approx(53.33, abs=0.08)
    assert lon == pytest.approx(-113.73, abs=0.12)


def test_survey_grid_geometry():
    lat1, lon1 = to_latlon(Dls(1, 1, 1, 1, 4))  # SE-most LSD of the first township west of the 4th meridian
    assert 49.0 < lat1 < 49.01 and -110.02 < lon1 < -110.0
    # one township north is six survey miles
    lat2, _ = to_latlon(Dls(1, 1, 2, 1, 4))
    assert (lat2 - lat1) * 111.2 == pytest.approx(6 * 1.609, rel=0.02)
    # sections run 1-6 westward along the bottom row, then 7-12 back eastward
    assert to_latlon(Dls(1, 6, 1, 1, 4))[1] < to_latlon(Dls(1, 1, 1, 1, 4))[1]
    assert to_latlon(Dls(1, 7, 1, 1, 4))[1] == pytest.approx(to_latlon(Dls(1, 6, 1, 1, 4))[1], abs=0.002)
    assert to_latlon(Dls(1, 7, 1, 1, 4))[0] > to_latlon(Dls(1, 6, 1, 1, 4))[0]
