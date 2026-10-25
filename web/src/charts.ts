// Small dependency-free charts: log-frequency line charts with a crosshair
// tooltip, directivity heatmaps (sequential blue ramp, −6 dB contour) and a
// polar plot. Styling follows the dataviz reference: hairline grids, 2 px
// lines, text in ink tokens (never series colours), legends for ≥2 series.

const NS = "http://www.w3.org/2000/svg";
const INK2 = "#c3c2b7";
const MUTED = "#898781";
const GRID = "#2c2c2a";
const AXIS = "#383835";

export interface Series {
  name: string;
  color: string;
  points: [number, number][];
  emphasis?: "ref";
  /** SVG stroke-dasharray, e.g. "4 3". */
  dash?: string;
}

function svgEl<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number> = {}, parent?: Element): SVGElementTagNameMap[K] {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  parent?.appendChild(e);
  return e;
}

function text(parent: Element, x: number, y: number, s: string, attrs: Record<string, string | number> = {}) {
  const t = svgEl("text", { x, y, fill: MUTED, "font-size": 11, ...attrs }, parent);
  t.textContent = s;
  return t;
}

export function fmtHz(f: number): string {
  if (f >= 1000) return (f / 1000).toFixed(f >= 10000 ? 0 : f % 1000 === 0 ? 0 : 1) + "k";
  return f.toFixed(0);
}

const LOG_TICKS = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000];

function niceTicks(lo: number, hi: number, n = 5): number[] {
  const span = hi - lo || 1;
  const raw = span / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n + 0.5) ?? 10 * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

function tooltipEl(host: HTMLElement): HTMLDivElement {
  let tt = host.querySelector<HTMLDivElement>(":scope > .tooltip");
  if (!tt) {
    tt = document.createElement("div");
    tt.className = "tooltip";
    tt.hidden = true;
    host.appendChild(tt);
  }
  return tt;
}

function legend(host: HTMLElement, series: Series[]) {
  if (series.length < 2) return;
  const lg = document.createElement("div");
  lg.className = "legend";
  for (const s of series) {
    const sp = document.createElement("span");
    const i = document.createElement("i");
    i.style.background = s.color;
    sp.append(i, document.createTextNode(s.name));
    lg.appendChild(sp);
  }
  host.appendChild(lg);
}

export interface LineOpts {
  height?: number;
  yLabel?: string;
  yDomain?: [number, number];
  xDomain?: [number, number];
  yUnit?: string;
  yDigits?: number;
  bands?: { from: number; to: number; label: string }[];
  table?: boolean;
  /** Horizontal guide lines (limits such as Xmax), on the left axis. */
  hlines?: { y: number; label: string; color?: string }[];
  /** Secondary series on a right-hand axis (e.g. impedance phase). */
  y2?: { series: Series[]; label?: string; domain?: [number, number]; unit?: string; digits?: number };
}

