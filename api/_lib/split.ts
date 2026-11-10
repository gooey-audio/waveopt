// Halves and quarters for the hosted export: a port of
// python/waveopt_studio/split.py (seam cuts at x = 0 and y = 0 through the
// throat axis, seam keys from `design.print.seam`, and a C4 check so
// rotationally symmetric bodies get identical quarters).
//
// Keys: `dowels` cuts sockets (pin radius + fit) through both faces before the
// split; `pegs` cuts a socket from the female face and unions a chamfered peg
// onto the male face after the split; `rail` does the same with a tongue and a
// closed groove along the seam section's spine, falling back to pegs on
// half-seams whose spine is too short.

import { zipSync } from "fflate";
import type { CrossSection, Manifold, Mat4 } from "manifold-3d";
import { type M3D, type Tier, buildSolid, extraFiles, stlBytes } from "./print.js";

type Seam = "x" | "y";
type Vec3 = [number, number, number];

/** Seam frames, row-major: u runs across the seam, v is the horn axis z, w the seam normal. */
const FRAMES: Record<Seam, number[][]> = {
  x: [
    [0, 1, 0],
    [0, 0, 1],
    [1, 0, 0],
  ],
  y: [
    [1, 0, 0],
    [0, 0, 1],
    [0, -1, 0],
  ],
};

export type SeamKey = "dowels" | "pegs" | "rail";
export const SEAM_KEYS: SeamKey[] = ["dowels", "pegs", "rail"];

/** `print.seam`, as in crates/horn-geometry/src/waveguide/design.rs. */
export interface SeamSettings {
  key: SeamKey;
  pin_diameter: number;
  pin_depth: number;
  per_side: number;
  fit: number;
  rail_width: number;
  rail_depth: number;
}

export const SEAM_DEFAULTS: SeamSettings = {
  key: "pegs",
  pin_diameter: 4.0,
  pin_depth: 8.0,
  per_side: 3,
  fit: 0.25,
  rail_width: 6.0,
  rail_depth: 4.0,
};

const GRID = 0.5; // seam-section lattice (mm)
const CELL = 8;
const CLEARANCE = 1.4; // material kept around a socket or groove in the seam plane
const MIN_AXIS = 12.0;
const SPACING = 25.0;
const SEGMENTS = 24;
const CHAMFER = 0.8; // peg tip chamfer
const EMBED = 0.5; // pegs and tongues reach this far into the part that carries them
const CLAMP = 24; // distance cap of the boundary search
const RAIL_STEP = 3.0; // spacing of the rail polyline points

/** `design.print.seam` with every missing field defaulted. */
export function seamSettings(design: any): SeamSettings {
  const given = design?.print?.seam ?? {};
  const s: any = { ...SEAM_DEFAULTS };
  for (const k of Object.keys(SEAM_DEFAULTS)) if (given[k] !== undefined && given[k] !== null) s[k] = given[k];
  if (!SEAM_KEYS.includes(s.key)) throw new Error(`print.seam.key must be one of ${SEAM_KEYS.join(", ")}`);
  s.per_side = Math.trunc(s.per_side);
  return s as SeamSettings;
}

const transpose = (r: number[][]) => r[0].map((_, c) => r.map((row) => row[c]));

function mul(m: number[][], v: readonly number[]): Vec3 {
  return [
    m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
    m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
    m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
  ];
}

/** Column-major Mat4 from a row-major rotation (manifold applies p' = M·p). */
function mat4(r: number[][]): Mat4 {
  return [r[0][0], r[1][0], r[2][0], 0, r[0][1], r[1][1], r[2][1], 0, r[0][2], r[1][2], r[2][2], 0, 0, 0, 0, 1];
}

function seamWorld(seam: Seam, u: number, v: number): Vec3 {
  return mul(transpose(FRAMES[seam]), [u, v, 0]);
}

function seamUV(seam: Seam, p: readonly number[]): [number, number] {
  const [u, v] = mul(FRAMES[seam], p);
  return [u, v];
}

function section(M: M3D, solid: Manifold, seam: Seam): CrossSection {
  const moved = solid.transform(mat4(FRAMES[seam]));
  const cs = moved.slice(0);
  moved.delete();
  return cs;
}

