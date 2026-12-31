// From an imported part to the body the BEM solver works on: the browser's
// counterpart of `bem_mesh` in python/waveopt_studio/references.py.

import type { BemBody } from "../bem/pipeline";
import { SOURCE_TAG } from "../bem/pipeline";
import { Closest } from "./closest";
import { bounds, compact, concat, faceNormals, pick, ringArea, Sets, split, topology, totalArea, volume, type Mesh, type V3 } from "./mesh";
import type { Fields } from "./normalize";
import { remesh } from "./remesh";
import { cylinder, grown, meshOf, prism, roundedBox, shadow, simplified, solidOf, tidy, union, type Solid } from "./solid";
import { drivenFaces, type SourceFields } from "./sources";

const HORN_TAG = 1, ENCLOSURE_TAG = 3, OUTER_TAG = 5;
/** Labels while meshing: the driven surface, and the cuts at x = 0 and y = 0. */
const BODY = 0, SOURCE = 1, CUT = 2;
/** The box overlaps the part's walls by this much (mm). */
const POCKET_INSET = 1;
/** Element size (mm) per mesh tier; far from the horn (box, driver, outer walls) coarser. */
const EDGE: Record<string, number> = { quick: 6, full: 3.5 };
const FAR_EDGE: Record<string, number> = { quick: 20, full: 12 };
/** Elements across the radius of a marked source, and the finest they get (mm). */
const SOURCE_ELEMENTS = 3, MIN_SOURCE_EDGE = 1.5;
/** How fast elements grow away from where they must be fine. */
const GROWTH = 0.35;
/** How far the rim of the source may stray (mm). */
const RIM_STRAY = 0.1;

export type ImportFields = Fields & { source?: SourceFields };

function solid(m: Mesh): Solid {
  const s = solidOf(m);
  if (!s) throw new Error("the imported body is not a valid solid");
  return s;
}

/** Closed simulation body. Free-standing: the part, with the driver as a plug
 * behind the throat unless the body has it. Baffle: the part flush in the
 * front of a rounded box. */
function simulationBody(part: Mesh, o: ImportFields): Solid {
  const p = solid(part);
  if (o.mount.mode === "free") {
    if (!o.plug) return p;
    // The driver may seal pockets in the rear: cavities, wound inwards, make no sound.
    const shells = split(meshOf(union([p, cylinder(o.plug.radius, -o.plug.length, 0)])));
    return solid(concat(shells.filter((s) => volume(s) > 0)));
  }
  const { width, height, depth, edge_radius } = o.mount;
  const front = bounds(part)[1][2];
  const box = roundedBox(width, height, depth, edge_radius).translate(0, 0, front - depth / 2);
  const outer = shadow(p).reduce((a, b) => (Math.abs(ringArea(b)) > Math.abs(ringArea(a)) ? b : a));
  const pocket = prism(grown(simplified([outer], 0.05), -POCKET_INSET), 0, front + 5);
  const shells = split(meshOf(union([box.subtract(pocket), p])));
  // Without the closed pockets behind the part.
  return solid(shells.reduce((a, b) => (totalArea(b) > totalArea(a) ? b : a)));
}

/** The throat of an unmarked import: the floor of the bore, level at z = 0
 * around the axis, whatever its outline. */
function throatFaces(m: Mesh): boolean[] {
  const { n } = faceNormals(m);
  const count = m.f.length / 3;
  const floor = Array.from({ length: count }, (_, i) => n[3 * i + 2] > 0.99 && [0, 1, 2].every((k) => Math.abs(m.v[3 * m.f[3 * i + k] + 2]) < 0.05));
  const { twin } = topology(m);
  const sets = new Sets(count);
  twin.forEach((t, h) => {
    const i = (h / 3) | 0, j = (t / 3) | 0;
    if (t > h && floor[i] && floor[j]) sets.join(i, j);
  });
  const near = new Closest(pick(m, (i) => floor[i])).query(0, 0, 0);
  if (!near) return floor;
  let at = -1; // `near` counts the floor's triangles only
  for (let i = 0, k = 0; i < count && at < 0; i++) if (floor[i] && k++ === near.face) at = i;
  const own = sets.find(at);
  return floor.map((x, i) => x && sets.find(i) === own);
}

const cutsOf = (symmetry: "xy" | "x" | "off") => ({ xy: [0, 1], x: [0], off: [] })[symmetry];