export function lineChart(host: HTMLElement, series: Series[], opts: LineOpts = {}) {
  host.replaceChildren();
  host.classList.add("chart");
  const y2 = opts.y2;
  legend(host, [...series, ...(y2?.series ?? [])]);
  const W = host.clientWidth || 460;
  const H = opts.height ?? 180;
  const m = { l: 40, r: y2 ? 40 : 10, t: opts.yLabel || y2?.label ? 20 : 8, b: 22 };
  const finite = (ss: Series[]) => ss.flatMap((s) => s.points).filter((p) => Number.isFinite(p[1]));
  const pts = finite(series);
  if (!pts.length) {
    const e = document.createElement("div");
    e.className = "empty";
    e.textContent = "No data yet";
    host.appendChild(e);
    return;
  }
  const allPts = [...pts, ...(y2 ? finite(y2.series) : [])];
  let xd = opts.xDomain ?? [Math.min(...allPts.map((p) => p[0])), Math.max(...allPts.map((p) => p[0]))];
  if (!(xd[1] > xd[0])) xd = [xd[0] / 1.5, xd[0] * 1.5];
  const domainOf = (ps: [number, number][], extra: number[] = []): [number, number] => {
    const ys = [...ps.map((p) => p[1]), ...extra];
    const lo = Math.min(...ys), hi = Math.max(...ys);
    const pad = (hi - lo) * 0.08 || 1;
    return [lo - pad, hi + pad];
  };
  const yd = opts.yDomain ?? domainOf(pts, (opts.hlines ?? []).map((g) => g.y));
  const y2d = y2 ? y2.domain ?? domainOf(finite(y2.series)) : null;
  const lx = (x: number) => m.l + ((Math.log(x) - Math.log(xd[0])) / (Math.log(xd[1]) - Math.log(xd[0]))) * (W - m.l - m.r);
  const lyOf = (d: [number, number]) => (y: number) => m.t + (1 - (y - d[0]) / (d[1] - d[0])) * (H - m.t - m.b);
  const ly = lyOf(yd);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img" });
  host.appendChild(svg);
  for (const t of niceTicks(yd[0], yd[1], 4)) {
    svgEl("line", { x1: m.l, x2: W - m.r, y1: ly(t), y2: ly(t), stroke: GRID, "stroke-width": 1 }, svg);
    text(svg, m.l - 6, ly(t) + 3.5, String(+t.toFixed(2)), { "text-anchor": "end", style: "font-variant-numeric: tabular-nums" });
  }
  if (y2d) {
    const ly2 = lyOf(y2d);
    for (const t of niceTicks(y2d[0], y2d[1], 4)) text(svg, W - m.r + 6, ly2(t) + 3.5, String(+t.toFixed(2)), { "text-anchor": "start", style: "font-variant-numeric: tabular-nums" });
    if (y2?.label) text(svg, W - 4, 2, y2.label, { "dominant-baseline": "hanging", "text-anchor": "end", fill: MUTED });
  }
  for (const t of LOG_TICKS) {
    if (t < xd[0] * 0.999 || t > xd[1] * 1.001) continue;
    svgEl("line", { x1: lx(t), x2: lx(t), y1: m.t, y2: H - m.b, stroke: GRID, "stroke-width": 1 }, svg);
    text(svg, lx(t), H - 6, fmtHz(t), { "text-anchor": "middle" });
  }
  svgEl("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, stroke: AXIS }, svg);
  if (opts.yLabel) text(svg, 4, 2, opts.yLabel, { "dominant-baseline": "hanging", fill: MUTED });
  for (const b of opts.bands ?? []) {
    const y0 = ly(Math.min(b.to, yd[1])), y1 = ly(Math.max(b.from, yd[0]));
    svgEl("rect", { x: m.l, width: W - m.l - m.r, y: y0, height: Math.max(0, y1 - y0), fill: "rgba(57,135,229,0.07)" }, svg);
  }
  for (const g of opts.hlines ?? []) {
    if (g.y < yd[0] || g.y > yd[1]) continue;
    svgEl("line", { x1: m.l, x2: W - m.r, y1: ly(g.y), y2: ly(g.y), stroke: g.color ?? INK2, "stroke-width": 1, "stroke-dasharray": "5 4", opacity: 0.8 }, svg);
    text(svg, W - m.r - 4, ly(g.y) - 4, g.label, { "text-anchor": "end", fill: INK2, "font-size": 10 });
  }
  const draw = (s: Series, yScale: (y: number) => number, d: [number, number]) => {
    const p = s.points.filter((q) => Number.isFinite(q[1])).sort((a, b) => a[0] - b[0]);
    if (!p.length) return;
    // Break the line across gaps (non-finite values).
    let path = "";
    let pen = false;
    const sorted = [...s.points].sort((a, b) => a[0] - b[0]);
    for (const q of sorted) {
      if (!Number.isFinite(q[1])) {
        pen = false;
        continue;
      }
      path += `${pen ? "L" : "M"}${lx(q[0]).toFixed(1)},${yScale(Math.max(d[0], Math.min(d[1], q[1]))).toFixed(1)}`;
      pen = true;
    }
    const attrs: Record<string, string | number> = { d: path, fill: "none", stroke: s.color, "stroke-width": s.emphasis === "ref" ? 1.5 : 2, "stroke-linejoin": "round", "stroke-linecap": "round", opacity: s.emphasis === "ref" ? 0.8 : 1 };
    if (s.dash) attrs["stroke-dasharray"] = s.dash;
    svgEl("path", attrs, svg);
    if (p.length <= 40) for (const q of p) svgEl("circle", { cx: lx(q[0]), cy: yScale(Math.max(d[0], Math.min(d[1], q[1]))), r: 2.2, fill: s.color }, svg);
  };
  for (const s of series) draw(s, ly, yd);
  if (y2 && y2d) for (const s of y2.series) draw(s, lyOf(y2d), y2d);
  // Crosshair + tooltip
  const cross = svgEl("line", { y1: m.t, y2: H - m.b, stroke: INK2, "stroke-width": 1, visibility: "hidden" }, svg);
  const tt = tooltipEl(host);
  const both = [...series.map((s) => ({ s, unit: opts.yUnit ?? "", digits: opts.yDigits ?? 1 })), ...(y2?.series ?? []).map((s) => ({ s, unit: y2!.unit ?? "", digits: y2!.digits ?? 1 }))];
  const xs = [...new Set(both.flatMap((b) => b.s.points.map((p) => p[0])))].sort((a, b) => a - b);
  svg.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    let best = xs[0], bd = Infinity;
    for (const x of xs) {
      const dd = Math.abs(lx(x) - px);
      if (dd < bd) { bd = dd; best = x; }
    }
    cross.setAttribute("x1", String(lx(best)));
    cross.setAttribute("x2", String(lx(best)));
    cross.setAttribute("visibility", "visible");
    tt.replaceChildren();
    const head = document.createElement("div");
    head.className = "tt-head";
    head.textContent = `${fmtHz(best)} Hz`;
    tt.appendChild(head);
    for (const { s, unit, digits } of both) {
      const q = s.points.find((p) => p[0] === best);
      if (!q || !Number.isFinite(q[1])) continue;
      const row = document.createElement("div");
      row.className = "tt-row";
      const i = document.createElement("i");
      i.style.background = s.color;
      const b = document.createElement("b");
      b.textContent = `${q[1].toFixed(digits)}${unit}`;
      row.append(i, b, document.createTextNode(s.name));
      tt.appendChild(row);
    }
    tt.hidden = false;
    const hx = (lx(best) / W) * r.width;
    tt.style.left = `${Math.min(r.width - 150, hx + 12)}px`;
    tt.style.top = `${(host.querySelector(".legend") as HTMLElement | null)?.offsetHeight ?? 0}px`;
  });
  svg.addEventListener("pointerleave", () => {
    cross.setAttribute("visibility", "hidden");
    tt.hidden = true;
  });
  if (opts.table !== false) tableView(host, [...series, ...(y2?.series ?? [])], opts);
}