/** Cylinder of length 2*depth along the seam normal, centred on the seam. */
function pinSolid(M: M3D, seam: Seam, u: number, v: number, diameter: number, depth: number): Manifold {
  const r = diameter / 2;
  const cyl = M.Manifold.cylinder(2 * depth, r, r, SEGMENTS);
  const moved = cyl.translate(u, v, -depth);
  const out = moved.transform(mat4(transpose(FRAMES[seam])));
  cyl.delete();
  moved.delete();
  return out;
}

/**
 * Place a solid built in (u, v, t) seam coordinates, t = -male * w running
 * from the male face into the female part, in the world. Consumes `local`.
 */
function toWorld(seam: Seam, local: Manifold, male: number): Manifold {
  const flipped = male > 0 ? local.mirror([0, 0, 1]) : local;
  const out = flipped.transform(mat4(transpose(FRAMES[seam])));
  if (flipped !== local) flipped.delete();
  local.delete();
  return out;
}

/** Male peg: radius r, `length` proud of the seam, chamfered tip, embedded EMBED into the male part. */
function pegSolid(M: M3D, seam: Seam, u: number, v: number, r: number, length: number, male: number): Manifold {
  const ch = Math.min(CHAMFER, 0.5 * r, 0.5 * length);
  const shank = M.Manifold.cylinder(length - ch + EMBED, r, r, SEGMENTS).translate(u, v, -EMBED);
  const tip = M.Manifold.cylinder(ch, r, r - ch, SEGMENTS).translate(u, v, length - ch);
  const peg = M.Manifold.hull([shank, tip]);
  shank.delete();
  tip.delete();
  return toWorld(seam, peg, male);
}

/** Blind socket in the female part (its EMBED overhang lies in the male part's space). */
function socketSolid(M: M3D, seam: Seam, u: number, v: number, r: number, depth: number, male: number): Manifold {
  return toWorld(seam, M.Manifold.cylinder(depth + EMBED, r, r, SEGMENTS).translate(u, v, -EMBED), male);
}

/** Hull chain of discs (radius r, t from t0 to t1) along a (u, v) polyline. */
function railSolid(M: M3D, seam: Seam, line: number[][], r: number, t0: number, t1: number, male: number): Manifold {
  const discs = line.map(([u, v]) => M.Manifold.cylinder(t1 - t0, r, r, SEGMENTS).translate(u, v, t0));
  const links = discs.length > 1 ? discs.slice(1).map((b, i) => M.Manifold.hull([discs[i], b])) : discs;
  const joined = M.Manifold.union(links);
  for (const m of new Set([...discs, ...links])) m.delete();
  return toWorld(seam, joined, male);
}

/** Even-odd filled points of the seam section on a 0.5 mm lattice, with their lattice indices. */
function insidePoints(polys: number[][][], min: number[], max: number[]): number[][] {
  const out: number[][] = [];
  const rows = Math.floor((max[1] - min[1]) / GRID);
  for (let j = 0; j <= rows; j++) {
    const v = min[1] + j * GRID;
    const xs: number[] = [];
    for (const ring of polys) {
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i];
        const b = ring[(i + 1) % ring.length];
        if (a[1] > v !== b[1] > v) xs.push(a[0] + ((v - a[1]) * (b[0] - a[0])) / (b[1] - a[1]));
      }
    }
    xs.sort((p, q) => p - q);
    for (let k = 0; k + 1 < xs.length; k += 2) {
      const from = Math.ceil((xs[k] - min[0]) / GRID);
      const to = Math.floor((xs[k + 1] - min[0]) / GRID);
      for (let i = from; i <= to; i++) out.push([min[0] + i * GRID, v, i, j]);
    }
  }
  // Row-major like numpy's meshgrid ravel (rows by v, then u).
  return out;
}

