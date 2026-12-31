// Indexed triangle meshes for the mesh import: welding, topology and
// measurements. Pure (no wasm, no DOM). Lengths are millimetres.

export type V3 = [number, number, number];

export interface Mesh {
  /** xyz per vertex. */
  v: Float64Array;
  /** Three vertex indices per triangle, counter-clockwise from outside. */
  f: Uint32Array;
}

export const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
/** a + s b */
export const along = (a: V3, b: V3, s: number): V3 => [a[0] + s * b[0], a[1] + s * b[1], a[2] + s * b[2]];
export const unit = (a: V3): V3 => {
  const l = Math.hypot(...a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
};
export const point = (m: { v: ArrayLike<number> }, i: number): V3 => [m.v[3 * i], m.v[3 * i + 1], m.v[3 * i + 2]];

/** Union-find with path halving. */
export class Sets {
  private p: Int32Array;
  constructor(n: number) {
    this.p = Int32Array.from({ length: n }, (_, i) => i);
  }
  find(i: number): number {
    const p = this.p;
    while (p[i] !== i) i = p[i] = p[p[i]];
    return i;
  }
  join(a: number, b: number) {
    this.p[this.find(a)] = this.find(b);
  }
  /** 0-based label of every element, numbered by first appearance. */
  labels(): Int32Array {
    const at = new Map<number, number>();
    return Int32Array.from(this.p, (_, i) => {
      const r = this.find(i);
      let l = at.get(r);
      if (l === undefined) at.set(r, (l = at.size));
      return l;
    });
  }
}

/** Index of the first vertex equal to each one, with coordinates rounded to `digits`. */
function firstEqual(v: Float64Array, digits: number): Int32Array {
  const n = v.length / 3;
  const k = 10 ** digits;
  let size = 16;
  while (size < 2 * n) size *= 2;
  const table = new Int32Array(size).fill(-1);
  const q = Float64Array.from(v, (x) => Math.round(x * k) || 0);
  const first = new Int32Array(n);
  for (let i = 0; i < n; i++) {
    const x = q[3 * i], y = q[3 * i + 1], z = q[3 * i + 2];
    let h = (Math.imul(x | 0, 73856093) ^ Math.imul(y | 0, 19349663) ^ Math.imul(z | 0, 83492791)) >>> 0;
    h = (h ^ (h >>> 15)) & (size - 1);
    for (;;) {
      const j = table[h];
      if (j < 0) {
        table[h] = first[i] = i;
        break;
      }
      if (q[3 * j] === x && q[3 * j + 1] === y && q[3 * j + 2] === z) {
        first[i] = j;
        break;
      }
      h = (h + 1) & (size - 1);
    }
  }
  return first;
}

/** Only the vertices that `f` uses, renumbered. */
export function compact(v: ArrayLike<number>, f: ArrayLike<number>): Mesh {
  const at = new Int32Array(v.length / 3).fill(-1);
  const out = new Uint32Array(f.length);
  let n = 0;
  for (let i = 0; i < f.length; i++) {
    if (at[f[i]] < 0) at[f[i]] = n++;
    out[i] = at[f[i]];
  }
  const w = new Float64Array(3 * n);
  for (let i = 0; i < at.length; i++) if (at[i] >= 0) for (let k = 0; k < 3; k++) w[3 * at[i] + k] = v[3 * i + k];
  return { v: w, f: out };
}

/** Merge equal vertices and drop the triangles that collapse. */
export function weld(m: Mesh, digits: number): Mesh {
  const first = firstEqual(m.v, digits);
  const f: number[] = [];
  for (let i = 0; i < m.f.length; i += 3) {
    const a = first[m.f[i]], b = first[m.f[i + 1]], c = first[m.f[i + 2]];
    if (a !== b && b !== c && c !== a) f.push(a, b, c);
  }
  return compact(m.v, f);
}

/** The triangles where `keep(i)`. */
export function pick(m: Mesh, keep: (i: number) => boolean): Mesh {
  const f: number[] = [];
  for (let i = 0; i < m.f.length / 3; i++) if (keep(i)) f.push(m.f[3 * i], m.f[3 * i + 1], m.f[3 * i + 2]);
  return compact(m.v, f);
}

export function concat(parts: Mesh[]): Mesh {
  const v = new Float64Array(parts.reduce((n, p) => n + p.v.length, 0));
  const f = new Uint32Array(parts.reduce((n, p) => n + p.f.length, 0));
  let nv = 0, nf = 0;
  for (const p of parts) {
    v.set(p.v, nv);
    for (let i = 0; i < p.f.length; i++) f[nf + i] = p.f[i] + nv / 3;
    nv += p.v.length;
    nf += p.f.length;
  }
  return { v, f };
}

export function flipped(m: Mesh): Mesh {
  const f = m.f.slice();
  for (let i = 0; i < f.length; i += 3) [f[i + 1], f[i + 2]] = [f[i + 2], f[i + 1]];
  return { v: m.v, f };
}

/** `r` holds the rows of a rotation. */
export function rotated(m: Mesh, r: [V3, V3, V3]): Mesh {
  const v = new Float64Array(m.v.length);
  for (let i = 0; i < v.length; i += 3) {
    const p: V3 = [m.v[i], m.v[i + 1], m.v[i + 2]];
    for (let k = 0; k < 3; k++) v[i + k] = dot(r[k], p);
  }
  return { v, f: m.f };
}

export function moved(m: Mesh, d: V3): Mesh {
  return { v: m.v.map((x, i) => x + d[i % 3]), f: m.f };
}

/** Per triangle: unit normal (zero for a degenerate one) and area. */
export function faceNormals(m: Mesh): { n: Float64Array; area: Float64Array } {
  const { v, f } = m;
  const n = new Float64Array(f.length);
  const area = new Float64Array(f.length / 3);
  for (let i = 0; i < f.length; i += 3) {
    const a = 3 * f[i], b = 3 * f[i + 1], c = 3 * f[i + 2];
    const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2];
    const wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
    const x = uy * wz - uz * wy, y = uz * wx - ux * wz, z = ux * wy - uy * wx;
    const l = Math.hypot(x, y, z);
    area[i / 3] = l / 2;
    if (l > 0) {
      n[i] = x / l;
      n[i + 1] = y / l;
      n[i + 2] = z / l;
    }
  }
  return { n, area };
}

