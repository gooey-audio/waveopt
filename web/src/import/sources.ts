// The driven surface of an imported mesh, marked by hand.
//
// `inspect` splits a mesh into what can be marked: surfaces (faces joined
// across edges flatter than `edge_angle`) and holes. A hole is where the
// driver would sit: "open", a gap in the triangles, such as a horn exported
// without its throat; or "bore", the rim of an opening in a solid, such as the
// throat of a print STL.
//
// `normalizeMarked` closes the marked holes and moves the body into the
// studio's frame. It also returns the source patch, the triangles that move,
// found again on the solver mesh by `drivenFaces`. All marked patches move
// together, at 1 m/s along their normal.

import type { MeshSurvey, SurveyHole } from "../source_marks";
import { Closest } from "./closest";
import {
  along, areaVector, bounds, concat, cross, dot, faceNormals, flipped, headOf, isClosed, loops, moved, pick, planeFrame, ringArea, ringCentroid, rotated, split, sub, topology, totalArea,
  Sets, unit, volume, weld, type Mesh, type P2, type V3,
} from "./mesh";
import { asymmetry, baffleMount, fillBack, ImportError, loadParts, symmetryOf, type Fields, type Placement } from "./normalize";
import { grown, inFrame, isSimple, meshOf, prism, solidOf, triangulate, union } from "./solid";

/** A piston flush in a flat face is set back this far (mm): the step marks its outline. */
export const RECESS_MM = 1;
/** Smallest hole worth listing (equivalent diameter), and how many at most. */
const MIN_HOLE_MM = 2, MAX_HOLES = 60;
/** Overlap (mm) between a plug and the body it closes. */
const OVERLAP = 0.05;
/** A plug outside the body reaches this far past the rim, and is this thick. */
const STUB_MARGIN = 5, STUB_LENGTH = 10;
/** The driver body added behind a hole in the rear. */
const DRIVER_RADIUS = 50, DRIVER_LENGTH = 60;
/** How far (mm) a body may stray from the patch marked on it. */
const PATCH_TOLERANCE = 0.05;

export interface Pick {
  kind: "hole" | "surface";
  id: number;
  /** Bores only: along the hole's normal ("out") or down into it ("in"). */
  fires?: "in" | "out";
}

export interface Source {
  edge_angle: number;
  patches: Pick[];
}

interface Hole {
  kind: "open" | "bore";
  /** Rim, counter-clockwise about `normal`. */
  rim: V3[];
  /** Out of the body. */
  normal: V3;
  area: number;
  /** The surface around the rim lies in the plane of the hole. */
  flush: boolean;
}

const DEG = Math.PI / 180;
const flat = (rim: V3[], frame: V3[]): P2[] => rim.map((p) => [dot(p, frame[0]), dot(p, frame[1])]);
const mean = (x: number[]) => x.reduce((a, b) => a + b, 0) / x.length;
const levelOf = (h: Hole) => mean(h.rim.map((p) => dot(p, h.normal)));
/** How far the rim strays from its mean plane. */
const depthOf = (h: Hole) => Math.max(...h.rim.map((p) => Math.abs(dot(p, h.normal) - levelOf(h))));
const diameterOf = (h: Hole) => 2 * Math.sqrt(h.area / Math.PI);

/** Triangles over the rim, facing along the normal. */
const capOf = (h: Hole): V3[] => triangulate(flat(h.rim, planeFrame(h.normal)));
const patchOf = (points: V3[], tri: V3[]): Mesh => ({ v: Float64Array.from(points.flat()), f: Uint32Array.from(tri.flat()) });

function centreOf(h: Hole): V3 {
  const [u, v, n] = planeFrame(h.normal);
  const [x, y] = ringCentroid(flat(h.rim, [u, v]));
  return along(along(along([0, 0, 0], u, x), v, y), n, levelOf(h));
}

// ------------------------------------------------------------- what is there
/** Surface id of every face. */
function surfacesOf(m: Mesh, edgeAngle: number): Int32Array {
  const { twin } = topology(m);
  const { n } = faceNormals(m);
  const sets = new Sets(m.f.length / 3);
  const cos = Math.cos(edgeAngle * DEG);
  for (let h = 0; h < twin.length; h++) {
    if (twin[h] < h) continue;
    const i = (h / 3) | 0, j = (twin[h] / 3) | 0;
    if (n[3 * i] * n[3 * j] + n[3 * i + 1] * n[3 * j + 1] + n[3 * i + 2] * n[3 * j + 2] > cos) sets.join(i, j);
  }
  return sets.labels();
}