/** The solver mesh of an import: tier "quick" or "full". */
export function bemBody(part: Mesh, patch: Mesh | null, o: ImportFields, tier: string): BemBody & { source?: SourceFields } {
  const edge = EDGE[tier] ?? EDGE.quick, far = FAR_EDGE[tier] ?? FAR_EDGE.quick;
  const cuts = cutsOf(o.symmetry);
  let body = simulationBody(part, o);
  for (const axis of cuts) body = body.trimByPlane([0, 1, 2].map((k) => (k === axis ? 1 : 0)) as V3, 0);
  // The solver sees a tenth of a millimetre at most; the file may have far more.
  const m = meshOf(tidy(body, 0.01));

  const on = patch ? drivenFaces(m, patch) : throatFaces(m);
  if (!on.some((x) => x)) throw new Error("the driven surface was not found on the simulation body");
  const driven = faceNormals(m).area.reduce((a, x, i) => a + (on[i] ? x : 0), 0) * 2 ** cuts.length;
  // A throat diameter may be given that is smaller than the bore.
  const within = !patch && driven > 1.1 * Math.PI * o.throat_radius ** 2 ? o.throat_radius : Infinity;
  const label = on.map((x, i) => {
    for (const axis of cuts) if ([0, 1, 2].every((k) => Math.abs(m.v[3 * m.f[3 * i + k] + axis]) < 0.005)) return CUT + axis;
    return x ? SOURCE : BODY;
  });

  const front = bounds(part)[1][2];
  let radius = 0;
  for (let i = 0; i < part.v.length; i += 3) radius = Math.max(radius, Math.hypot(part.v[i], part.v[i + 1]));
  radius += 30;
  const fine = o.source ? Math.min(edge, Math.max(MIN_SOURCE_EDGE, o.source.min_radius_mm / SOURCE_ELEMENTS)) : edge;
  const source = new Closest(pick(m, (i) => label[i] === SOURCE));
  /** Exterior that does not see the sound field from the horn is coarse. */
  const size = (p: V3, d: V3): number => {
    const r = Math.hypot(p[0], p[1]);
    let away = Math.max(r - radius, o.floor_mm - 2 - p[2]);
    if (d[2] < -0.7) away = Infinity;
    else if (p[0] * d[0] + p[1] * d[1] > 0.7 * r) away = Math.max(away, front - 20 - p[2]);
    const want = away > 0 ? Math.min(far, edge + GROWTH * away) : edge;
    if (want <= fine) return want;
    const near = source.query(p[0], p[1], p[2], (want - fine) / GROWTH);
    return near ? Math.min(want, fine + GROWTH * near.distance) : want;
  };
  const r = remesh(m, { label, size, featureDeg: Math.min(40, o.source?.edge_angle ?? 40), exact: { label: SOURCE, stray: RIM_STRAY } });

  // Open the cuts: the solver mirrors the body there.
  const v = r.mesh.v.slice();
  for (let i = 0; i < r.label.length; i++) if (r.label[i] >= CUT) for (let k = 0; k < 3; k++) v[3 * r.mesh.f[3 * i + k] + r.label[i] - CUT] = 0;
  const kept: number[] = [], labels: number[] = [];
  for (let i = 0; i < r.label.length; i++) {
    if (r.label[i] >= CUT) continue;
    kept.push(r.mesh.f[3 * i], r.mesh.f[3 * i + 1], r.mesh.f[3 * i + 2]);
    labels.push(r.label[i]);
  }
  const out = compact(v, kept);
  if (topology(out).count.some((c) => c > 2)) throw new Error("the solver mesh has non-manifold edges after the symmetry cut");
  const { n: on2, area } = faceNormals(out);
  if (patch) {
    const got = (area.reduce((a, x, i) => a + (labels[i] === SOURCE ? x : 0), 0) * 2 ** cuts.length) / totalArea(patch);
    if (!(got > 0.9 && got < 1.1)) throw new Error(`the driven surface came out at ${(100 * got).toFixed(0)}% of the marked area; try the Full tier`);
  }
  // Tag the coarse exterior like the parametric meshes do, so resolution
  // diagnostics report the horn surface on its own.
  const tags = labels.map((l, i) => {
    const c = [0, 1, 2].map((k) => (out.v[3 * out.f[3 * i] + k] + out.v[3 * out.f[3 * i + 1] + k] + out.v[3 * out.f[3 * i + 2] + k]) / 3);
    const at = Math.hypot(c[0], c[1]);
    if (l === SOURCE && at < within) return SOURCE_TAG;
    if (at > radius || c[2] < o.floor_mm - 2) return ENCLOSURE_TAG;
    const outward = c[0] * on2[3 * i] + c[1] * on2[3 * i + 1] > 0.7 * at;
    return on2[3 * i + 2] < -0.7 || (outward && c[2] < front - 20) ? OUTER_TAG : HORN_TAG;
  });
  const longest: Record<string, number> = {};
  for (let h = 0; h < out.f.length; h++) {
    const a = 3 * out.f[h], b = 3 * out.f[h % 3 === 2 ? h - 2 : h + 1];
    const l = Math.hypot(out.v[a] - out.v[b], out.v[a + 1] - out.v[b + 1], out.v[a + 2] - out.v[b + 2]);
    const t = tags[(h / 3) | 0];
    longest[t] = Math.max(longest[t] ?? 0, l);
  }
  for (const t of Object.keys(longest)) longest[t] = Math.round(longest[t] * 1000) / 1000;
  const triples = (a: ArrayLike<number>) => Array.from({ length: a.length / 3 }, (_, i) => [a[3 * i], a[3 * i + 1], a[3 * i + 2]]);
  return {
    // Observation arcs are centred on the mouth plane: the frontmost point.
    depth: bounds(out)[1][2],
    throat_radius: o.throat_radius,
    sizing: { uniform_edge: edge, far_edge: far },
    summary: {
      symmetry: o.symmetry,
      triangles: tags.length,
      vertices: out.v.length / 3,
      source_triangles: tags.filter((t) => t === SOURCE_TAG).length,
      closed: true,
      max_edge_mm: Math.max(...Object.values(longest)),
      max_edge_mm_by_tag: longest,
      mount: o.mount.mode,
    },
    mesh: { vertices: triples(out.v), triangles: triples(out.f), tags, symmetry: o.symmetry },
    ...(o.source ? { source: o.source } : {}),
  };
}

/** The whole part for the 3D view, with the driver behind it. */
export function previewBody(part: Mesh, patch: Mesh | null, o: ImportFields): { positions: Float32Array; indices: Uint32Array; tags: Uint8Array } {
  // In a baffle, show the part rather than the box.
  const m = o.mount.mode === "baffle" ? part : meshOf(simulationBody(part, o));
  const on = patch ? drivenFaces(m, patch) : throatFaces(m);
  return { positions: Float32Array.from(m.v), indices: Uint32Array.from(m.f), tags: Uint8Array.from(on, (x) => (x ? SOURCE_TAG : HORN_TAG)) };
}
