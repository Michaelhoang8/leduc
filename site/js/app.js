import { SurveyMap } from "./map.js";
import { arps, economics, BBL_PER_M3, MCF_PER_E3M3 } from "./decline.js";
import { el, text, linear, logScale, decades, path, pencilRing, fmt } from "./svg.js";
import { renderTypeCurves } from "./typecurves.js";
import { renderModel } from "./model.js";
import { renderOps } from "./ops.js";
import { renderLogs } from "./logs.js";

const $ = (s) => document.querySelector(s);
const S = { wells: [], byUwi: new Map(), chunks: new Map(), summary: null, typecurves: null, plays: new Set(), current: null, map: null };
const UNIT = { oil: "m³/d", gas: "e³m³/d" };
const EVENT_LABEL = { "shut-in": "shut in", downtime: "downtime", uplift: "uplift: workover?", "gor-rise": "GOR climbing", "water-rise": "water cut rising" };
const econ = { oilPrice: 85, gasPrice: 2.2, royalty: 10, opexBoe: 14, opexFixed: 2500, capex: null, discount: 10, limit: 0.5 };

async function getJSON(p) { const r = await fetch(p); if (!r.ok) throw new Error(p + " " + r.status); return r.json(); }

async function boot() {
  const [idx, summary, tc] = await Promise.all([getJSON("data/wells.json"), getJSON("data/summary.json"), getJSON("data/typecurves.json")]);
  S.summary = summary; S.typecurves = tc;
  const cols = idx.columns;
  S.wells = idx.rows.map((r) => Object.fromEntries(cols.map((c, i) => [c, r[i]])));
  S.wells.forEach((w, i) => { w.i = i; S.byUwi.set(w.uwi, w); w.search = `${w.name} ${w.location} ${w.operator} ${w.uwi} ${w.play}`.toLowerCase(); });
  $("#h-date").textContent = monthName(summary.window[1]);
  $("#foot").innerHTML = `${fmt.n(summary.wells)} wells that started producing between ${monthName(summary.window[0])} and ${monthName(summary.window[1])}, out of ${fmt.n(summary.all_producing_wells)} Alberta wells reporting production. ${summary.source} Locations are approximate (legal subdivision centres). Not investment advice. <a href="https://github.com/Michaelhoang8/leduc">Source on GitHub</a>.`;

  S.map = new SurveyMap($("#map"), { onPick: (w) => go(`well/${w.uwi}`), onHover: (w) => ($("#map-count").textContent = w ? `${w.name}` : countLabel()) });
  S.map.setWells(S.wells);
  buildPlays();
  $("#q").addEventListener("input", search);
  document.querySelectorAll("nav.tabs button").forEach((b) => b.addEventListener("click", () => go(b.dataset.view === "well" && S.current ? `well/${S.current.uwi}` : b.dataset.view)));
  window.addEventListener("hashchange", route);
  route();
}

function countLabel() { const n = S.plays.size ? S.wells.filter((w) => S.plays.has(w.play)).length : S.wells.length; return `${fmt.n(n)} wells shown`; }
function monthName(ym) { const [y, m] = ym.split("-"); return new Date(+y, +m - 1, 1).toLocaleString("en-CA", { month: "short", year: "numeric" }); }
function go(h) { location.hash = h; }

