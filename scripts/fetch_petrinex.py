"""Download Petrinex Alberta public data: monthly well production and the well register.

    python scripts/fetch_petrinex.py            # every month Petrinex publishes (a rolling ~5-year window)
    python scripts/fetch_petrinex.py 2025-01    # from this month on

Only well-level production rows are kept (about 2 MB a month instead of ~100 MB).
Data: Petrinex Alberta Public Data, https://www.petrinex.gov.ab.ca/PublicData
"""

import io
import os
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import date

import pandas as pd

BASE = "https://www.petrinex.gov.ab.ca/publicdata/API/Files/AB"
RAW = os.environ.get("LEDUC_RAW", "data/raw")


def fetch_zip(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(url, timeout=600) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def unzip_all(blob: bytes) -> tuple[str, bytes]:
    """Petrinex wraps a zip inside a zip."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    name = z.namelist()[0]
    data = z.read(name)
    if name.lower().endswith(".zip"):
        return unzip_all(data)
    return name, data


def months(start: str):
    y, m = map(int, start.split("-"))
    today = date.today()
    while (y, m) <= (today.year, today.month):
        yield f"{y}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def main() -> int:
    os.makedirs(f"{RAW}/vol", exist_ok=True)
    os.makedirs(f"{RAW}/infra", exist_ok=True)
    start = sys.argv[1] if len(sys.argv) > 1 else f"{date.today().year - 5}-01"
    for ym in months(start):
        out = f"{RAW}/vol/prod-{ym}.csv.gz"
        if os.path.exists(out):
            continue
        blob = fetch_zip(f"{BASE}/Vol/{ym}/CSV")
        if blob is None:
            continue
        _, data = unzip_all(blob)
        d = pd.read_csv(io.BytesIO(data), dtype=str, low_memory=False)
        d = d[(d.ActivityID == "PROD") & (d.FromToIDType == "WI") & d.ProductID.isin(["OIL", "GAS", "WATER", "COND"])]
        d[["ProductionMonth", "OperatorName", "ReportingFacilityID", "ReportingFacilitySubTypeDesc", "FromToIDIdentifier", "ProductID", "Volume", "Hours"]].to_csv(out, index=False)
        print(ym, len(d), "rows", flush=True)
    name, data = unzip_all(fetch_zip(f"{BASE}/Infra/Well%20Infrastructure/CSV"))
    with open(f"{RAW}/infra/Well Infrastructure-AB.CSV", "wb") as f:
        f.write(data)
    print("well register", name, len(data) // 1_000_000, "MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
