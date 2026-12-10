// Arps modified-hyperbolic decline (port of leduc/decline.py) and a simple well economics model.
export const DAYS_PER_YEAR = 365.25;
export const BBL_PER_M3 = 6.2898;
export const MCF_PER_E3M3 = 35.3147;

export function arps({ qi, di, b, dmin }) {
  const hyp = (t) => (b <= 1e-6 ? qi * Math.exp(-di * t) : qi / Math.pow(1 + b * di * t, 1 / b));
  const hypCum = (t) => {
    if (b <= 1e-6) return (qi / di) * (1 - Math.exp(-di * t));
    if (Math.abs(b - 1) < 1e-6) return (qi / di) * Math.log1p(di * t);
    return (qi / ((1 - b) * di)) * (1 - Math.pow(1 + b * di * t, 1 - 1 / b));
  };
  let ts = Infinity;
  if (di <= dmin) ts = 0;
  else if (b > 1e-6) ts = (di / dmin - 1) / (b * di);
  const qs = isFinite(ts) ? hyp(ts) : 0;
  const rate = (t) => {
    if (ts === 0) return qi * Math.exp(-di * t);
    return t < ts ? hyp(t) : qs * Math.exp(-dmin * (t - ts));
  };
  const cum = (t) => {
    let v;
    if (ts === 0) v = (qi / di) * (1 - Math.exp(-di * t));
    else if (!isFinite(ts) || t <= ts) v = hypCum(t);
    else v = hypCum(ts) + (qs / dmin) * (1 - Math.exp(-dmin * (t - ts)));
    return v * DAYS_PER_YEAR;
  };
  return { rate, cum, tSwitch: ts };
}

// Monthly volumes (main fluid) for `months` months starting `t0` years after the fit's start.
export function forecastMonths(model, t0, months) {
  const out = [];
  let prev = model.cum(t0);
  for (let k = 1; k <= months; k++) {
    const c = model.cum(t0 + k / 12);
    out.push(c - prev);
    prev = c;
  }
  return out;
}

// Life-cycle cash flow: actual history, then the decline forecast to the economic limit.
// Prices in C$: oil per bbl, gas per mcf. Opex per boe plus a fixed monthly cost. Capex at first production.
export function economics(well, fit, a) {
  const oilBoe = (m3) => m3 * BBL_PER_M3;
  const gasBoe = (e3) => (e3 * MCF_PER_E3M3) / 6;
  const hist = well.months.map((_, i) => ({ oil: well.oil[i], gas: well.gas[i] }));
  const fcst = [];
  if (fit) {
    const model = arps(fit);
    const lastMop = well.mop[well.mop.length - 1];
    const t0 = (lastMop - fit.start_mop + 1) / 12; // years from fit start to the end of history
    const last = hist.slice(-6);
    const so = last.reduce((s, m) => s + m.oil, 0), sg = last.reduce((s, m) => s + m.gas, 0);
    const vols = forecastMonths(model, t0, Math.max(12 * 30 - lastMop, 0)).map((v) => v * fit.uptime); // 30-year well life
    for (const v of vols) {
      const main = v;
      const days = 30.44;
      if (main / days < a.limit) break;
      if (well.fluid === "oil") fcst.push({ oil: main, gas: so > 0 ? main * (sg / so) : 0 });
      else fcst.push({ gas: main, oil: sg > 0 ? main * (so / sg) : 0 });
    }
  }
  const rows = hist.concat(fcst);
  let npv = -a.capex, cum = -a.capex, payout = null, revenue = 0, royalty = 0, opex = 0;
  const r = Math.pow(1 + a.discount / 100, 1 / 12) - 1;
  rows.forEach((m, i) => {
    const rev = oilBoe(m.oil) * a.oilPrice + m.gas * MCF_PER_E3M3 * a.gasPrice;
    const roy = rev * (a.royalty / 100);
    const op = (oilBoe(m.oil) + gasBoe(m.gas)) * a.opexBoe + a.opexFixed;
    const cf = rev - roy - op;
    revenue += rev; royalty += roy; opex += op;
    cum += cf;
    npv += cf / Math.pow(1 + r, i + 1);
    if (payout === null && cum >= 0) payout = i + 1;
  });
  return { revenue, royalty, opex, net: cum, npv, payout, histMonths: hist.length, fcstMonths: fcst.length,
           boe: rows.reduce((s, m) => s + oilBoe(m.oil) + gasBoe(m.gas), 0) };
}
