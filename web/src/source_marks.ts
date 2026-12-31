// Which surfaces and holes of an imported mesh drive the air: the data behind
// the picker in the import dialog. Pure (no DOM, no three.js). The server
// (`python/waveopt_studio/sources.py`) finds the surfaces and holes.

export type Vec3 = [number, number, number];

export interface SurveyHole {
  id: number;
  /** "open": a gap in the triangles; "bore": the rim of an opening in a solid. */
  kind: "open" | "bore";
  diameter_mm: number;
  area_mm2: number;
  centre: Vec3;
  /** Out of the body. */
  normal: Vec3;
  rim: Vec3[];
  cap: Vec3[];
}

/** `POST /api/imports/inspect`, in the file's own axes (mm). */
export interface MeshSurvey {
  vertices: Vec3[];
  triangles: Vec3[];
  /** Surface id of each triangle. */
  surfaces: number[];
  holes: SurveyHole[];
  closed: boolean;
  edge_angle: number;
  notes: string[];
}

export interface Mark {
  kind: "hole" | "surface";
  id: number;
  /** Bores: fire the other way than `defaultFires`. */
  flipped?: boolean;
}

/** Mouth direction in the file → file axes of studio X, Y and Z, as
 * `MOUTH_FRAMES` in python/waveopt_studio/normalize.py. */
const FRAMES: Record<string, [Vec3, Vec3, Vec3]> = {
  "+z": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
  "-z": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],
  "+y": [[1, 0, 0], [0, 0, -1], [0, 1, 0]],
  "-y": [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
  "+x": [[0, 1, 0], [0, 0, 1], [1, 0, 0]],
  "-x": [[0, -1, 0], [0, 0, 1], [-1, 0, 0]],
};

/** File axes of studio X, Y and Z; `rotate` turns the part 90° about Z. */
export function studioAxes(mouth: string, rotate: boolean): [Vec3, Vec3, Vec3] {
  const [x, y, z] = FRAMES[mouth] ?? FRAMES["+z"];
  return rotate ? [y.map((v) => -v || 0) as Vec3, x, z] : [x, y, z];
}

export const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** Which way a driver in a bore most likely fires: towards the mouth, or for a
 * hole in a side wall towards the axis. "out" is along the hole's normal. */
export function defaultFires(h: SurveyHole, mouth: Vec3, middle: Vec3): "in" | "out" {
  const ahead = dot(h.normal, mouth);
  if (Math.abs(ahead) > 0.7) return ahead > 0 ? "out" : "in";
  const d = h.centre.map((v, i) => middle[i] - v) as Vec3;
  const along = dot(d, mouth);
  const inward = d.map((v, i) => v - along * mouth[i]) as Vec3;
  return dot(h.normal, inward) > 0 ? "out" : "in";
}

export function fires(m: Mark, h: SurveyHole, mouth: Vec3, middle: Vec3): "in" | "out" {
  const d = defaultFires(h, mouth, middle);
  return m.flipped ? (d === "in" ? "out" : "in") : d;
}

/** Something under the cursor. */
export interface Candidate {
  kind: "hole" | "surface";
  id: number;
  area: number;
  distance: number;
}

/** What a click means: the smallest thing under the cursor, so a throat can be
 * picked through the mouth. Of the two ends of one bore, the nearer. */
export function choose(candidates: Candidate[]): Candidate | null {
  if (!candidates.length) return null;
  const least = Math.min(...candidates.map((c) => c.area));
  return candidates.filter((c) => c.area <= 1.1 * least).reduce((a, b) => (b.distance < a.distance ? b : a));
}

export function toggle(marks: Mark[], kind: Mark["kind"], id: number): Mark[] {
  const rest = marks.filter((m) => m.kind !== kind || m.id !== id);
  return rest.length < marks.length ? rest : [...marks, { kind, id }];
}

/** The `source` field of `POST /api/imports`. */
export function sourceField(survey: MeshSurvey, marks: Mark[], mouth: Vec3, middle: Vec3, independent = false): string {
  return JSON.stringify({
    ...(independent && marks.length > 1 ? { independent: true } : {}),
    edge_angle: survey.edge_angle,
    patches: marks.map((m) =>
      m.kind === "hole" && survey.holes[m.id].kind === "bore"
        ? { kind: m.kind, id: m.id, fires: fires(m, survey.holes[m.id], mouth, middle) }
        : { kind: m.kind, id: m.id },
    ),
  });
}

export interface SurfaceInfo {
  area: number;
  centre: Vec3;
  normal: Vec3;
}

/** Area, centroid and mean normal of every surface. */
export function surfaceInfo(s: MeshSurvey): SurfaceInfo[] {
  const out: SurfaceInfo[] = [];
  s.triangles.forEach((t, i) => {
    const [a, b, c] = t.map((k) => s.vertices[k]);
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const area = 0.5 * Math.hypot(n[0], n[1], n[2]);
    const r = (out[s.surfaces[i]] ??= { area: 0, centre: [0, 0, 0], normal: [0, 0, 0] });
    r.area += area;
    for (let k = 0; k < 3; k++) {
      r.centre[k] += (area * (a[k] + b[k] + c[k])) / 3;
      r.normal[k] += n[k];
    }
  });
  for (const r of out) {
    const len = Math.hypot(...r.normal) || 1;
    r.normal = r.normal.map((v) => v / len) as Vec3;
    r.centre = r.centre.map((v) => v / (r.area || 1)) as Vec3;
  }
  return out;
}
