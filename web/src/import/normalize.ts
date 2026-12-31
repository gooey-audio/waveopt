// Cleans up an imported mesh and moves it into the studio's frame: one closed
// body in mm, throat centre at the origin, source plane z = 0, +Z to the
// mouth, X horizontal and Y vertical. The browser's counterpart of
// python/waveopt_studio/normalize.py.

import { Closest } from "./closest";
import { areaVector, bounds, concat, faceNormals, flipped, headOf, isClosed, loops, moved, pick, ringArea, ringCentroid, ringContains, rotated, sample, split, topology, volume, weld, type Mesh, type P2, type V3 } from "./mesh";
import { grown, meshOf, prism, shadow, solidOf, tidy, union, type Rings, type Solid } from "./solid";

export const UNITS: Record<string, number> = { mm: 1, cm: 10, m: 1000, in: 25.4 };

/** A problem with the file or the choices made, in words for the dialog. */
export class ImportError extends Error {}

/** Fill gaps of one or two triangles. */
function patchSpecks(m: Mesh): Mesh {
  const t = topology(m);
  const gap: number[] = [];
  for (let h = 0; h < t.count.length; h++) if (t.count[h] === 1) gap.push(h);
  if (!gap.length) return m;
  const tail = gap.map((h) => headOf(m.f, h)), head = gap.map((h) => m.f[h]);
  const f: number[] = [];
  for (const l of loops(tail, head)) {
    const r = l.map((e) => tail[e]);
    if (r.length === 3) f.push(...r);
    else if (r.length === 4) f.push(r[0], r[1], r[2], r[0], r[2], r[3]);
  }
  return f.length ? { v: m.v, f: Uint32Array.from([...m.f, ...f]) } : m;
}

/** Clean the triangles of a file and join its bodies. */
export function loadParts(positions: ArrayLike<number>, units: string, allowOpen: boolean): { mesh: Mesh; notes: string[] } {
  const notes: string[] = [];
  if (positions.length < 9) throw new ImportError("no triangles found in the file");
  const raw: Mesh = { v: Float64Array.from(positions), f: Uint32Array.from({ length: positions.length / 3 }, (_, i) => i) };
  if (!raw.v.every(Number.isFinite)) throw new ImportError("the file has invalid coordinates");
  const [lo, hi] = bounds(raw);
  const size = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
  let u = units;
  if (u === "auto") {
    u = size < 5 ? "m" : "mm";
    if (u === "m") notes.push(`the model is ${size.toFixed(2)} units across: read as metres`);
    else if (size < 60) notes.push(`the model is only ${size.toFixed(0)} mm across: if it was drawn in inches or cm, set the units`);
  }
  if (!UNITS[u]) throw new ImportError(`unknown units ${u}`);
  for (let i = 0; i < raw.v.length; i++) raw.v[i] *= UNITS[u];
  let t = weld(raw, 3);
  const { area } = faceNormals(t);
  t = weld(pick(t, (i) => area[i] > 1e-6), 3); // CAD exports carry zero-area slivers
  if (!t.f.length) throw new ImportError("no triangles found in the file");
  const closed: Mesh[] = [], open: Mesh[] = [];
  for (let b of split(t)) {
    if (b.f.length < 0.005 * t.f.length) continue; // stray fragments
    if (!isClosed(b)) b = patchSpecks(b);
    if (isClosed(b)) closed.push(volume(b) < 0 ? flipped(b) : b);
    else if (allowOpen) open.push(b);
    else throw new ImportError("the mesh is not closed: try the baffle mount, which only needs the front surface, or mark the source");
  }
  if (closed.length > 1) {
    const solids = closed.map(solidOf);
    if (solids.every((s) => s)) closed.splice(0, closed.length, meshOf(union(solids as Solid[])));
  }
  if (!closed.length && !open.length) throw new ImportError("no usable bodies in the file");
  return { mesh: concat([...closed, ...open]), notes };
}

