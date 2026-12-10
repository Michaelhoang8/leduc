"""Download the Alberta Geological Survey's McMurray/Wabiskaw oil sands well logs (about 2,170 LAS files)
for use on your own machine. Open any of them on the app's "Well logs" tab.

    python scripts/fetch_ags_logs.py        # -> data/ags/OilSandsDB/Logs/*.LAS

The AGS terms say this data "will not be redistributed in any form, in whole or in part, to third parties",
so it is never committed to this repository or published with the site.

Wynne, D.A. et al. (1995): Athabasca Oil Sands data McMurray/Wabiskaw oil sands deposit - electronic data;
Alberta Research Council, ARC/AGS Special Report 6.
"""

import io
import urllib.request
import zipfile

URL = "https://static.ags.aer.ca/files/document/SPE/SPE_006.zip"

with urllib.request.urlopen(URL, timeout=600) as r:
    zipfile.ZipFile(io.BytesIO(r.read())).extractall("data/ags")
print("saved to data/ags/OilSandsDB/Logs")