/** Open boundaries and rims of openings, largest first. */
function findHoles(m: Mesh, surface: Int32Array, edgeAngle: number): Hole[] {
  const { f } = m;
  const { twin, count } = topology(m);
  const { n: fn } = faceNormals(m);
  const at = (i: number): V3 => [m.v[3 * i], m.v[3 * i + 1], m.v[3 * i + 2]];
  const normal = (h: number): V3 => {
    const i = 3 * ((h / 3) | 0);
    return [fn[i], fn[i + 1], fn[i + 2]];
  };
  const upright = Math.cos(edgeAngle * DEG);

  /** Rim points, unit normal and area of a loop worth listing. */
  const ring = (rim: V3[]): { unit: V3; area: number } | null => {
    if (rim.length < 3) return null;
    const c: V3 = [mean(rim.map((p) => p[0])), mean(rim.map((p) => p[1])), mean(rim.map((p) => p[2]))];
    const s: V3 = [0, 0, 0];
    rim.forEach((p, i) => cross(sub(p, c), sub(rim[(i + 1) % rim.length], c)).forEach((x, k) => (s[k] += x / 2)));
    const size = Math.hypot(...s);
    if (size < Math.PI * (MIN_HOLE_MM / 2) ** 2) return null;
    const u = unit(s);
    const level = mean(rim.map((p) => dot(p, u)));
    // Too far from flat to put a piston in.
    if (rim.some((p) => Math.abs(dot(p, u) - level) > 0.5 * Math.sqrt(size / Math.PI))) return null;
    const flatRim = flat(rim, planeFrame(u));
    const area = ringArea(flatRim);
    return isSimple(flatRim, area) ? { unit: u, area } : null;
  };
  /** Length-weighted mean over the edges of a rim. */
  const average = (values: number[], lengths: number[]) => values.reduce((s, x, i) => s + x * lengths[i], 0) / (lengths.reduce((a, b) => a + b, 0) || 1);

  const holes: Hole[] = [];
  // Gaps in the triangles. The missing face runs against its neighbours.
  const gap: number[] = [];
  for (let h = 0; h < f.length; h++) if (count[h] === 1) gap.push(h);
  for (const l of loops(gap.map((h) => headOf(f, h)), gap.map((h) => f[h]))) {
    const rim = l.map((e) => at(headOf(f, gap[e])));
    const r = ring(rim);
    if (!r) continue;
    const len = l.map((e) => Math.hypot(...sub(at(f[gap[e]]), at(headOf(f, gap[e])))));
    const around = average(l.map((e) => dot(normal(gap[e]), r.unit)), len);
    holes.push({ kind: "open", rim, normal: r.unit, area: r.area, flush: around > upright });
  }

  // Rims: loops of sharp edges with air, not material, just inside them.
  const bySurface = new Map<number, number[]>();
  for (let h = 0; h < f.length; h++) {
    if (twin[h] < 0) continue;
    const s = surface[(h / 3) | 0];
    if (s === surface[(twin[h] / 3) | 0]) continue;
    const list = bySurface.get(s);
    if (list) list.push(h);
    else bySurface.set(s, [h]);
  }
  const seen = new Set<string>();
  for (const edges of bySurface.values()) {
    for (const l of loops(edges.map((h) => f[h]), edges.map((h) => headOf(f, h)))) {
      const hs = l.map((e) => edges[e]);
      let rim = hs.map((h) => at(f[h]));
      const r = ring(rim);
      if (!r) continue;
      const id = hs.map((h) => f[h]).sort((a, b) => a - b).join();
      if (seen.has(id)) continue;
      seen.add(id);
      const len: number[] = [], air: number[] = [], own: number[] = [], other: number[] = [];
      hs.forEach((h, i) => {
        const run = sub(at(headOf(f, h)), rim[i]);
        const inward = cross(r.unit, unit(run));
        const na = normal(h), nb = normal(twin[h]);
        // Third corner of the neighbour, below the face on a convex edge.
        const t = twin[h] - (twin[h] % 3);
        const far = [f[t], f[t + 1], f[t + 2]].find((x) => x !== f[h] && x !== headOf(f, h))!;
        const convex = dot(na, sub(at(far), rim[i])) < 0;
        const ua = dot(inward, na), ub = dot(inward, nb);
        len.push(Math.hypot(...run));
        air.push((convex ? Math.max(ua, ub) : Math.min(ua, ub)) > 0.2 ? 1 : 0);
        own.push(dot(na, r.unit));
        other.push(dot(nb, r.unit));
      });
      if (average(air, len) < 0.9) continue;
      // Outwards is the side of the flatter face around the rim.
      const a = average(own, len), b = average(other, len);
      const around = Math.abs(a) >= Math.abs(b) ? a : b;
      let out = r.unit;
      if (around < 0) {
        rim = [...rim].reverse();
        out = [-out[0], -out[1], -out[2]];
      }
      holes.push({ kind: "bore", rim, normal: out, area: r.area, flush: Math.abs(around) > upright });
    }
  }
  return holes.sort((a, b) => b.area - a.area).slice(0, MAX_HOLES);
}

