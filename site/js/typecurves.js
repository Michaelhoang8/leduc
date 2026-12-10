import { arps } from "./decline.js";
import { el, text, linear, logScale, decades, path, fmt } from "./svg.js";

const UNIT = { oil: "m³/d", gas: "e³m³/d" };

export function renderTypeCurves(root, S, arg, setHeader) {
  const keys = Object.keys(S.typecurves).sort((a, b) => S.typecurves[b].wells - S.typecurves[a].wells);
  const key = keys.includes(decodeURIComponent(arg || "")) ? decodeURIComponent(arg) : keys[0];
  const tc = S.typecurves[key];
  setHeader(`${tc.play} ${tc.fluid} type well`, "horizontal wells only", tc.play, `${keys.indexOf(key) + 1} of ${keys.length}`);
  root.innerHTML = `
    <div class="tc">
      <div>
        <h2 class="sheet-title">Type curves</h2>
        <p class="muted" style="margin-top:0">Every horizontal well in a play lined up by its month on production, so you can see what a typical new well does.</p>
        <div class="tc-list">${keys.map((k) => {
          const t = S.typecurves[k];
          return `<button class="${k === key ? "on" : ""}" data-k="${encodeURIComponent(k)}"><span>${t.play} <small>${t.fluid}</small></span><small>${fmt.n(t.wells)} wells</small></button>`;
        }).join("")}</div>
      </div>
      <div>
        <div class="chart" id="tc-chart"></div>
        <div class="below" id="tc-notes"></div>
      </div>
    </div>`;
  root.querySelectorAll(".tc-list button").forEach((b) => b.addEventListener("click", () => (location.hash = `typecurves/${b.dataset.k}`)));
  draw(root.querySelector("#tc-chart"), tc, S.current && S.current.play === tc.play && S.current.fluid === tc.fluid ? S.current : null, S);
  const fit = tc.fit;
  const model = fit ? arps(fit) : null;
  const yr1 = model ? model.cum(1) - model.cum(0) : null;
  root.querySelector("#tc-notes").innerHTML = `
    <div><h3>The typical (P50) well</h3>
      <p>${fit ? `Peaks around <b>${fmt.n(fit.qi, fit.qi < 10 ? 1 : 0)} ${UNIT[tc.fluid]}</b> and falls <b>${Math.round(fit.di_effective * 100)}%</b> in its first year of decline (b = ${fit.b.toFixed(2)}), easing to an 8% terminal decline.` : "Not enough history to fit."}
      Half the wells beat the P50 line each month; one in ten beats the P10.</p>
      <p>Median first-year volume: <b>${fmt.n(tc.first12_p50)} ${tc.fluid === "oil" ? "m³" : "e³m³"}</b>.</p></div>
    <div><h3>How to read it</h3>
      <p>The shaded band runs from P90 (nine wells in ten do better) to P10 (one in ten does better). Counts along the bottom show how many wells reached each month: later months rest on fewer, older wells.</p>
      ${S.current && S.current.play === tc.play && S.current.fluid === tc.fluid ? `<p>Your open well, <b>${S.current.name}</b>, is drawn in blue ink for comparison.</p>` : ""}</div>`;
}

