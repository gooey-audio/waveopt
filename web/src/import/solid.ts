// Solid operations (unions, cuts, prisms) for the mesh import, on the
// `manifold-3d` WebAssembly module. Objects are not freed one by one: the
// import runs in a worker that ends with its task (`client.ts`).

import type { CrossSection, Manifold, ManifoldToplevel, SimplePolygon } from "manifold-3d";
import { bounds, compact, type Mesh, type P2, type V3 } from "./mesh";

export type Solid = Manifold;

let wasm: ManifoldToplevel | null = null;

/** Load the module once; `url` is where the bundler put its .wasm file. */
export async function loadSolids(url?: string): Promise<void> {
  if (wasm) return;
  const { default: init } = await import("manifold-3d");
  const m = await init(url ? { locateFile: () => url } : undefined);
  m.setup();
  wasm = m;
}

function api(): ManifoldToplevel {
  if (!wasm) throw new Error("the solid modeller is not loaded");
  return wasm;
}

/** The solid inside a closed mesh, or null if it is not a valid one. */
export function solidOf(m: Mesh): Solid | null {
  const { Manifold, Mesh } = api();
  try {
    const s = Manifold.ofMesh(new Mesh({ numProp: 3, vertProperties: Float32Array.from(m.v), triVerts: Uint32Array.from(m.f) }));
    return s.isEmpty() ? null : s;
  } catch {
    return null;
  }
}

export function meshOf(s: Solid): Mesh {
  const m = s.getMesh();
  if (m.numProp === 3) return compact(m.vertProperties, m.triVerts);
  const v = new Float64Array(3 * m.numVert);
  for (let i = 0; i < m.numVert; i++) for (let k = 0; k < 3; k++) v[3 * i + k] = m.vertProperties[m.numProp * i + k];
  return compact(v, m.triVerts);
}

export const union = (s: Solid[]): Solid => (s.length === 1 ? s[0] : api().Manifold.union(s));

/** Disc of `radius` from z = `lo` to `hi` about the Z axis. */
export const cylinder = (radius: number, lo: number, hi: number, segments = 96): Solid => api().Manifold.cylinder(hi - lo, radius, radius, segments).translate(0, 0, lo);

export function roundedBox(w: number, h: number, d: number, r: number): Solid {
  const { Manifold } = api();
  const e = Math.max(Math.min(r, 0.49 * Math.min(w, h, d)), 0.1);
  const ball = Manifold.sphere(e, 24);
  const corners: Solid[] = [];
  for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) corners.push(ball.translate(x * (w / 2 - e), y * (h / 2 - e), z * (d / 2 - e)));
  return Manifold.hull(corners);
}

// ------------------------------------------------------------------ outlines
/** A flat region, as rings: outer ones counter-clockwise, holes clockwise. */
export type Rings = P2[][];

const rings = (c: CrossSection): Rings => c.toPolygons() as SimplePolygon[] as Rings;

/** What the body covers, seen along Z. */
export const shadow = (s: Solid): Rings => rings(s.project().simplify(1e-3));

/** Grow (or shrink) a region by `by`, with round corners. */
export const grown = (r: Rings, by: number): Rings => rings(new (api().CrossSection)(r, "Positive").offset(by, "Round", 2, 64));

/** Straighten outlines within `eps`. */
export const simplified = (r: Rings, eps: number): Rings => rings(new (api().CrossSection)(r, "Positive").simplify(eps));

/** The region from height `lo` to `hi`. */
export const prism = (r: Rings, lo: number, hi: number): Solid => new (api().CrossSection)(r, "Positive").extrude(hi - lo).translate(0, 0, lo);

/** Triangles over a ring, wound like it. */
export const triangulate = (ring: P2[]): V3[] => api().triangulate([ring]) as V3[];

/** Turn a solid built in the axes `frame` (rows) into world axes. */
export const inFrame = (s: Solid, [u, v, n]: [V3, V3, V3]): Solid => s.transform([...u, 0, ...v, 0, ...n, 0, 0, 0, 0, 1]);

export const isSimple = (ring: P2[], area: number): boolean => {
  // Loops that cross themselves cover less (or more) than their signed area.
  const c = new (api().CrossSection)([ring], "NonZero").area();
  return Math.abs(c - Math.abs(area)) < 1e-3 * Math.abs(area) + 1e-6;
};

/** `s` without the faces' needless detail: within `tolerance` of it. */
export const tidy = (s: Solid, tolerance: number): Solid => s.simplify(tolerance);

export const height = (s: Solid): [number, number] => {
  const [lo, hi] = bounds(meshOf(s));
  return [lo[2], hi[2]];
};