function tableView(host: HTMLElement, series: Series[], opts: LineOpts) {
  const det = document.createElement("details");
  det.className = "table-view";
  const sum = document.createElement("summary");
  sum.textContent = "Table";
  det.appendChild(sum);
  const tbl = document.createElement("table");
  tbl.className = "data";
  const xs = [...new Set(series.flatMap((s) => s.points.map((p) => p[0])))].sort((a, b) => a - b);
  const hr = tbl.insertRow();
  for (const h of ["Hz", ...series.map((s) => s.name)]) {
    const th = document.createElement("th");
    th.textContent = h;
    hr.appendChild(th);
  }
  for (const x of xs) {
    const r = tbl.insertRow();
    r.insertCell().textContent = x.toFixed(0);
    for (const s of series) {
      const q = s.points.find((p) => p[0] === x);
      r.insertCell().textContent = q ? q[1].toFixed(opts.yDigits ?? 1) : "";
    }
  }
  det.appendChild(tbl);
  host.appendChild(det);
}

// ------------------------------------------------------------------ heatmap
const RAMP = ["#0d366b", "#104281", "#184f95", "#1c5cab", "#256abf", "#2a78d6", "#3987e5", "#5598e7", "#6da7ec", "#86b6ef", "#9ec5f4", "#b7d3f6", "#cde2fb"];

