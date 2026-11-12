// Shape maths shared by the builder, the repair rules and the enclosure
// bridge: the body's plan section at any height, the flat baffle zone,
// the usable baffle width, the driver layout and the inner volume.
//
// Frame (same as the enclosure design): mm, Y up from the cabinet bottom,
// the baffle faces +Z, X horizontal with 0 on the centre line.

import { isFlatFront, type StyleGenome } from "./genome";

const CURVY = new Set(["cylinder", "egg", "sphere"]);
const ELLIPSOID = new Set(["egg", "sphere"]);

export const isEllipsoid = (g: StyleGenome) => ELLIPSOID.has(g.form.archetype);
export const isCurvy = (g: StyleGenome) => CURVY.has(g.form.archetype);

/** Sample counts per segment of one half section; fixed so every row of the loft lines up. */
const SEG = { front: 8, corner: 8, side: 5, superQ: 22 };

export interface Dims {
  /** Half width. */
  a: number;
  /** Front and back z of the section. */
  zf: number;
  zb: number;
}

/** Height of the cabinet body (the part the enclosure model sees). */
export function bodyHeight(g: StyleGenome): number {
  return g.form.height;
}

/** Shape scale for ellipsoids (0 at the poles, 1 at the belly). */
function ellipsoidScale(g: StyleGenome, t: number): number {
  const c = g.form.archetype === "sphere" ? 0.5 : g.form.belly;
  const u = t < c ? (c - t) / c : (t - c) / (1 - c);
  return Math.sqrt(Math.max(0, 1 - Math.min(1, u) ** 2));
}

/** Outer size of the plan section at height fraction t, before edge rounding. */
export function dimsAt(g: StyleGenome, t: number): Dims {
  const f = g.form;
  const lerp = (a: number, b: number) => a + (b - a) * t;
  let w = f.width * lerp(1, f.taper_w) * (1 + f.bow * Math.sin(Math.PI * t));
  let d = f.depth * lerp(1, f.taper_d);
  const lean = -Math.tan((f.rake_deg * Math.PI) / 180) * t * f.height;
  if (isEllipsoid(g)) {
    const s = Math.max(0.002, ellipsoidScale(g, t));
    w *= s;
    d *= s;
    return { a: w / 2, zf: d / 2 + lean, zb: -d / 2 + lean };
  }
  // Prismatic forms keep the back plane: depth taper slopes the front.
  const zb = -f.depth / 2 + lean;
  return { a: w / 2, zf: zb + d, zb };
}

/** Corner radius of the front / back of prismatic sections. */
function cornerRadius(g: StyleGenome, dims: Dims): number {
  const f = g.form;
  const r = f.edge === "sharp" ? 2.5 : f.edge_size;
  return Math.max(0.5, Math.min(r, 0.45 * Math.min(2 * dims.a, dims.zf - dims.zb)));
}

type HalfKind = { kind: "rrect"; r: number; chamfer: boolean } | { kind: "super"; n: number };

function halves(g: StyleGenome, dims: Dims): { front: HalfKind; back: HalfKind } {
  const f = g.form;
  const rr: HalfKind = { kind: "rrect", r: cornerRadius(g, dims), chamfer: f.edge === "chamfer" };
  if (isCurvy(g)) return { front: { kind: "super", n: f.plan_front }, back: { kind: "super", n: f.plan_back } };
  if (f.archetype === "lute") return { front: rr, back: { kind: "super", n: f.plan_back } };
  return { front: rr, back: rr };
}

const spow = (v: number, p: number) => Math.sign(v) * Math.abs(v) ** p;

