// Well-log viewer and quick-look petrophysics. Everything runs in the browser: a LAS file
// you open here is read locally and never uploaded.
import { el, text, linear, logScale, fmt } from "./svg.js";

export function parseLas(src) {
  const lines = src.split(/\r?\n/);
  const curves = [];
  const well = {};
  let section = "";
  const data = [];
  let nul = -999.25;
  for (const raw of lines) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    if (line.startsWith("~")) { section = line[1].toUpperCase(); continue; }
    if (section === "A") {
      const vals = line.split(/\s+/).map(Number);
      data.push(...vals);
      continue;
    }
    const m = line.match(/^([^.\s]+)\s*\.([^\s]*)\s+(.*?):\s*(.*)$/) || line.match(/^([^.\s]+)\s*\.([^\s]*)\s*(.*?)$/);
    if (!m) continue;
    const [, mnem, unit, value, desc] = m;
    if (section === "W") { well[mnem.toUpperCase()] = (value || "").trim(); if (mnem.toUpperCase() === "NULL") nul = parseFloat(value); }
    if (section === "C") curves.push({ mnem: mnem.toUpperCase(), unit, desc: (desc || "").trim() });
  }
  const n = curves.length;
  const out = Object.fromEntries(curves.map((c) => [c.mnem, []]));
  for (let i = 0; i + n <= data.length; i += n) curves.forEach((c, j) => out[c.mnem].push(data[i + j] === nul ? NaN : data[i + j]));
  return { well, curves, data: out };
}

// Find a curve by the usual mnemonics.
const pick = (las, names) => names.map((n) => las.data[n]).find((a) => a && a.some(isFinite));

// Gamma ray -> shale volume (linear index), density/neutron -> porosity, Archie -> water saturation.
export function petro(las, p) {
  const depth = las.data[las.curves[0].mnem];
  const gr = pick(las, ["GR", "GRC", "SGR"]);
  const rt = pick(las, ["ILD", "RT", "RESD", "LLD", "ILM", "RILD"]);
  const dphi = pick(las, ["DPHI", "DPHZ", "PHID", "DPHS"]);
  const nphi = pick(las, ["NPHI", "PHIN", "NPOR", "NPHS"]);
  const rows = depth.map((d, i) => {
    const vsh = gr ? Math.min(Math.max((gr[i] - p.grClean) / (p.grShale - p.grClean), 0), 1) : NaN;
    let phi = NaN;
    if (dphi && nphi && isFinite(dphi[i]) && isFinite(nphi[i])) phi = Math.sqrt((dphi[i] ** 2 + nphi[i] ** 2) / 2);
    else if (dphi && isFinite(dphi[i])) phi = dphi[i];
    else if (nphi && isFinite(nphi[i])) phi = nphi[i];
    const phie = isFinite(phi) && isFinite(vsh) ? Math.max(phi * (1 - vsh), 0) : phi;
    const sw = rt && isFinite(rt[i]) && phie > 0.01 ? Math.min(Math.pow((p.a * p.rw) / (Math.pow(phie, p.m) * rt[i]), 1 / p.n), 1) : NaN;
    const pay = vsh <= p.vshCut && phie >= p.phiCut && sw <= p.swCut;
    return { depth: d, gr: gr?.[i], rt: rt?.[i], dphi: dphi?.[i], nphi: nphi?.[i], vsh, phie, sw, pay };
  });
  const step = Math.abs(depth[1] - depth[0]) || 0.25;
  const payRows = rows.filter((r) => r.pay);
  const net = payRows.length * step;
  const avg = (k) => payRows.reduce((s, r) => s + r[k], 0) / (payRows.length || 1);
  return { rows, step, net, phi: avg("phie"), sw: avg("sw"), hcpv: payRows.reduce((s, r) => s + r.phie * (1 - r.sw) * step, 0), has: { gr: !!gr, rt: !!rt, phi: !!(dphi || nphi) } };
}

// A made-up but plausible sand-shale sequence, so the viewer has something to show.
export function syntheticLas() {
  let s = 7;
  const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647 - 0.5);
  const rows = [];
  for (let d = 300; d <= 480; d += 0.25) {
    const sand = (d > 352 && d < 371) || (d > 402 && d < 431) || (d > 446 && d < 452);
    const oil = sand && d < 420;
    const gr = sand ? 32 + rnd() * 14 : 104 + rnd() * 22;
    const phi = sand ? 0.29 + rnd() * 0.05 : 0.12 + rnd() * 0.04;
    const rt = oil ? 60 + rnd() * 40 : sand ? 2.5 + rnd() : 6 + rnd() * 2;
    rows.push([d, rt, phi + 0.01, phi + (sand ? -0.01 : 0.12), gr]);
  }
  return `~VERSION INFORMATION\n VERS. 2.0: CWLS LOG ASCII STANDARD\n WRAP. NO:\n~WELL INFORMATION\n WELL. SYNTHETIC EXAMPLE (NOT A REAL WELL): WELL\n NULL. -999.25: NULL\n~CURVE INFORMATION\n DEPT.M : DEPTH\n ILD .OHMM : DEEP RESISTIVITY\n DPHI.V/V : DENSITY POROSITY\n NPHI.V/V : NEUTRON POROSITY\n GR  .API : GAMMA RAY\n~A\n` +
    rows.map((r) => r.map((v) => v.toFixed(3)).join(" ")).join("\n");
}

