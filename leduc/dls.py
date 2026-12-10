"""Alberta Township System (Dominion Land Survey) locations.

A well like 100/06-12-045-25W4/00 is legal subdivision 6, section 12, township 45,
range 25, west of the 4th meridian. These helpers parse Petrinex well identifiers and
place them on a map. The lat/lon conversion is the standard rectangular approximation
(townships 6 miles square counted north from the 49th parallel, ranges counted west of
the meridian, sections and LSDs numbered back and forth). It's accurate to about a
kilometre, which is plenty for a province-wide map; survey-grade work uses the
official ATS shape files.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

MERIDIAN_LON = {4: -110.005, 5: -114.0, 6: -118.0}
MILE_KM = 1.609344
ROAD = 1.0066  # road allowances make a "mile" of survey a touch longer than a mile
KM_PER_DEG_LAT = 111.2

_UWI = re.compile(r"^(\d)(\w{2})(\d{2})(\d{2})(\d{3})(\d{2})W(\d)(\d{2})$")


@dataclass(frozen=True)
class Dls:
    lsd: int
    section: int
    township: int
    range: int
    meridian: int
    exception: str = "00"
    event: int = 0

    def __str__(self) -> str:  # 100/06-12-045-25W4/0 style
        return f"1{self.exception}/{self.lsd:02d}-{self.section:02d}-{self.township:03d}-{self.range:02d}W{self.meridian}/{self.event}"

    def short(self) -> str:
        return f"{self.lsd:02d}-{self.section:02d}-{self.township:03d}-{self.range:02d}W{self.meridian}"


def parse_uwi(uwi: str) -> Dls | None:
    """Parse a Petrinex well identifier such as '100060104525W400'."""
    m = _UWI.match(uwi.strip())
    if not m:
        return None
    _, exc, lsd, sec, twp, rge, mer, ev = m.groups()
    d = Dls(int(lsd), int(sec), int(twp), int(rge), int(mer), exc, int(ev))
    if not (1 <= d.lsd <= 16 and 1 <= d.section <= 36 and 1 <= d.township <= 126 and 1 <= d.range <= 34 and d.meridian in MERIDIAN_LON):
        return None
    return d


def _serpentine(n: int, width: int) -> tuple[int, int]:
    """Row from the south and column from the east for back-and-forth numbering
    (1..width along the bottom row heading west, the next row heading east, ...)."""
    row, k = divmod(n - 1, width)
    col = k if row % 2 == 0 else width - 1 - k
    return row, col


def to_latlon(d: Dls) -> tuple[float, float]:
    """Approximate centre of the legal subdivision."""
    srow, scol = _serpentine(d.section, 6)
    lrow, lcol = _serpentine(d.lsd, 4)
    north_mi = (d.township - 1) * 6 + srow + (lrow + 0.5) / 4
    west_mi = (d.range - 1) * 6 + scol + (lcol + 0.5) / 4
    lat = 49.0 + north_mi * MILE_KM * ROAD / KM_PER_DEG_LAT
    km_per_deg_lon = 111.32 * math.cos(math.radians(lat))
    lon = MERIDIAN_LON[d.meridian] - west_mi * MILE_KM * ROAD / km_per_deg_lon
    return round(lat, 5), round(lon, 5)