/** One quarter (x ≥ 0) from the centre line to the side, front (dir=+1) or back (dir=-1). */
function quarter(h: HalfKind, a: number, zEdge: number, zm: number, dir: 1 | -1, shrink: number, out: number[]) {
  const depth = Math.abs(zEdge - zm);
  if (h.kind === "super") {
    const n = h.n;
    for (let i = 0; i <= SEG.superQ; i++) {
      const th = (Math.PI / 2) * (1 - i / SEG.superQ);
      out.push(Math.max(0, a - shrink) * spow(Math.cos(th), 2 / n), zm + dir * Math.max(0, depth - shrink) * spow(Math.sin(th), 2 / n));
    }
    return;
  }
  const r = Math.max(0.3, h.r - shrink);
  const ae = a - shrink;
  const ze = zEdge - dir * shrink;
  const rc = Math.min(r, ae * 0.95, Math.abs(ze - zm) * 0.95);
  // Edge: centre line to the corner start.
  for (let i = 0; i <= SEG.front; i++) out.push(((ae - rc) * i) / SEG.front, ze);
  // Corner: arc (or straight chamfer) to the side.
  for (let i = 1; i <= SEG.corner; i++) {
    const u = i / SEG.corner;
    if (h.chamfer) out.push(ae - rc + rc * u, ze - dir * rc * u);
    else {
      const th = (Math.PI / 2) * u;
      out.push(ae - rc + rc * Math.sin(th), ze - dir * rc * (1 - Math.cos(th)));
    }
  }
  // Side: corner end to the mid plane.
  for (let i = 1; i <= SEG.side; i++) out.push(ae, ze - dir * rc + ((zm - (ze - dir * rc)) * i) / SEG.side);
}

/** Number of points of the front edge (centre line to corner start) in one half; the flat baffle segment. */
export const FRONT_EDGE = SEG.front;

/**
 * Closed plan section at height fraction t (x, z pairs), starting at the
 * front centre and running towards +x. `shrink` offsets it inwards (edge
 * roundovers, walls). Every call for one genome gives the same count.
 */
export function sectionAt(g: StyleGenome, t: number, shrink = 0): number[] {
  const dims = dimsAt(g, t);
  const zm = (dims.zf + dims.zb) / 2;
  const { front, back } = halves(g, dims);
  const fq: number[] = [];
  quarter(front, dims.a, dims.zf, zm, 1, shrink, fq);
  const bq: number[] = [];
  quarter(back, dims.a, dims.zb, zm, -1, shrink, bq);
  // Right half: front quarter as built (centre → side), back quarter reversed (side → back centre).
  const right: number[] = [...fq];
  for (let i = bq.length / 2 - 2; i >= 0; i--) right.push(bq[2 * i], bq[2 * i + 1]);
  // Tail: the back narrows towards a keel.
  const tail = g.form.tail;
  if (tail > 0) {
    const hb = Math.max(1e-6, zm - dims.zb);
    for (let i = 0; i < right.length; i += 2) {
      const z = right[i + 1];
      if (z < zm) right[i] *= Math.max(0.02, 1 - tail * ((zm - z) / hb) ** 1.6);
    }
  }
  // Left half: mirror, skipping both centre points.
  const loop = [...right];
  for (let i = right.length / 2 - 2; i >= 1; i--) loop.push(-right[2 * i], right[2 * i + 1]);
  return loop;
}

/** Inward offset of the edge roundover/chamfer at distance `dist` from a module end. */
function edgeOffset(g: StyleGenome, dist: number): number {
  const f = g.form;
  if (isEllipsoid(g)) return 0;
  const e = f.edge === "sharp" ? 2.5 : f.edge_size;
  if (dist >= e || e <= 0) return 0;
  if (f.edge === "chamfer") return e - dist;
  return e - Math.sqrt(Math.max(0, e * e - (e - dist) ** 2));
}

/** Vertical modules of the body: one, or two separated by a shadow gap. */
export function modules(g: StyleGenome): [number, number][] {
  const H = bodyHeight(g);
  if (g.form.split !== "split" || isEllipsoid(g)) return [[0, H]];
  const ys = g.form.split_at * H;
  const gap = 8;
  return [
    [0, ys - gap / 2],
    [ys + gap / 2, H],
  ];
}

export const SPLIT_GAP = 8;

export interface LoftRow {
  y: number;
  t: number;
  pts: number[];
  /** True when the row's front edge lies on the baffle plane (no roundover). */
  flat: boolean;
}