/** Distance from each point to the nearest contour segment (capped at `clamp`). */
function distanceToBoundary(polys: number[][][], points: number[][], clamp = CLAMP): number[] {
  const segs: number[][][] = [];
  for (const ring of polys) {
    for (let i = 0; i < ring.length; i++) segs.push([ring[i], ring[(i + 1) % ring.length]]);
  }

  // Bucket segments by the 8 mm cells their bounding box touches.
  const cells = new Map<string, number[]>();
  segs.forEach(([a, b], idx) => {
    for (let ci = Math.floor(Math.min(a[0], b[0]) / CELL); ci <= Math.floor(Math.max(a[0], b[0]) / CELL); ci++) {
      for (let cj = Math.floor(Math.min(a[1], b[1]) / CELL); cj <= Math.floor(Math.max(a[1], b[1]) / CELL); cj++) {
        const k = `${ci},${cj}`;
        const list = cells.get(k);
        if (list) list.push(idx);
        else cells.set(k, [idx]);
      }
    }
  });

  const reach = Math.ceil(clamp / CELL);
  const distance = (p: number[], a: number[], b: number[]) => {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len2 = dx * dx + dy * dy;
    let t = len2 > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2 : 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
  };

  return points.map((p) => {
    const ci = Math.floor(p[0] / CELL);
    const cj = Math.floor(p[1] / CELL);
    let best = clamp;
    const seen = new Set<number>();
    for (let i = ci - reach; i <= ci + reach; i++) {
      for (let j = cj - reach; j <= cj + reach; j++) {
        for (const idx of cells.get(`${i},${j}`) ?? []) {
          if (seen.has(idx)) continue;
          seen.add(idx);
          const d = distance(p, segs[idx][0], segs[idx][1]);
          if (d < best) best = d;
        }
      }
    }
    return best;
  });
}

/** Seam-section lattice: (u, v), boundary distance and integer indices per point. */
interface Lattice {
  u: number[];
  v: number[];
  d: number[];
  i: number[];
  j: number[];
}

function seamLattice(M: M3D, solid: Manifold, seam: Seam): Lattice | null {
  const cs = section(M, solid, seam);
  const polys = cs.toPolygons() as number[][][];
  const { min, max } = cs.bounds();
  const empty = cs.isEmpty() || !polys.length;
  cs.delete();
  if (empty) return null;
  const pts = insidePoints(polys, min, max);
  return {
    u: pts.map((p) => p[0]),
    v: pts.map((p) => p[1]),
    d: distanceToBoundary(polys, pts),
    i: pts.map((p) => p[2]),
    j: pts.map((p) => p[3]),
  };
}

/** Keys stay this far from the axis so x- and y-seam keys never cross. */
const minAxis = (depth: number, rp: number, fit: number) => Math.max(MIN_AXIS, depth + rp + fit + 0.5);

export interface Pin {
  seam: Seam;
  center: Vec3;
  diameter: number;
  depth_each_side: number;
  fit: number;
  /** Which side of the seam normal w carries the peg (+1 / -1). */
  male: number;
  clearance_mm: number;
}

export interface Rail {
  seam: Seam;
  points: Vec3[];
  width: number;
  depth: number;
  fit: number;
  male: number;
  length_mm: number;
}

/**
 * Pick pin positions on one seam, `perSide` on each side of the axis, keeping
 * CLEARANCE of material around each socket (pin radius + fit) and staying clear
 * of the axis. Farthest-point sampling seeded at the thickest spot, as in
 * split.py. Every pin starts with male = +1.
 */
