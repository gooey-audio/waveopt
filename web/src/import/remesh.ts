// Isotropic remeshing of a closed surface for the BEM solver (after Botsch &
// Kobbelt, "A Remeshing Approach to Multiresolution Modeling", 2004): long
// edges are split, short ones collapsed, thin pairs flipped, and vertices
// slide along the surface. Pure (no wasm, no DOM). Lengths are millimetres.
//
// Faces carry a label. The lines between labels (the rim of the source, the
// symmetry cuts) and sharp creases keep their shape, so every new triangle
// lies on one side and its label is exact.

import { Closest } from "./closest";
import { cross, dot, faceNormals, sub, topology, unit, type Mesh, type V3 } from "./mesh";

export interface RemeshOptions {
  label: ArrayLike<number>;
  /** Wanted edge length at a point of the surface with this normal. */
  size: (p: V3, n: V3) => number;
  /** Edges sharper than this keep their shape. */
  featureDeg: number;
  /** How far a line next to this label may stray (mm); others: a tenth of the edge length. */
  exact?: { label: number; stray: number };
  iterations?: number;
}

const KEY = 2 ** 26;
const key = (a: number, b: number) => (a < b ? a * KEY + b : b * KEY + a);

/** Smallest angle (radians) of a triangle; 0 when degenerate. */
function minAngle(a: V3, b: V3, c: V3): number {
  const l = [Math.hypot(...sub(b, c)), Math.hypot(...sub(c, a)), Math.hypot(...sub(a, b))].sort((x, y) => x - y);
  const d = 2 * l[1] * l[2];
  return d > 0 ? Math.acos(Math.min(1, Math.max(-1, (l[1] ** 2 + l[2] ** 2 - l[0] ** 2) / d))) : 0;
}

const normalOf = (a: V3, b: V3, c: V3): V3 => cross(sub(b, a), sub(c, a));