/** Rows of one module's loft, dense near the rounded ends. */
export function loftRows(g: StyleGenome, y0: number, y1: number): LoftRow[] {
  const H = bodyHeight(g);
  const ys: number[] = [];
  if (isEllipsoid(g)) {
    const n = 44;
    for (let i = 0; i <= n; i++) ys.push(y0 + ((1 - Math.cos((Math.PI * i) / n)) / 2) * (y1 - y0));
  } else {
    const e = Math.min(g.form.edge === "sharp" ? 2.5 : g.form.edge_size, (y1 - y0) / 2 - 1);
    const ne = 7;
    for (let i = 0; i <= ne; i++) ys.push(y0 + e * (1 - Math.cos((Math.PI / 2) * (i / ne))));
    const nm = 20;
    for (let i = 1; i < nm; i++) ys.push(y0 + e + ((y1 - y0 - 2 * e) * i) / nm);
    for (let i = ne; i >= 0; i--) ys.push(y1 - e * (1 - Math.cos((Math.PI / 2) * (i / ne))));
  }
  return ys.map((y) => {
    const dist = Math.min(y - y0, y1 - y);
    const o = edgeOffset(g, dist);
    return { y, t: y / H, pts: sectionAt(g, y / H, o), flat: o < 1e-6 && isFlatFront(g) };
  });
}

// ---------------------------------------------------------------- baffle plane

export interface BafflePlane {
  /** Point on the plane at x = 0, y = 0 (extrapolated). */
  z0: number;
  /** dz/dy of the front plane. */
  slope: number;
}

/** The plane the flat front lies in (flat-front forms only). */
export function bafflePlane(g: StyleGenome): BafflePlane {
  const H = bodyHeight(g);
  const z0 = dimsAt(g, 0).zf;
  const z1 = dimsAt(g, 1).zf;
  return { z0, slope: (z1 - z0) / H };
}

/** Full width of the flat front at height y (between the corner starts), or the section width for curvy forms. */
export function frontWidthAt(g: StyleGenome, y: number): number {
  const t = Math.min(1, Math.max(0, y / bodyHeight(g)));
  const d = dimsAt(g, t);
  if (!isFlatFront(g)) return 2 * d.a * (isEllipsoid(g) ? 0.8 : 0.72);
  return 2 * (d.a - cornerRadius(g, d));
}

// ---------------------------------------------------------------- layout

export type SlotRole = "woofer" | "mid" | "tweeter" | "coax" | "waveguide";
export type SlotFace = "front" | "side_r" | "side_l" | "bottom" | "pod";

export interface Slot {
  role: SlotRole;
  /** Frame diameter (drivers) or mouth width (waveguide). */
  d: number;
  /** Mouth height (waveguide), else = d. */
  h: number;
  x: number;
  y: number;
  face: SlotFace;
}