async function draw(box, tc, well, S) {
  const W = 900, H = 470, M = { l: 62, r: 18, t: 22, b: 58 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `P10, P50 and P90 type curves for ${tc.play} ${tc.fluid} wells` });
  box.appendChild(svg);
  const months = tc.months;
  const maxM = 60;
  const vals = tc.p10.concat(tc.p90).filter((v, i) => v > 0 && tc.months[i % tc.months.length] >= 2);
  const [y0, y1] = decades(vals);
  const x = linear(0.5, maxM + 0.5, M.l, W - M.r);
  const y = logScale(y0, y1, H - M.b, M.t);
  for (let m = 1; m <= maxM; m++) el("line", { x1: x(m), x2: x(m), y1: M.t, y2: H - M.b, stroke: m % 12 === 0 ? "var(--grid-major)" : "var(--grid)", "stroke-width": m % 12 === 0 ? 1.2 : 0.6 }, svg);
  for (let m = 12; m <= maxM; m += 12) text(svg, x(m), H - M.b + 16, `${m / 12} yr`, { "text-anchor": "middle", "font-size": 13, fill: "var(--ink-soft)" });
  for (let dec = y0; dec <= y1 * 1.0001; dec *= 10) for (const k of [1, 2, 5]) {
    const v = dec * k; if (v > y1 * 1.0001) break;
    el("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), stroke: k === 1 ? "var(--grid-major)" : "var(--grid)", "stroke-width": k === 1 ? 1.2 : 0.6 }, svg);
    text(svg, M.l - 6, y(v) + 4, v >= 1 ? fmt.n(v) : String(+v.toPrecision(2)), { "text-anchor": "end", "font-size": 13, fill: "var(--ink-soft)" });
  }
  el("line", { x1: M.l, x2: M.l, y1: M.t, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, svg);
  el("line", { x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, svg);
  text(svg, 14, M.t + 4, UNIT[tc.fluid], { "font-size": 13, fill: "var(--ink-soft)", transform: `rotate(-90 14 ${M.t + 4})`, "text-anchor": "end" });
  // P10-P90 band in highlighter
  const band = months.map((m, i) => [x(m), y(tc.p10[i])]).concat(months.map((m, i) => [x(m), y(tc.p90[i])]).reverse());
  el("path", { d: path(band) + "Z", fill: "var(--hilite)", stroke: "none" }, svg);
  el("path", { d: path(months.map((m, i) => [x(m), y(tc.p10[i])])), fill: "none", stroke: "var(--ink-soft)", "stroke-width": 1, "stroke-dasharray": "3 3" }, svg);
  el("path", { d: path(months.map((m, i) => [x(m), y(tc.p90[i])])), fill: "none", stroke: "var(--ink-soft)", "stroke-width": 1, "stroke-dasharray": "3 3" }, svg);
  const lastI = months.length - 1;
  text(svg, x(months[lastI]) + 6, y(tc.p10[lastI]) + 4, "P10", { "font-size": 13, fill: "var(--ink-soft)" });
  text(svg, x(months[lastI]) + 6, y(tc.p90[lastI]) + 4, "P90", { "font-size": 13, fill: "var(--ink-soft)" });
  // fitted type well, extended to five years
  if (tc.fit) {
    const model = arps(tc.fit);
    const pts = [];
    for (let m = tc.fit.start_mop; m <= maxM; m += 0.25) pts.push([x(m), y(model.rate((m - tc.fit.start_mop) / 12))]);
    el("path", { d: path(pts), fill: "none", stroke: "var(--pencil)", "stroke-width": 2.4 }, svg);
    const mx = x(months[lastI] + 3), my = y(model.rate((months[lastI] + 3 - tc.fit.start_mop) / 12));
    text(svg, mx + 10, my - 18, `type well: b ${tc.fit.b.toFixed(2)}, Di ${Math.round(tc.fit.di_effective * 100)}%`, { "font-family": "Pencil", "font-size": 22, fill: "var(--pencil)" });
  }
  months.forEach((m, i) => el("circle", { cx: x(m), cy: y(tc.p50[i]), r: 3, fill: "var(--pencil)" }, svg));
  // well counts along the bottom
  const maxN = Math.max(...tc.n);
  months.forEach((m, i) => el("rect", { x: x(m) - 3, y: H - 18 - (tc.n[i] / maxN) * 14, width: 6, height: (tc.n[i] / maxN) * 14, fill: "var(--ink-soft)", opacity: 0.55 }, svg));
  text(svg, M.l, H - 2, `wells reporting each month (max ${fmt.n(maxN)})`, { "font-size": 12, fill: "var(--graphite)" });
  // the open well, for comparison
  if (well) {
    if (!S.chunks.has(well.chunk)) S.chunks.set(well.chunk, await (await fetch(`data/wells/${well.chunk}.json`)).json());
    const d = S.chunks.get(well.chunk)[well.uwi];
    const [fy, fm] = d.months[0].split("-").map(Number);
    const pts = d.months.map((mm, i) => {
      const [yy, mo] = mm.split("-").map(Number);
      const mop = (yy - fy) * 12 + (mo - fm) + 1;
      const days = new Date(yy, mo, 0).getDate();
      const v = (tc.fluid === "oil" ? d.oil[i] : d.gas[i]) / days;
      return [x(mop), v > 0 ? y(v) : NaN];
    }).filter(([px]) => px <= W - M.r);
    el("path", { d: path(pts), fill: "none", stroke: "var(--ink)", "stroke-width": 1.6 }, svg);
    pts.forEach(([px, py]) => isFinite(py) && el("circle", { cx: px, cy: py, r: 2.4, fill: "var(--ink)" }, svg));
  }
}