const PARAMS = { grClean: 30, grShale: 120, rw: 0.08, a: 1, m: 2, n: 2, vshCut: 0.4, phiCut: 0.15, swCut: 0.5 };

export function renderLogs(root, setHeader) {
  setHeader("Well logs", "read in your browser", "—", "—");
  if (root.dataset.ready) return;
  root.dataset.ready = "1";
  root.innerHTML = `
    <div class="desk" style="grid-template-columns: 300px 1fr">
      <div>
        <h2 class="sheet-title">Well logs</h2>
        <p class="prose">Open a LAS 2.0 file to see its gamma ray, resistivity and porosity tracks with a quick-look interpretation: shale volume, effective porosity, water saturation (Archie) and net pay.
        The file is read in your browser and never uploaded.</p>
        <label class="drop" id="drop" tabindex="0">Drop a .las file here, or click to choose one<input type="file" accept=".las,.LAS,.txt" hidden></label>
        <button id="synthetic" style="border:1px solid var(--ink);background:transparent;padding:4px 10px;cursor:pointer">Show a synthetic example</button>
        <p class="muted" style="font-size:13px">Alberta's public oil sands logs (AGS Special Report 6) can't be republished, so none are bundled. <code>scripts/fetch_ags_logs.py</code> downloads them to your own machine.</p>
        <div class="calc" id="params"></div>
      </div>
      <div><div id="logsummary"></div><div class="logwrap"><div class="chart" id="logchart" style="min-height:200px"></div></div></div>
    </div>`;
  let las = null;
  const params = { ...PARAMS };
  const box = root.querySelector("#params");
  const labels = { grClean: "Clean sand GR, API", grShale: "Shale GR, API", rw: "Formation water Rw, ohm·m", vshCut: "Shale cut-off, V/V", phiCut: "Porosity cut-off, V/V", swCut: "Water saturation cut-off, V/V" };
  box.innerHTML = `<h3 style="margin-top:14px">Interpretation inputs</h3>` + Object.entries(labels).map(([k, l]) => `<div class="line"><span>${l}</span><input type="number" step="any" data-k="${k}" value="${params[k]}"></div>`).join("");
  const redraw = () => las && draw(root, las, params);
  box.querySelectorAll("input").forEach((i) => i.addEventListener("input", () => { const v = parseFloat(i.value); if (isFinite(v)) { params[i.dataset.k] = v; redraw(); } }));
  const drop = root.querySelector("#drop");
  const file = drop.querySelector("input");
  const load = async (f) => { las = parseLas(await f.text()); redraw(); };
  file.addEventListener("change", () => file.files[0] && load(file.files[0]));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && load(e.dataTransfer.files[0]); });
  root.querySelector("#synthetic").addEventListener("click", () => { las = parseLas(syntheticLas()); redraw(); });
}