export function placePins(
  M: M3D,
  solid: Manifold,
  seam: Seam,
  diameter = SEAM_DEFAULTS.pin_diameter,
  depth = SEAM_DEFAULTS.pin_depth,
  perSide = SEAM_DEFAULTS.per_side,
  fit = SEAM_DEFAULTS.fit,
  lattice?: Lattice | null,
): Pin[] {
  const lat = lattice === undefined ? seamLattice(M, solid, seam) : lattice;
  if (!lat) return [];

  const rp = diameter / 2;
  const rs = rp + fit;
  const need = rs + CLEARANCE;
  const axis = minAxis(depth, rp, fit);
  const us: number[] = [];
  const vs: number[] = [];
  const cc: number[] = [];
  lat.u.forEach((u, i) => {
    if (lat.d[i] >= need && Math.abs(u) >= axis) {
      us.push(u);
      vs.push(lat.v[i]);
      cc.push(lat.d[i]);
    }
  });

  const pinVol = Math.PI * rs * rs * 2 * depth;
  const pins: Pin[] = [];

  for (const sign of [1, -1]) {
    const order: number[] = [];
    for (let i = 0; i < us.length; i++) if (Math.sign(us[i]) === sign) order.push(i);
    order.sort((a, b) => cc[b] - cc[a] || a - b);
    const chosen: [number, number][] = [];

    while (chosen.length < perSide && order.length) {
      let at = 0;
      if (chosen.length) {
        let bestD = -1;
        for (let k = 0; k < order.length; k++) {
          const i = order[k];
          let dmin = Infinity;
          for (const [a, b] of chosen) dmin = Math.min(dmin, Math.hypot(us[i] - a, vs[i] - b));
          if (dmin > bestD) {
            bestD = dmin;
            at = k;
          }
        }
        if (bestD < SPACING) break;
      }
      let i = order.splice(at, 1)[0];

      // Re-centre on the thickest spot nearby (mid-plate, not at a face).
      let near = -1;
      for (let k = 0; k < order.length; k++) {
        const j = order[k];
        if (Math.hypot(us[j] - us[i], vs[j] - vs[i]) <= 6 && cc[j] > cc[i] && (near < 0 || cc[j] > cc[near])) near = k;
      }
      if (near >= 0) {
        const j = order.splice(near, 1)[0];
        order.push(i);
        i = j;
      }

      const pin = pinSolid(M, seam, us[i], vs[i], 2 * rs, depth);
      const inside = pin.intersect(solid);
      const overlap = inside.volume();
      pin.delete();
      inside.delete();
      if (overlap < 0.98 * pinVol) continue; // breaks through a thin wall

      chosen.push([us[i], vs[i]]);
      pins.push({
        seam,
        center: seamWorld(seam, us[i], vs[i]),
        diameter,
        depth_each_side: depth,
        fit,
        male: 1,
        clearance_mm: cc[i],
      });
    }
  }
  return pins;
}

/** Every point about `step` apart along the polyline, both ends kept. */
function resample(line: number[][], step = RAIL_STEP): number[][] {
  const out = [line[0]];
  for (const p of line.slice(1, -1)) {
    const q = out[out.length - 1];
    if (Math.hypot(p[0] - q[0], p[1] - q[1]) >= step) out.push(p);
  }
  if (line.length > 1) {
    const last = line[line.length - 1];
    const q = out[out.length - 1];
    if (out.length > 1 && Math.hypot(last[0] - q[0], last[1] - q[1]) < 0.5 * step) out[out.length - 1] = last;
    else out.push(last);
  }
  return out;
}

function polylineLength(line: number[][]): number {
  let n = 0;
  for (let k = 1; k < line.length; k++) n += Math.hypot(line[k][0] - line[k - 1][0], line[k][1] - line[k - 1][1]);
  return n;
}

/** Min-heap of [cost, index], ties broken by index (like Python's heapq on tuples). */
class Heap {
  private a: [number, number][] = [];
  get size() {
    return this.a.length;
  }
  private less(x: [number, number], y: [number, number]) {
    return x[0] < y[0] || (x[0] === y[0] && x[1] < y[1]);
  }
  push(e: [number, number]) {
    const a = this.a;
    a.push(e);
    let k = a.length - 1;
    while (k > 0) {
      const p = (k - 1) >> 1;
      if (!this.less(a[k], a[p])) break;
      [a[k], a[p]] = [a[p], a[k]];
      k = p;
    }
  }
  pop(): [number, number] {
    const a = this.a;
    const top = a[0];
    const last = a.pop()!;
    if (a.length) {
      a[0] = last;
      let k = 0;
      for (;;) {
        const l = 2 * k + 1;
        const r = l + 1;
        let m = k;
        if (l < a.length && this.less(a[l], a[m])) m = l;
        if (r < a.length && this.less(a[r], a[m])) m = r;
        if (m === k) break;
        [a[k], a[m]] = [a[m], a[k]];
        k = m;
      }
    }
    return top;
  }
}