// ------------------------------------------------------------------ throat
/** Outlines of the cut through `t` at height z. */
function section(t: Mesh, z: number): Rings {
  const { v, f } = t;
  const at = new Map<number, number>();
  const pts: P2[] = [];
  const n = v.length / 3;
  const crossing = (a: number, b: number) => {
    const k = a < b ? a * n + b : b * n + a;
    let i = at.get(k);
    if (i === undefined) {
      const s = (z - v[3 * a + 2]) / (v[3 * b + 2] - v[3 * a + 2]);
      at.set(k, (i = pts.length));
      pts.push([v[3 * a] + s * (v[3 * b] - v[3 * a]), v[3 * a + 1] + s * (v[3 * b + 1] - v[3 * a + 1])]);
    }
    return i;
  };
  const tail: number[] = [], head: number[] = [];
  for (let i = 0; i < f.length; i += 3) {
    const up = [0, 1, 2].map((k) => v[3 * f[i + k] + 2] >= z);
    if (up[0] === up[1] && up[1] === up[2]) continue;
    // The corner on its own side, then the others in order.
    const k = up[0] === up[1] ? 2 : up[1] === up[2] ? 0 : 1;
    const a = f[i + k], b = f[i + ((k + 1) % 3)], c = f[i + ((k + 2) % 3)];
    const p = crossing(a, b), q = crossing(c, a);
    tail.push(up[k] ? q : p);
    head.push(up[k] ? p : q);
  }
  return loops(tail, head).map((l) => l.map((e) => pts[tail[e]]));
}

/** Centre and equivalent radius of the hole around `at` in the cut at z. */
export function bore(t: Mesh, z: number, at: P2 = [0, 0]): { centre: P2; radius: number } | null {
  const around = section(t, z).filter((r) => r.length > 2 && ringContains(r, at)).sort((a, b) => Math.abs(ringArea(b)) - Math.abs(ringArea(a)));
  // The first is the outside of the part, the next its bore.
  if (around.length < 2) return null;
  return { centre: ringCentroid(around[1]), radius: Math.sqrt(Math.abs(ringArea(around[1])) / Math.PI) };
}

/** Height above the rear of the narrowest bore in the rear half (the lowest
 * on ties): recesses for the driver sit below it. */
function findThroat(t: Mesh, at: P2, step = 0.25): number {
  const [lo, hi] = bounds(t);
  let best: [number, number] | null = null;
  for (let z = lo[2] + step; z < lo[2] + 0.5 * (hi[2] - lo[2]); z += step) {
    const b = bore(t, z, at);
    if (b && (!best || b.radius < best[1] - 0.05)) best = [z, b.radius];
  }
  if (!best) throw new ImportError("no throat found along the axis: check the mouth direction, or mark the source on the mesh");
  return best[0] - lo[2];
}

// ------------------------------------------------------------ baffle mount
/** Solid under the front-visible surface, down to 5 mm below its floor: what a
 * flush-mounted part presents to the room. Hidden back structure (ribs,
 * pockets, screw bosses) goes away and through-holes such as screw holes are
 * plugged. With `bore`, the hole on the axis stays open and its floor is
 * z = 0; otherwise `caps` close the marked holes. An open sheet may be wound
 * either way: `bothSides`.
 *
 * Each patch of front-facing triangles is swept down to the base, and the
 * sweeps are joined. */