function draw(root, las, params) {
  const r = petro(las, params);
  const rows = r.rows.filter((x) => isFinite(x.depth));
  const d0 = rows[0].depth, d1 = rows[rows.length - 1].depth;
  root.querySelector("#logsummary").innerHTML = `<h3 style="margin:0">${las.well.WELL || "Unnamed well"} ${las.well.UWI || las.well.LOC ? `<span class="muted">${las.well.UWI || las.well.LOC}</span>` : ""}</h3>
    <p style="margin:4px 0 10px">Net pay <b>${fmt.n(r.net, 1)} m</b> at ${fmt.pct(r.phi)} average porosity and ${fmt.pct(r.sw)} water saturation:
    <b>${fmt.n(r.hcpv, 2)} m</b> of hydrocarbon-filled pore thickness.</p>`;
  const box = root.querySelector("#logchart");
  box.innerHTML = "";
  const tracks = [["Depth", 60], ["Gamma ray", 240], ["Resistivity", 260], ["Porosity", 260], ["Interpretation", 250]];
  const W = tracks.reduce((s, t) => s + t[1], 0); const H = Math.min(Math.max((d1 - d0) * 6, 500), 1400), top = 46;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H + top}`, width: W, height: H + top, style: `width:${W}px;height:auto;max-width:none` });
  box.appendChild(svg);
  const y = linear(d0, d1, top, H + top - 6);
  let x0 = 0;
  const lanes = tracks.map(([name, w]) => { const l = { name, x: x0, w }; x0 += w; return l; });
  for (const l of lanes) {
    el("rect", { x: l.x, y: 0, width: l.w, height: H + top, fill: "none", stroke: "var(--ink)", "stroke-width": 1.5 }, svg);
    text(svg, l.x + l.w / 2, 16, l.name, { "text-anchor": "middle", "font-size": 14, "font-weight": 600, fill: "var(--ink)" });
    el("line", { x1: l.x, x2: l.x + l.w, y1: top - 4, y2: top - 4, stroke: "var(--ink)" }, svg);
    for (let d = Math.ceil(d0 / 5) * 5; d <= d1; d += 5) el("line", { x1: l.x, x2: l.x + l.w, y1: y(d), y2: y(d), stroke: d % 25 === 0 ? "var(--grid-major)" : "var(--grid)", "stroke-width": d % 25 === 0 ? 1 : 0.5 }, svg);
  }
  for (let d = Math.ceil(d0 / 25) * 25; d <= d1; d += 25) text(svg, 54, y(d) + 4, String(d), { "text-anchor": "end", "font-size": 13, fill: "var(--ink-soft)" });
  const curve = (lane, key, scale, col, w = 1.4, dash) => {
    let dstr = "", pen = false;
    for (const row of rows) {
      const v = row[key];
      if (!isFinite(v)) { pen = false; continue; }
      const px = Math.min(Math.max(scale(v), lane.x + 1), lane.x + lane.w - 1);
      dstr += (pen ? "L" : "M") + px.toFixed(1) + "," + y(row.depth).toFixed(1);
      pen = true;
    }
    el("path", { d: dstr, fill: "none", stroke: col, "stroke-width": w, "stroke-dasharray": dash }, svg);
  };
  // gamma ray, sand shaded where it reads clean
  const [, gl, rl, pl, il] = lanes;
  const gx = linear(0, 150, gl.x, gl.x + gl.w);
  for (const row of rows) if (row.vsh < params.vshCut) el("rect", { x: gl.x, y: y(row.depth), width: gx(row.gr) - gl.x, height: Math.max(y(row.depth + r.step) - y(row.depth), 1), fill: "#e8c55a", opacity: 0.7 }, svg);
  curve(gl, "gr", gx, "var(--ink)");
  text(svg, gl.x + 4, top - 10, "0", { "font-size": 11, fill: "var(--graphite)" }); text(svg, gl.x + gl.w - 4, top - 10, "150 API", { "font-size": 11, fill: "var(--graphite)", "text-anchor": "end" });
  const rx = logScale(0.2, 2000, rl.x, rl.x + rl.w);
  for (const v of [2, 20, 200]) el("line", { x1: rx(v), x2: rx(v), y1: top - 4, y2: H + top, stroke: "var(--grid)" }, svg);
  curve(rl, "rt", rx, "var(--pencil)", 1.6);
  text(svg, rl.x + 4, top - 10, "0.2", { "font-size": 11, fill: "var(--graphite)" }); text(svg, rl.x + rl.w - 4, top - 10, "2000 ohm·m", { "font-size": 11, fill: "var(--graphite)", "text-anchor": "end" });
  const px = linear(0.45, -0.15, pl.x, pl.x + pl.w);
  curve(pl, "nphi", px, "var(--water)", 1.4, "4 3");
  curve(pl, "dphi", px, "var(--ink)", 1.4);
  text(svg, pl.x + 4, top - 10, "0.45", { "font-size": 11, fill: "var(--graphite)" }); text(svg, pl.x + pl.w - 4, top - 10, "density / neutron −0.15", { "font-size": 11, fill: "var(--graphite)", "text-anchor": "end" });
  // interpretation: shale volume from the left, pay flagged in the margin
  const ix = linear(0, 1, il.x, il.x + il.w - 24);
  for (const row of rows) {
    const h = Math.max(y(row.depth + r.step) - y(row.depth), 1);
    if (isFinite(row.vsh)) el("rect", { x: il.x, y: y(row.depth), width: ix(row.vsh) - il.x, height: h, fill: "var(--graphite)", opacity: 0.35 }, svg);
    if (isFinite(row.phie)) el("rect", { x: ix(1 - row.phie * 2), y: y(row.depth), width: ix(1) - ix(1 - row.phie * 2), height: h, fill: row.sw < params.swCut ? "#3d8b4f" : "var(--water)", opacity: 0.6 }, svg);
    if (row.pay) el("rect", { x: il.x + il.w - 20, y: y(row.depth), width: 16, height: h, fill: "var(--pencil)" }, svg);
  }
  text(svg, il.x + 4, top - 10, "shale | pore space", { "font-size": 11, fill: "var(--graphite)" });
  text(svg, il.x + il.w - 4, top - 10, "pay", { "font-size": 11, fill: "var(--pencil)", "text-anchor": "end" });
}