/**
 * Medial polyline of the region covered by the points (8-connected lattice):
 * per connected component, the two geodesically farthest points joined by the
 * path of least sum(step / clearance²), which follows the ridge of the distance
 * field (boss, then wall, then flare). Returns the longest.
 */
function spine(u: number[], v: number[], d: number[], ii: number[], jj: number[]): { line: number[][]; length: number } {
  const at = new Map<string, number>();
  ii.forEach((i, k) => at.set(`${i},${jj[k]}`, k));
  const steps: [number, number, number][] = [];
  for (const di of [-1, 0, 1]) for (const dj of [-1, 0, 1]) if (di || dj) steps.push([di, dj, Math.hypot(di, dj)]);

  const dijkstra = (src: number, weighted: boolean) => {
    const dist = new Map<number, number>([[src, 0]]);
    const prev = new Map<number, number>([[src, -1]]);
    const heap = new Heap();
    heap.push([0, src]);
    while (heap.size) {
      const [dk, k] = heap.pop();
      if (dk > dist.get(k)!) continue;
      for (const [di, dj, h] of steps) {
        const n = at.get(`${ii[k] + di},${jj[k] + dj}`);
        if (n === undefined) continue;
        const nd = dk + (weighted ? h / (d[n] * d[n]) : h);
        if (nd < (dist.get(n) ?? Infinity)) {
          dist.set(n, nd);
          prev.set(n, k);
          heap.push([nd, n]);
        }
      }
    }
    return { dist, prev };
  };
  const farthest = (dist: Map<number, number>) => {
    let best = -1;
    for (const [k, x] of dist) if (best < 0 || x > dist.get(best)! || (x === dist.get(best)! && k < best)) best = k;
    return best;
  };

  const seen = new Set<number>();
  let best = { line: [] as number[][], length: 0 };
  for (let start = 0; start < u.length; start++) {
    if (seen.has(start)) continue;
    const comp = dijkstra(start, false).dist;
    for (const k of comp.keys()) seen.add(k);
    const a = farthest(comp);
    const b = farthest(dijkstra(a, false).dist);
    const { prev } = dijkstra(a, true);
    const path = [b];
    while (prev.get(path[path.length - 1])! >= 0) path.push(prev.get(path[path.length - 1])!);
    const line = resample(path.map((k) => [u[k], v[k]]));
    const length = polylineLength(line);
    if (length > best.length + 1e-9) best = { line, length };
  }
  return best;
}

/**
 * A medial rail on one half-seam (the side of the axis where sign(u) ===
 * `sign`), or a note saying why not (spine shorter than 3 rail widths, or the
 * groove would break through a wall).
 */
export function placeRail(
  M: M3D,
  solid: Manifold,
  seam: Seam,
  sign: number,
  s: SeamSettings = SEAM_DEFAULTS,
  lattice?: Lattice | null,
): { rail: Rail | null; note?: string } {
  const lat = lattice === undefined ? seamLattice(M, solid, seam) : lattice;
  const hw = s.rail_width / 2;
  const { fit } = s;
  const depth = s.rail_depth;
  const where = `rail on the ${seam} = 0 seam (${sign > 0 ? "+" : "-"}${seam === "x" ? "y" : "x"} side)`;
  if (!lat) return { rail: null, note: `${where}: empty seam section, pegs instead` };

  const reach = Math.max(s.pin_depth, depth + fit);
  const axis = Math.max(minAxis(s.pin_depth, s.pin_diameter / 2, fit), reach + hw + fit + 0.5);
  const need = hw + fit + CLEARANCE;
  const pick: number[] = [];
  lat.u.forEach((u, k) => {
    if (Math.min(lat.d[k], CLAMP) >= need && Math.sign(u) === sign && Math.abs(u) >= axis) pick.push(k);
  });
  const { line, length } = spine(
    pick.map((k) => lat.u[k]),
    pick.map((k) => lat.v[k]),
    pick.map((k) => Math.min(lat.d[k], CLAMP)),
    pick.map((k) => lat.i[k]),
    pick.map((k) => lat.j[k]),
  );
  if (length < 3 * s.rail_width) {
    return { rail: null, note: `${where}: spine ${length.toFixed(0)} mm is shorter than 3 x ${s.rail_width} mm, pegs instead` };
  }
  const groove = railSolid(M, seam, line, hw + fit, -(depth + fit), depth + fit, -1);
  const inside = groove.intersect(solid);
  const ok = inside.volume() >= 0.98 * groove.volume();
  groove.delete();
  inside.delete();
  if (!ok) return { rail: null, note: `${where}: groove would break through a wall, pegs instead` };
  return {
    rail: {
      seam,
      points: line.map(([u, v]) => seamWorld(seam, u, v)),
      width: s.rail_width,
      depth,
      fit,
      male: 1,
      length_mm: length,
    },
  };
}