function route() {
  const [view, arg] = location.hash.slice(1).split("/");
  const v = ["well", "typecurves", "model", "ops", "logs"].includes(view) ? view : "well";
  document.querySelectorAll("nav.tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === v)));
  document.querySelectorAll(".view").forEach((s) => s.classList.toggle("on", s.id === "v-" + v));
  if (v === "well") openWell(arg && S.byUwi.has(arg) ? S.byUwi.get(arg) : S.current || defaultWell());
  if (v === "typecurves") renderTypeCurves($("#v-typecurves"), S, arg, setHeader);
  if (v === "model") renderModel($("#v-model"), S, setHeader);
  if (v === "ops") openOps();
  if (v === "logs") renderLogs($("#v-logs"), setHeader);
}

async function openOps() {
  if (!S.mlops) {
    $("#v-ops").innerHTML = `<p class="muted">Loading the model's logbook…</p>`;
    S.mlops = await getJSON("data/mlops.json");
  }
  renderOps($("#v-ops"), S, setHeader);
}

function setHeader(subject, sub, play, sheet) {
  $("#h-subject").textContent = subject; $("#h-sub2").textContent = sub || ""; $("#h-play").textContent = play || "—"; $("#h-sheet").textContent = sheet || "—";
}

function defaultWell() {
  // a long-lived, well-behaved Montney oil well makes a good first sheet
  const c = S.wells.filter((w) => w.play === "Montney" && w.fluid === "oil" && w.months >= 40 && w.r2 > 0.9 && w.events.length);
  c.sort((a, b) => b.cum - a.cum);
  return c[0] || S.wells[0];
}

// ---------------------------------------------------------------- filters & search
function buildPlays() {
  const counts = {};
  S.wells.forEach((w) => (counts[w.play] = (counts[w.play] || 0) + 1));
  const tail = ["Other", "Commingled", "Unassigned"];  // catch-alls go last
  const names = Object.keys(counts).sort((a, b) => tail.indexOf(a) - tail.indexOf(b) || counts[b] - counts[a]);
  const box = $("#plays");
  box.innerHTML = "";
  for (const p of names) {
    const btn = document.createElement("button");
    btn.setAttribute("aria-pressed", "false");
    btn.innerHTML = `${p}<span>${fmt.n(counts[p])}</span>`;
    btn.addEventListener("click", () => {
      S.plays.has(p) ? S.plays.delete(p) : S.plays.add(p);
      btn.setAttribute("aria-pressed", String(S.plays.has(p)));
      S.map.setVisible(S.plays.size ? new Set(S.wells.filter((w) => S.plays.has(w.play)).map((w) => w.uwi)) : null);
      $("#map-count").textContent = countLabel();
      search();
    });
    box.appendChild(btn);
  }
  $("#map-count").textContent = countLabel();
}

function search() {
  const q = $("#q").value.trim().toLowerCase();
  const hits = $("#hits");
  hits.innerHTML = "";
  if (!q && !S.plays.size) return;
  const pool = S.wells.filter((w) => (!S.plays.size || S.plays.has(w.play)) && (!q || w.search.includes(q)));
  pool.sort((a, b) => (b.eur || b.cum) - (a.eur || a.cum));
  for (const w of pool.slice(0, 40)) {
    const b = document.createElement("button");
    b.innerHTML = `<span>${w.name}<br><small>${w.location}, ${w.play}</small></span><small>${fmt.n(w.cum)} ${w.fluid === "oil" ? "m³" : "e³m³"}</small>`;
    b.addEventListener("click", () => go(`well/${w.uwi}`));
    hits.appendChild(b);
  }
  if (!pool.length) hits.innerHTML = `<p class="muted" style="padding:6px 2px">No wells match “${q}”. Try a licensee name or a township like 065-10W6.</p>`;
}

// ---------------------------------------------------------------- well sheet
async function loadWell(w) {
  if (!S.chunks.has(w.chunk)) S.chunks.set(w.chunk, await getJSON(`data/wells/${w.chunk}.json`));
  const d = S.chunks.get(w.chunk)[w.uwi];
  const [fy, fm] = d.months[0].split("-").map(Number);
  d.mop = d.months.map((m) => { const [y, mo] = m.split("-").map(Number); return (y - fy) * 12 + (mo - fm) + 1; });
  d.fluid = w.fluid;
  return d;
}

async function openWell(w) {
  S.current = w;
  S.map.select(w);
  setHeader(w.name, w.location, w.play, `${fmt.n(w.i + 1)} of ${fmt.n(S.wells.length)}`);
  const d = await loadWell(w);
  if (S.current !== w) return;
  const sheet = $("#sheet");
  const main = w.fluid === "oil" ? d.oil : d.gas;
  const unitVol = w.fluid === "oil" ? "m³" : "e³m³";
  const fit = d.fit;
  const eurBoe = fit ? (w.fluid === "oil" ? fit.eur * BBL_PER_M3 : (fit.eur * MCF_PER_E3M3) / 6) : null;
  econ.capex = econ.capex ?? null;
  sheet.innerHTML = `
    <h2 class="sheet-title">${w.name}</h2>
    <div class="facts">
      <div><small>Location</small><strong>${w.location}</strong></div>
      <div><small>Operator</small><strong>${w.operator || d.licensee}</strong></div>
      <div><small>Field / pool</small><strong>${d.field || "—"}, ${d.pool || "no pool assigned"}</strong></div>
      <div><small>Well</small><strong>${w.horizontal ? `Horizontal, ~${fmt.n(w.lateral)} m lateral` : "Vertical / directional"}</strong></div>
      <div><small>True vertical depth</small><strong>${w.tvd ? fmt.n(w.tvd) + " m" : "—"}</strong></div>
      <div><small>First production</small><strong>${monthName(w.first)}</strong></div>
      <div><small>Produced to date</small><strong>${fmt.n(w.cum)} ${unitVol} ${w.fluid}</strong></div>
      <div><small>Estimated ultimate recovery</small><strong>${fit ? `${fmt.n(fit.eur)} ${unitVol} (${fmt.n(eurBoe / 1000, 0)} k boe)` : "no forecast yet"}</strong></div>
    </div>
    <div class="chart-controls">
      <label><input type="checkbox" id="c-other" checked> ${w.fluid === "oil" ? "gas" : "oil & condensate"}</label>
      <label><input type="checkbox" id="c-water" checked> water</label>
      <label><input type="checkbox" id="c-fcst" checked> forecast</label>
      <span class="muted">Rates per producing day. Hollow dots are months with heavy downtime, left out of the fit.</span>
    </div>
    <div class="chart" id="chart"><div class="tip" id="tip"></div></div>
    <div class="below">
      <div class="events" id="events"></div>
      <div class="calc" id="calc"></div>
    </div>`;
  const draw = () => drawWellChart($("#chart"), w, d);
  draw();
  ["#c-other", "#c-water", "#c-fcst"].forEach((s) => $(s).addEventListener("change", draw));
  renderEvents(w, d);
  renderCalc(w, d);
}

function rates(d, arr) {
  return arr.map((v, i) => {
    const up = d.uptime[i];
    const [y, m] = d.months[i].split("-").map(Number);
    const days = new Date(y, m, 0).getDate();
    return up > 0 ? v / (days * up) : 0;
  });
}

function drawWellChart(box, w, d) {
  box.querySelector("svg")?.remove();
  const W = 940, H = 440, M = { l: 62, r: 20, t: 22, b: 38 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Production history and decline forecast for ${w.name}` });
  box.prepend(svg);
  const fit = d.fit;
  const showF = $("#c-fcst").checked && fit;
  const main = rates(d, w.fluid === "oil" ? d.oil : d.gas);
  const other = rates(d, w.fluid === "oil" ? d.gas : d.oil);
  const water = rates(d, d.water);
  const n = d.months.length;
  const lastMop = d.mop[n - 1];
  const horizon = showF ? 48 : 0;
  const model = fit ? arps(fit) : null;
  const fitRate = (mop) => (model && mop >= fit.start_mop ? model.rate((mop - fit.start_mop) / 12) : NaN);
  const vals = main.concat($("#c-other").checked ? other : [], $("#c-water").checked ? water : []).filter((v) => v > 0);
  if (showF) vals.push(fitRate(lastMop + horizon));
  const [y0, y1] = decades(vals);
  const x = linear(0.5, lastMop + horizon + 0.5, M.l, W - M.r);
  const y = logScale(y0, y1, H - M.b, M.t);
  // grid: one line per month, heavier at each year; decade and half-decade lines on the rate axis
  const g = el("g", {}, svg);
  const [fy, fm] = d.months[0].split("-").map(Number);
  for (let mop = 1; mop <= lastMop + horizon; mop++) {
    const calMonth = (fm - 1 + mop - 1) % 12;
    el("line", { x1: x(mop), x2: x(mop), y1: M.t, y2: H - M.b, stroke: calMonth === 0 ? "var(--grid-major)" : "var(--grid)", "stroke-width": calMonth === 0 ? 1.2 : 0.6 }, g);
    if (calMonth === 0) text(g, x(mop) + 3, H - M.b + 16, String(fy + Math.floor((fm - 1 + mop - 1) / 12)), { "font-size": 13, fill: "var(--ink-soft)" });
  }
  for (let dec = y0; dec <= y1 * 1.0001; dec *= 10) {
    for (const k of [1, 2, 5]) {
      const v = dec * k;
      if (v > y1 * 1.0001) break;
      el("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), stroke: k === 1 ? "var(--grid-major)" : "var(--grid)", "stroke-width": k === 1 ? 1.2 : 0.6 }, g);
      if (k === 1 || (y1 / y0 <= 100)) text(g, M.l - 6, y(v) + 4, v >= 1 ? fmt.n(v) : String(+v.toPrecision(2)), { "text-anchor": "end", "font-size": 13, fill: "var(--ink-soft)" });
    }
  }
  el("line", { x1: M.l, x2: M.l, y1: M.t, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, g);
  el("line", { x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b, stroke: "var(--ink)", "stroke-width": 2 }, g);
  text(g, 14, M.t + 4, UNIT[w.fluid], { "font-size": 13, fill: "var(--ink-soft)", transform: `rotate(-90 14 ${M.t + 4})`, "text-anchor": "end" });
  if (showF) {
    const xn = x(lastMop + 0.5);
    el("line", { x1: xn, x2: xn, y1: M.t, y2: H - M.b, stroke: "var(--ink)", "stroke-dasharray": "2 4" }, g);
    text(g, xn + 5, M.t + 12, "forecast →", { "font-size": 13, fill: "var(--ink-soft)" });
  }
  // secondary fluids
  const dots = (arr, col, r, shape) => {
    arr.forEach((v, i) => {
      if (v <= 0) return;
      const cx = x(d.mop[i]), cy = y(v);
      if (shape === "sq") el("rect", { x: cx - r, y: cy - r, width: r * 2, height: r * 2, fill: col, opacity: 0.8 }, svg);
      else el("circle", { cx, cy, r, fill: col, opacity: 0.85 }, svg);
    });
  };
  if ($("#c-water").checked) dots(water, "var(--water)", 2.3);
  if ($("#c-other").checked) dots(other, "var(--gas)", 2.2, "sq");
  // the fit, drawn in red pencil
  if (model) {
    const pts = [];
    const end = showF ? lastMop + horizon : lastMop;
    for (let mop = fit.start_mop; mop <= end; mop += 0.25) pts.push([x(mop), y(fitRate(mop))]);
    const histPts = pts.filter(([px]) => px <= x(lastMop + 0.5));
    const fcPts = pts.filter(([px]) => px >= x(lastMop + 0.5) - 1);
    const p1 = el("path", { d: path(histPts), fill: "none", stroke: "var(--pencil)", "stroke-width": 2.4, "stroke-linecap": "round", class: "draw" }, svg);
    if (showF) el("path", { d: path(fcPts), fill: "none", stroke: "var(--pencil)", "stroke-width": 2.4, "stroke-dasharray": "7 6", class: "draw", opacity: 0.9 }, svg);
    animateDraw(svg);
    // annotation, written beside the curve
    const ax = x(fit.start_mop) + 26, ay = y(fitRate(fit.start_mop));
    const tx = Math.min(ax + 120, W - 300), ty = Math.max(M.t + 26, ay - 40);
    const note = el("g", { class: "note", opacity: 0 }, svg);
    el("path", { d: `M${ax},${ay - 6} Q${ax + 6},${ty + 12} ${tx - 6},${ty + 4}`, fill: "none", stroke: "var(--pencil)", "stroke-width": 1.4 }, note);
    const t1 = `qi ${fmt.n(fit.qi, fit.qi < 10 ? 1 : 0)} ${UNIT[w.fluid]}   b ${fit.b.toFixed(2)}`;
    const t2 = `Di ${Math.round(fit.di_effective * 100)}%/yr  → ${Math.round((1 - Math.exp(-fit.dmin)) * 100)}% terminal`;
    text(note, tx, ty, t1, { "font-family": "Pencil", "font-size": 23, fill: "var(--pencil)" });
    text(note, tx, ty + 22, t2, { "font-family": "Pencil", "font-size": 23, fill: "var(--pencil)" });
    setTimeout(() => note.setAttribute("opacity", 1), matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 1100);
  }
  // main fluid on top: filled when used in the fit, hollow when downtime kept it out
  main.forEach((v, i) => {
    if (v <= 0) return;
    const usedInFit = d.uptime[i] >= 0.6;
    el("circle", { cx: x(d.mop[i]), cy: y(v), r: 3.6, fill: usedInFit ? "var(--ink)" : "var(--paper)", stroke: "var(--ink)", "stroke-width": 1.4 }, svg);
  });
  // events circled by hand
  const seen = new Set();
  d.events.filter((e) => e.kind !== "gor-rise" && e.kind !== "water-rise").slice(0, 7).forEach((e, k) => {
    const v = main[e.i] > 0 ? main[e.i] : y0 * 1.3;
    const cx = x(d.mop[e.i]), cy = y(v);
    el("path", { d: pencilRing(cx, cy, 11, k + 3), fill: "none", stroke: "var(--pencil)", "stroke-width": 1.5 }, svg);
    if (!seen.has(e.kind)) {
      seen.add(e.kind);
      text(svg, cx + 13, cy + (k % 2 ? 26 : -14), EVENT_LABEL[e.kind], { "font-family": "Pencil", "font-size": 20, fill: "var(--pencil)" });
    }
  });
  // hover read-out
  const tip = box.querySelector(".tip");
  const hit = el("rect", { x: M.l, y: M.t, width: W - M.l - M.r, height: H - M.t - M.b, fill: "transparent" }, svg);
  hit.addEventListener("mousemove", (ev) => {
    const r = svg.getBoundingClientRect();
    const mx = ((ev.clientX - r.left) / r.width) * W;
    const mop = Math.round(x.invert(mx));
    const i = d.mop.indexOf(mop);
    if (i < 0) { tip.style.display = "none"; return; }
    tip.style.display = "block";
    tip.innerHTML = `<b>${monthName(d.months[i])}</b>: oil ${fmt.n(d.oil[i], 1)} m³, gas ${fmt.n(d.gas[i], 1)} e³m³, water ${fmt.n(d.water[i], 1)} m³, on ${Math.round(d.uptime[i] * 100)}% of the month`;
    tip.style.left = Math.min(ev.clientX - box.getBoundingClientRect().left + 12, box.clientWidth - tip.offsetWidth - 4) + "px";
    tip.style.top = ev.clientY - box.getBoundingClientRect().top - 34 + "px";
  });
  hit.addEventListener("mouseleave", () => (tip.style.display = "none"));
}

function animateDraw(svg) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  svg.querySelectorAll("path.draw").forEach((p, k) => {
    const len = p.getTotalLength();
    const dash = p.getAttribute("stroke-dasharray");
    p.style.strokeDasharray = `${len}`;
    p.style.strokeDashoffset = `${len}`;
    p.animate([{ strokeDashoffset: len }, { strokeDashoffset: 0 }], { duration: 900, delay: k * 850, easing: "ease-in-out", fill: "forwards" })
      .finished.then(() => { p.style.strokeDasharray = dash || ""; p.style.strokeDashoffset = ""; });
  });
}

function renderEvents(w, d) {
  const box = $("#events");
  const items = d.events.slice(0, 12).map((e) => `<li><mark>${EVENT_LABEL[e.kind]}</mark> ${monthName(e.month)}: ${e.note}</li>`).join("");
  const fit = d.fit;
  const quality = !fit ? `No decline curve yet: this well is ${d.fit_note || "short on clean history"}, so there's nothing honest to extrapolate.` :
    fit.r2 > 0.9 ? `The curve explains ${Math.round(fit.r2 * 100)}% of the variation in (log) rate over ${fit.n} months, a tidy decline.` :
    fit.r2 > 0.6 ? `The curve explains ${Math.round(fit.r2 * 100)}% of the variation over ${fit.n} months, so read the forecast with some care.` :
    `The curve only explains ${Math.round(fit.r2 * 100)}% of the variation: this well isn't behaving like a simple decline, so the forecast is rough.`;
  let mlNote = "";
  if (d.ml) {
    const m = d.ml;
    mlNote = `<h3 style="margin-top:16px">Forecast check (held-out well)</h3>
      <p>This well was kept out of the model's training. From its first six months, the model predicted <b>${fmt.n(m.ml)} boe</b> for months 7 to 18
      (range ${fmt.n(m.ml_low)}–${fmt.n(m.ml_high)}); a decline curve on the same six months said <b>${fmt.n(m.arps)} boe</b>. It actually made <b>${fmt.n(m.actual)} boe</b>.</p>`;
  }
  box.innerHTML = `<h3>What the history shows</h3><p>${quality}</p>${items ? `<ol>${items}</ol>` : `<p class="muted">No shut-ins, downtime, uplifts or fluid-ratio shifts flagged.</p>`}${mlNote}`;
}

function renderCalc(w, d) {
  const box = $("#calc");
  const capexDefault = w.horizontal ? (w.play === "Duvernay" ? 9e6 : w.play === "Montney" ? 6e6 : 3.5e6) : 1.2e6;
  const a = { ...econ, capex: econ.capex ?? capexDefault };
  const input = (k, v, step) => `<input type="number" data-k="${k}" value="${v}" step="${step}" aria-label="${k}">`;
  const run = () => {
    const r = economics(d, d.fit, a);
    box.querySelector("#calc-out").innerHTML = `
      <div class="line"><span>Life: ${fmt.n(r.histMonths)} months produced + ${fmt.n(r.fcstMonths)} forecast</span><span>${fmt.n(r.boe / 1000, 0)} k boe</span></div>
      <div class="line"><span>Revenue</span><span>${fmt.mm(r.revenue)}</span></div>
      <div class="line"><span>− royalty</span><span>${fmt.mm(-r.royalty)}</span></div>
      <div class="line"><span>− operating cost</span><span>${fmt.mm(-r.opex)}</span></div>
      <div class="line"><span>− drill, complete &amp; tie in</span><span>${fmt.mm(-a.capex)}</span></div>
      <div class="line total"><span>Net present value at ${a.discount}%</span><span>${fmt.mm(r.npv)}</span></div>
      <p class="note">${r.payout ? `pays out in month ${r.payout} (${(r.payout / 12).toFixed(1)} yrs)` : "doesn't pay out at these numbers"}</p>`;
  };
  box.innerHTML = `<h3>Back-of-the-pad economics</h3>
    <div class="line"><span>Oil price, C$/bbl</span>${input("oilPrice", a.oilPrice, 1)}</div>
    <div class="line"><span>Gas price, C$/mcf</span>${input("gasPrice", a.gasPrice, 0.1)}</div>
    <div class="line"><span>Royalty, %</span>${input("royalty", a.royalty, 1)}</div>
    <div class="line"><span>Operating cost, C$/boe</span>${input("opexBoe", a.opexBoe, 1)}</div>
    <div class="line"><span>Fixed cost, C$/month</span>${input("opexFixed", a.opexFixed, 100)}</div>
    <div class="line"><span>Well cost, C$</span>${input("capex", a.capex, 100000)}</div>
    <div class="line"><span>Discount rate, %</span>${input("discount", a.discount, 1)}</div>
    <div id="calc-out"></div>
    <p class="muted" style="font-size:13px">Flat royalty and costs, actual volumes to date, then the decline forecast to ${a.limit} ${UNIT[w.fluid]}. A screening number, not a reserves report.</p>`;
  box.querySelectorAll("input").forEach((i) => i.addEventListener("input", () => {
    const v = parseFloat(i.value);
    if (isFinite(v)) { a[i.dataset.k] = v; if (i.dataset.k !== "capex") econ[i.dataset.k] = v; run(); }
  }));
  run();
}

boot().catch((e) => { $("#sheet").innerHTML = `<p>Couldn't load the well data: ${e.message}. If you opened index.html straight from disk, serve the folder instead (python -m http.server).</p>`; });