export function fillBack(t: Mesh, caps: Mesh[], { bore, bothSides }: { bore: boolean; bothSides: boolean }): { mesh: Mesh; floor: number } {
  if (!bothSides) {
    const s = solidOf(t);
    if (s) t = meshOf(tidy(s, 0.01)); // print files are far denser than this needs
  }
  t = concat([t, ...caps]);
  // On a 1 µm lattice "vertical" is exact, so neighbouring sweeps meet.
  const v = t.v.map((x, i) => (i % 3 === 2 ? x : Math.round(x * 1000) / 1000));
  const f: number[] = [];
  for (let i = 0; i < t.f.length; i += 3) {
    const [a, b, c] = [t.f[i], t.f[i + 1], t.f[i + 2]];
    const x = (k: number) => Math.round(v[3 * k] * 1000), y = (k: number) => Math.round(v[3 * k + 1] * 1000);
    const area = (x(b) - x(a)) * (y(c) - y(a)) - (x(c) - x(a)) * (y(b) - y(a));
    if (area > 0) f.push(a, b, c);
    else if (area < 0 && bothSides) f.push(a, c, b);
  }
  if (!f.length) throw new ImportError("nothing faces the front: check the mouth direction");
  const front = weld({ v, f: Uint32Array.from(f) }, 4);
  const base = bounds(front)[0][2] - 10;
  // A patch must not run under itself, so it ends at sharp edges.
  const { n } = faceNormals(front);
  const level = (h: number, k: number) => n[3 * ((h / 3) | 0) + k];
  const patches = split(front, (h, t) => front.f[h] !== front.f[t] && level(h, 0) * level(t, 0) + level(h, 1) * level(t, 1) + level(h, 2) * level(t, 2) > 0.94);
  const sweeps: Solid[] = [];
  for (const p of patches) {
    const s = sweep(p, base);
    if (s) sweeps.push(s);
    // Slivers may vanish, but not more.
    else if (areaVector(p)[2] > 0.5) throw new ImportError("the front surface is not clean enough to fill behind it: repair the mesh, or use the free-standing mount");
  }
  let body = union(sweeps);

  const outline = shadow(body);
  const outer = outline.reduce((a, b) => (Math.abs(ringArea(b)) > Math.abs(ringArea(a)) ? b : a));
  const plugs: Solid[] = [];
  for (const r of outline) {
    if (r === outer || ringArea(r) > 0 || (bore && ringContains(r, [0, 0]))) continue;
    // Level with the rim, as the screw head would be.
    const rim = grown([[...r].reverse()], 0.05);
    const top = heightAround(front, rim.flat());
    if (Number.isFinite(top)) plugs.push(prism(grown([[...r].reverse()], 0.01), base, top));
  }
  if (plugs.length) body = union([body, ...plugs]);
  const floor = bore ? 0 : Math.min(0, lowestFloor(meshOf(body), base));
  // Nothing is lower than the floor, and islands beside the part go.
  body = union([body, prism([outer], base, floor)]);
  if (outline.some((r) => r !== outer && ringArea(r) > 0 && !ringContains(outer, r[0]))) body = body.intersect(prism([outer], base - 1, bounds(front)[1][2] + 1));
  const shells = split(meshOf(tidy(body.trimByPlane([0, 0, 1], floor - 5), 0.01)));
  return { mesh: shells.reduce((a, b) => (volume(b) > volume(a) ? b : a)), floor };
}

/** Height of the lowest ground. The base itself is not: it lies 10 mm below
 * the part, and shows only through hairline gaps. */
function lowestFloor(m: Mesh, base: number): number {
  const { n } = faceNormals(m);
  let low = Infinity;
  for (let i = 0; i < n.length; i += 3) {
    if (n[i + 2] <= 1e-3) continue;
    const z = Math.min(...[0, 1, 2].map((k) => m.v[3 * m.f[i + k] + 2]));
    if (z > base + 5) low = Math.min(low, z);
  }
  return low;
}

/** The region under a patch, down to z = `base`. */
function sweep(p: Mesh, base: number): Solid | null {
  const n = p.v.length / 3;
  const v = new Float64Array(2 * p.v.length);
  v.set(p.v);
  for (let i = 0; i < n; i++) v.set([p.v[3 * i], p.v[3 * i + 1], base], 3 * (n + i));
  const f = [...p.f];
  const { twin } = topology(p);
  for (let i = 0; i < p.f.length; i += 3) f.push(n + p.f[i], n + p.f[i + 2], n + p.f[i + 1]);
  for (let h = 0; h < twin.length; h++) {
    if (twin[h] >= 0 && p.f[h] !== p.f[twin[h]]) continue;
    const a = p.f[h], b = headOf(p.f, h);
    f.push(a, n + a, n + b, a, n + b, b);
  }
  return solidOf({ v, f: Uint32Array.from(f) });
}

/** Highest point of the front-facing triangles at any of `points`; -∞ off the part. */
function heightAround({ v, f }: Mesh, points: P2[]): number {
  const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
  const box = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  let top = -Infinity;
  for (let i = 0; i < f.length; i += 3) {
    const a = 3 * f[i], b = 3 * f[i + 1], c = 3 * f[i + 2];
    const out = (lo: number, hi: number, k: number) => Math.max(v[a + k], v[b + k], v[c + k]) < lo || Math.min(v[a + k], v[b + k], v[c + k]) > hi;
    if (out(box[0], box[1], 0) || out(box[2], box[3], 1)) continue;
    const d = (v[b + 1] - v[c + 1]) * (v[a] - v[c]) + (v[c] - v[b]) * (v[a + 1] - v[c + 1]);
    for (const [x, y] of points) {
      const s = ((v[b + 1] - v[c + 1]) * (x - v[c]) + (v[c] - v[b]) * (y - v[c + 1])) / d;
      const u = ((v[c + 1] - v[a + 1]) * (x - v[c]) + (v[a] - v[c]) * (y - v[c + 1])) / d;
      if (s >= -1e-9 && u >= -1e-9 && s + u <= 1 + 1e-9) top = Math.max(top, s * v[a + 2] + u * v[b + 2] + (1 - s - u) * v[c + 2]);
    }
  }
  return top;
}

