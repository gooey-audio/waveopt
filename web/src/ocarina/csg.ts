// Printable ocarina solid: evaluate the Rust print recipe (horn-wasm
// `ocarina_print_recipe`) with manifold-3d in the browser, then place it on
// the bed and write a binary STL. Nothing here needs the studio server.

import ManifoldModule from "manifold-3d";
import wasmUrl from "manifold-3d/manifold.wasm?url";

type M3D = Awaited<ReturnType<typeof ManifoldModule>>;
type Manifold = InstanceType<M3D["Manifold"]>;

let modulePromise: Promise<M3D> | null = null;

export function manifold(): Promise<M3D> {
  modulePromise ??= ManifoldModule({ locateFile: () => wasmUrl }).then((m) => {
    m.setup();
    return m;
  });
  return modulePromise;
}

type V3 = [number, number, number];
type Shape =
  | { op: "prism"; polygon: [number, number][]; z: [number, number] }
  | { op: "box"; min: V3; max: V3 }
  | { op: "cylinder"; center: [number, number]; z: [number, number]; r: number }
  | { op: "cone"; center: [number, number]; z0: number; r0: number; z1: number; r1: number }
  | { op: "hull"; points: V3[] };

export interface Recipe {
  steps: { mode: "add" | "cut"; part: string; shape: Shape }[];
  /** Row-major 3×4 placement on the bed. */
  transform: number[][];
  expected: { genus: number; cavity_mm3: number; size: V3 };
  bed: V3;
}

export interface PrintSolid {
  positions: Float32Array;
  indices: Uint32Array;
  genus: number;
  expectedGenus: number;
  /** Plastic volume (mm³) and the bounding box on the bed (mm). */
  volume: number;
  size: V3;
  fitsBed: boolean;
}

const segs = (r: number) => Math.max(24, Math.ceil((2 * Math.PI * r) / 0.4));

function shape(M: M3D, s: Shape): Manifold {
  switch (s.op) {
    case "prism":
      return M.Manifold.extrude([s.polygon], s.z[1] - s.z[0]).translate([0, 0, s.z[0]]);
    case "box":
      return M.Manifold.cube([s.max[0] - s.min[0], s.max[1] - s.min[1], s.max[2] - s.min[2]]).translate(s.min);
    case "cylinder":
      return M.Manifold.cylinder(s.z[1] - s.z[0], s.r, s.r, segs(s.r)).translate([s.center[0], s.center[1], s.z[0]]);
    case "cone": {
      const [z0, r0, z1, r1] = s.z1 >= s.z0 ? [s.z0, s.r0, s.z1, s.r1] : [s.z1, s.r1, s.z0, s.r0];
      return M.Manifold.cylinder(z1 - z0, r0, r1, segs(Math.max(r0, r1))).translate([s.center[0], s.center[1], z0]);
    }
    case "hull":
      return M.Manifold.hull(s.points);
  }
}

/** Run the recipe; the caller owns nothing (all manifolds are freed). */
export async function buildPrintSolid(recipe: Recipe): Promise<PrintSolid> {
  const M = await manifold();
  let acc: Manifold | null = null;
  for (const st of recipe.steps) {
    const s = shape(M, st.shape);
    if (!acc) {
      if (st.mode === "cut") throw new Error(`recipe starts with a cut (${st.part})`);
      acc = s;
      continue;
    }
    const next: Manifold = st.mode === "add" ? acc.add(s) : acc.subtract(s);
    acc.delete();
    s.delete();
    acc = next;
  }
  if (!acc) throw new Error("empty recipe");
  const status = String(acc.status());
  if (!status.includes("NoError")) {
    acc.delete();
    throw new Error(`print solid is not a valid manifold: ${status}`);
  }
  const mesh = acc.getMesh();
  const genus = acc.genus();
  const volume = acc.volume();
  acc.delete();
  const n = mesh.numProp;
  const src = mesh.vertProperties;
  const nv = src.length / n;
  const T = recipe.transform;
  const positions = new Float32Array(nv * 3);
  const lo: V3 = [Infinity, Infinity, Infinity];
  const hi: V3 = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < nv; i++) {
    const x = src[i * n], y = src[i * n + 1], z = src[i * n + 2];
    for (let k = 0; k < 3; k++) {
      const v = T[k][0] * x + T[k][1] * y + T[k][2] * z + T[k][3];
      positions[i * 3 + k] = v;
      lo[k] = Math.min(lo[k], v);
      hi[k] = Math.max(hi[k], v);
    }
  }
  // Rest exactly on the bed (z = 0) and centre in x/y.
  const shift: V3 = [-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]];
  for (let i = 0; i < nv; i++) for (let k = 0; k < 3; k++) positions[i * 3 + k] += shift[k];
  const size: V3 = [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]];
  return {
    positions,
    indices: new Uint32Array(mesh.triVerts),
    genus,
    expectedGenus: recipe.expected.genus,
    volume,
    size,
    fitsBed: size.every((s, k) => s <= recipe.bed[k]),
  };
}

/** Binary STL (little endian, zero attribute bytes). */
export function stlBytes(positions: Float32Array, indices: Uint32Array, header = "WaveOpt ocarina"): Uint8Array {
  const count = indices.length / 3;
  const buf = new ArrayBuffer(84 + 50 * count);
  const out = new Uint8Array(buf);
  out.set(new TextEncoder().encode(header.slice(0, 79)));
  const dv = new DataView(buf);
  dv.setUint32(80, count, true);
  let o = 84;
  for (let t = 0; t < count; t++) {
    const p = [0, 1, 2].map((k) => indices[3 * t + k] * 3);
    const v = p.map((i) => [positions[i], positions[i + 1], positions[i + 2]]);
    const u = [v[1][0] - v[0][0], v[1][1] - v[0][1], v[1][2] - v[0][2]];
    const w = [v[2][0] - v[0][0], v[2][1] - v[0][1], v[2][2] - v[0][2]];
    const nrm = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
    const l = Math.hypot(nrm[0], nrm[1], nrm[2]) || 1;
    for (let k = 0; k < 3; k++, o += 4) dv.setFloat32(o, nrm[k] / l, true);
    for (const q of v) for (let k = 0; k < 3; k++, o += 4) dv.setFloat32(o, q[k], true);
    o += 2;
  }
  return out;
}
