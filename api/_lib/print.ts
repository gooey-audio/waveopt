// Shared print-geometry pipeline for the hosted export: the same horn-wasm
// print body and manifold3d hole booleans as python/waveopt_studio/export.py.
// The wasm-bindgen nodejs glue is CommonJS (the build renames it to .cjs so it
// does not fight the root package's "type": "module").

import { createRequire } from "node:module";
import ManifoldModule, { type Manifold, type ManifoldToplevel } from "manifold-3d";

const require = createRequire(import.meta.url);

export const STL_HEADER = "WaveOpt Studio waveguide (mm)";
const HOLE_SEGMENTS = 32;

export interface MeshBuffers {
  positions: Float32Array;
  indices: Uint32Array;
  info: string;
  free(): void;
}

export interface Hole {
  center: [number, number];
  z0: number;
  z1: number;
  diameter: number;
  countersink?: [number, number];
  /** Printed internal thread (major diameter, pitch); `diameter` is the minor. */
  thread?: [number, number];
}

/** A closed triangle mesh (mm): the channel between the legs. */
export interface SolidMesh {
  vertices: [number, number, number][];
  triangles: [number, number, number][];
}

/** A separately printed part (the cradle stand), in the body frame. */
export interface Part {
  name: string;
  solids: SolidMesh[];
  cuts: SolidMesh[];
  /** The floor plane (y); it goes onto the bed. */
  floor_y: number;
  notes: string[];
}

/** Steel bracket flat patterns (not printed: drawings for a metal shop). */
export interface Brackets {
  svg: string;
  dxf: string;
  preview: SolidMesh[];
  report: Record<string, any>;
}

export interface PrintInfo {
  holes: Hole[];
  /** Closed solids subtracted with the holes. */
  cuts?: SolidMesh[];
  parts?: Part[];
  brackets?: Brackets | null;
  report: Record<string, any>;
}

interface HornWasm {
  print_mesh(designJson: string, detail: number, tier?: string): MeshBuffers;
}

/** Surface mesh: "preview" = the 3D-view mesh; "print" = ~0.01 mm facets for printing and mould masters. */
export type Tier = "preview" | "print";
export const TIERS: readonly Tier[] = ["preview", "print"];

/** A design the geometry engine refuses to build (validation, bad profiles). */
export class GeometryError extends Error {}

let hornModule: HornWasm | null = null;

function horn(): HornWasm {
  hornModule ??= require("../_lib/wasm/horn_wasm.cjs") as HornWasm;
  return hornModule;
}

export type M3D = ManifoldToplevel;

// Instantiating the CSG wasm costs ~100 ms; keep it warm across invocations.
let manifoldPromise: Promise<M3D> | null = null;

export function manifold(): Promise<M3D> {
  manifoldPromise ??= ManifoldModule().then((m) => {
    m.setup();
    return m;
  });
  return manifoldPromise;
}

/** Points around a printed thread's cross-section. */
const THREAD_SEGMENTS = 48;
/** Twist slices per turn of the thread. */
const THREAD_DIVISIONS = 24;

/**
 * Radius of a thread cutter (the bolt's ISO 60° profile, clearance included)
 * at axial phase u (mm, mod pitch): 1/8 P flat at the major radius, 1/4 P flat
 * at the minor radius and straight flanks between (ISO 68-1).
 */
export function threadRadius(u: number, minor: number, major: number, pitch: number): number {
  const t = (((u / pitch) % 1) + 1) % 1;
  const [rMin, rMaj] = [minor / 2, major / 2];
  const flank = 5 / 16;
  if (t < 1 / 16) return rMaj;
  if (t < 1 / 16 + flank) return rMaj - ((t - 1 / 16) / flank) * (rMaj - rMin);
  if (t < 1 / 16 + flank + 1 / 4) return rMin;
  if (t < 1 - 1 / 16) return rMin + ((t - 1 / 16 - flank - 1 / 4) / flank) * (rMaj - rMin);
  return rMaj;
}