function rotZ(k: number): number[][] {
  const [c, s] = [
    [1, 0],
    [0, 1],
    [-1, 0],
    [0, -1],
  ][((k % 4) + 4) % 4];
  return [
    [c, -s, 0],
    [s, c, 0],
    [0, 0, 1],
  ];
}

/**
 * Copies of +x half-seam keys on the y seam by quarter turns. The male sign
 * travels with the seam normal, so the pegs land on every quarter's clockwise
 * face (quarter 1's y = 0 face) and the sockets on its counter-clockwise face:
 * the four quarters are identical.
 */
function turned<T extends Pin | Rail>(keys: T[]): Record<Seam, T[]> {
  const out: Record<Seam, T[]> = { x: [], y: [] };
  for (let k = 0; k < 4; k++) {
    const rot = rotZ(k);
    const seam: Seam = k % 2 === 0 ? "y" : "x";
    for (const f of keys) {
      const w = mul(rot, FRAMES[f.seam][2]);
      const n = FRAMES[seam][2];
      const male = f.male * Math.round(w[0] * n[0] + w[1] * n[1] + w[2] * n[2]);
      const g: any = { ...f, seam, male };
      if ("center" in f) g.center = mul(rot, f.center);
      if ("points" in f) g.points = f.points.map((p) => mul(rot, p));
      out[seam].push(g as T);
    }
  }
  return out;
}

/** Pins by quarter turns, so all four quadrants carry the same keys. */
export function placePinsC4(
  M: M3D,
  solid: Manifold,
  diameter = SEAM_DEFAULTS.pin_diameter,
  depth = SEAM_DEFAULTS.pin_depth,
  perSide = SEAM_DEFAULTS.per_side,
  fit = SEAM_DEFAULTS.fit,
): Record<Seam, Pin[]> {
  return turned(placePins(M, solid, "y", diameter, depth, perSide, fit).filter((p) => p.center[0] > 0));
}

export interface Keys {
  pins: Record<Seam, Pin[]>;
  rails: Record<Seam, Rail[]>;
  notes: string[];
}

/**
 * Pins and rails for `seams` under seam settings `s`. With `c4` they are placed
 * on the +x half of the y seam and copied by quarter turns.
 */
export function placeKeys(M: M3D, solid: Manifold, seams: Seam[], s: SeamSettings, c4 = false): Keys {
  let pins: Record<Seam, Pin[]> = { x: [], y: [] };
  let rails: Record<Seam, Rail[]> = { x: [], y: [] };
  const notes: string[] = [];
  const lattices = new Map<Seam, Lattice | null>();
  const seamPins = new Map<Seam, Pin[]>();
  const halves: [Seam, number][] = c4 ? [["y", 1]] : seams.flatMap((seam) => [[seam, 1], [seam, -1]] as [Seam, number][]);
  for (const [seam, sign] of halves) {
    if (!lattices.has(seam)) lattices.set(seam, seamLattice(M, solid, seam));
    if (s.key === "rail") {
      const { rail, note } = placeRail(M, solid, seam, sign, s, lattices.get(seam));
      if (rail) {
        rails[seam].push(rail);
        continue;
      }
      notes.push(note!);
    }
    if (!seamPins.has(seam)) {
      seamPins.set(seam, placePins(M, solid, seam, s.pin_diameter, s.pin_depth, s.per_side, s.fit, lattices.get(seam)));
    }
    pins[seam].push(...seamPins.get(seam)!.filter((p) => Math.sign(seamUV(seam, p.center)[0]) === sign));
  }
  if (c4) {
    pins = turned(pins.y);
    rails = turned(rails.y);
  }
  return { pins, rails, notes };
}

