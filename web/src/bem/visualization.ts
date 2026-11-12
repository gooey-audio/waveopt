// Geometry and data for harmonic BEM playback. All coordinates are solver metres,
// with the mouth at z=0. No interpolation between solved frequencies.
import { C_SOUND, solverVertices, type BemBody } from "./pipeline";
import type { Cx } from "./metrics";

export const FIELD_SETTINGS = { samplesPerWavelength: 8, maxAxisSamples: 256, padding: 0.25, forward: 1 } as const;
export interface FieldRun {
  design: Record<string, any>;
  tier: string;
  meshScale: number;
  frequencies: number[];
}
export const fieldKey = (run: FieldRun) => JSON.stringify([run.design, run.tier, run.meshScale, run.frequencies, FIELD_SETTINGS]);

export interface ExpandedMesh {
  vertices: number[][];
  triangles: number[][];
  /** Expanded triangle → solver triangle (piecewise constant pressure). */
  sourceTriangles: number[];
}
export interface AirSlice {
  plane: "xz" | "yz";
  positions: Float32Array;
  valid: Uint8Array;
  indices: Uint32Array;
  /** Valid grid node → index in the appended observation points. */
  samples: Int32Array;
  width: number;
  height: number;
  spacing: number;
}
export interface FieldFrame {
  frequency: number;
  surface: Float32Array;
  slices: [Float32Array, Float32Array];
  peak: number;
  supported: boolean;
}
export interface PreparedField {
  key: string;
  run: FieldRun;
  body: BemBody;
  mesh: ExpandedMesh;
  slices: [AirSlice, AirSlice];
  frames: FieldFrame[];
  peak: number;
  maxDisplayHz: number;
  warning: string | null;
  preparationMs: number;
}

export function expandBody(body: BemBody): ExpandedMesh {
  const mesh: ExpandedMesh = { vertices: [], triangles: [], sourceTriangles: [] };
  const flips = body.mesh.symmetry === "xy" ? [[1, 1], [-1, 1], [1, -1], [-1, -1]] : body.mesh.symmetry === "x" ? [[1, 1], [-1, 1]] : [[1, 1]];
  const vertices = solverVertices(body);
  for (const [sx, sy] of flips) {
    const offset = mesh.vertices.length;
    mesh.vertices.push(...vertices.map(([x, y, z]) => [sx * x, sy * y, z]));
    body.mesh.triangles.forEach(([a, b, c], i) => {
      mesh.triangles.push((sx * sy < 0 ? [a, c, b] : [a, b, c]).map((j) => j + offset));
      mesh.sourceTriangles.push(i);
    });
  }
  return mesh;
}

type Point = [number, number];
type Segment = [Point, Point];
const EPS = 1e-8;
const close = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]) < EPS;

/** Intersect the actual solid boundary with a central plane. Deduplicate mirror
 * seams and edges lying on the plane, including coplanar faces. */
