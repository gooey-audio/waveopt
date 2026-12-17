// The handle as a signed distance field (negative inside, mm). Each
// archetype is a few primitives (ellipsoids, capsules, planes) melted
// together with smooth min/max; the organic controls bend, warp and lump the
// space they are evaluated in; the back is clipped flat at z = 0 and the
// bolt holes are subtracted last, in unwarped space, so they stay straight.
//
// Axes: x along the wall, y up the wall, z out of the wall.

import { ANTI_SPIN, BOLTS, type HandleParams, type HoleStyle, rng, washerOf } from "./params";
import { rockLayer } from "./rock";

export type Field = (x: number, y: number, z: number) => number;

// ---------------------------------------------------------------- noise

function hash3(ix: number, iy: number, iz: number, seed: number): number {
  let h = Math.imul(ix, 0x27d4eb2d) ^ Math.imul(iy, 0x165667b1) ^ Math.imul(iz, 0x1b873593) ^ Math.imul(seed + 0x3c6ef372, 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  h = Math.imul(h ^ (h >>> 12), 0x297a2d39);
  h ^= h >>> 15;
  return (h >>> 0) / 4294967296;
}

/** Smooth value noise in [-1, 1]. */
export function noise3(x: number, y: number, z: number, seed: number): number {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const iz = Math.floor(z);
  const fx = x - ix;
  const fy = y - iy;
  const fz = z - iz;
  const ux = fx * fx * fx * (fx * (fx * 6 - 15) + 10);
  const uy = fy * fy * fy * (fy * (fy * 6 - 15) + 10);
  const uz = fz * fz * fz * (fz * (fz * 6 - 15) + 10);
  const a = hash3(ix, iy, iz, seed);
  const b = hash3(ix + 1, iy, iz, seed);
  const c = hash3(ix, iy + 1, iz, seed);
  const d = hash3(ix + 1, iy + 1, iz, seed);
  const e = hash3(ix, iy, iz + 1, seed);
  const f = hash3(ix + 1, iy, iz + 1, seed);
  const g = hash3(ix, iy + 1, iz + 1, seed);
  const h = hash3(ix + 1, iy + 1, iz + 1, seed);
  const ab = a + (b - a) * ux;
  const cd = c + (d - c) * ux;
  const ef = e + (f - e) * ux;
  const gh = g + (h - g) * ux;
  const abcd = ab + (cd - ab) * uy;
  const efgh = ef + (gh - ef) * uy;
  return (abcd + (efgh - abcd) * uz) * 2 - 1;
}

function fbm3(x: number, y: number, z: number, seed: number, oct: number): number {
  let s = 0;
  let a = 0.5;
  let f = 1;
  for (let i = 0; i < oct; i++) {
    s += a * noise3(x * f, y * f, z * f, seed + i * 101);
    a *= 0.5;
    f *= 2.03;
  }
  return s;
}

// ---------------------------------------------------------------- primitives

const clamp = (v: number, a: number, b: number) => (v < a ? a : v > b ? b : v);
const smoothstep = (e0: number, e1: number, x: number) => {
  const t = clamp((x - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
};
const len3 = (x: number, y: number, z: number) => Math.sqrt(x * x + y * y + z * z);

export function smin(a: number, b: number, k: number): number {
  if (k <= 0) return Math.min(a, b);
  const h = Math.max(k - Math.abs(a - b), 0) / k;
  return Math.min(a, b) - h * h * k * 0.25;
}

export function smax(a: number, b: number, k: number): number {
  return -smin(-a, -b, k);
}

/** Approximate ellipsoid distance (exact on the surface, a bound nearby). */
export function ellipsoid(x: number, y: number, z: number, rx: number, ry: number, rz: number): number {
  const k0 = len3(x / rx, y / ry, z / rz);
  const k1 = len3(x / (rx * rx), y / (ry * ry), z / (rz * rz));
  return k1 === 0 ? -Math.min(rx, ry, rz) : (k0 * (k0 - 1)) / k1;
}

function roundBox(x: number, y: number, z: number, bx: number, by: number, bz: number, r: number): number {
  const qx = Math.abs(x) - bx + r;
  const qy = Math.abs(y) - by + r;
  const qz = Math.abs(z) - bz + r;
  return len3(Math.max(qx, 0), Math.max(qy, 0), Math.max(qz, 0)) + Math.min(Math.max(qx, qy, qz), 0) - r;
}

/** Distance to the segment a→b, minus a radius that runs from ra to rb. */
function capsule(px: number, py: number, pz: number, ax: number, ay: number, az: number, bx: number, by: number, bz: number, ra: number, rb = ra): number {
  const bax = bx - ax;
  const bay = by - ay;
  const baz = bz - az;
  const pax = px - ax;
  const pay = py - ay;
  const paz = pz - az;
  const h = clamp((pax * bax + pay * bay + paz * baz) / (bax * bax + bay * bay + baz * baz), 0, 1);
  return len3(pax - bax * h, pay - bay * h, paz - baz * h) - (ra + (rb - ra) * h);
}

/** A capsule lying along x at (y, z). */
function capsuleX(x: number, y: number, z: number, x0: number, x1: number, cy: number, cz: number, r: number): number {
  const cx = clamp(x, x0, x1);
  return len3(x - cx, y - cy, z - cz) - r;
}

// ---------------------------------------------------------------- archetypes

interface Ctx {
  L: number;
  W: number;
  H: number;
  e: number;
  k: number;
  incut: number;
  lip: number;
  depth: number;
  pockets: number;
  /** Loop: centre distance of the two posts; 0 for a single-bolt tee. */
  posts: number;
  /** Radius of the bolt's head recess (loops thicken their posts to hold it). */
  recess: number;
}

/** Where on the footprint each archetype keeps solid material for the bolt pattern. */
function anchorFor(p: HandleParams): [number, number] {
  const W = p.width;
  switch (p.archetype) {
    case "jug":
      return [0, -0.18 * W];
    case "pocket":
      return [0, -0.28 * W];
    case "crimp":
      return [0, -0.2 * W];
    case "rail":
      return [0, -0.12 * W];
    case "sloper":
      return [0, -0.06 * W];
    case "horn":
      // In the foot below the column, which rises from the upper half and leans up the wall.
      return [0, -0.24 * W];
    default:
      return [0, 0];
  }
}

function jug(c: Ctx): Field {
  const { L, W, H, e, k } = c;
  const a = clamp(c.incut, -25, 50) * (Math.PI / 180);
  const ca = Math.cos(a);
  const sa = Math.sin(a);
  const ru = W * (0.17 + 0.16 * c.depth);
  const rv = H * (0.12 + 0.14 * c.depth);
  const rx = L * 0.37;
  const back = Math.max(3.5, H * 0.1);
  const cy = W * 0.3;
  const cz = Math.max(H * 0.42, rv + back);
  const lr = 1.2 + e * 0.45 + c.lip * H * 0.15;
  // Lip: on the outer rim of the slot, rolled up toward the opening.
  const lu = ru * 0.35;
  const lv = rv + lr * 0.45;
  const ly = cy + lu * ca - lv * sa;
  const lz = cz + lu * sa + lv * ca;
  return (x, y, z) => {
    const body = ellipsoid(x, y + 0.04 * W, z + 0.05 * H, L / 2, W * 0.52, H * 1.05);
    const yy = y - cy;
    const zz = z - cz;
    const u = yy * ca + zz * sa;
    const v = -yy * sa + zz * ca;
    let d = smax(body, -ellipsoid(x, u, v, rx, ru, rv), e + 0.5);
    // The lip rolls along the rim but never past the body's own outline.
    if (c.lip > 0.01) d = smin(d, Math.max(ellipsoid(x, y - ly, z - lz, L * 0.36, lr, lr * 1.1), body - lr * 0.5), Math.max(2, Math.min(k, lr * 2)));
    return d;
  };
}

function shelf(c: Ctx, rail: boolean): Field {
  const { L, W, H, e, k } = c;
  const t = Math.tan(clamp(c.incut, -25, 50) * (Math.PI / 180));
  const nt = 1 / Math.sqrt(1 + t * t);
  const yTop = W * 0.24;
  const lr = 0.4 + c.lip * H * 0.2;
  const gr = c.depth * Math.min(H * 0.32, W * 0.22);
  const by = W * 0.38;
  const rr = Math.min(by, H) * 0.85;
  return (x, y, z) => {
    let d: number;
    if (rail) {
      d = roundBox(x, y - yTop + by * 0.9, z, L / 2, by, H, rr);
    } else {
      // Crimp outline: tapered ellipse (depth 0) to a full-width bar (depth 1).
      const el = ellipsoid(x, y - yTop, z, L / 2, W * 0.74, H);
      d = c.depth > 0.01 ? el + (roundBox(x, y - yTop + W * 0.36, z, L / 2, W * 0.37, H, Math.min(W * 0.36, H) * 0.9) - el) * c.depth : el;
    }
    const plane = (y - yTop - (z - H) * t) * nt;
    d = smax(d, plane, e * 1.6);
    if (rail && gr > 0.3) d = smax(d, -capsuleX(x, y, z, -L * 0.42, L * 0.42, yTop + gr * 0.25, H * 0.48, gr), e);
    // The lip only lives where the body is: no needles past the ends.
    if (c.lip > 0.01) d = smin(d, Math.max(ellipsoid(x, y - yTop + lr * 0.35, z - H + lr * 1.05, L * (rail ? 0.47 : 0.36), lr, lr * 1.1), d - lr * 0.6), Math.max(1.5, Math.min(k, lr * 2)));
    return d;
  };
}

function sloper(c: Ctx): Field {
  const { L, W, H, e } = c;
  const phi = clamp(40 + c.incut, 5, 85) * (Math.PI / 180);
  const sp = Math.sin(phi);
  const cp = Math.cos(phi);
  const support = Math.sqrt((W * 0.5 * sp) ** 2 + (H * 1.12 * cp) ** 2) - H * 0.12 * cp;
  const dP = support * (0.9 - 0.22 * c.depth);
  const R = Math.max(L, W) * 0.9;
  const off = dP + R - c.depth * H * 0.12;
  const sy = sp * off;
  const sz = cp * off;
  return (x, y, z) => {
    let d = ellipsoid(x, y, z + H * 0.12, L / 2, W / 2, H * 1.12);
    d = smax(d, y * sp + z * cp - dP, e * 2);
    if (c.depth > 0.01) d = smax(d, -(len3(x, y - sy, z - sz) - R), e);
    return d;
  };
}

function pinch(c: Ctx): Field {
  const { L, W, H, e, k } = c;
  const R = H * 1.1;
  const off = W * 0.5 + R - c.depth * W * 0.24;
  const crest = W * 0.32 * c.lip + 0.5;
  return (x, y, z) => {
    let d = ellipsoid(x, y, z + 0.05 * H, L / 2, W / 2, H * 1.05);
    d = smin(d, ellipsoid(x, y, z, L * 0.58, Math.max(W * 1.15, 30), H * 0.28), k * 1.5);
    if (c.depth > 0.01) {
      d = smax(d, -(len3(x, y - off, z - H * 0.62) - R), e);
      d = smax(d, -(len3(x, y + off, z - H * 0.62) - R), e);
    }
    if (c.lip > 0.01) d = smin(d, capsuleX(x, y, z, -L * 0.28, L * 0.28, 0, H * 0.9 - crest * 0.5, crest), Math.min(k, crest * 1.5));
    return d;
  };
}

function pocket(c: Ctx): Field {
  const { L, W, H, e } = c;
  const n = Math.round(clamp(c.pockets, 1, 3));
  const pr = clamp(0.1 * W + 4, 6, 12) * (n === 1 ? 0.9 : 1);
  const b = clamp(c.incut, -15, 45) * (Math.PI / 180);
  const zEnd = Math.max(4 + pr, H * (0.82 - 0.55 * c.depth));
  const z0 = H * 1.3;
  const y0 = W * 0.2;
  const run = (z0 - zEnd) / Math.cos(b);
  const y1 = y0 - Math.sin(b) * run;
  const xs = Array.from({ length: n }, (_, i) => (i - (n - 1) / 2) * pr * 2.6);
  return (x, y, z) => {
    let d = ellipsoid(x, y + 0.02 * W, z + 0.08 * H, L / 2, W / 2, H * 1.08);
    for (const xi of xs) d = smax(d, -capsule(x, y, z, xi, y0, z0, xi, y1, zEnd, pr), e);
    return d;
  };
}

function loop(c: Ctx): Field {
  const { L, W, H, e, k } = c;
  const r = clamp(W * 0.24, 5, 18);
  const fr = clamp(W * 0.5, 10, 34);
  const fh = Math.max(9, r * 1.4);
  const s = c.posts > 0 ? c.posts : Math.max(20, L - 2 * fr);
  const zb = r * 0.6;
  const top = Math.max(zb + 2, H - r);
  const n = 1 / (1 + 3 * c.depth);
  const N = 22;
  const px: number[] = [];
  const pz: number[] = [];
  for (let i = 0; i <= N; i++) {
    const th = Math.PI * (1 - i / N);
    const co = Math.cos(th);
    const si = Math.sin(th);
    px.push((s / 2) * Math.sign(co) * Math.abs(co) ** n);
    pz.push(zb + (top - zb) * Math.abs(si) ** n);
  }
  const tee = c.posts <= 0;
  const gr = r * (0.25 + 0.5 * c.lip);
  const gz = top - r - gr * (1 - 0.55 * c.lip);
  const fw = clamp(s * 0.16, 13, 22);
  return (x, y, z) => {
    let bar = Infinity;
    for (let i = 0; i < N; i++) bar = Math.min(bar, capsule(x, y * 0.9, z, px[i], 0, pz[i], px[i + 1], 0, pz[i + 1], r));
    let d = bar;
    d = smin(d, ellipsoid(x - s / 2, y, z, fr, W / 2, fh), k);
    d = smin(d, ellipsoid(x + s / 2, y, z, fr, W / 2, fh), k);
    if (tee) d = smin(d, capsule(x, y, z, 0, 0, 0, 0, 0, top, Math.max(W * 0.3, r * 1.1, c.recess + 4), r * 0.9), k);

    if (c.lip > 0.02) for (let i = 0; i < 4; i++) d = smax(d, -(len3(x - (i - 1.5) * fw, y, z - gz) - gr), e * 0.6);
    return d;
  };
}

function horn(c: Ctx): Field {
  const { L, W, H, k } = c;
  const tilt = clamp(c.incut, -20, 60) * (Math.PI / 180);
  const rb = Math.min(L, W) * 0.2;
  const rk = rb * (0.7 + c.lip * 0.9);
  const hc = Math.max(5, (H - rk) / Math.cos(tilt));
  const ty = Math.sin(tilt) * hc;
  const tz = Math.cos(tilt) * hc;
  // The column rises from the upper part of a broad foot, leaving the lower part of the
  // foot clear for the bolt.
  const by = W * 0.3;
  return (x, y, z) => {
    let d = ellipsoid(x, y, z, L / 2, W / 2, H * 0.36);
    d = smin(d, capsule(x, y, z, 0, by, 0, 0, by + ty, tz, rb, rb * 0.62), k * 1.2);
    if (c.lip > 0.01) d = smin(d, ellipsoid(x, y - by - ty, z - tz, rk * 1.15, rk, rk * 0.9), k * 0.7);
    return d;
  };
}

// ---------------------------------------------------------------- mounting

export interface Site {
  x: number;
  y: number;
  kind: "main" | "antispin";
}

export interface BoltReport extends Site {
  /** Top of the solid column under the bolt (mm above the wall); 0 when it misses. */
  column: number;
  /** Where the head bears (counterbore / countersink). */
  seat: number;
  /** Material the bolt passes through (counterbore/countersink/through) or thread depth (insert). */
  grip: number;
  style: HoleStyle | "antispin" | "pin";
  /** Hole radii for drawing: shaft, head recess. */
  r: number;
  rHead: number;
  /** Washer under the head: outer diameter and thickness (0 = none). */
  washer: [number, number];
}

/** Effective bolt spacing for the pattern (the automatic value depends on the archetype). */
export function spacingFor(p: HandleParams): [number, number] {
  const auto = p.archetype === "rail" ? Math.round(p.length * 0.62) : p.archetype === "loop" ? Math.round(Math.max(20, p.length - 2 * Math.min(34, Math.max(10, p.width * 0.5)))) : p.pattern === "triple" ? Math.round(Math.min(p.length, p.width) * 0.5) : Math.round(p.length * 0.5);
  const sx = p.spacing > 0 ? p.spacing : auto;
  const sy = p.spacingY > 0 ? p.spacingY : Math.round(p.width * 0.45);
  return [sx, sy];
}

export function boltSites(p: HandleParams): Site[] {
  const [ax, ay] = anchorFor(p);
  const ox = ax + p.offsetX;
  const oy = ay + p.offsetY;
  const [sx, sy] = spacingFor(p);
  const pts: [number, number][] = [];
  switch (p.pattern) {
    case "single":
      pts.push([0, 0]);
      break;
    case "double":
      pts.push([-sx / 2, 0], [sx / 2, 0]);
      break;
    case "triple": {
      const R = sx / Math.sqrt(3);
      for (const a of [90, 210, 330]) pts.push([R * Math.cos((a * Math.PI) / 180), R * Math.sin((a * Math.PI) / 180)]);
      break;
    }
    case "quad":
      pts.push([-sx / 2, -sy / 2], [sx / 2, -sy / 2], [sx / 2, sy / 2], [-sx / 2, sy / 2]);
      break;
  }
  const sites: Site[] = pts.map(([x, y]) => ({ x: x + ox, y: y + oy, kind: "main" }));
  if (p.antiSpin) {
    const da = clamp(0.3 * Math.min(p.length, p.width), 14, 32);
    const a = (p.antiSpinAngle * Math.PI) / 180;
    sites.push({ x: sites[0].x + da * Math.cos(a), y: sites[0].y + da * Math.sin(a), kind: "antispin" });
  }
  return sites;
}

interface Hole extends BoltReport {
  rc: number;
  rcb: number;
  depth: number;
}

function holeField(holes: Hole[]): Field {
  const S = Math.SQRT1_2;
  return (x, y, z) => {
    let hd = Infinity;
    for (const h of holes) {
      const q = Math.hypot(x - h.x, y - h.y);
      let d: number;
      switch (h.style) {
        case "counterbore":
          d = Math.min(q - h.rc, Math.max(q - h.rcb, h.seat - z));
          break;
        case "countersink":
        case "antispin":
          d = Math.min(q - h.rc, Math.max((q - h.rc - (z - h.seat)) * S, q - h.rcb));
          break;
        case "insert":
        case "pin":
          d = Math.max(q - h.rc, z - h.depth);
          break;
        default:
          d = q - h.rc;
      }
      if (d < hd) hd = d;
    }
    return hd;
  };
}

/** Walk up the column at (x, y): top of the first solid run, and whether more material hangs above it. */
function column(f: Field, x: number, y: number, zMax: number): { top: number; above: boolean } {
  if (f(x, y, 0.3) >= 0) return { top: 0, above: false };
  let z = 0.3;
  const dz = 0.35;
  while (z < zMax && f(x, y, z) < 0) z += dz;
  const top = z;
  let above = false;
  for (; z < zMax; z += dz * 2)
    if (f(x, y, z) < 0) {
      above = true;
      break;
    }
  return { top, above };
}

// ---------------------------------------------------------------- the handle

export interface Built {
  /** The finished part (holes included). */
  field: Field;
  /** The body before the bolt holes. */
  pre: Field;
  min: [number, number, number];
  max: [number, number, number];
  /** How much faster than 1 mm/mm the field can change (for skipping empty space safely). */
  lipschitz: number;
  /** Amplitude of fine detail not covered by the Lipschitz bound. */
  slack: number;
  /** Finger pocket under the lower edge: gap off the panel, reach under the lip, thinnest lip (mm). */
  undercling?: { gap: number; reach: number; lip: number; stress: number; sf: number };
  /** A cheap lower bound of the field (base shape minus the most stone the detail can add), for bounds. */
  outer: Field;
  /** Lipschitz bound of `outer`. */
  outerLipschitz: number;
  bolts: BoltReport[];
  warnings: string[];
  notes: string[];
}

export interface BuildOpts {
  /** Smallest relief wavelength worth computing (about two mesh cells), mm. */
  minFeature?: number;
  /** Also drop the surface grain (`texture`) when it is finer than `minFeature`: a smooth part
   * meshed finer than its detail (export --detail). Off by default, so meshes stay as they were. */
  smoothGrain?: boolean;
}

export function buildHandle(p: HandleParams, opts: BuildOpts = {}): Built {
  const L = p.length;
  const W = p.width;
  const H = p.height;
  const [sx] = spacingFor(p);
  const posts = p.archetype === "loop" && p.pattern !== "single" ? sx : 0;
  const b0 = BOLTS[p.bolt];
  const recess = p.hole === "counterbore" ? Math.max(b0.head, washerOf(p)[0]) / 2 + 1 : p.hole === "countersink" ? b0.csk / 2 : b0.clear / 2;
  // Only the jug's cavity goes past 1 (a bucket); the other archetypes keep 0..1.
  const ctx: Ctx = { L, W, H, e: p.edge, k: p.blend, incut: p.incut, lip: p.lip, depth: p.archetype === "jug" ? p.depth : Math.min(p.depth, 1), pockets: p.pockets, posts, recess };
  const shape: Field = (() => {
    switch (p.archetype) {
      case "jug":
        return jug(ctx);
      case "crimp":
        return shelf(ctx, false);
      case "rail":
        return shelf(ctx, true);
      case "sloper":
        return sloper(ctx);
      case "pinch":
        return pinch(ctx);
      case "pocket":
        return pocket(ctx);
      case "loop":
        return loop(ctx);
      case "horn":
        return horn(ctx);
    }
  })();

  // Space-bending controls, applied to the point before the shape sees it.
  const seed = p.seed | 0;
  const warp = p.warp;
  const ws = 1 / p.warpScale;
  const bendA = p.bend * W * 0.6;
  const invHL2 = 1 / ((L / 2) * (L / 2));
  const tanLean = Math.tan((p.lean * Math.PI) / 180);
  const twist = (p.twist * Math.PI) / 180;
  const zc = H * 0.4;
  const asym = p.asym;
  const base0: Field = (x, y, z) => {
    let px = x;
    let py = y;
    let pz = z;
    if (warp > 0) {
      const nx = x * ws;
      const ny = y * ws;
      const nz = z * ws;
      px += warp * noise3(nx, ny, nz, seed + 11);
      py += warp * noise3(nx, ny, nz, seed + 23);
      pz += warp * 0.7 * smoothstep(-2, 10, z) * noise3(nx, ny, nz, seed + 37);
    }
    if (bendA !== 0) py -= bendA * px * px * invHL2;
    if (tanLean !== 0) py -= pz * tanLean;
    if (twist !== 0) {
      const a = twist * clamp(px / L, -0.6, 0.6) * smoothstep(0, H * 0.6, pz);
      const c = Math.cos(a);
      const s = Math.sin(a);
      const yy = py;
      const zz = pz - zc;
      py = c * yy + s * zz;
      pz = -s * yy + c * zz + zc;
    }
    let sc = 1;
    if (asym !== 0) {
      sc = 1 + asym * 0.45 * clamp(px / (L / 2), -1, 1);
      py /= sc;
      pz /= sc;
    }
    return shape(px, py, pz) * Math.min(sc, 1);
  };

  // Overhang: the stone's own lower edge lifted off the panel. Points in a band along the lower
  // edge of the footprint sample the stone `lift` lower down, so that band (top and underside
  // alike) stands off the panel; the stone's flat back, lifted, becomes the roof of the finger
  // pocket. The lift is 0 at a hinge line `reach` inside the edge (and at the ends), rising to
  // `gap` at the edge; the bolt column above the hinge does not move.
  let pitch: null | { reach: number; gap: number; half: number; q: number; bulk: number; rr: number; seat: number; tilt: number; fade: number; arch: number; edge: Float64Array; x0: number; dx: number; grad: number } = null;
  if (p.overhang > 0) {
    const reach = p.overhang * Math.min(0.45 * W, 40);
    const gap = p.overhangGap;
    const half = Math.max(10, (L / 2) * p.overhangSpan);
    const q = 1 + 2 * p.overhangRoof;
    // The lower edge of the footprint along the hold, at the panel.
    const n = 41;
    const x0 = -half;
    const dx = (2 * half) / (n - 1);
    const edge = new Float64Array(n).fill(NaN);
    for (let i = 0; i < n; i++) {
      const x = x0 + i * dx;
      for (let y = -W * 1.5; y < W; y += 0.5)
        if (base0(x, y, 1) < 0) {
          edge[i] = y;
          break;
        }
    }
    // Fill the misses from the middle out, and keep the hinge line gentle (slope ≤ 1) so the
    // lift never changes faster than the stone can follow.
    const mid = (n - 1) / 2;
    if (!Number.isFinite(edge[mid])) edge[mid] = 0;
    for (let i = mid + 1; i < n; i++) edge[i] = Math.min(Number.isFinite(edge[i]) ? edge[i] : Infinity, edge[i - 1] + dx);
    for (let i = mid - 1; i >= 0; i--) edge[i] = Math.min(Number.isFinite(edge[i]) ? edge[i] : Infinity, edge[i + 1] + dx);
    // |∇lift|: the roof profile's steepest slope (max of d/dt [1 − (1 − smoothstep t)^q] ≈ 1.5 + 0.45·(q − 1),
    // times gap/reach), along a hinge line of slope ≤ 1 (×√2), and the taper at the ends.
    const tilt = p.overhangTilt;
    const fade = Math.max(8, H * 0.3);
    // ...and the top's fade, which stretches z by up to 1 + (1 − tilt)·gap/fade.
    const grad = (((1.5 + 0.45 * (q - 1)) * gap) / reach) * Math.SQRT2 + (1.8 * gap) / half + ((1 - tilt) * gap) / fade;
    pitch = { reach, gap, half, q, bulk: p.overhangBulk, rr: Math.min(6, gap * 0.4), seat: Math.min(4, gap * 0.25), tilt, fade, arch: p.overhangArch, edge, x0, dx, grad };
  }
  const liftAt = (x: number, y: number): number => {
    const o = pitch!;
    const ux = x / o.half;
    if (ux <= -1 || ux >= 1) return 0;
    const fi = clamp((x - o.x0) / o.dx, 0, o.edge.length - 1.000001);
    const i = Math.floor(fi);
    const e = o.edge[i] + (o.edge[i + 1] - o.edge[i]) * (fi - i);
    const t = (e + o.reach - y) / o.reach;
    if (t <= 0) return 0;
    const s = smoothstep(0, 1, t);
    // An arch along the hold, easing down to the panel at the ends. `arch` 1: full lift through the
    // middle (1 − smoothstep(0.15, 1, |u|)); 0: a round arch, (1 − u²)², lifting most at the centre
    // (the overhang5 sheet). A flat plateau would read as a boxy slot.
    const round = (1 - ux * ux) * (1 - ux * ux);
    const wx = round * (1 - o.arch) + (1 - smoothstep(0.15, 1, Math.abs(ux))) * o.arch;
    return o.gap * (1 - Math.pow(1 - s, o.q)) * wx;
  };
  const body0: Field = !pitch
    ? base0
    : (x, y, z) => {
        const o = pitch!;
        const l = liftAt(x, y);
        if (l <= 0) return base0(x, y, z);
        const w = l / o.gap;
        // The lifted stone, a little fuller as it leaves the panel. Below its old back the
        // footprint runs straight down to the panel...
        // The top rises only `tilt` of the lift: the shift fades from l at the old back to tilt·l
        // over `fade`, so the lifted band thins a little instead of growing a crest.
        const k = o.tilt + (1 - o.tilt) * Math.exp(-Math.max(z - l, 0) / o.fade);
        const d = base0(x, y, Math.max(z - l * k, 0)) - o.bulk * w;
        // ...except under the pocket's roof, which only opens where the lift is more than `seat`:
        // a stone lifted a millimetre would leave a hairline slit (ragged in a mesh) under its sides.
        const roof = l > o.seat ? ((l - o.seat) * o.gap) / (o.gap - o.seat) : 0;
        return roof > 0 ? smax(d, roof - z, (o.rr * roof) / o.gap) : d;
      };

  // Undercling: a flat-roofed finger pocket along the lower edge of the footprint, between
  // the panel and an overhanging lip, so the fingers hook up underneath to lift. The hook
  // raises the roof deeper inside, so the lip edge hangs down in front of the fingertips.
  let undercling: null | { yb: number; reach: number; gap: number; rx: number; rr: number; rise: number; lip: number; out: number } = null;
  if (pitch) {
    // Not a brow: only the region the strength check walks (and the bolts keep clear of).
    const yb = pitch.edge[(pitch.edge.length - 1) / 2];
    // The pocket opens only where the lift passes `seat`, a little way out from the hinge:
    // that is how far in the bolt's head recess has to keep clear of.
    const o = pitch;
    let lo = 0;
    let hi = 1;
    for (let i = 0; i < 30; i++) {
      const t = (lo + hi) / 2;
      if (o.gap * (1 - Math.pow(1 - smoothstep(0, 1, t), o.q)) < o.seat) lo = t;
      else hi = t;
    }
    undercling = { yb, reach: o.reach * (1 - lo), gap: o.gap, rx: o.half * 0.8, rr: 0, rise: 0, lip: 0, out: 0 };
  } else if (p.undercut > 0) {
    let yb = 0;
    while (yb > -W * 1.5 && body0(0, yb, 1) < 0) yb -= 0.5;
    const reach = p.undercut * Math.min(0.34 * W, 32);
    const gap = p.undercutGap;
    // The brow projects a little past the old edge, so it reads as an overhang from the front.
    undercling = { yb, reach, gap, rx: L * 0.36, rr: Math.min(gap * 0.6, reach * 0.45, 8), rise: p.undercutHook * Math.min(8, gap * 0.5), lip: p.undercutLip, out: reach * 0.3 };
  }
  // The bolt's washer seat keeps clear of the pocket: move the pattern up the wall if needed.
  const b00 = BOLTS[p.bolt];
  const recess0 = p.hole === "counterbore" ? Math.max(b00.head, washerOf(p)[0]) / 2 + 1 : p.hole === "countersink" ? b00.csk / 2 : b00.clear / 2;
  let pb = p;
  if (undercling) {
    const lowest = Math.min(...boltSites(p).filter((s) => s.kind === "main").map((s) => s.y));
    const shift = undercling.yb + undercling.reach + recess0 + 4 - lowest;
    if (shift > 0) pb = { ...p, offsetY: p.offsetY + shift };
  }

  // Lumps and dimples: seeded points near the surface of the bare body.
  const r = rng(seed * 7 + 3);
  const xr = (posts ? Math.max(L, posts + W) : L) / 2;
  const lumps: number[] = [];
  const lumpMax = p.lumpSize * Math.min(L, W, 2 * H) * 0.38;
  for (let i = 0; i < p.lumps; i++) {
    const rad = lumpMax * (0.45 + 0.55 * r());
    for (let tries = 0; tries < 60; tries++) {
      const x = (r() * 2 - 1) * xr * 0.9;
      const y = (r() * 2 - 1) * W * 0.5;
      const z = H * (0.1 + 0.85 * r());
      const d = body0(x, y, z);
      if (d > -rad * 0.55 && d < rad * 0.15 && z > rad * 0.25) {
        lumps.push(x, y, z, rad);
        break;
      }
    }
  }
  const dimples: number[] = [];
  const dimMax = clamp(Math.min(L, W) * 0.07, 2.5, 9);
  for (let i = 0; i < p.dimples; i++) {
    const rad = dimMax * (0.6 + 0.6 * r());
    for (let tries = 0; tries < 60; tries++) {
      const x = (r() * 2 - 1) * xr;
      const y = (r() * 2 - 1) * W * 0.55;
      const z = H * (0.15 + 0.9 * r());
      const d = body0(x, y, z);
      if (d > -rad * 0.1 && d < rad * 0.4 && z > rad + 2) {
        dimples.push(x, y, z, rad);
        break;
      }
    }
  }

  const blend = p.blend;
  const tex = opts.smoothGrain && p.grain < (opts.minFeature ?? 1) ? 0 : p.texture;
  const gs = 1 / p.grain;
  // Bolted loop posts: a pillar at each bolt, in unwarped space so it stays on the bolt,
  // thick enough for the head recess and its wall.
  const pillars = posts && p.archetype === "loop" ? boltSites(pb).filter((s) => s.kind === "main") : [];
  const pr = recess + 4;
  const pTop = Math.max(8, (H - clamp(W * 0.24, 5, 18)) * 0.8);
  const formOf = (body: Field): Field => (x, y, z) => {
    let d = body(x, y, z);
    for (const s of pillars) d = smin(d, capsule(x, y, z, s.x, s.y, 0, s.x, s.y, pTop, pr, pr * 0.85), blend);
    for (let i = 0; i < lumps.length; i += 4) {
      const ld = len3(x - lumps[i], y - lumps[i + 1], z - lumps[i + 2]) - lumps[i + 3];
      if (ld < d + blend) d = smin(d, ld, blend);
    }
    for (let i = 0; i < dimples.length; i += 4) {
      const dd = len3(x - dimples[i], y - dimples[i + 1], z - dimples[i + 2]) - dimples[i + 3];
      if (dd < -d + dimples[i + 3]) d = smax(d, -dd, dimples[i + 3] * 0.6);
    }
    if (undercling && !pitch) {
      const u = undercling;
      // The brow: a rounded bar along the lower edge, at the pocket's roof, melted into the hold.
      const ry = (u.reach + u.out) / 2 + 2;
      d = smin(d, ellipsoid(x, y - (u.yb + (u.reach - u.out) / 2), z - (u.gap + u.lip / 2), u.rx * 1.08, ry, u.lip / 2 + 1.5), blend * 0.9);
      // A box from below the edge to `reach` inside it, `gap` tall, its inner corners rounded.
      const hy = (u.reach + 24) / 2;
      let pocket = roundBox(x, y - (u.yb + u.reach - hy), z, u.rx, hy + u.out, u.gap, u.rr);
      if (u.rise > 0) pocket = smin(pocket, ellipsoid(x, y - (u.yb + u.reach * 0.62), z - u.gap, u.rx * 0.92, u.reach * 0.42, u.rise + 0.5), u.rr * 0.8);
      d = smax(d, -pocket, Math.min(3, u.gap * 0.25));
    }
    return d;
  };
  const form = formOf(body0);
  // For bounds only: the overhang's lift bends space hard (a large Lipschitz bound, so `tighten`
  // could not shrink the box). The lifted stone lies inside the stone swept up by 0..gap, which
  // five unbent copies bound to within formLip·gap/8 (and they keep the unbent stone's bound).
  const sweep: Field | null = pitch
    ? (() => {
        const o = pitch;
        const pad = o.bulk + (1.5 + (4 * warp) / p.warpScale + Math.abs(tanLean) + (Math.abs(twist) * H) / L + (Math.abs(p.bend) * 2 * W) / L) * (o.gap / 8);
        return (x, y, z) => {
          let d = base0(x, y, z);
          for (let i = 1; i <= 4; i++) d = Math.min(d, base0(x, y, Math.max(z - (o.gap * i) / 4, 0)));
          return d - pad;
        };
      })()
    : null;
  const formOuter = sweep ? formOf(sweep) : form;

  // Natural rock: fracture and weathering of the form, then relief and erosion as a displacement.
  // Keep-out for the joints: a wall round every bolt's head recess, up to about where the head sits.
  const keep = boltSites(pb).map((s) => ({ x: s.x, y: s.y, r: (s.kind === "main" ? recess : ANTI_SPIN.csk / 2) + 4, z: H * 0.55 }));
  // ...and nowhere near the undercling's brow: it is the part that carries the load.
  if (undercling && !pitch) for (let f = -0.8; f <= 0.81; f += 0.2) keep.push({ x: f * undercling.rx, y: undercling.yb - undercling.out * 0.6, r: 2, z: undercling.gap + undercling.lip });
  // ...nor through the lifted lip of an overhang.
  if (pitch) for (let f = -0.8; f <= 0.81; f += 0.2) keep.push({ x: f * pitch.half, y: pitch.edge[(pitch.edge.length - 1) / 2] + pitch.reach * 0.3, r: 2, z: pitch.gap + 10 });
  // A horn's column stands in the upper part of its foot, leaning further up the wall.
  const axis: [number, number] = p.archetype === "horn" ? [0, W * 0.3 + Math.sin((clamp(p.incut, -20, 60) * Math.PI) / 180) * H * 0.3] : [0, 0];
  const rock = rockLayer(p, form, [posts ? Math.max(L, posts + W) : L, W, H], r, Math.max(0.5, opts.minFeature ?? 1), keep, axis);
  const reach = rock.amplitude + tex + 1;
  const pre: Field = (x, y, z) => {
    let d = rock.fracture(form(x, y, z), x, y, z);
    // Far from the surface the detail cannot change the sign: skip it (and stay a lower bound).
    if (d > reach) return Math.max(d - rock.amplitude - tex, -z);
    if (d < -reach) return Math.max(d + rock.amplitude + tex, -z);
    d -= rock.detail(x, y, z);
    if (tex > 0 && d < tex * 3 && d > -tex * 3) d += tex * fbm3(x * gs, y * gs, z * gs, seed + 59, 3) * smoothstep(0.3, 2.5, z);
    return Math.max(d, -z);
  };

  // Bounds: the archetype's box plus everything the modifiers can push out.
  const m = rock.margin + (pitch ? pitch.gap + pitch.bulk : 0) + warp * 1.3 + lumpMax + Math.abs(bendA) + H * Math.abs(tanLean) + Math.abs(Math.sin(twist)) * H * 0.7 + tex * 2 + 6;
  const zTop = (p.archetype === "horn" ? H * 1.1 : H * 1.15) * (1 + Math.max(0, asym) * 0.45);
  const xHalf = Math.max(L / 2, posts ? posts / 2 + Math.min(34, Math.max(10, W * 0.5)) : 0) * (1 + Math.abs(asym) * 0.1);
  const min: [number, number, number] = [-xHalf - m, -W * 0.7 - m, -2];
  const max: [number, number, number] = [xHalf + m, W * 0.7 + m + (p.archetype === "horn" ? H * Math.max(0, Math.sin((p.incut * Math.PI) / 180)) : 0), zTop + m];
  const formLip = 1.5 + (4 * warp) / p.warpScale + Math.abs(tanLean) + (Math.abs(twist) * H) / L + (Math.abs(p.bend) * 2 * W) / L;
  // The overhang samples the stone at z − lift(x, y): stretch by up to 1 + |∇lift|, plus the bulk's own slope.
  const lipschitz = (pitch ? formLip * (1 + pitch.grad) + (pitch.bulk * pitch.grad) / pitch.gap : formLip) + rock.lipschitz;
  const slack = rock.slack + tex;
  const outerLipschitz = (pitch ? formLip : lipschitz - rock.lipschitz);
  const outer: Field = (x, y, z) => Math.max(rock.fracture(formOuter(x, y, z), x, y, z) - rock.outward - tex, -z);

  // Bolts: find the column under each, settle the head seat, cut the holes.
  const bolt = BOLTS[p.bolt];
  const warnings: string[] = [];
  const notes: string[] = [];
  const holes: Hole[] = [];
  const sites = boltSites(pb);
  sites.forEach((s, i) => {
    const name = s.kind === "antispin" ? "the anti-spin screw" : sites.filter((t) => t.kind === "main").length > 1 ? `bolt ${i + 1}` : "the bolt";
    const col = column(pre, s.x, s.y, max[2]);
    const top = col.top;
    if (top <= 0) {
      warnings.push(`${cap(name)} misses the hold: there is no material under it. Move the pattern or change the spacing.`);
      return;
    }
    if (s.kind === "antispin") {
      if (p.hole === "insert") {
        holes.push({ ...s, column: top, seat: 0, grip: ANTI_SPIN.pinDepth, style: "pin", r: ANTI_SPIN.pin / 2, rHead: ANTI_SPIN.pin / 2, washer: [0, 0], rc: ANTI_SPIN.pin / 2 + 0.1, rcb: 0, depth: ANTI_SPIN.pinDepth });
      } else {
        const rc = ANTI_SPIN.clear / 2;
        const rcb = ANTI_SPIN.csk / 2;
        const seat = Math.max(2, top - (rcb - rc) - 1.5);
        holes.push({ ...s, column: top, seat, grip: seat, style: "antispin", r: rc, rHead: rcb, washer: [0, 0], rc, rcb, depth: 0 });
        if (col.above) warnings.push(`Material overhangs the anti-spin screw; its countersink cuts through it.`);
      }
      return;
    }
    const rc = bolt.clear / 2;
    if (p.hole === "insert") {
      const depth = bolt.insertDepth;
      holes.push({ ...s, column: top, seat: 0, grip: depth, style: "insert", r: bolt.insert / 2, rHead: bolt.insert / 2, washer: [0, 0], rc: bolt.insert / 2, rcb: 0, depth });
      if (top < depth + 2) warnings.push(`${cap(name)}: the ${bolt.insertDepth} mm insert needs ${(depth + 2).toFixed(0)} mm of material, the column is ${top.toFixed(1)} mm.`);
      return;
    }
    if (p.hole === "through") {
      holes.push({ ...s, column: top, seat: top, grip: top, style: "through", r: rc, rHead: bolt.head / 2, washer: [0, 0], rc, rcb: 0, depth: 0 });
      return;
    }
    const csk = p.hole === "countersink";
    const washer = washerOf(p);
    const rcb = csk ? bolt.csk / 2 : Math.max(bolt.head, washer[0]) / 2 + 1;
    const need = csk ? rcb - rc : bolt.headH + washer[1];
    const seat = p.seat > 0 ? p.seat : clamp(Math.min(top - need - 3, top * 0.55), 4, Math.max(4, top));
    holes.push({ ...s, column: top, seat, grip: seat, style: csk ? "countersink" : "counterbore", r: rc, rHead: rcb, washer, rc, rcb, depth: 0 });
    if (seat < 5) warnings.push(`${cap(name)}: only ${seat.toFixed(1)} mm of material under the head.`);
    if (seat + need > top + 0.5) warnings.push(`${cap(name)}'s head stands proud: it needs ${need.toFixed(0)} mm above the ${seat.toFixed(1)} mm seat, the column is ${top.toFixed(1)} mm.`);
    if (col.above) warnings.push(`Material overhangs ${name}; the head recess cuts through it (move the pattern to clear the lip).`);
    // The head should bear on material all round, not on a thin rim.
    let open = 0;
    for (let a = 0; a < 8; a++) if (column(pre, s.x + (rcb + 1.5) * Math.cos((a * Math.PI) / 4), s.y + (rcb + 1.5) * Math.sin((a * Math.PI) / 4), max[2]).top < seat) open++;
    if (open >= 2) warnings.push(`${cap(name)}'s head recess breaks out of the side of the hold (${open} of 8 sides have less than ${seat.toFixed(0)} mm of wall): move it inward, lower the seat or use a smaller bolt.`);
    // Stone rising beside the axis, above the surface there, would be cut into a slot by the
    // recess (and would block the hex key): the head needs a clear, straight way in.
    let slot = 0;
    for (const rr of [0.5, 0.92])
      for (let a = 0; a < 8; a++) {
        const qx = s.x + rcb * rr * Math.cos((a * Math.PI) / 4);
        const qy = s.y + rcb * rr * Math.sin((a * Math.PI) / 4);
        for (let z = top + 3; z < max[2]; z += 1)
          if (pre(qx, qy, z) < 0) {
            slot = Math.max(slot, z - top);
            break;
          }
      }
    // A sloping surface rises on one side of any counterbore; only a rise steeper than 45°
    // on average (more than the recess radius) is a ridge or a column beside the bolt.
    if (slot > rcb + 4) warnings.push(`Stone rises beside ${name}, above its head recess: the recess would cut a slot through it (and block the hex key). Move the bolt off the ridge or into a flatter spot.`);
  });

  const mains = holes.filter((h) => h.kind === "main");
  if (mains.length) {
    const g = mains.map((h) => h.grip);
    const lo = Math.min(...g);
    const hi = Math.max(...g);
    const span = lo === hi ? `${lo.toFixed(0)} mm` : `${lo.toFixed(0)}–${hi.toFixed(0)} mm`;
    if (p.hole === "insert") notes.push(`${bolt.label} insert ${bolt.insert} mm × ${bolt.insertDepth} mm from the back: bolt from inside the panel, length = panel + up to ${(bolt.insertDepth - 1).toFixed(0)} mm.`);
    else {
      const w = washerOf(p);
      const wtxt = w[0] ? ` on a ${w[0]} mm ${p.washer === "large" ? "DIN 9021" : "DIN 125"} washer` : "";
      notes.push(`${bolt.label} ${p.hole === "countersink" ? "countersunk" : p.hole === "through" ? "through" : "socket cap"} bolt${mains.length > 1 ? "s" : ""}${wtxt}: ${span} through the hold, plus the panel and nut.`);
    }
  }
  if (p.archetype === "loop" && posts) {
    const r0 = clamp(W * 0.24, 5, 18);
    const clear = H - 2 * r0 - r0 * 0.6;
    notes.push(`Finger clearance under the bar ≈ ${clear.toFixed(0)} mm.`);
    if (clear < 22) warnings.push(`Only ≈${clear.toFixed(0)} mm of finger room under the bar; 25 mm or more is comfortable.`);
  }

  // Undercling strength: walk the pocket on a few lines along the hold; the lip over the
  // pocket is a cantilever of unreinforced concrete, so report its thinnest section.
  let underclingReport: Built["undercling"] = undefined;
  if (undercling) {
    const u = undercling;
    // A cantilever breaks at its root, not at its rounded nose: take the lip's section half
    // way in and at the back of the pocket, on three lines along the hold.
    let lip = Infinity;
    let reachMax = 0;
    let gapMin = Infinity;
    for (const xf of [-0.5, 0, 0.5]) {
      const x = xf * u.rx;
      const line: { y: number; t: number; roof: number }[] = [];
      for (let y = u.yb - u.out - 6; y < u.yb + u.reach + u.out + 4; y += 1) {
        if (pre(x, y, 0.6) < 0) {
          if (line.length) break; // the pocket ends here (back wall)
          continue; // not under the hold yet
        }
        // Roof: the first solid at least 1 mm thick (grain specks do not count).
        let z = 0.6;
        while (z < max[2] && !(pre(x, y, z) < 0 && pre(x, y, z + 1) < 0)) z += 0.5;
        if (z >= max[2]) continue; // in front of the hold: open air
        const roof = z;
        while (z < max[2] && pre(x, y, z) < 0) z += 0.5;
        line.push({ y, t: z - roof, roof });
      }
      if (line.length < 2) continue;
      const span = line[line.length - 1].y - line[0].y;
      const mid = line[Math.floor(line.length / 2)];
      // Root: the deepest section still at finger height (the back corner is a fillet).
      const roofMid = mid.roof;
      const root = [...line].reverse().find((l) => l.roof >= roofMid * 0.7) ?? mid;
      lip = Math.min(lip, mid.t, root.t);
      reachMax = Math.max(reachMax, span);
      // Finger gap: the roof over the middle third (the nose and the back corner are rounded).
      const midRoofs = line.slice(Math.floor(line.length / 3), Math.ceil((2 * line.length) / 3)).map((l) => l.roof);
      gapMin = Math.min(gapMin, ...midRoofs);
    }
    if (Number.isFinite(lip)) {
      // Bending at the lip root: a 200 N lift (about 20 kg on this handle) with the fingertips
      // half way in, across the pocket's width, against plain concrete's modulus of rupture
      // (0.62·√f'c ≈ 3.4 MPa for 30 MPa concrete). σ = 6·F·a / (b·t²), in N and mm → MPa.
      const width = 2 * u.rx * 0.8;
      const stress = (6 * LIFT_N * (reachMax / 2)) / (width * lip * lip);
      const sf = RUPTURE_MPA / stress;
      underclingReport = { gap: gapMin, reach: reachMax, lip, stress, sf };
      notes.push(`Undercling: ${gapMin.toFixed(0)} mm finger gap, ${reachMax.toFixed(0)} mm reach under a ${lip.toFixed(0)} mm lip; ${stress.toFixed(1)} MPa at its root lifting 20 kg (safety ×${sf.toFixed(1)} on plain concrete).`);
      if (lip < 12) warnings.push(`The undercling lip is only ${lip.toFixed(0)} mm thick: too thin to cast well in concrete (keep it 12 mm or more).`);
      if (sf < 2) warnings.push(`The undercling lip would see ${stress.toFixed(1)} MPa lifting 20 kg (safety ×${sf.toFixed(1)}): thicken it or shorten the reach.`);
      if (gapMin < 11) warnings.push(`The undercling gap is only ${gapMin.toFixed(0)} mm: tight for fingertips (12–18 mm is comfortable).`);
    } else warnings.push("The undercling pocket missed the hold (nothing overhangs it).");
  }

  const hf = holes.length ? holeField(holes) : null;
  const field: Field = hf ? (x, y, z) => Math.max(pre(x, y, z), -hf(x, y, z)) : pre;
  return { field, pre, min, max, lipschitz, slack, outer, outerLipschitz, undercling: underclingReport, bolts: holes.map(({ rc: _a, rcb: _b, depth: _c, ...b }) => b), warnings, notes };
}

const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Lift assumed per handle for the undercling check (N, about 20 kg). */
const LIFT_N = 200;
/** Modulus of rupture of plain concrete, 0.62·√f'c for f'c = 30 MPa (ACI 318). */
const RUPTURE_MPA = 3.4;