/**
 * A right-hand internal thread cutter along +z from z = 0: the cross-section
 * at height z is the one at z = 0 turned by +360° z / pitch, so a bolt entering
 * from below advances when turned clockwise seen from its head.
 */
export function threadSolid(M: M3D, minor: number, major: number, pitch: number, height: number): Manifold {
  const pts: [number, number][] = [];
  for (let i = 0; i < THREAD_SEGMENTS; i++) {
    const a = (2 * Math.PI * i) / THREAD_SEGMENTS;
    const r = threadRadius((-pitch * a) / (2 * Math.PI), minor, major, pitch);
    pts.push([r * Math.cos(a), r * Math.sin(a)]);
  }
  const turns = height / pitch;
  return M.Manifold.extrude([pts], height, Math.ceil(turns * THREAD_DIVISIONS), 360 * turns);
}

/** One mounting hole as a solid: the bore (or printed thread) plus the countersink cone. */
export function holeSolid(M: M3D, h: Hole): Manifold {
  const r = h.diameter / 2;
  const height = h.z1 - h.z0;
  if (h.thread) {
    // A 45° lead-in at the entry face (1 mm above z0), so the first turn starts
    // cleanly and elephant's foot does not close it.
    const [major, pitch] = h.thread;
    const thread = threadSolid(M, h.diameter, major, pitch, height).translate(h.center[0], h.center[1], h.z0);
    const lead = M.Manifold.cylinder(1.5, major / 2 + 1.5, major / 2, HOLE_SEGMENTS).translate(h.center[0], h.center[1], h.z0);
    return thread.add(lead);
  }
  let solid = M.Manifold.cylinder(height, r, r, HOLE_SEGMENTS).translate(h.center[0], h.center[1], h.z0);
  if (h.countersink) {
    const [top, depth] = h.countersink;
    solid = solid.add(
      M.Manifold.cylinder(depth + 0.01, r, top / 2, HOLE_SEGMENTS).translate(h.center[0], h.center[1], h.z1 - 1 - depth),
    );
  }
  return solid;
}

/** The print body as built by horn-wasm, before any holes are cut. */
export function buildBody(M: M3D, design: unknown, tier: Tier = "preview"): { body: Manifold; info: PrintInfo } {
  let buffers: MeshBuffers;
  try {
    buffers = horn().print_mesh(JSON.stringify(design), 1, tier);
  } catch (e: any) {
    // The wasm throws a plain string on validation errors, like horn-cli's stderr.
    throw new GeometryError(typeof e === "string" ? e : String(e?.message ?? e));
  }

  const info = JSON.parse(buffers.info) as PrintInfo;
  const body = new M.Manifold(
    new M.Mesh({
      numProp: 3,
      vertProperties: new Float32Array(buffers.positions),
      triVerts: new Uint32Array(buffers.indices),
    }),
  );
  buffers.free();

  const status = String(body.status());
  if (!status.includes("NoError")) {
    body.delete();
    throw new GeometryError(`print body is not a valid manifold: ${status}`);
  }
  return { body, info };
}

export function solidFromMesh(M: M3D, m: SolidMesh): Manifold {
  return new M.Manifold(
    new M.Mesh({ numProp: 3, vertProperties: new Float32Array(m.vertices.flat()), triVerts: new Uint32Array(m.triangles.flat()) }),
  );
}

/** The printable body: horn surface plus rear/plate (and any base), mounting holes and the leg channel cut. */
export function buildSolid(M: M3D, design: unknown, tier: Tier = "preview"): { solid: Manifold; info: PrintInfo } {
  const { body, info } = buildBody(M, design, tier);
  const cutters = [...(info.holes ?? []).map((h) => holeSolid(M, h)), ...(info.cuts ?? []).map((c) => solidFromMesh(M, c))];
  if (!cutters.length) return { solid: body, info };

  const cutter = M.Manifold.union(cutters);
  const drilled = body.subtract(cutter);
  body.delete();
  cutter.delete();
  for (const c of cutters) c.delete();
  return { solid: drilled, info };
}