export function sliceBoundary(mesh: ExpandedMesh, plane: "xz" | "yz"): Segment[] {
  const normal = plane === "xz" ? 1 : 0;
  const axis = plane === "xz" ? 0 : 1;
  const segments = new Map<string, Segment>();
  const coplanar = new Map<string, { segment: Segment; count: number }>();
  const segmentKey = (a: Point, b: Point) => [a, b].map((p) => p.map((x) => Math.round(x / EPS)).join(",")).sort().join(";");
  const add = (a: Point, b: Point) => {
    if (close(a, b)) return;
    segments.set(segmentKey(a, b), [a, b]);
  };
  for (const tri of mesh.triangles) {
    const v = tri.map((i) => mesh.vertices[i]);
    if (v.every((p) => Math.abs(p[normal]) < EPS)) {
      for (let i = 0; i < 3; i++) {
        const a: Point = [v[i][axis], v[i][2]], b: Point = [v[(i + 1) % 3][axis], v[(i + 1) % 3][2]];
        const key = segmentKey(a, b), edge = coplanar.get(key);
        coplanar.set(key, { segment: [a, b], count: (edge?.count ?? 0) + 1 });
      }
      continue;
    }
    const hits: Point[] = [];
    for (let i = 0; i < 3; i++) {
      const a = v[i], b = v[(i + 1) % 3];
      if (Math.abs(a[normal]) < EPS) hits.push([a[axis], a[2]]);
      if ((a[normal] < -EPS && b[normal] > EPS) || (a[normal] > EPS && b[normal] < -EPS)) {
        const t = a[normal] / (a[normal] - b[normal]);
        hits.push([a[axis] + t * (b[axis] - a[axis]), a[2] + t * (b[2] - a[2])]);
      }
    }
    const unique = hits.filter((p, i) => !hits.slice(0, i).some((q) => close(p, q)));
    if (unique.length === 2) add(unique[0], unique[1]);
  }
  // A face lying on the slice is solid boundary throughout its area. Its
  // triangulation diagonals must not toggle the odd/even solid test.
  for (const { segment, count } of coplanar.values()) if (count === 1) add(...segment);
  return [...segments.values()];
}

const distanceToSegment = (p: Point, [a, b]: Segment) => {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
};

/** Odd/even solid classification; source caps close the air cavity at the throat. */
export function isAir(p: Point, boundary: Segment[]): boolean {
  let crossings = 0;
  for (const s of boundary) {
    if (distanceToSegment(p, s) < EPS) return false;
    const [a, b] = s;
    if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])) crossings++;
  }
  return crossings % 2 === 0;
}

/** Exact segment/rectangle overlap (slab clipping). Conservatively removes every
 * cell touched by a wall, even when both endpoints of a thin wall fall in it. */
export function touchesCell([a, b]: Segment, lo: Point, hi: Point): boolean {
  let t0 = 0, t1 = 1;
  for (let d = 0; d < 2; d++) {
    const delta = b[d] - a[d];
    if (Math.abs(delta) < EPS) {
      if (a[d] < lo[d] - EPS || a[d] > hi[d] + EPS) return false;
    } else {
      const p = (lo[d] - EPS - a[d]) / delta, q = (hi[d] + EPS - a[d]) / delta;
      t0 = Math.max(t0, Math.min(p, q));
      t1 = Math.min(t1, Math.max(p, q));
      if (t0 > t1) return false;
    }
  }
  return true;
}