/** An open mesh that is wound inwards is turned around, so that its holes face
 * out of the body too. */
function survey(m: Mesh, edgeAngle: number): { mesh: Mesh; surface: Int32Array; holes: Hole[] } {
  const surface = surfacesOf(m, edgeAngle);
  let holes = findHoles(m, surface, edgeAngle);
  const gaps = holes.filter((h) => h.kind === "open");
  if (gaps.length && volume(m) + gaps.reduce((s, h) => s + volume(patchOf(h.rim, capOf(h))), 0) < 0) {
    m = flipped(m);
    holes = findHoles(m, surface, edgeAngle);
  }
  return { mesh: m, surface, holes };
}

/** What can be marked in a file, in the file's own axes (mm). */
export function inspect(positions: ArrayLike<number>, units: string, edgeAngle: number): MeshSurvey {
  const { mesh, notes } = loadParts(positions, units, true);
  const s = survey(mesh, edgeAngle);
  const triples = (a: ArrayLike<number>) => Array.from({ length: a.length / 3 }, (_, i): V3 => [a[3 * i], a[3 * i + 1], a[3 * i + 2]]);
  return {
    vertices: triples(s.mesh.v),
    triangles: triples(s.mesh.f),
    surfaces: Array.from(s.surface),
    holes: s.holes.map((h, id): SurveyHole => ({ id, kind: h.kind, diameter_mm: diameterOf(h), area_mm2: h.area, centre: centreOf(h), normal: h.normal, rim: h.rim, cap: capOf(h) })),
    closed: isClosed(s.mesh),
    edge_angle: edgeAngle,
    notes,
  };
}

// -------------------------------------------------------------- closing holes
/** The opening as a flat piston, `offset` along the normal from its plane. */
function flatCap(h: Hole, offset: number, out: boolean): Mesh {
  const level = levelOf(h) + offset;
  const p = patchOf(h.rim.map((q) => along(q, h.normal, level - dot(q, h.normal))), capOf(h));
  return out ? p : flipped(p);
}

/** Solid over the opening from `lo` to `hi` along its normal: the rim grown
 * by `margin`, or a disc of at least `radius` that covers it. */
function plugOf(h: Hole, lo: number, hi: number, { margin = OVERLAP, radius = 0 }) {
  const frame = planeFrame(h.normal);
  const rim = flat(h.rim, frame);
  let area = grown([rim], margin);
  if (radius) {
    const [x, y] = ringCentroid(rim);
    const r = Math.max(radius, STUB_MARGIN + Math.max(...rim.map((p) => Math.hypot(p[0] - x, p[1] - y))));
    area = [Array.from({ length: 96 }, (_, i): P2 => [x + r * Math.cos((i * Math.PI) / 48), y + r * Math.sin((i * Math.PI) / 48)])];
  }
  return inFrame(prism(area, levelOf(h) + lo, levelOf(h) + hi), frame);
}

const join = (m: Mesh, extra: Mesh[]) => weld(concat([m, ...extra]), 4);

/** Faces that close an open hole, and which of them are the piston. */
function closeGap(h: Hole, recess: boolean): { faces: Mesh[]; piston: Mesh } {
  if (!recess) {
    const cap = patchOf(h.rim, capOf(h));
    return { faces: [cap], piston: cap };
  }
  const n = h.rim.length;
  const low = h.rim.map((p) => along(p, h.normal, -RECESS_MM));
  const wall = patchOf([...h.rim, ...low], h.rim.flatMap((_, i): V3[] => [[i, (i + 1) % n, ((i + 1) % n) + n], [i, ((i + 1) % n) + n, i + n]]));
  const piston = patchOf(low, capOf(h));
  return { faces: [wall, piston], piston };
}

/** Closed free-standing body, the pistons in its holes, and the height of the
 * rear face when a driver was added behind it. */