export interface PortSpot {
  kind: "round" | "slot" | "pr";
  face: "front" | "rear" | "side_r" | "side_l";
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Layout {
  slots: Slot[];
  ports: PortSpot[];
  /** Lowest and highest extent of the front stack (mm from the bottom). */
  stackLo: number;
  stackHi: number;
  /** Whether everything fitted the baffle. */
  fits: boolean;
  problems: string[];
}

function waveguideSize(g: StyleGenome): [number, number] {
  const m = g.waveguide.mouth;
  const s = g.waveguide.shape;
  return [m, s === "oval" ? m * 0.72 : s === "rect" ? m * 0.62 : m];
}

/** Where every driver, waveguide and port goes. */
export function layout(g: StyleGenome): Layout {
  const L = g.layout;
  const H = bodyHeight(g);
  const wg = g.waveguide.mount;
  const onFront = wg === "embedded" || wg === "integrated";
  const tw: Slot | null = wg === "top_pod" || wg === "top_horn" ? null : onFront ? { role: "waveguide", d: waveguideSize(g)[0], h: waveguideSize(g)[1], x: 0, y: 0, face: "front" } : { role: "tweeter", d: Math.max(L.tweeter_d * 3.6, 80), h: Math.max(L.tweeter_d * 3.6, 80), x: 0, y: 0, face: "front" };
  const W = (d = L.woofer_d): Slot => ({ role: "woofer", d, h: d, x: 0, y: 0, face: "front" });
  const mid: Slot | null = L.mid ? { role: "mid", d: Math.max(90, L.woofer_d * 0.62), h: Math.max(90, L.woofer_d * 0.62), x: 0, y: 0, face: "front" } : null;
  const n = Math.max(1, Math.round(L.woofer_count));
  const gap = L.spacing * L.woofer_d;
  const slots: Slot[] = [];
  let stack: Slot[] = [];
  let row: Slot[] | null = null;
  const sideWoofers: Slot[] = [];

  switch (L.arrangement) {
    case "mtm": {
      const ws = Array.from({ length: Math.max(2, n) }, () => W());
      const top = ws.slice(0, Math.ceil(ws.length / 2) - (ws.length > 2 ? 1 : 0) || 1);
      const bottom = ws.slice(top.length);
      stack = [...top, ...(mid ? [mid] : []), ...(tw ? [tw] : []), ...(mid ? [{ ...mid }] : []), ...bottom];
      break;
    }
    case "coax":
      stack = [{ role: "coax", d: L.woofer_d, h: L.woofer_d, x: 0, y: 0, face: "front" }, ...Array.from({ length: n - 1 }, () => W())];
      break;
    case "horizontal": {
      const ws = Array.from({ length: Math.max(2, n) }, () => W());
      const left = ws.slice(0, Math.ceil(ws.length / 2));
      const right = ws.slice(left.length);
      row = [...left, ...(tw ? [tw] : []), ...right];
      break;
    }
    case "array": {
      const d = Math.min(L.woofer_d, 140);
      const ws = Array.from({ length: Math.max(3, n) }, () => W(d));
      const half = Math.ceil(ws.length / 2);
      stack = [...ws.slice(0, half), ...(tw ? [tw] : []), ...ws.slice(half)];
      break;
    }
    case "side_woofer":
    case "opposed":
    case "down": {
      const m = mid ?? { role: "mid" as const, d: Math.max(90, L.woofer_d * 0.6), h: Math.max(90, L.woofer_d * 0.6), x: 0, y: 0, face: "front" as const };
      stack = [...(tw ? [tw] : []), m];
      const face: SlotFace[] = L.arrangement === "side_woofer" ? ["side_r"] : L.arrangement === "opposed" ? ["side_r", "side_l"] : ["bottom"];
      for (const f of face) sideWoofers.push({ ...W(), face: f });
      break;
    }
    default:
      stack = [...(tw ? [tw] : []), ...(mid ? [mid] : []), ...Array.from({ length: n }, () => W())];
  }

  const problems: string[] = [];
  const top = Math.min(L.position * H, H - margin(g));
  let lo = top;
  let hi = top;
  if (L.pinned?.length) {
    // Woofers stay where the enclosure put them; the rest stacks above the top one.
    const pins = [...L.pinned].sort((p, q) => q.y - p.y);
    const others = stack.filter((s) => s.role !== "woofer" && s.role !== "coax");
    let y = pins[0].y + pins[0].d / 2 + gap;
    for (const s of [...others].reverse()) {
      s.y = y + s.h / 2;
      y += s.h + gap;
      slots.push(s);
    }
    for (const p of pins) slots.push({ role: L.arrangement === "coax" && p === pins[0] ? "coax" : "woofer", d: p.d, h: p.d, x: p.x, y: p.y, face: "front" });
    lo = Math.min(...slots.map((s) => s.y - s.h / 2));
    hi = Math.max(...slots.map((s) => s.y + s.h / 2));
  } else if (row) {
    const total = row.reduce((s, r) => s + r.d, 0) + gap * (row.length - 1);
    const hRow = Math.max(...row.map((r) => r.h));
    const y = top - hRow / 2;
    let x = -total / 2;
    for (const r of row) {
      r.x = x + r.d / 2;
      r.y = y;
      x += r.d + gap;
      slots.push(r);
    }
    lo = y - hRow / 2;
    if (total > frontWidthAt(g, y) - 2 * sideMargin()) problems.push("row wider than the baffle");
  } else {
    let y = top;
    for (const s of stack) {
      s.y = y - s.h / 2;
      y -= s.h + gap;
      slots.push(s);
    }
    lo = y + gap;
  }
  if (L.arrangement === "offset") {
    for (const s of slots) if (s.role === "tweeter" || s.role === "waveguide") s.x = Math.sign(L.offset || 1) * Math.max(0, frontWidthAt(g, s.y) / 2 - s.d / 2 - sideMargin()) * Math.min(1, Math.abs(L.offset) * 2);
  }
  for (const s of slots) {
    if (s.face !== "front") continue;
    const avail = frontWidthAt(g, s.y) - 2 * sideMargin();
    if (Math.abs(s.x) + s.d / 2 > avail / 2 + 0.5 && !row) problems.push(`${s.role} ${Math.round(s.d)} mm wider than the baffle`);
  }
  if (lo < margin(g)) problems.push("driver stack runs off the bottom");
  for (const w of sideWoofers) {
    w.y = w.face === "bottom" ? 0 : Math.max(margin(g) + w.d / 2, Math.min(lo, H * 0.3));
    w.x = 0;
    slots.push(w);
    if (w.face !== "bottom" && w.d > g.form.depth * 0.86) problems.push("side woofer deeper than the cabinet");
  }

  // Ports.
  const ports: PortSpot[] = [];
  const P = g.port;
  const count = Math.max(1, Math.round(P.count));
  const flat = isFlatFront(g);
  if (P.kind === "round_front" || P.kind === "trumpet" || (!flat && P.kind === "slot_front")) {
    const pitch = P.size * 1.4;
    const y = Math.max(margin(g) + P.size / 2 + 12, Math.min(lo - P.size / 2 - 25, H * 0.2));
    for (let i = 0; i < count; i++) ports.push({ kind: "round", face: "front", x: (i - (count - 1) / 2) * pitch, y, w: P.size, h: P.size });
    if (y + P.size / 2 > lo - 4) problems.push("no room for the front port below the drivers");
  } else if (P.kind === "slot_front") {
    const h = Math.max(14, P.size * 0.35);
    const y = margin(g) + h / 2 + 14;
    ports.push({ kind: "slot", face: "front", x: 0, y, w: frontWidthAt(g, y) - 2 * sideMargin() - 10, h });
    if (y + h / 2 > lo - 4) problems.push("no room for the slot port below the drivers");
  } else if (P.kind === "rear") {
    for (let i = 0; i < count; i++) ports.push({ kind: "round", face: "rear", x: (i - (count - 1) / 2) * P.size * 1.4, y: H * 0.75, w: P.size, h: P.size });
  } else if (P.kind === "side_slots") {
    const h = Math.min(H * 0.45, 260);
    for (const face of ["side_r", "side_l"] as const) ports.push({ kind: "slot", face, x: 0, y: margin(g) + h / 2 + 20, w: Math.max(10, P.size * 0.25), h });
  } else if (P.kind === "side_pr") {
    const d = Math.min(L.woofer_d * 1.05, g.form.depth * 0.8, H * 0.6);
    ports.push({ kind: "pr", face: "side_r", x: 0, y: Math.max(margin(g) + d / 2, H * 0.32), w: d, h: d });
  }
  return { slots, ports, stackLo: lo, stackHi: hi, fits: problems.length === 0, problems };
}

/** Clearance from the top and bottom of the baffle to the drivers. */
export function margin(g: StyleGenome): number {
  return Math.max(18, (g.form.edge === "sharp" ? 0 : g.form.edge_size) + 12, g.form.height * 0.03);
}

export function sideMargin(): number {
  return 8;
}

// ---------------------------------------------------------------- volume

function polyArea(pts: number[]): number {
  let s = 0;
  for (let i = 0, n = pts.length / 2; i < n; i++) {
    const j = (i + 1) % n;
    s += pts[2 * i] * pts[2 * j + 1] - pts[2 * j] * pts[2 * i + 1];
  }
  return Math.abs(s) / 2;
}

/** Inside volume of the body (L) with walls of thickness `wall` (mm). */
export function innerVolumeL(g: StyleGenome, wall = 18): number {
  let v = 0;
  for (const [y0, y1] of modules(g)) {
    const a = y0 + wall;
    const b = y1 - wall;
    if (b <= a) continue;
    const n = 48;
    const dy = (b - a) / n;
    for (let i = 0; i < n; i++) {
      const y = a + (i + 0.5) * dy;
      v += polyArea(sectionAt(g, y / bodyHeight(g), wall)) * dy;
    }
  }
  return v / 1e6;
}

/** Outside bounding box of the body (mm). */
export function bodyBounds(g: StyleGenome): { width: number; depth: number; height: number; zMin: number; zMax: number } {
  let xMax = 0;
  let zMin = Infinity;
  let zMax = -Infinity;
  for (let i = 0; i <= 24; i++) {
    const pts = sectionAt(g, i / 24);
    for (let k = 0; k < pts.length; k += 2) {
      xMax = Math.max(xMax, Math.abs(pts[k]));
      zMin = Math.min(zMin, pts[k + 1]);
      zMax = Math.max(zMax, pts[k + 1]);
    }
  }
  return { width: 2 * xMax, depth: zMax - zMin, height: bodyHeight(g), zMin, zMax };
}
