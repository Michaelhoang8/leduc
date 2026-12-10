// Tiny SVG + scale helpers (no chart library: every mark is drawn on purpose).
export const NS = "http://www.w3.org/2000/svg";

export function el(name, attrs = {}, parent) {
  const e = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

export function text(parent, x, y, str, attrs = {}) {
  const t = el("text", { x, y, ...attrs }, parent);
  t.textContent = str;
  return t;
}

export const linear = (d0, d1, r0, r1) => {
  const f = (v) => r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);
  f.invert = (p) => d0 + ((p - r0) / (r1 - r0)) * (d1 - d0);
  return f;
};

export const logScale = (d0, d1, r0, r1) => {
  const l0 = Math.log10(d0), l1 = Math.log10(d1);
  const f = (v) => r0 + ((Math.log10(Math.max(v, d0 * 1e-3)) - l0) / (l1 - l0)) * (r1 - r0);
  f.invert = (p) => Math.pow(10, l0 + ((p - r0) / (r1 - r0)) * (l1 - l0));
  return f;
};

// Decade range that covers the values, for log axes.
export function decades(values, minSpan = 2) {
  const v = values.filter((x) => x > 0 && isFinite(x));
  if (!v.length) return [0.1, 100];
  let lo = Math.floor(Math.log10(Math.min(...v)));
  let hi = Math.ceil(Math.log10(Math.max(...v)));
  if (hi - lo < minSpan) lo = hi - minSpan;
  return [Math.pow(10, lo), Math.pow(10, hi)];
}

export function path(points) {
  let d = "";
  let pen = false;
  for (const [x, y] of points) {
    if (!isFinite(x) || !isFinite(y)) { pen = false; continue; }
    d += (pen ? "L" : "M") + x.toFixed(1) + "," + y.toFixed(1);
    pen = true;
  }
  return d;
}

// A slightly wobbly pencil circle so event marks look hand-drawn, not stamped.
export function pencilRing(cx, cy, r, seed = 1) {
  let d = "";
  const n = 28;
  let s = seed * 9301 + 49297;
  const rnd = () => ((s = (s * 9301 + 49297) % 233280) / 233280);
  for (let i = 0; i <= n + 3; i++) {
    const a = (i / n) * Math.PI * 2 - 0.3;
    const rr = r * (1 + (rnd() - 0.5) * 0.12) + i * 0.08;
    d += (i ? "L" : "M") + (cx + Math.cos(a) * rr).toFixed(1) + "," + (cy + Math.sin(a) * rr * 0.92).toFixed(1);
  }
  return d;
}

export const fmt = {
  n: (v, d = 0) => (v === null || v === undefined || !isFinite(v) ? "—" : Number(v).toLocaleString("en-CA", { minimumFractionDigits: d, maximumFractionDigits: d })),
  money: (v) => (!isFinite(v) ? "—" : (v < 0 ? "−" : "") + "$" + Math.abs(v).toLocaleString("en-CA", { maximumFractionDigits: 0 })),
  mm: (v) => (!isFinite(v) ? "—" : (v < 0 ? "−" : "") + "$" + (Math.abs(v) / 1e6).toFixed(2) + " M"),
  pct: (v, d = 0) => (v === null || !isFinite(v) ? "—" : (v * 100).toFixed(d) + "%"),
};