export const totalArea = (m: Mesh) => faceNormals(m).area.reduce((a, b) => a + b, 0);

/** Area-weighted sum of the normals: the projected area, and which way it faces. */
export function areaVector(m: Mesh): V3 {
  const { n, area } = faceNormals(m);
  const s: V3 = [0, 0, 0];
  for (let i = 0; i < n.length; i++) s[i % 3] += n[i] * area[(i / 3) | 0];
  return s;
}

export function bounds(m: Mesh): [V3, V3] {
  const lo: V3 = [Infinity, Infinity, Infinity], hi: V3 = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < m.v.length; i++) {
    const k = i % 3;
    if (m.v[i] < lo[k]) lo[k] = m.v[i];
    if (m.v[i] > hi[k]) hi[k] = m.v[i];
  }
  return [lo, hi];
}

export function volume(m: Mesh): number {
  let s = 0;
  for (let i = 0; i < m.f.length; i += 3) s += dot(point(m, m.f[i]), cross(point(m, m.f[i + 1]), point(m, m.f[i + 2])));
  return s / 6;
}

/** Edges, by half-edge `3 * face + k` (from corner k to corner k + 1). */
export interface Topology {
  /** The half-edge across, where exactly two triangles meet; else -1. */
  twin: Int32Array;
  /** Triangles on the half-edge's edge. */
  count: Int32Array;
  /** Every edge joins two triangles. */
  closed: boolean;
  /** Neighbours run along shared edges in opposite directions. */
  consistent: boolean;
}

export const headOf = (f: ArrayLike<number>, h: number) => f[h % 3 === 2 ? h - 2 : h + 1];

export function topology(m: Mesh): Topology {
  const { f } = m;
  const n = f.length;
  const nv = m.v.length / 3;
  // Half-edges bucketed by their lower vertex.
  const start = new Int32Array(nv + 1);
  const lower = (h: number) => Math.min(f[h], headOf(f, h));
  for (let h = 0; h < n; h++) start[lower(h) + 1]++;
  for (let i = 0; i < nv; i++) start[i + 1] += start[i];
  const order = new Int32Array(n);
  const fill = start.slice();
  for (let h = 0; h < n; h++) order[fill[lower(h)]++] = h;
  const twin = new Int32Array(n).fill(-1);
  const count = new Int32Array(n);
  let closed = n > 0, consistent = true;
  const group: number[] = [];
  for (let i = 0; i < nv; i++) {
    for (let a = start[i]; a < start[i + 1]; a++) {
      const h = order[a];
      if (count[h]) continue;
      const upper = Math.max(f[h], headOf(f, h));
      group.length = 0;
      for (let b = a; b < start[i + 1]; b++) if (Math.max(f[order[b]], headOf(f, order[b])) === upper) group.push(order[b]);
      for (const g of group) count[g] = group.length;
      if (group.length === 2) {
        twin[group[0]] = group[1];
        twin[group[1]] = group[0];
        if (f[group[0]] === f[group[1]]) consistent = false;
      } else closed = false;
    }
  }
  return { twin, count, closed, consistent };
}