export function buildSlices(mesh: ExpandedMesh, maxFrequency: number, cap = FIELD_SETTINGS.maxAxisSamples): { slices: [AirSlice, AirSlice]; observationPoints: number[][]; maxDisplayHz: number } {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const v of mesh.vertices) for (let d = 0; d < 3; d++) { lo[d] = Math.min(lo[d], v[d]); hi[d] = Math.max(hi[d], v[d]); }
  const largest = Math.max(...hi.map((x, d) => x - lo[d]));
  const padding = largest * FIELD_SETTINGS.padding;
  for (let d = 0; d < 3; d++) { lo[d] -= padding; hi[d] += padding; }
  hi[2] = Math.max(hi[2], largest * FIELD_SETTINGS.forward);
  const target = C_SOUND / (FIELD_SETTINGS.samplesPerWavelength * maxFrequency);
  const observationPoints: number[][] = [];
  const slices = (["xz", "yz"] as const).map((plane): AirSlice => {
    const axis = plane === "xz" ? 0 : 1;
    const width = Math.min(cap, Math.max(2, Math.ceil((hi[axis] - lo[axis]) / target) + 1));
    const height = Math.min(cap, Math.max(2, Math.ceil((hi[2] - lo[2]) / target) + 1));
    const dx = (hi[axis] - lo[axis]) / (width - 1), dz = (hi[2] - lo[2]) / (height - 1);
    const boundary = sliceBoundary(mesh, plane);
    const positions = new Float32Array(width * height * 3), valid = new Uint8Array(width * height);
    const samples = new Int32Array(width * height).fill(-1), indices: number[] = [];
    const at = (i: number, j: number): Point => [lo[axis] + i * dx, lo[2] + j * dz];
    for (let j = 0; j < height; j++) for (let i = 0; i < width; i++) {
      const n = j * width + i, p = at(i, j);
      const xyz = plane === "xz" ? [p[0], 0, p[1]] : [0, p[0], p[1]];
      positions.set(xyz, 3 * n);
      if (isAir(p, boundary)) {
        valid[n] = 1;
        samples[n] = observationPoints.length;
        observationPoints.push(xyz);
      }
    }
    // Mark blocked cells by rasterizing boundary segment bounding boxes. This
    // stays fast on a 256² grid without testing every cell against every face.
    const blocked = new Uint8Array(width * height);
    for (const segment of boundary) {
      const imin = Math.max(0, Math.floor((Math.min(segment[0][0], segment[1][0]) - lo[axis]) / dx) - 1);
      const imax = Math.min(width - 2, Math.floor((Math.max(segment[0][0], segment[1][0]) - lo[axis]) / dx) + 1);
      const jmin = Math.max(0, Math.floor((Math.min(segment[0][1], segment[1][1]) - lo[2]) / dz) - 1);
      const jmax = Math.min(height - 2, Math.floor((Math.max(segment[0][1], segment[1][1]) - lo[2]) / dz) + 1);
      for (let j = jmin; j <= jmax; j++) for (let i = imin; i <= imax; i++) if (touchesCell(segment, at(i, j), at(i + 1, j + 1))) blocked[j * width + i] = 1;
    }
    for (let j = 0; j < height - 1; j++) for (let i = 0; i < width - 1; i++) {
      const a = j * width + i, b = a + 1, c = a + width, d = c + 1;
      if (!blocked[a] && valid[a] && valid[b] && valid[c] && valid[d]) indices.push(a, b, d, a, d, c);
    }
    return { plane, positions, valid, samples, indices: new Uint32Array(indices), width, height, spacing: Math.max(dx, dz) };
  }) as [AirSlice, AirSlice];
  return { slices, observationPoints, maxDisplayHz: C_SOUND / (FIELD_SETTINGS.samplesPerWavelength * Math.max(...slices.map((s) => s.spacing))) };
}

export function makeFrame(frequency: number, surface: Cx[], points: Cx[], triangleCount: number, slices: [AirSlice, AirSlice], maxDisplayHz: number): FieldFrame {
  if (surface.length !== triangleCount) throw new Error("Surface pressure triangle count does not match the solved mesh");
  const check = (p: Cx | undefined): Cx => {
    if (!p || !p.every(Number.isFinite)) throw new Error("Solver returned missing or non-finite acoustic pressure");
    return p;
  };
  let peak = 0;
  const include = (p: Cx) => { check(p); peak = Math.max(peak, Math.hypot(...p)); return p; };
  const surfaceData = new Float32Array(surface.flatMap(include));
  const sliceData = slices.map((s) => {
    const data = new Float32Array(2 * s.valid.length);
    s.samples.forEach((index, n) => { if (index >= 0) data.set(include(check(points[index])), 2 * n); });
    return data;
  }) as [Float32Array, Float32Array];
  return { frequency, surface: surfaceData, slices: sliceData, peak, supported: frequency <= maxDisplayHz * (1 + 1e-8) };
}

/** exp(+iωt): the minus sign on Im(P) is essential for outward travel. */
export const pressureAtPhase = (p: Cx, phase: number) => p[0] * Math.cos(phase) - p[1] * Math.sin(phase);
export function nearestFrequency(frames: FieldFrame[], hz = 1000): number {
  return frames.reduce((best, f, i) => f.supported && (!frames[best]?.supported || Math.abs(f.frequency - hz) < Math.abs(frames[best].frequency - hz)) ? i : best, -1);
}
