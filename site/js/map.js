// Alberta drawn the way the land is surveyed: meridians, range lines and township rows,
// with every new well plotted at its legal subdivision.
const BOUNDS = { lat0: 48.85, lat1: 60.15, lon0: -120.3, lon1: -109.7 };
// The provincial outline: straight survey lines on three sides, the Continental Divide on the southwest.
const OUTLINE = [[49, -110.005], [60, -110.005], [60, -120], [53.8, -120], [53.42, -119.4], [52.9, -118.5], [52.3, -117.7],
  [51.75, -116.95], [51.15, -116.0], [50.55, -115.3], [50.0, -114.7], [49.55, -114.4], [49, -114.06], [49, -110.005]];
const MERIDIANS = [[-110.005, "W4"], [-114, "W5"], [-118, "W6"]];

export class SurveyMap {
  constructor(canvas, { onPick, onHover }) {
    this.c = canvas;
    this.ctx = canvas.getContext("2d");
    this.onPick = onPick;
    this.onHover = onHover;
    this.wells = [];
    this.visible = null;
    this.selected = null;
    this.hover = null;
    this.colors = {};
    const ro = new ResizeObserver(() => this.resize());
    ro.observe(canvas);
    canvas.addEventListener("mousemove", (e) => this._move(e));
    canvas.addEventListener("mouseleave", () => { this.hover = null; this.draw(); this.onHover?.(null); });
    canvas.addEventListener("click", (e) => { const w = this._nearest(e); if (w) this.onPick(w); });
  }

  resize() {
    const r = this.c.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    this.c.width = Math.round(r.width * dpr);
    this.c.height = Math.round(r.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.w = r.width; this.h = r.height;
    const css = getComputedStyle(document.documentElement);
    for (const k of ["ink", "gas", "grid", "grid-major", "pencil", "graphite", "paper"]) this.colors[k] = css.getPropertyValue("--" + k).trim();
    this.draw();
  }

  // equirectangular, squeezed by cos(latitude) so a township looks square-ish
  xy(lat, lon) {
    const k = Math.cos((54.5 * Math.PI) / 180);
    const spanX = (BOUNDS.lon1 - BOUNDS.lon0) * k, spanY = BOUNDS.lat1 - BOUNDS.lat0;
    const s = Math.min(this.w / spanX, this.h / spanY);
    const ox = (this.w - spanX * s) / 2, oy = (this.h - spanY * s) / 2;
    return [ox + (lon - BOUNDS.lon0) * k * s, oy + (BOUNDS.lat1 - lat) * s];
  }

  setWells(wells) { this.wells = wells; this.draw(); }
  setVisible(set) { this.visible = set; this.draw(); }
  select(w) { this.selected = w; this.draw(); }

  draw() {
    if (!this.w) return;
    const g = this.ctx, C = this.colors;
    g.clearRect(0, 0, this.w, this.h);
    // township rows every 6 survey miles (drawn every 2nd row to keep it calm) and the meridians
    g.save();
    g.beginPath();
    OUTLINE.forEach(([la, lo], i) => { const [x, y] = this.xy(la, lo); i ? g.lineTo(x, y) : g.moveTo(x, y); });
    g.closePath();
    g.fillStyle = "rgba(228,238,220,0.85)";
    g.fill();
    g.clip();
    g.strokeStyle = C.grid; g.lineWidth = 0.6;
    for (let twp = 1; twp <= 126; twp += 2) {
      const lat = 49 + ((twp - 1) * 6 * 1.609344 * 1.0066) / 111.2;
      const [x0, y] = this.xy(lat, -120.5), [x1] = this.xy(lat, -109.5);
      g.beginPath(); g.moveTo(x0, y); g.lineTo(x1, y); g.stroke();
    }
    for (const [mlon] of MERIDIANS) {
      for (let rge = 0; rge <= 30; rge += 2) {
        const lon = mlon - (rge * 6 * 1.609344 * 1.0066) / (111.32 * Math.cos((54.5 * Math.PI) / 180));
        const [x, y0] = this.xy(60.2, lon), [, y1] = this.xy(48.8, lon);
        g.beginPath(); g.moveTo(x, y0); g.lineTo(x, y1); g.stroke();
      }
    }
    g.restore();
    // meridian lines, labelled like a survey plan
    g.strokeStyle = C["grid-major"]; g.lineWidth = 1.2; g.fillStyle = C.graphite;
    g.font = '500 12px "Barlow SC", sans-serif';
    for (const [lon, lab] of MERIDIANS) {
      const [x, y0] = this.xy(60, lon), [, y1] = this.xy(49, lon);
      g.setLineDash([5, 4]);
      g.beginPath(); g.moveTo(x, y0); g.lineTo(x, y1); g.stroke();
      g.setLineDash([]);
      g.fillText(lab, x + 4, y0 + 14);
    }
    // outline
    g.strokeStyle = C.ink; g.lineWidth = 1.8;
    g.beginPath();
    OUTLINE.forEach(([la, lo], i) => { const [x, y] = this.xy(la, lo); i ? g.lineTo(x, y) : g.moveTo(x, y); });
    g.stroke();
    // a few towns for orientation
    g.fillStyle = C.graphite; g.font = '400 12px "Barlow SC", sans-serif';
    for (const [n, la, lo] of [["Calgary", 51.05, -114.07], ["Edmonton", 53.55, -113.49], ["Grande Prairie", 55.17, -118.8], ["Fort McMurray", 56.73, -111.38], ["Lloydminster", 53.28, -110.01], ["Medicine Hat", 50.04, -110.68]]) {
      const [x, y] = this.xy(la, lo);
      g.beginPath(); g.arc(x, y, 2.2, 0, Math.PI * 2); g.fill();
      g.fillText(n, x + (n === "Lloydminster" || n === "Medicine Hat" ? -g.measureText(n).width - 6 : 5), y - 4);
    }
    // wells
    for (const w of this.wells) {
      const on = !this.visible || this.visible.has(w.uwi);
      const [x, y] = this.xy(w.lat, w.lon);
      w._x = x; w._y = y;
      if (!on) continue;
      g.fillStyle = w.fluid === "oil" ? C.ink : C.gas;
      g.globalAlpha = 0.72;
      g.fillRect(x - 1.2, y - 1.2, 2.4, 2.4);
    }
    g.globalAlpha = 1;
    const mark = (w, ring) => {
      if (!w) return;
      g.strokeStyle = C.pencil; g.lineWidth = ring ? 2 : 1.4;
      g.beginPath(); g.arc(w._x, w._y, ring ? 8 : 6, 0, Math.PI * 2); g.stroke();
      if (ring) { g.beginPath(); g.moveTo(w._x + 8, w._y - 8); g.lineTo(w._x + 22, w._y - 22); g.stroke(); }
    };
    mark(this.hover, false);
    mark(this.selected, true);
  }

  _nearest(e) {
    const r = this.c.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    let best = null, bd = 64;
    for (const w of this.wells) {
      if (this.visible && !this.visible.has(w.uwi)) continue;
      const d = (w._x - mx) ** 2 + (w._y - my) ** 2;
      if (d < bd) { bd = d; best = w; }
    }
    return best;
  }

  _move(e) {
    const w = this._nearest(e);
    if (w !== this.hover) { this.hover = w; this.draw(); this.onHover?.(w); }
  }
}