export const isClosed = (m: Mesh) => topology(m).closed;

/** Bodies joined through edges: those where `joined(h, twin)`, given the
 * half-edges on both sides. */
export function split(m: Mesh, joined: (h: number, twin: number) => boolean = () => true): Mesh[] {
  const { twin } = topology(m);
  const n = m.f.length / 3;
  const sets = new Sets(n);
  for (let h = 0; h < twin.length; h++) if (twin[h] > h && joined(h, twin[h])) sets.join((h / 3) | 0, (twin[h] / 3) | 0);
  const labels = sets.labels();
  const faces: number[][] = [];
  for (let i = 0; i < n; i++) (faces[labels[i]] ??= []).push(m.f[3 * i], m.f[3 * i + 1], m.f[3 * i + 2]);
  return faces.map((f) => compact(m.v, f));
}

/** Closed cycles of directed edges, as edge indices. Cycles that touch at a
 * vertex are separated; edges that do not close are left out. */
export function loops(tail: ArrayLike<number>, head: ArrayLike<number>): number[][] {
  const out = new Map<number, number[]>();
  for (let e = 0; e < tail.length; e++) {
    const l = out.get(tail[e]);
    if (l) l.push(e);
    else out.set(tail[e], [e]);
  }
  const found: number[][] = [];
  for (const start of [...out.keys()]) {
    while (out.get(start)!.length) {
      let path: number[] = [];
      const at = new Map([[start, 0]]);
      let v = start;
      while (out.get(v)?.length) {
        const e = out.get(v)!.pop()!;
        path.push(e);
        v = head[e];
        const k = at.get(v);
        if (k !== undefined) {
          const cycle = path.slice(k);
          found.push(cycle);
          for (const x of cycle) at.delete(tail[x]);
          path = path.slice(0, k);
          at.set(v, k);
        } else at.set(v, path.length);
      }
    }
  }
  return found;
}

/** Orthonormal in-plane basis (u, v) and the unit normal. */
export function planeFrame(normal: V3): [V3, V3, V3] {
  const n = unit(normal);
  const u = unit(cross(n, Math.abs(n[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
  return [u, cross(n, u), n];
}

export type P2 = [number, number];

export function ringArea(p: P2[]): number {
  let s = 0;
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) s += p[j][0] * p[i][1] - p[i][0] * p[j][1];
  return s / 2;
}

export function ringCentroid(p: P2[]): P2 {
  let x = 0, y = 0, s = 0;
  const [ox, oy] = p[0]; // near the ring: no cancellation far from the origin
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
    const ax = p[j][0] - ox, ay = p[j][1] - oy, bx = p[i][0] - ox, by = p[i][1] - oy;
    const c = ax * by - bx * ay;
    s += c;
    x += c * (ax + bx);
    y += c * (ay + by);
  }
  return [ox + x / (3 * s), oy + y / (3 * s)];
}

export function ringContains(p: P2[], [x, y]: P2): boolean {
  let inside = false;
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
    const [xi, yi] = p[i], [xj, yj] = p[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** `n` points spread evenly over the surface (repeatable). */
export function sample(m: Mesh, n: number): V3[] {
  const { area } = faceNormals(m);
  const sum = new Float64Array(area.length);
  let total = 0;
  for (let i = 0; i < area.length; i++) sum[i] = total += area[i];
  let seed = 1;
  const random = () => {
    // mulberry32
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return Array.from({ length: n }, () => {
    const x = random() * total;
    let lo = 0, hi = sum.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (sum[mid] < x) lo = mid + 1;
      else hi = mid;
    }
    let s = random(), t = random();
    if (s + t > 1) [s, t] = [1 - s, 1 - t];
    const [a, b, c] = [0, 1, 2].map((k) => point(m, m.f[3 * lo + k]));
    return a.map((q, k) => q + s * (b[k] - q) + t * (c[k] - q)) as V3;
  });
}