function closeFree(m: Mesh, holes: Hole[], picks: Pick[], closeOthers: boolean, notes: string[]): { mesh: Mesh; pistons: Mesh[]; driver: number | null } {
  const marked = new Set(picks.filter((p) => p.kind === "hole").map((p) => p.id));
  const pistons: Mesh[] = [];
  if (!isClosed(m)) {
    const caps: Mesh[] = [], others: Hole[] = [];
    holes.forEach((h, i) => {
      if (h.kind !== "open") return;
      const c = closeGap(h, marked.has(i) && h.flush);
      caps.push(...c.faces);
      if (marked.has(i)) pistons.push(c.piston);
      else others.push(h);
    });
    if (others.length && !closeOthers)
      throw new ImportError(
        `the mesh is still open (${others.slice(0, 4).map((h) => `Ø${diameterOf(h).toFixed(0)} mm`).join(", ")}). A free-standing body must be closed: ` +
          "close the other openings with rigid caps, mount it in a baffle box, or export it as a solid",
      );
    if (others.length) notes.push(`closed ${others.length} other opening${others.length > 1 ? "s" : ""} with rigid caps`);
    m = join(m, caps);
    const t = topology(m);
    if (!t.closed) throw new ImportError("the mesh has gaps that are not clean holes: repair it, or mount it in a baffle box");
    if (!t.consistent) throw new ImportError("neighbouring triangles face opposite ways: unify the normals in your CAD tool, or mount it in a baffle box");
  }
  let body = solidOf(m);
  if (!body) throw new ImportError("the mesh is not a valid solid (self-touching or non-manifold edges): repair it, or mount it in a baffle box");
  let driver: number | null = null;
  for (const p of picks) {
    if (p.kind !== "hole" || holes[p.id].kind !== "bore") continue;
    const h = holes[p.id];
    let plug;
    if (p.fires === "out") {
      const back = -depthOf(h) - (h.flush ? RECESS_MM : 0);
      pistons.push(flatCap(h, back, true));
      plug = plugOf(h, back - 3, back, {});
    } else {
      // Just inside the rim, so the plug bites into the material.
      const front = -depthOf(h) - OVERLAP;
      const piston = flatCap(h, front, false);
      pistons.push(piston);
      if (h.normal[2] < -0.95) {
        driver = Math.min(driver ?? Infinity, bounds(piston)[0][2]);
        plug = plugOf(h, front, DRIVER_LENGTH, { radius: DRIVER_RADIUS });
      } else plug = plugOf(h, front, STUB_LENGTH, { margin: STUB_MARGIN });
    }
    const before = body.genus();
    body = union([body, plug]);
    // Closing a through hole removes a handle; closing a cavity adds a shell.
    if (body.genus() >= before) notes.push(`the Ø${diameterOf(h).toFixed(0)} mm hole may not be fully closed: check the sim mesh`);
  }
  // Without sealed cavities: shells that are wound inwards.
  const shells = split(meshOf(body)).filter((s) => volume(s) > 0);
  return { mesh: concat(shells), pistons, driver };
}

/** Which faces of `m` lie on the source patch and face the same way. */
export function drivenFaces(m: Mesh, patch: Mesh): boolean[] {
  const near = new Closest(patch);
  const { n: pn } = faceNormals(patch);
  const { n } = faceNormals(m);
  return Array.from({ length: m.f.length / 3 }, (_, i) => {
    const c = [0, 1, 2].map((k) => (m.v[3 * m.f[3 * i] + k] + m.v[3 * m.f[3 * i + 1] + k] + m.v[3 * m.f[3 * i + 2] + k]) / 3) as V3;
    const h = near.query(...c, PATCH_TOLERANCE);
    return !!h && n[3 * i] * pn[3 * h.face] + n[3 * i + 1] * pn[3 * h.face + 1] + n[3 * i + 2] * pn[3 * h.face + 2] > 0.7;
  });
}

/** Piston area: the projected area for a dome, all of it for a closed shape. */
function baseArea(p: Mesh): number {
  const base = Math.hypot(...areaVector(p)), all = totalArea(p);
  return base > 0.25 * all ? base : all;
}

export interface SourceFields {
  edge_angle: number;
  patches: Pick[];
  area_mm2: number;
  /** The smallest piston decides how fine the mesh around it must be. */
  min_radius_mm: number;
}

const round = (x: number, d: number) => Math.round(x * 10 ** d) / 10 ** d;

/** Like `normalize`, for a source marked on the mesh. z = 0 is the source
 * plane; X and Y are centred on the part of the source that faces the front,
 * otherwise on the body. */
