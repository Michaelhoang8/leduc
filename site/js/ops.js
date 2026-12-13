// "Model in service": the forecast model's logbook, replayed month by month over real wells.
import { el, text, linear, fmt } from "./svg.js";

const INPUTS = { cum6: "Volume, months 1–6", rate6: "Rate in month 6", peak: "Peak rate", decline6: "Decline so far", wcut6: "Water cut",
  gor6: "Gas-oil ratio", uptime6: "Uptime", tvd: "Depth", lateral_m: "Lateral length", play: "Play mix" };
const GATES = { beats_decline_curve: "Beats the decline curve", coverage_in_band: "80% range catches 72–88%", no_worse_than_champion: "No worse than the model in service" };
const mon = (s) => { const [y, m] = s.split("-").map(Number); return new Date(y, m - 1, 1).toLocaleString("en-CA", { month: "short" }) + (m === 1 ? " " + y : ""); };
const pct = (v, d = 0) => (v === null || v === undefined ? "—" : (v * 100).toFixed(d) + "%");

export function renderOps(root, S, setHeader) {
  const D = S.mlops;
  const s = D.summary;
  const live = D.retrains.filter((r) => r.promoted).at(-1);
  setHeader("The model in service", "quarterly retrains, monthly checks", "all plays", `v${live.version} live`);
  root.innerHTML = `
    <div class="ops">
      <div class="ops-head">
        <div class="prose">
          <h2 class="sheet-title">Keeping the forecast honest after it ships</h2>
          <p>A model that was right last year can drift as drilling changes. This page replays running the forecast model since mid-2024 on the real wells, using only data that existed at each point.
          Every quarter a new version is trained and has to pass three checks before it replaces the one in service. Every month, the wells that just reached six months are forecast, and a year later those forecasts are graded against what the wells actually made.</p>
          <p>The first model's "80% range" caught only 71% of wells. Each version now learns one correction from wells it didn't train on (<i>conformal calibration</i>), which stretches or shrinks the range until it keeps its promise.</p>
        </div>
        <div class="ops-tally">
          <div><b>${pct(s.coverage)}</b><span>of ${fmt.n(s.graded_wells)} graded wells landed inside the 80% range</span></div>
          <div><b class="was">${pct(s.coverage_raw)}</b><span>would have, without calibration</span></div>
          <div><b>${s.median_abs_pct_error}%</b><span>typical error on months 7–18, month after month</span></div>
          <div><b>${s.promoted} of ${s.versions}</b><span>versions passed their checks and went live</span></div>
        </div>
      </div>

      <h3 class="ops-h">Did the range keep its promise?</h3>
      <p class="muted ops-cap">Each column is a month's batch of new wells, graded twelve months later. The band is the 72–88% the checks allow around the 80% target. Hover for the numbers.</p>
      <div class="chart" id="ops-cover"></div>

      <h3 class="ops-h">Have the new wells moved away from what the model was checked on?</h3>
      <p class="muted ops-cap">Population stability index of each input, this month's wells against the newest wells the version in service was checked on. Pale is stable (under 0.1), pencilled is worth a look, solid ink means the inputs have shifted (over 0.25).
      Each month’s wells come from a handful of drilling programs, so the mix swings a lot. The range held through it, which is why drift here prompts a look, not an automatic retrain.</p>
      <div class="chart" id="ops-drift"></div>

      <h3 class="ops-h">Retrain ledger</h3>
      <p class="muted ops-cap">Every version is registered in MLflow with its data window, a fingerprint of the exact training rows, its scores and the result of each check. Only versions that pass get the <code>champion</code> alias, which is what the forecast API serves.</p>
      <div class="ledger" id="ops-ledger"></div>
    </div>`;
  coverage(root.querySelector("#ops-cover"), D);
  driftGrid(root.querySelector("#ops-drift"), D);
  ledger(root.querySelector("#ops-ledger"), D);
}

function axisMonths(svg, months, x, y0, every = 3) {
  months.forEach((m, i) => {
    if (i % every && m.slice(5) !== "01") return;
    text(svg, x(i), y0 + 16, mon(m), { "text-anchor": "middle", "font-size": 12, fill: "var(--ink-soft)" });
  });
}