/** Area mismatch of the +x half of the y section against the +y half of the x section. */
function seamMismatch(M: M3D, solid: Manifold): number {
  const half = M.CrossSection.square([1e5, 2e5], false).translate(0, -1e5);
  const sy = section(M, solid, "y");
  const sx = section(M, solid, "x");
  const a = sy.intersect(half);
  const b = sx.intersect(half);
  const both = a.intersect(b);
  const ratio = (a.area() + b.area() - 2 * both.area()) / Math.max(a.area(), 1e-9);
  for (const c of [half, sy, sx, a, b, both]) c.delete();
  return ratio;
}

/** Dowel sockets through both faces (pin radius + fit, depth each side). */
function cutPins(M: M3D, pins: Pin[]): Manifold {
  const solids = pins.map((p) => {
    const [u, v] = seamUV(p.seam, p.center);
    return pinSolid(M, p.seam, u, v, p.diameter + 2 * p.fit, p.depth_each_side);
  });
  const joined = M.Manifold.union(solids);
  for (const s of solids) s.delete();
  return joined;
}

/** Short name (R/L, or RT/LT/LB/RB) of the part containing `p`. */
function pieceOf(p: readonly number[], parts: number): string {
  const name = p[0] > 0 ? "R" : "L";
  return parts === 2 ? name : name + (p[1] > 0 ? "T" : "B");
}

/** Short names of the male and the female part of a key on `seam` at `at`. */
function sides(seam: Seam, at: readonly number[], male: number, parts: number): [string, string] {
  const w = FRAMES[seam][2];
  return [
    pieceOf([0, 1, 2].map((k) => at[k] + male * w[k]), parts),
    pieceOf([0, 1, 2].map((k) => at[k] - male * w[k]), parts),
  ];
}

function splitSolid(
  M: M3D,
  solid: Manifold,
  parts: number,
  keys: Pick<Keys, "pins" | "rails">,
  key: SeamKey,
): [string, Manifold][] {
  if (parts === 1) return [["full", solid]];
  const seams: Seam[] = parts === 2 ? ["x"] : ["x", "y"];
  const pins = seams.flatMap((s) => keys.pins[s] ?? []);
  const rails = seams.flatMap((s) => keys.rails[s] ?? []);
  const dowels = key === "dowels";

  let body = solid;
  if (dowels && pins.length) {
    const cutter = cutPins(M, pins);
    body = solid.subtract(cutter);
    cutter.delete();
    solid.delete();
  }

  const [right, left] = body.splitByPlane([1, 0, 0], 0);
  body.delete();
  const pieces = new Map<string, Manifold>();
  if (parts === 2) {
    pieces.set("R", right).set("L", left);
  } else {
    for (const [name, half] of [["R", right], ["L", left]] as const) {
      const [top, bottom] = half.splitByPlane([0, 1, 0], 0);
      half.delete();
      pieces.set(`${name}T`, top).set(`${name}B`, bottom);
    }
  }

  if (!dowels) {
    const add = new Map<string, Manifold[]>([...pieces.keys()].map((n) => [n, []]));
    const sub = new Map<string, Manifold[]>([...pieces.keys()].map((n) => [n, []]));
    for (const p of pins) {
      const [u, v] = seamUV(p.seam, p.center);
      const [m, f] = sides(p.seam, p.center, p.male, parts);
      const r = p.diameter / 2;
      add.get(m)!.push(pegSolid(M, p.seam, u, v, r, p.depth_each_side - 0.5, p.male));
      sub.get(f)!.push(socketSolid(M, p.seam, u, v, r + p.fit, p.depth_each_side, p.male));
    }
    for (const r of rails) {
      const line = r.points.map((q) => seamUV(r.seam, q));
      const [m, f] = sides(r.seam, r.points[0], r.male, parts);
      const hw = r.width / 2;
      add.get(m)!.push(railSolid(M, r.seam, line, hw, -EMBED, r.depth, r.male));
      sub.get(f)!.push(railSolid(M, r.seam, line, hw + r.fit, -EMBED, r.depth + r.fit, r.male));
    }
    for (const [n, piece] of pieces) {
      let out = piece;
      for (const [list, op] of [
        [sub.get(n)!, "subtract"],
        [add.get(n)!, "add"],
      ] as const) {
        if (!list.length) continue;
        const joined = M.Manifold.union(list);
        const next = op === "subtract" ? out.subtract(joined) : out.add(joined);
        joined.delete();
        for (const m of list) m.delete();
        out.delete();
        out = next;
      }
      pieces.set(n, out);
    }
  }

  if (parts === 2) return [["half-R", pieces.get("R")!], ["half-L", pieces.get("L")!]];
  // Quadrant numbering: counter-clockwise from +x +y, viewed from the mouth.
  const order: Record<string, number> = { RT: 1, LT: 2, LB: 3, RB: 4 };
  return [...pieces.entries()]
    .sort((a, b) => order[a[0]] - order[b[0]])
    .map(([n, m]) => [`quarter-${order[n]}`, m] as [string, Manifold]);
}

