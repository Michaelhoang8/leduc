"""The browser recomputes forecasts and economics with site/js/decline.js. It must agree with the Python model."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from leduc.decline import Arps

ROOT = Path(__file__).resolve().parents[1]
CASES = [dict(qi=120, di=1.5, b=0.8), dict(qi=30, di=0.4, b=0.0), dict(qi=9, di=2.5, b=1.4), dict(qi=50, di=0.05, b=1.0)]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_javascript_matches_python(tmp_path):
    mod = tmp_path / "decline.mjs"
    shutil.copy(ROOT / "site/js/decline.js", mod)
    dmin = Arps(1, 1, 0).dmin
    script = f"""
      import {{ arps }} from "{mod.as_posix()}";
      const cases = {json.dumps(CASES)};
      const out = cases.map((c) => {{ const m = arps({{...c, dmin: {dmin}}}); return [0.25, 1, 5, 30].map((t) => [m.rate(t), m.cum(t)]); }});
      console.log(JSON.stringify(out));
    """
    res = json.loads(subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True).stdout)
    for case, rows in zip(CASES, res):
        m = Arps(**case)
        for t, (rate, cum) in zip([0.25, 1, 5, 30], rows):
            assert rate == pytest.approx(float(m.rate(t)), rel=1e-9)
            assert cum == pytest.approx(float(m.cum(t)), rel=1e-9)