/** A separate part as printed: its solids joined, its holes cut, floor down on the bed (z = 0). */
export function buildPart(M: M3D, part: Part): Manifold {
  const solids = part.solids.map((m) => solidFromMesh(M, m));
  let solid = M.Manifold.union(solids);
  for (const m of solids) m.delete();
  if (part.cuts.length) {
    const cuts = part.cuts.map((m) => solidFromMesh(M, m));
    const cutter = M.Manifold.union(cuts);
    const drilled = solid.subtract(cutter);
    for (const m of [solid, cutter, ...cuts]) m.delete();
    solid = drilled;
  }
  // +90° about x takes +y (up on the cabinet) to +z (up from the bed).
  const placed = solid.rotate([90, 0, 0]).translate([0, 0, -part.floor_y]);
  solid.delete();
  return placed;
}

/** Files that go with the body: separate parts as STL and the bracket drawings. */
export function extraFiles(M: M3D, info: PrintInfo, stem: string): { files: Record<string, Uint8Array>; reports: Record<string, any> } {
  const files: Record<string, Uint8Array> = {};
  const reports: Record<string, any> = {};
  for (const part of info.parts ?? []) {
    const solid = buildPart(M, part);
    const mesh = solid.getMesh();
    files[`${stem}-${part.name}.stl`] = stlBytes(mesh.vertProperties, mesh.triVerts);
    const { min, max } = solid.boundingBox();
    reports[part.name] = {
      size_mm: [max[0] - min[0], max[1] - min[1], max[2] - min[2]],
      volume_cm3: solid.volume() / 1000,
      genus: solid.genus(),
      pieces: solid.decompose().length,
      triangles: solid.numTri(),
    };
    solid.delete();
  }
  if (info.brackets) {
    files[`${stem}-brackets.svg`] = new TextEncoder().encode(info.brackets.svg);
    files[`${stem}-brackets.dxf`] = new TextEncoder().encode(info.brackets.dxf);
    reports.brackets = info.brackets.report;
  }
  return { files, reports };
}

/** Binary STL, byte for byte the same layout as `stl_bytes` in export.py. */
export function stlBytes(vertices: Float32Array, triangles: Uint32Array): Uint8Array {
  const count = triangles.length / 3;
  const buf = new ArrayBuffer(84 + 50 * count);
  const view = new DataView(buf);
  const header = new Uint8Array(buf, 0, 80);
  header.fill(0x20); // Python pads the header with spaces
  header.set(new TextEncoder().encode(STL_HEADER));
  view.setUint32(80, count, true);

  let at = 84;
  const v = (i: number) => [vertices[3 * i], vertices[3 * i + 1], vertices[3 * i + 2]] as const;
  for (let t = 0; t < count; t++) {
    const a = v(triangles[3 * t]);
    const b = v(triangles[3 * t + 1]);
    const c = v(triangles[3 * t + 2]);
    // Normal = normalize((b - a) × (c - a)), recomputed rather than trusted.
    const ux = b[0] - a[0];
    const uy = b[1] - a[1];
    const uz = b[2] - a[2];
    const wx = c[0] - a[0];
    const wy = c[1] - a[1];
    const wz = c[2] - a[2];
    let nx = uy * wz - uz * wy;
    let ny = uz * wx - ux * wz;
    let nz = ux * wy - uy * wx;
    const len = Math.max(Math.hypot(nx, ny, nz), 1e-20);
    nx /= len;
    ny /= len;
    nz /= len;
    for (const value of [nx, ny, nz, ...a, ...b, ...c]) {
      view.setFloat32(at, value, true);
      at += 4;
    }
    view.setUint16(at, 0, true); // attribute byte count
    at += 2;
  }
  return new Uint8Array(buf);
}

export function slug(name: unknown): string {
  const s = String(name ?? "waveguide").replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
  return s || "waveguide";
}