export function remesh(m: Mesh, o: RemeshOptions): { mesh: Mesh; label: Uint8Array } {
  const p: V3[] = [];
  for (let i = 0; i < m.v.length; i += 3) p.push([m.v[i], m.v[i + 1], m.v[i + 2]]);
  /** Corners of each face; null once it is gone. */
  const face: (V3 | null)[] = [];
  const label = Array.from(o.label);
  const around: number[][] = p.map(() => []);
  for (let i = 0; i < m.f.length; i += 3) {
    const t: V3 = [m.f[i], m.f[i + 1], m.f[i + 2]];
    for (const v of t) around[v].push(face.length);
    face.push(t);
  }
  const topo = topology(m);
  if (!topo.closed || !topo.consistent) throw new Error("the body to mesh is not closed");

  // ------------------------------------------------ the shape to stay on
  const start = faceNormals(m);
  const surface = new Closest(m);
  const crease = new Set<number>();
  const lines: number[] = [];
  const cos = Math.cos((o.featureDeg * Math.PI) / 180);
  for (let h = 0; h < topo.twin.length; h++) {
    const t = topo.twin[h];
    if (t < h) continue;
    const i = (h / 3) | 0, j = (t / 3) | 0;
    const sharp = start.area[i] > 1e-9 && start.area[j] > 1e-9 && start.n[3 * i] * start.n[3 * j] + start.n[3 * i + 1] * start.n[3 * j + 1] + start.n[3 * i + 2] * start.n[3 * j + 2] < cos;
    if (!sharp && label[i] === label[j]) continue;
    const a = m.f[h], b = m.f[t];
    crease.add(key(a, b));
    lines.push(a, b, b);
  }
  const outline = new Closest({ v: m.v, f: Uint32Array.from(lines) });

  /** Slide a point back onto the surface, on the side that faces `n`. */
  const onSurface = (q: V3, n: V3, reach: number): V3 | null =>
    surface.query(q[0], q[1], q[2], reach, (i) => start.n[3 * i] * n[0] + start.n[3 * i + 1] * n[1] + start.n[3 * i + 2] * n[2] > 0.5)?.point ?? null;

  // --------------------------------------------------------- neighbourhood
  const has = (i: number, v: number) => face[i]![0] === v || face[i]![1] === v || face[i]![2] === v;
  const third = (i: number, a: number, b: number) => face[i]!.find((v) => v !== a && v !== b)!;
  const facesOn = (a: number, b: number) => around[a].filter((i) => has(i, b));
  const ring = (v: number) => {
    const s = new Set<number>();
    for (const i of around[v]) for (const w of face[i]!) if (w !== v) s.add(w);
    return s;
  };
  const drop = (i: number) => {
    for (const v of face[i]!) around[v].splice(around[v].indexOf(i), 1);
    face[i] = null;
  };
  const add = (t: V3, l: number) => {
    for (const v of t) around[v].push(face.length);
    face.push(t);
    label.push(l);
  };
  const faceNormal = (i: number) => normalOf(p[face[i]![0]], p[face[i]![1]], p[face[i]![2]]);
  /** Ends of the kept lines that leave a vertex. */
  const kept = (v: number) => [...ring(v)].filter((w) => crease.has(key(v, w)));
  /** The two line neighbours of a vertex along a line; null for a corner. */
  const between = (v: number, k: number[]): [number, number] | null => {
    if (k.length !== 2) return null;
    return dot(unit(sub(p[v], p[k[0]])), unit(sub(p[k[1]], p[v]))) > 0.7 ? [k[0], k[1]] : null;
  };
  /** Labels on both sides of an edge. */
  const sides = (a: number, b: number) => facesOn(a, b).map((i) => label[i]);
  const vertexSize = (v: number) => {
    let s = Infinity;
    for (const i of around[v]) s = Math.min(s, o.size(p[v], unit(faceNormal(i))));
    return s;
  };
  let sizes: number[] = [];
  const edgeSize = (a: number, b: number) => (sizes[a] + sizes[b]) / 2;
  const length = (a: number, b: number) => Math.hypot(p[a][0] - p[b][0], p[a][1] - p[b][1], p[a][2] - p[b][2]);
  const strayOf = (a: number, b: number) => (o.exact && sides(a, b).includes(o.exact.label) ? o.exact.stray : 0.1 * edgeSize(a, b));

  const eachEdge = (visit: (a: number, b: number) => void) => {
    const n = face.length;
    for (let i = 0; i < n; i++)
      for (let k = 0; k < 3; k++) {
        const t = face[i];
        if (!t) break;
        const a = t[k], b = t[(k + 1) % 3];
        if (a < b) visit(a, b);
      }
  };

  // ------------------------------------------------------------------ steps
  /** Put a vertex on the edge (a, b), at `s` of the way. */
  const insert = (a: number, b: number, s = 0.5): number => {
    const on = facesOn(a, b);
    const line = crease.has(key(a, b));
    const v = p.length;
    const at = p[a].map((x, k) => x + s * (p[b][k] - x)) as V3;
    p.push(at);
    around.push([]);
    for (const i of on) {
      const t = face[i]!, lab = label[i];
      drop(i);
      add(t.map((x) => (x === b ? v : x)) as V3, lab);
      add(t.map((x) => (x === a ? v : x)) as V3, lab);
    }
    if (line) {
      crease.delete(key(a, b));
      crease.add(key(a, v)).add(key(v, b));
    }
    const reach = (length(a, b) * Math.min(s, 1 - s)) / 2;
    const n = around[v].map(faceNormal).reduce((x, y) => [x[0] + y[0], x[1] + y[1], x[2] + y[2]]);
    const to = line ? outline.query(at[0], at[1], at[2], reach)?.point : onSurface(at, unit(n), reach);
    if (to && moveOk(v, to)) p[v] = to;
    sizes[v] = Math.min(vertexSize(v), (sizes[a] + sizes[b]) / 2);
    return v;
  };

  /** Longest first: cutting a short side of a needle would add long edges. */
  const split = (): number => {
    const long: [number, number, number][] = [];
    eachEdge((a, b) => {
      const l = length(a, b);
      let want = edgeSize(a, b);
      // A long edge may run across a place that wants shorter ones.
      if (l > 2 * Math.min(sizes[a], sizes[b])) {
        const mid = p[a].map((x, k) => (x + p[b][k]) / 2) as V3;
        for (const i of facesOn(a, b)) want = Math.min(want, o.size(mid, unit(faceNormal(i))));
      }
      if (l > (4 / 3) * want) long.push([l, a, b]);
    });
    for (const [, a, b] of long.sort((x, y) => y[0] - x[0])) insert(a, b);
    return long.length;
  };

  /** Needles whose long side is a kept line: their far corner joins the line. */
  const unpin = (): number => {
    let n = 0;
    const count = face.length;
    for (let i = 0; i < count; i++) {
      const t = face[i];
      if (!t || minAngle(p[t[0]], p[t[1]], p[t[2]]) > 0.17) continue;
      const k = [0, 1, 2].reduce((x, y) => (length(t[y], t[(y + 1) % 3]) > length(t[x], t[(x + 1) % 3]) ? y : x));
      const a = t[k], b = t[(k + 1) % 3], u = t[(k + 2) % 3];
      if (!crease.has(key(a, b)) || kept(u).length) continue;
      const l = length(a, b);
      const s = dot(sub(p[u], p[a]), sub(p[b], p[a])) / l ** 2;
      if (!(s > 0.02 && s < 0.98)) continue;
      const v = insert(a, b, s);
      if (collapse(u, v, true)) n++;
    }
    return n;
  };

  /** No triangle around `v` turns over when it moves to `to`. */
  const moveOk = (v: number, to: V3) =>
    around[v].every((i) => {
      const t = face[i]!;
      const n = normalOf(...(t.map((w) => (w === v ? to : p[w])) as [V3, V3, V3]));
      const was = faceNormal(i);
      const ln = Math.hypot(...n), lw = Math.hypot(...was);
      return ln > 1e-9 && (lw < 1e-9 || dot(n, was) > 0.5 * ln * lw);
    });

  /** Remove `u` by pulling it onto its neighbour `v`. */
  const collapse = (u: number, v: number, small: boolean): boolean => {
    const lineU = kept(u);
    const l = length(u, v);
    const want = edgeSize(u, v);
    if (lineU.length) {
      const strict = lineU.some((w) => new Set(sides(u, w)).size > 1);
      if (!crease.has(key(u, v))) {
        if (strict || !small) return false;
      } else if (lineU.length !== 2) {
        // Where lines meet: only specks go. Where labels meet, only the same
        // corner twice, a hair apart.
        if (!small || (strict && (l > 0.02 * want || !around[u].every((i) => around[v].some((j) => label[i] === label[j]))))) return false;
      } else {
        const w = lineU[0] === v ? lineU[1] : lineU[0];
        const stray = Math.min(strayOf(u, v), strayOf(u, w));
        const mid: V3 = [(p[v][0] + p[w][0]) / 2, (p[v][1] + p[w][1]) / 2, (p[v][2] + p[w][2]) / 2];
        const d = unit(sub(p[w], p[v]));
        const off = sub(p[u], p[v]);
        const s = dot(off, d);
        if (Math.hypot(off[0] - s * d[0], off[1] - s * d[1], off[2] - s * d[2]) > stray) return false;
        if (!outline.query(mid[0], mid[1], mid[2], stray + 1e-6)) return false;
        if (crease.has(key(v, w)) && (strict || !small)) return false; // would merge two lines
      }
    }
    const on = facesOn(u, v);
    if (on.length !== 2) return false;
    // Around both ends there may be no other common neighbour (no pinching).
    const rv = ring(v);
    let common = 0;
    for (const w of ring(u)) if (rv.has(w)) common++;
    if (common !== 2) return false;
    let turned = false;
    const next: [number, V3][] = [];
    for (const i of around[u]) {
      if (has(i, v)) continue;
      const t = face[i]!.map((w) => (w === u ? v : w)) as V3;
      const [a, b, c] = t.map((w) => p[w]);
      const n = normalOf(a, b, c), was = faceNormal(i);
      const ln = Math.hypot(...n), lw = Math.hypot(...was);
      if (ln < 1e-9) return false;
      // A speck or a needle has no direction to keep.
      const speck = small && lw < 0.02 * want * want && minAngle(p[face[i]![0]], p[face[i]![1]], p[face[i]![2]]) < 0.05;
      const agree = lw < 1e-9 || speck ? 1 : dot(n, was) / (ln * lw);
      if (agree < (small ? 0.2 : 0.7)) return false;
      if (agree < 0.9998) turned = true;
      for (const w of t) if (w !== v && length(v, w) > (small ? 1.8 : 4 / 3) * edgeSize(v, w) && length(v, w) > length(u, w)) return false;
      if (minAngle(a, b, c) < 0.05 && minAngle(p[face[i]![0]], p[face[i]![1]], p[face[i]![2]]) > 0.05) return false;
      next.push([i, t]);
    }
    if (turned) {
      const stray = Math.max(0.15 * want, small ? l : 0);
      for (const [, t] of next) {
        const [a, b, c] = t.map((w) => p[w]);
        if (!surface.query((a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3, stray)) return false;
      }
    }
    // Lines of `u` carry over to `v`.
    for (const w of lineU) {
      crease.delete(key(u, w));
      if (w !== v) crease.add(key(v, w));
    }
    for (const i of on) drop(i);
    for (const [i, t] of next) {
      face[i] = t;
      around[v].push(i);
    }
    around[u] = [];
    return true;
  };

  const shorten = (below = 0.8): number => {
    let n = 0;
    eachEdge((a, b) => {
      const l = length(a, b), want = edgeSize(a, b);
      if (l >= below * want) return;
      const small = l < 0.3 * want;
      // Keep the end that more lines hold in place.
      const [u, v] = kept(a).length > kept(b).length ? [b, a] : [a, b];
      if (collapse(u, v, small) || collapse(v, u, small)) n++;
    });
    return n;
  };

  const flip = (): number => {
    let n = 0;
    eachEdge((a, b) => {
      const on = facesOn(a, b);
      if (on.length !== 2 || label[on[0]] !== label[on[1]]) return;
      const [i, j] = face[on[0]]![(face[on[0]]!.indexOf(a) + 1) % 3] === b ? on : [on[1], on[0]];
      const c = third(i, a, b), d = third(j, a, b); // i = (a, b, c), j = (b, a, d)
      const ai = minAngle(p[a], p[b], p[c]), aj = minAngle(p[b], p[a], p[d]);
      const line = (u: number) => crease.has(key(a, u)) && crease.has(key(u, b));
      // A needle has no direction of its own, so it may not hold a line that
      // also runs through its far corner.
      const needle = ai < 0.1 || aj < 0.1;
      if (crease.has(key(a, b)) && !(needle && (ai < aj ? line(c) : line(d)))) return;
      if (c === d || around[c].some((k) => has(k, d))) return;
      const ni = faceNormal(i), nj = faceNormal(j);
      if (!needle && dot(ni, nj) < 0.94 * Math.hypot(...ni) * Math.hypot(...nj)) return;
      if (Math.min(minAngle(p[a], p[d], p[c]), minAngle(p[d], p[b], p[c])) <= Math.min(ai, aj) + 1e-3) return;
      const n1 = normalOf(p[a], p[d], p[c]), n2 = normalOf(p[d], p[b], p[c]);
      const ref: V3 = [ni[0] + nj[0], ni[1] + nj[1], ni[2] + nj[2]];
      const lr = Math.hypot(...ref);
      if (dot(n1, ref) < 0.8 * lr * Math.hypot(...n1) || dot(n2, ref) < 0.8 * lr * Math.hypot(...n2)) return;
      const lab = label[i];
      crease.delete(key(a, b));
      drop(i);
      drop(j);
      add([a, d, c], lab);
      add([d, b, c], lab);
      n++;
    });
    return n;
  };

  const relax = () => {
    for (let v = 0; v < p.length; v++) {
      if (!around[v].length) continue;
      const line = kept(v);
      let to: V3 | null = null;
      if (line.length) {
        const e = between(v, line);
        if (!e) continue;
        const [a, b] = e;
        to = outline.query((p[a][0] + p[b][0]) / 2, (p[a][1] + p[b][1]) / 2, (p[a][2] + p[b][2]) / 2, sizes[v])?.point ?? null;
        // Stay on this line, not one that runs close by.
        if (to && Math.hypot(...sub(to, p[v])) > sizes[v] / 2) to = null;
      } else {
        const c: V3 = [0, 0, 0], n: V3 = [0, 0, 0];
        let w = 0;
        for (const i of around[v]) {
          const t = face[i]!, x = faceNormal(i);
          // Weighting by area over size² keeps the grading.
          const g = Math.hypot(...x) / ((sizes[t[0]] + sizes[t[1]] + sizes[t[2]]) / 3) ** 2;
          w += g;
          for (let k = 0; k < 3; k++) {
            n[k] += x[k];
            c[k] += (g * (p[t[0]][k] + p[t[1]][k] + p[t[2]][k])) / 3;
          }
        }
        if (w <= 0) continue;
        const u = unit(n);
        const d: V3 = [c[0] / w - p[v][0], c[1] / w - p[v][1], c[2] / w - p[v][2]];
        const s = dot(d, u);
        to = onSurface([p[v][0] + d[0] - s * u[0], p[v][1] + d[1] - s * u[1], p[v][2] + d[2] - s * u[2]], u, sizes[v]);
      }
      if (to && moveOk(v, to)) p[v] = to;
    }
  };

  const resize = () => (sizes = p.map((_, v) => (around[v].length ? vertexSize(v) : Infinity)));
  resize();
  // Dense input first: everything after works on far fewer triangles.
  for (let k = 0; k < 6; k++) if (shorten() < 0.02 * face.length) break;
  const rounds = o.iterations ?? 10;
  for (let k = 0; k < rounds; k++) {
    resize();
    for (let j = 0; j < 12 && split(); j++);
    shorten();
    unpin();
    flip();
    relax();
  }
  // Last needles.
  resize();
  for (let k = 0; k < 6; k++) if (!(shorten(0.1) + unpin() + flip())) break;

  // ------------------------------------------------------------------ result
  const at = new Int32Array(p.length).fill(-1);
  const v: number[] = [], f: number[] = [], l: number[] = [];
  face.forEach((t, i) => {
    if (!t) return;
    for (const w of t) {
      if (at[w] < 0) {
        at[w] = v.length / 3;
        v.push(...p[w]);
      }
      f.push(at[w]);
    }
    l.push(label[i]);
  });
  return { mesh: { v: Float64Array.from(v), f: Uint32Array.from(f) }, label: Uint8Array.from(l) };
}