function rampColor(t: number): [number, number, number] {
  const x = Math.max(0, Math.min(1, t)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(x));
  const f = x - i;
  const a = hex(RAMP[i]), b = hex(RAMP[i + 1]);
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

function hex(h: string): [number, number, number] {
  const n = parseInt(h.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export interface HeatOpts {
  height?: number;
  range?: number; // dB below 0 shown (default 30)
  angleLimit?: number; // ±deg shown
  xDomain?: [number, number];
}

/** Normalized directivity map: rows = frequencies (sorted), cols = angles. */
export function heatmap(host: HTMLElement, freqs: number[], angles: number[], norm: number[][], opts: HeatOpts = {}) {
  host.replaceChildren();
  host.classList.add("chart");
  const W = host.clientWidth || 460;
  const H = opts.height ?? 190;
  const m = { l: 40, r: 10, t: 6, b: 22 };
  const range = opts.range ?? 30;
  const lim = opts.angleLimit ?? 180;
  if (freqs.length < 1) return;
  const order = freqs.map((f, i) => [f, i] as [number, number]).sort((a, b) => a[0] - b[0]);
  const fs = order.map((o) => o[0]);
  const rows = order.map((o) => norm[o[1]]);
  let xd = opts.xDomain ?? [fs[0], fs[fs.length - 1]];
  if (!(xd[1] > xd[0])) xd = [xd[0] / 1.5, xd[0] * 1.5];
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const canvas = document.createElement("canvas");
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(pw * dpr);
  canvas.height = Math.round(ph * dpr);
  canvas.style.cssText = `position:absolute;left:${m.l}px;top:${m.t}px;width:${pw}px;height:${ph}px;border-radius:2px`;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(canvas.width, canvas.height);
  const lf0 = Math.log(xd[0]), lf1 = Math.log(xd[1]);
  const sample = (f: number, a: number): number => {
    // log-frequency linear interpolation between solved rows; angle linear.
    const lf = Math.log(f);
    let j = 0;
    while (j < fs.length - 2 && Math.log(fs[j + 1]) < lf) j++;
    const t = fs.length === 1 ? 0 : Math.max(0, Math.min(1, (lf - Math.log(fs[j])) / (Math.log(fs[j + 1] ?? fs[j]) - Math.log(fs[j]) || 1)));
    const ai = ((a - angles[0]) / (angles[angles.length - 1] - angles[0])) * (angles.length - 1);
    const k = Math.max(0, Math.min(angles.length - 2, Math.floor(ai)));
    const u = ai - k;
    const v = (r: number[]) => r[k] * (1 - u) + r[k + 1] * u;
    const r0 = rows[j], r1 = rows[Math.min(j + 1, rows.length - 1)];
    return v(r0) * (1 - t) + v(r1) * t;
  };
  for (let py = 0; py < canvas.height; py++) {
    const a = lim - (py / (canvas.height - 1)) * 2 * lim;
    for (let px = 0; px < canvas.width; px++) {
      const f = Math.exp(lf0 + (px / (canvas.width - 1)) * (lf1 - lf0));
      const val = sample(f, a);
      const [r, g, b] = rampColor(1 + val / range);
      const o = 4 * (py * canvas.width + px);
      img.data[o] = r; img.data[o + 1] = g; img.data[o + 2] = b; img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  // −6 dB contour via marching squares on a coarse grid.
  const gx = 160, gy = 120;
  const grid: number[][] = [];
  for (let y = 0; y <= gy; y++) {
    const row: number[] = [];
    const a = lim - (y / gy) * 2 * lim;
    for (let x = 0; x <= gx; x++) row.push(sample(Math.exp(lf0 + (x / gx) * (lf1 - lf0)), a) + 6);
    grid.push(row);
  }
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.lineWidth = 1.5 * dpr;
  ctx.beginPath();
  const sx = canvas.width / gx, sy = canvas.height / gy;
  const lerp = (a: number, b: number) => a / (a - b);
  for (let y = 0; y < gy; y++) for (let x = 0; x < gx; x++) {
    const v = [grid[y][x], grid[y][x + 1], grid[y + 1][x + 1], grid[y + 1][x]];
    const e: [number, number][] = [];
    if ((v[0] > 0) !== (v[1] > 0)) e.push([x + lerp(v[0], v[1]), y]);
    if ((v[1] > 0) !== (v[2] > 0)) e.push([x + 1, y + lerp(v[1], v[2])]);
    if ((v[3] > 0) !== (v[2] > 0)) e.push([x + lerp(v[3], v[2]), y + 1]);
    if ((v[0] > 0) !== (v[3] > 0)) e.push([x, y + lerp(v[0], v[3])]);
    for (let i = 0; i + 1 < e.length; i += 2) {
      ctx.moveTo(e[i][0] * sx, e[i][1] * sy);
      ctx.lineTo(e[i + 1][0] * sx, e[i + 1][1] * sy);
    }
  }
  ctx.stroke();
  const wrap = document.createElement("div");
  wrap.style.cssText = `position:relative;height:${H}px`;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, height: H });
  svg.style.position = "absolute";
  svg.style.inset = "0";
  const lx = (f: number) => m.l + ((Math.log(f) - lf0) / (lf1 - lf0)) * pw;
  const ly = (a: number) => m.t + ((lim - a) / (2 * lim)) * ph;
  for (const t of LOG_TICKS) {
    if (t < xd[0] * 0.999 || t > xd[1] * 1.001) continue;
    text(svg, lx(t), H - 6, fmtHz(t), { "text-anchor": "middle" });
  }
  const aTicks = lim >= 180 ? [-180, -90, 0, 90, 180] : [-lim, -lim / 2, 0, lim / 2, lim];
  for (const a of aTicks) text(svg, m.l - 6, ly(a) + 3.5, `${a}°`, { "text-anchor": "end" });
  wrap.append(canvas, svg);
  host.appendChild(wrap);
  // Hover readout.
  const tt = tooltipEl(host);
  wrap.addEventListener("pointermove", (ev) => {
    const r = wrap.getBoundingClientRect();
    const x = ((ev.clientX - r.left) / r.width) * W, y = ((ev.clientY - r.top) / r.height) * H;
    if (x < m.l || x > W - m.r || y < m.t || y > H - m.b) { tt.hidden = true; return; }
    const f = Math.exp(lf0 + ((x - m.l) / pw) * (lf1 - lf0));
    const a = lim - ((y - m.t) / ph) * 2 * lim;
    tt.replaceChildren();
    const b = document.createElement("b");
    b.textContent = `${sample(f, a).toFixed(1)} dB`;
    const s = document.createElement("div");
    s.className = "tt-head";
    s.textContent = `${fmtHz(f)} Hz · ${a.toFixed(0)}°`;
    tt.append(s, b);
    tt.hidden = false;
    tt.style.left = `${Math.min(r.width - 120, x + 12)}px`;
    tt.style.top = `${Math.max(0, y - 40)}px`;
  });
  wrap.addEventListener("pointerleave", () => (tt.hidden = true));
}

/** Gradient scale legend for the heatmaps. */
export function heatLegend(host: HTMLElement, range = 30) {
  host.replaceChildren();
  host.className = "legend";
  const bar = document.createElement("span");
  const g = document.createElement("i");
  g.style.cssText = `width:140px;height:8px;border-radius:2px;background:linear-gradient(90deg,${RAMP.join(",")})`;
  const lo = document.createElement("span");
  lo.textContent = `−${range} dB`;
  const hi = document.createElement("span");
  hi.textContent = "0 dB (on-axis)";
  bar.append(lo, g, hi);
  const c = document.createElement("span");
  const ci = document.createElement("i");
  ci.style.cssText = "background:#fff;height:2px";
  c.append(ci, document.createTextNode("−6 dB contour"));
  host.append(bar, c);
}

// -------------------------------------------------------------------- polar
export function polarChart(host: HTMLElement, angles: number[], series: Series[], range = 30) {
  host.replaceChildren();
  host.classList.add("chart");
  legend(host, series);
  const W = host.clientWidth || 300;
  const S = Math.min(W, 240);
  const cx = W / 2, cy = S / 2, R = S / 2 - 16;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${S}`, height: S });
  host.appendChild(svg);
  for (let db = 0; db >= -range; db -= 6) {
    const r = R * (1 + db / range);
    svgEl("circle", { cx, cy, r: Math.max(0.5, r), fill: "none", stroke: GRID }, svg);
    if (db < 0) text(svg, cx + 3, cy - r + 11, `${db}`, { fill: MUTED, "font-size": 10 });
  }
  for (let a = -150; a <= 180; a += 30) {
    const t = (a * Math.PI) / 180;
    svgEl("line", { x1: cx, y1: cy, x2: cx + R * Math.sin(t), y2: cy - R * Math.cos(t), stroke: GRID }, svg);
    text(svg, cx + (R + 9) * Math.sin(t), cy - (R + 9) * Math.cos(t) + 3.5, `${a}°`, { "text-anchor": "middle", "font-size": 10 });
  }
  for (const s of series) {
    const d = s.points
      .map((p, i) => {
        const t = (p[0] * Math.PI) / 180;
        const r = R * Math.max(0, 1 + Math.max(-range, Math.min(0, p[1])) / range);
        return `${i ? "L" : "M"}${(cx + r * Math.sin(t)).toFixed(1)},${(cy - r * Math.cos(t)).toFixed(1)}`;
      })
      .join("");
    svgEl("path", { d: d + "Z", fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round" }, svg);
  }
  void angles;
}