function handoffs(svg, D, x, months, y0, y1, labels = true) {
  let prev = null;
  months.forEach((m, i) => {
    const v = D.monitoring.find((r) => r.month === m).version;
    if (v !== prev) {
      el("line", { x1: x(i - 0.5), x2: x(i - 0.5), y1: y0, y2: y1, stroke: "var(--water)", "stroke-width": 1.2, "stroke-dasharray": "3 3" }, svg);
      if (labels) text(svg, x(i - 0.5) + 3, y0 + 11, `v${v}`, { "font-size": 11.5, fill: "var(--water)", "font-weight": 600 });
      prev = v;
    }
  });
}

function coverage(box, D) {
  const W = 1180, H = 330, M = { l: 54, r: 20, t: 46, b: 34 };
  const months = D.monitoring.map((r) => r.month);
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Share of each month's wells inside the forecast range, calibrated and uncalibrated" });
  box.appendChild(svg);
  const x = linear(-0.5, months.length - 0.5, M.l, W - M.r), y = linear(0.4, 1, H - M.b, M.t);
  for (let v = 0.4; v <= 1.0001; v += 0.1) {
    el("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), stroke: "var(--grid-major)", "stroke-width": 1 }, svg);
    text(svg, M.l - 8, y(v) + 4, pct(v), { "text-anchor": "end", "font-size": 12, fill: "var(--ink-soft)" });
  }
  const [glo, ghi] = D.gates.coverage;
  el("rect", { x: M.l, width: W - M.l - M.r, y: y(ghi), height: y(glo) - y(ghi), fill: "var(--hilite)", opacity: 0.8 }, svg);
  el("line", { x1: M.l, x2: W - M.r, y1: y(0.8), y2: y(0.8), stroke: "var(--ink)", "stroke-width": 1.5 }, svg);
  text(svg, W - M.r - 4, y(0.8) - 6, "promised: 80%", { "text-anchor": "end", "font-family": "Pencil", "font-size": 20, fill: "var(--ink)" });
  handoffs(svg, D, x, months, M.t, H - M.b);
  el("line", { x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, svg);
  axisMonths(svg, months, x, H - M.b);
  const tip = document.createElement("div");
  tip.className = "tip";
  box.appendChild(tip);
  D.monitoring.forEach((r, i) => {
    const g = el("g", { class: "ops-col" }, svg);
    el("rect", { x: x(i - 0.5), width: x(1) - x(0), y: M.t, height: H - M.b - M.t, fill: "transparent" }, g);
    if (!r.outcome) {
      el("text", { x: x(i), y: y(0.5), "text-anchor": "middle", "font-size": 11, fill: "var(--graphite)", transform: `rotate(-90 ${x(i)} ${y(0.5)})` }, g).textContent = "graded " + mon(r.graded_in);
    } else {
      const o = r.outcome;
      el("line", { x1: x(i), x2: x(i), y1: y(o.coverage_raw), y2: y(o.coverage), stroke: "var(--pencil)", "stroke-width": 1.4, opacity: 0.55 }, g);
      el("circle", { cx: x(i), cy: y(o.coverage_raw), r: 4.5, fill: "#fbfdf9", stroke: "var(--graphite)", "stroke-width": 1.6 }, g);
      el("circle", { cx: x(i), cy: y(o.coverage), r: 5.5, fill: "var(--pencil)" }, g);
    }
    g.addEventListener("mousemove", (e) => {
      const b = box.getBoundingClientRect();
      tip.style.display = "block";
      tip.style.left = Math.min(e.clientX - b.left + 14, b.width - 260) + "px";
      tip.style.top = e.clientY - b.top - 10 + "px";
      tip.innerHTML = r.outcome
        ? `<b>${mon(r.month)} ${r.month.slice(0, 4)}</b> · ${fmt.n(r.outcome.wells)} wells · v${r.version}<br>inside the range: <b>${pct(r.outcome.coverage, 1)}</b> (uncalibrated ${pct(r.outcome.coverage_raw, 1)})<br>typical error ${r.outcome.median_abs_pct_error}%`
        : `<b>${mon(r.month)} ${r.month.slice(0, 4)}</b> · ${fmt.n(r.wells)} wells forecast by v${r.version}<br>their months 7–18 finish in ${mon(r.graded_in)} ${r.graded_in.slice(0, 4)}`;
    });
    g.addEventListener("mouseleave", () => (tip.style.display = "none"));
  });
  // key
  const k = el("g", { transform: `translate(${M.l} 14)` }, svg);
  el("circle", { cx: 4, cy: 4, r: 5.5, fill: "var(--pencil)" }, k);
  text(k, 14, 8.5, "calibrated range (what ships)", { "font-size": 13, fill: "var(--ink)" });
  el("circle", { cx: 204, cy: 4, r: 4.5, fill: "#fbfdf9", stroke: "var(--graphite)", "stroke-width": 1.6 }, k);
  text(k, 214, 8.5, "same model, uncalibrated", { "font-size": 13, fill: "var(--ink)" });
}

function driftGrid(box, D) {
  const months = D.monitoring.map((r) => r.month);
  const rows = Object.keys(INPUTS).filter((k) => k in D.monitoring[0].psi);
  const W = 1180, rowH = 24, M = { l: 150, r: 20, t: 22, b: 30 };
  const H = M.t + rows.length * rowH + M.b;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Drift of each model input by month" });
  box.appendChild(svg);
  const x = linear(-0.5, months.length - 0.5, M.l, W - M.r);
  const cw = x(1) - x(0);
  const defs = el("defs", {}, svg);
  const pat = el("pattern", { id: "pencilled", width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
  el("line", { x1: 0, y1: 0, x2: 0, y2: 5, stroke: "var(--pencil)", "stroke-width": 1.6 }, pat);
  const tip = document.createElement("div");
  tip.className = "tip";
  box.appendChild(tip);
  rows.forEach((k, j) => {
    const y = M.t + j * rowH;
    text(svg, M.l - 10, y + rowH / 2 + 4, INPUTS[k], { "text-anchor": "end", "font-size": 13, fill: "var(--ink)" });
    D.monitoring.forEach((r, i) => {
      const v = r.psi[k];
      const fill = v < 0.1 ? "var(--grid)" : v < 0.25 ? "url(#pencilled)" : "var(--ink)";
      const c = el("rect", { x: x(i) - cw / 2 + 1, y: y + 1, width: cw - 2, height: rowH - 2, fill, stroke: v < 0.1 ? "var(--grid-major)" : "none" }, svg);
      c.addEventListener("mousemove", (e) => {
        const b = box.getBoundingClientRect();
        tip.style.display = "block";
        tip.style.left = Math.min(e.clientX - b.left + 14, b.width - 240) + "px";
        tip.style.top = e.clientY - b.top - 10 + "px";
        tip.innerHTML = `<b>${INPUTS[k]}</b>, ${mon(r.month)} ${r.month.slice(0, 4)}<br>PSI ${v.toFixed(2)} · ${v < 0.1 ? "stable" : v < 0.25 ? "worth a look" : "shifted"} · ${fmt.n(r.wells)} wells`;
      });
      c.addEventListener("mouseleave", () => (tip.style.display = "none"));
    });
  });
  handoffs(svg, D, x, months, M.t - 14, M.t + rows.length * rowH, true);
  axisMonths(svg, months, x, M.t + rows.length * rowH);
}

function ledger(box, D) {
  const row = (r) => {
    const c = r.challenger, h = r.champion;
    const marks = Object.entries(r.gates).map(([g, ok]) => `<span class="gate ${ok ? "ok" : "no"}" title="${GATES[g]}">${ok ? "✓" : "✗"} ${GATES[g]}</span>`).join("");
    return `<div class="lrow ${r.promoted ? "" : "held"}">
      <div class="lv"><b>v${r.version}</b><small>as of ${mon(r.as_of)} ${r.as_of.slice(0, 4)}</small></div>
      <div><small>trained on</small>${fmt.n(r.train.wells)} wells<small>${r.train.from} to ${r.train.to}</small></div>
      <div><small>tested on</small>${fmt.n(r.holdout.wells)} newer wells<small>${r.holdout.from} to ${r.holdout.to}</small></div>
      <div><small>typical error</small><b>${c.median_abs_pct_error.toFixed(1)}%</b><small>in service: ${h ? h.median_abs_pct_error.toFixed(1) + "%" : "—"} · decline curve: ${r.decline_curve.median_abs_pct_error.toFixed(1)}%</small></div>
      <div><small>80% range caught</small><b>${pct(c.coverage)}</b><small>uncalibrated ${pct(c.coverage_raw)}</small></div>
      <div class="gates">${marks}</div>
      <div class="stamp ${r.promoted ? "go" : "stop"}">${r.promoted ? "Promoted" : "Kept v" + r.champion_version}</div>
    </div>`;
  };
  box.innerHTML = D.retrains.slice().reverse().map(row).join("");
}