export function partReport(solid: Manifold, bed?: number[]): Record<string, any> {
  const { min, max } = solid.boundingBox();
  const size = [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
  const rep: Record<string, any> = {
    size_mm: size,
    volume_cm3: solid.volume() / 1000,
    genus: solid.genus(),
    triangles: solid.numTri(),
    valid: String(solid.status()).includes("NoError"),
  };
  if (bed) {
    const [a, b] = [...size.slice(0, 2)].sort((x, y) => x - y);
    const [c, d] = [...bed.slice(0, 2)].sort((x, y) => x - y);
    rep.fits_bed = a <= c && b <= d && size[2] <= bed[2];
  }
  return rep;
}

export interface PartsResult {
  zip: Uint8Array;
  report: Record<string, any>;
}

/** Halves (2) or quarters (4) with the design's seam keys, as a zip of STLs. */
export function exportParts(M: M3D, design: any, parts: number, stem: string, tier: Tier = "preview"): PartsResult {
  const s = seamSettings(design);
  const { solid, info } = buildSolid(M, design, tier);
  const bed: number[] = design?.print?.bed ?? info.report?.bed ?? [256, 256, 256];
  const c4 = parts === 4 && seamMismatch(M, solid) < 0.02;
  const seams: Seam[] = parts === 2 ? ["x"] : ["x", "y"];
  const keys = placeKeys(M, solid, seams, s, c4);

  const pieces = splitSolid(M, solid, parts, keys, s.key);
  const files: Record<string, Uint8Array> = {};
  const partReports: Record<string, any> = {};
  for (const [name, m] of pieces) {
    const mesh = m.getMesh();
    files[`${stem}-${name}.stl`] = stlBytes(mesh.vertProperties, mesh.triVerts);
    partReports[name] = partReport(m, bed);
  }
  for (const [, m] of pieces) m.delete();
  const extra = extraFiles(M, info, stem);
  Object.assign(files, extra.files);

  const pins: Record<string, any> = {
    key: s.key,
    count: seams.reduce((n, x) => n + keys.pins[x].length, 0),
    diameter: s.pin_diameter,
    depth_each_side: s.pin_depth,
    fit: s.fit,
  };
  if (s.key === "rail") Object.assign(pins, { rail_width: s.rail_width, rail_depth: s.rail_depth });
  if (keys.notes.length) pins.notes = keys.notes;

  return {
    zip: zipSync(files, { level: 6 }),
    report: {
      ...info.report,
      tier,
      holes: (info.holes ?? []).length,
      split: parts,
      c4,
      pins,
      rails: seams.reduce((n, x) => n + keys.rails[x].length, 0),
      parts: partReports,
      ...(Object.keys(extra.reports).length ? { extras: extra.reports } : {}),
    },
  };
}