// ---------------------------------------------------------------- the frame
/** 95th-percentile distance (mm) between the mesh and its mirror image. */
export function asymmetry(t: Mesh, axis: number): number {
  const near = new Closest(t);
  const d = sample(t, 4000).map((p) => {
    p[axis] *= -1;
    return near.query(...p)!.distance;
  });
  return d.sort((a, b) => a - b)[Math.floor(0.95 * (d.length - 1))];
}

export function symmetryOf(x: number, y: number, tol = 1): "xy" | "x" | "off" {
  return Math.max(x, y) <= tol ? "xy" : x <= tol ? "x" : "off";
}

export type Mount = { mode: "free" } | { mode: "baffle"; width: number; height: number; depth: number; edge_radius: number };

const round = (x: number, d: number) => Math.round(x * 10 ** d) / 10 ** d;

/** W×H×D of the baffle box; null: fit the part. */
export type Box = [number | null, number | null, number | null];

export function baffleMount(lo: V3, hi: V3, box: Box): Mount {
  const w = box[0] ?? Math.max(260, hi[0] - lo[0] + 60), h = box[1] ?? Math.max(320, hi[1] - lo[1] + 60), d = box[2] ?? 240;
  return { mode: "baffle", width: round(w, 1), height: round(h, 1), depth: round(d, 1), edge_radius: 12 };
}

export interface Placement {
  /** Rows: the file's axes of studio X, Y and Z. */
  axes: [V3, V3, V3];
  mount: "baffle" | "free";
  box: Box;
}

export interface Fields {
  throat_radius: number;
  symmetry: "xy" | "x" | "off";
  /** The driver behind the throat, still to be added; null when the body has it. */
  plug: { radius: number; length: number } | null;
  mount: Mount;
  size_mm: V3;
  asymmetry_mm: { x: number; y: number };
  source_plane_mm: number;
  /** Lowest height that is part of the sound field. */
  floor_mm: number;
}

/** Place a part by its throat: the narrowest bore near the rear, or the plane
 * `throatZ` above the rear. */
export function normalize(t: Mesh, o: Placement & { throatZ: number | null; throatD: number | null }): { mesh: Mesh; fields: Fields; notes: string[] } {
  const notes: string[] = [];
  t = rotated(t, o.axes);
  let [lo, hi] = bounds(t);
  const mid: P2 = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2];
  const up = o.throatZ ?? findThroat(t, mid);
  const hole = bore(t, lo[2] + up + 0.05, mid);
  if (!hole) throw new ImportError(`no throat ${up.toFixed(1)} mm above the rear: check the mouth direction or the source plane, or mark the source on the mesh`);
  t = moved(t, [-hole.centre[0], -hole.centre[1], -(lo[2] + up)]);
  if (o.mount === "baffle") t = fillBack(t, [], { bore: true, bothSides: false }).mesh;
  if (!isClosed(t)) throw new ImportError("the mesh is not closed");
  const radius = o.throatD ? o.throatD / 2 : hole.radius;
  if (Math.abs(hole.radius - radius) > 1) notes.push(`the bore measures Ø${(2 * hole.radius).toFixed(1)} mm at the source plane`);
  const x = asymmetry(t, 0), y = asymmetry(t, 1);
  [lo, hi] = bounds(t);
  return {
    mesh: t,
    fields: {
      throat_radius: round(radius, 2),
      symmetry: symmetryOf(x, y),
      plug: { radius: Math.max(50, radius + 10), length: 60 },
      mount: o.mount === "baffle" ? baffleMount(lo, hi, o.box) : { mode: "free" },
      size_mm: hi.map((h, k) => round(h - lo[k], 1)) as V3,
      asymmetry_mm: { x: round(x, 2), y: round(y, 2) },
      source_plane_mm: round(up, 2),
      floor_mm: 0,
    },
    notes,
  };
}

