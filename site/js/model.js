import { el, text, logScale, fmt } from "./svg.js";

const NAMES = {
  rate6: "Rate in month 6", cum6: "Volume, months 1–6", peak: "Peak rate", spud_year: "Year drilled", lateral_m: "Lateral length",
  tvd: "Depth", operator_wells: "Operator's activity", decline6: "Decline so far", wcut6: "Water cut", gor6: "Gas-oil ratio",
  uptime6: "Uptime", horizontal: "Horizontal", is_gas: "Gas well", play_code: "Play",
};

export function renderModel(root, S, setHeader) {
  const m = S.summary.ml;
  setHeader("Can a model beat a decline curve?", "months 7–18 from months 1–6", "all plays", `${fmt.n(m.test_wells)} test wells`);
  const better = m.model.median_abs_pct_error < m.arps.median_abs_pct_error;
  const imp = m.importance.filter((f) => f.importance > 0).slice(0, 9);
  const maxImp = Math.max(...imp.map((f) => f.importance));
  root.innerHTML = `
    <div class="ml">
      <div class="prose">
        <h2 class="sheet-title">Can a model beat a decline curve?</h2>
        <p>Six months after a well comes on, someone has to guess its next year. The usual answer is to fit an Arps decline curve to those six months and extend it.
        Here that's compared with a gradient-boosted model trained on ${fmt.n(m.train_wells)} other wells. It sees the same six months plus things known about the well (play, depth, lateral length, year drilled, operator).</p>
        <p>Both forecasts were scored on <b>${fmt.n(m.test_wells)} wells the model never saw</b>, against what those wells actually produced in months 7 to 18 (barrels of oil equivalent).</p>
        <div class="score" role="table">
          <div></div><div>Decline curve</div><div>Model</div>
          <div>Typical error</div><div class="${better ? "" : "win"}">${m.arps.median_abs_pct_error}%</div><div class="${better ? "win" : ""}">${m.model.median_abs_pct_error}%</div>
          <div>Within ±25%</div><div>${m.arps.within_25pct}% of wells</div><div>${m.model.within_25pct}% of wells</div>
          <div>Bias</div><div>${m.arps.bias_pct > 0 ? "+" : ""}${m.arps.bias_pct}%</div><div>${m.model.bias_pct > 0 ? "+" : ""}${m.model.bias_pct}%</div>
        </div>
        <p>The decline curve runs ${Math.abs(m.arps.bias_pct)}% ${m.arps.bias_pct < 0 ? "low" : "high"} on the typical well: a likely reason is that early months include clean-up and choke changes, which can make six months of decline look steeper than the well's real trend.
        The model's P90–P10 range caught the actual result for ${m.p90_p10_coverage_pct}% of wells (it should be about 80%, so the range runs a little narrow).</p>
        <h3>What the model leans on</h3>
        <div class="bars">${imp.map((f) => `<div><span>${NAMES[f.feature] || f.feature}</span><i style="width:${(f.importance / maxImp) * 100}%"></i></div>`).join("")}</div>
        <p class="muted" style="font-size:13px">Permutation importance on the test wells: how much worse the model gets when that input is shuffled.</p>
      </div>
      <div>
        <div class="chart-controls"><label><input type="radio" name="which" value="ml" checked> model</label><label><input type="radio" name="which" value="arps"> decline curve</label>
          <span class="muted">Each dot is a test well. On the red line, the forecast was exactly right.</span></div>
        <div class="chart" id="ml-chart"></div>
      </div>
    </div>`;
  const draw = () => scatter(root.querySelector("#ml-chart"), m.scatter, root.querySelector("input[name=which]:checked").value);
  root.querySelectorAll("input[name=which]").forEach((r) => r.addEventListener("change", draw));
  draw();
}

function scatter(box, pts, which) {
  box.innerHTML = "";
  const W = 620, H = 600, M = { l: 66, r: 18, t: 18, b: 54 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Forecast versus actual production for test wells" });
  box.appendChild(svg);
  const lo = 100, hi = 1000000;
  const x = logScale(lo, hi, M.l, W - M.r), y = logScale(lo, hi, H - M.b, M.t);
  for (let dec = lo; dec <= hi; dec *= 10) for (const k of [1, 2, 5]) {
    const v = dec * k; if (v > hi * 1.0001) break;
    const major = k === 1 || v === lo;
    el("line", { x1: x(v), x2: x(v), y1: M.t, y2: H - M.b, stroke: major ? "var(--grid-major)" : "var(--grid)", "stroke-width": major ? 1.2 : 0.6 }, svg);
    el("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), stroke: major ? "var(--grid-major)" : "var(--grid)", "stroke-width": major ? 1.2 : 0.6 }, svg);
    if (k !== 2) {
      text(svg, x(v), H - M.b + 16, fmt.n(v), { "text-anchor": "middle", "font-size": 12, fill: "var(--ink-soft)" });
      text(svg, M.l - 6, y(v) + 4, fmt.n(v), { "text-anchor": "end", "font-size": 12, fill: "var(--ink-soft)" });
    }
  }
  el("line", { x1: M.l, x2: M.l, y1: M.t, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, svg);
  el("line", { x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, svg);
  text(svg, (M.l + W - M.r) / 2, H - 12, "actual boe, months 7–18", { "text-anchor": "middle", "font-size": 14, fill: "var(--ink)" });
  text(svg, 16, (M.t + H - M.b) / 2, "forecast boe", { "text-anchor": "middle", "font-size": 14, fill: "var(--ink)", transform: `rotate(-90 16 ${(M.t + H - M.b) / 2})` });
  // ±25% band and the 1:1 line
  const band = `M${x(lo)},${y(lo * 1.25)} L${x(hi / 1.25)},${y(hi)} L${x(hi)},${y(hi)} L${x(hi)},${y(hi * 0.75)} L${x(lo / 0.75)},${y(lo)} L${x(lo)},${y(lo)} Z`;
  el("path", { d: band, fill: "var(--hilite)", opacity: 0.7 }, svg);
  const g = el("g", {}, svg);
  const col = which === "ml" ? 1 : 2;
  for (const p of pts) {
    const a = p[0], f = p[col];
    if (!(a > lo && f > 0)) continue;
    el("circle", { cx: x(Math.min(Math.max(a, lo), hi)), cy: y(Math.min(Math.max(f, lo), hi)), r: 1.9, fill: "var(--ink)", opacity: 0.45 }, g);
  }
  el("line", { x1: x(lo), y1: y(lo), x2: x(hi), y2: y(hi), stroke: "var(--pencil)", "stroke-width": 2 }, svg);
  text(svg, x(250), y(250 * 1.25) - 12, "within ±25%", { "font-family": "Pencil", "font-size": 22, fill: "var(--pencil)", transform: `rotate(-45 ${x(250)} ${y(250 * 1.25) - 12})` });
}