export function normalizeMarked(t: Mesh, source: Source, o: Placement & { closeOthers: boolean }): { mesh: Mesh; patch: Mesh; fields: Fields & { source: SourceFields }; notes: string[] } {
  const notes: string[] = [];
  const s = survey(t, source.edge_angle);
  const surfaces = s.surface.reduce((a, b) => Math.max(a, b), -1) + 1;
  for (const p of source.patches) if (p.id >= (p.kind === "hole" ? s.holes.length : surfaces)) throw new ImportError(`${p.kind} ${p.id} is not in this mesh: mark the source again`);
  const turn = (p: V3) => o.axes.map((a) => dot(a, p)) as V3;
  const holes = s.holes.map((h) => ({ ...h, rim: h.rim.map(turn), normal: turn(h.normal) }));
  let m = rotated(s.mesh, o.axes);

  const pieces = source.patches.filter((p) => p.kind === "surface").map((p) => pick(m, (i) => s.surface[i] === p.id));
  let driver: number | null = null;
  let caps: Mesh[] = [];
  if (o.mount === "baffle") {
    // Only the surface seen from the front is kept, so the pistons are simply
    // laid into the holes, facing it.
    caps = source.patches.filter((p) => p.kind === "hole").map((p) => {
      const h = holes[p.id];
      if (Math.abs(h.normal[2]) < 0.3) throw new ImportError(`the Ø${diameterOf(h).toFixed(0)} mm hole faces sideways: in a baffle box the source must face the front. Use the free-standing mount`);
      const out = h.normal[2] > 0, offset = h.flush && out ? -RECESS_MM : 0;
      pieces.push(flatCap(h, offset, out));
      // Reaches under the material around the hole, so that no gap is left.
      const frame = planeFrame(h.normal);
      const rim = grown([flat(h.rim, frame)], OVERLAP)[0].map(([x, y]) => along(along([0, 0, 0], frame[0], x), frame[1], y));
      return flatCap({ ...h, rim: rim.map((p) => along(p, h.normal, levelOf(h))) }, offset, out);
    });
  } else {
    const c = closeFree(m, holes, source.patches, o.closeOthers, notes);
    m = c.mesh;
    driver = c.driver;
    pieces.push(...c.pistons);
  }

  const areas = pieces.map(baseArea);
  let patch = concat(pieces);
  // The pistons that face the front define the axis and the source plane.
  const ahead = pieces.filter((p) => areaVector(p)[2] > 0.7 * totalArea(p));
  let centre: V3;
  if (ahead.length) {
    const a = concat(ahead);
    const { area } = faceNormals(a);
    const sum = area.reduce((x, y) => x + y, 0);
    centre = [0, 0, bounds(a)[0][2]];
    for (let i = 0; i < a.f.length; i++) for (const k of [0, 1]) centre[k] += (area[(i / 3) | 0] * a.v[3 * a.f[i] + k]) / (3 * sum);
  } else {
    const [lo, hi] = bounds(m), [pl, ph] = bounds(patch);
    centre = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (pl[2] + ph[2]) / 2];
  }
  const shift = centre.map((x) => -x) as V3;
  m = moved(m, shift);
  patch = moved(patch, shift);
  const rear = bounds(m)[0][2];
  let floor = driver === null ? rear : driver + shift[2];
  if (o.mount === "baffle") ({ mesh: m, floor } = fillBack(m, caps.map((c) => moved(c, shift)), { bore: false, bothSides: !isClosed(m) }));
  if (!isClosed(m)) throw new ImportError("the body is not closed");

  const on = drivenFaces(m, patch);
  const seen = faceNormals(m).area.reduce((a, x, i) => a + (on[i] ? x : 0), 0) / totalArea(patch);
  if (seen < 0.85)
    throw new ImportError(
      `only ${(100 * seen).toFixed(0)}% of the marked source reaches the outside air. ` +
        (o.mount === "baffle" ? "In a baffle box it must be visible from the front: use the free-standing mount" : "It may face a sealed cavity: try the other direction, or mark another surface"),
    );

  const x = Math.max(asymmetry(m, 0), asymmetry(patch, 0)), y = Math.max(asymmetry(m, 1), asymmetry(patch, 1));
  const [lo, hi] = bounds(m);
  const area = areas.reduce((a, b) => a + b, 0);
  return {
    mesh: m,
    patch,
    fields: {
      throat_radius: round(Math.sqrt(area / Math.PI), 3),
      symmetry: symmetryOf(x, y),
      plug: null, // already part of the body
      mount: o.mount === "baffle" ? baffleMount(lo, hi, o.box) : { mode: "free" },
      size_mm: hi.map((h, k) => round(h - lo[k], 1)) as V3,
      asymmetry_mm: { x: round(x, 2), y: round(y, 2) },
      source_plane_mm: round(-rear, 2),
      floor_mm: round(floor, 3),
      source: { edge_angle: source.edge_angle, patches: source.patches, area_mm2: round(area, 2), min_radius_mm: round(Math.sqrt(Math.min(...areas) / Math.PI), 2) },
    },
    notes,
  };
}
