// The mesh import that runs in the browser: finding holes and surfaces,
// marking the source, and the solver mesh, solved here with the same module.
import ManifoldModule, { type Manifold, type ManifoldToplevel } from "manifold-3d";
import { beforeAll, describe, expect, it } from "vitest";
import { bemProblem, parseResult, throatArea, type BemBody } from "../src/bem/pipeline";
import { bounds, faceNormals, flipped, isClosed, pick, split, topology, volume, type Mesh, type V3 } from "../src/import/mesh";
import { loadSolids, meshOf } from "../src/import/solid";
import { inspect, type Pick, type Source } from "../src/import/sources";
import { tasks, type ImportedPart, type ImportOptions } from "../src/import/tasks";
import { Solver } from "./bem_solver";

const R0 = 12.7, R1 = 60, LENGTH = 70;
let m3d: ManifoldToplevel;
beforeAll(async () => {
  await loadSolids();
  m3d = await ManifoldModule();
  m3d.setup();
});

/** What a file holds: loose triangles. */
const soup = (m: Mesh) => Float32Array.from(Array.from(m.f).flatMap((i) => [m.v[3 * i], m.v[3 * i + 1], m.v[3 * i + 2]]));
const cylinder = (h: number, r: number, r2 = r, n = 96) => m3d.Manifold.cylinder(h, r, r2, n);

/** Conical horn, rear face at z = 0, mouth towards +Z. A closed one has a
 * solid throat 3 mm up; taps are Ø14 mm holes through its side walls. */
function horn({ closed = false, taps = 0 } = {}): Mesh {
  const air = cylinder(LENGTH + 5, R0, R0 + ((R1 - R0) * (LENGTH + 5)) / LENGTH);
  let s: Manifold = cylinder(LENGTH, R0 + 14, R1 + 6);
  s = closed ? s.subtract(air.trimByPlane([0, 0, 1], 3)) : s.subtract(air).subtract(cylinder(2, R0).translate(0, 0, -1));
  for (let i = 0; i < taps; i++) s = s.subtract(cylinder(200, 7, 7, 32).rotate(0, 90, 0).translate(0, 0, 35).rotate(0, 0, (360 / taps) * i));
  return meshOf(s);
}

/** The wall alone: no thickness, open at the throat and the mouth. */
function sheet(): Mesh {
  const n = 96, rows = 15;
  const v: number[] = [], f: number[] = [];
  for (let k = 0; k < rows; k++) {
    const s = k / (rows - 1);
    for (let i = 0; i < n; i++) v.push((R0 + (R1 - R0) * s) * Math.cos((2 * Math.PI * i) / n), (R0 + (R1 - R0) * s) * Math.sin((2 * Math.PI * i) / n), LENGTH * s);
  }
  for (let k = 0; k < rows - 1; k++) for (let i = 0; i < n; i++) f.push(...[i, (i + 1) % n, ((i + 1) % n) + n, i, ((i + 1) % n) + n, i + n].map((x) => x + k * n));
  return { v: Float64Array.from(v), f: Uint32Array.from(f) };
}

/** 200 × 300 × 160 mm box, front at z = 80, with a Ø100 mm woofer cut-out
 * 30 mm above the middle: through an 18 mm wall into the cavity, or (not
 * walled) just missing from the surface, along with a Ø40 mm port. */
function cabinet(walled = true): Mesh {
  const box = m3d.Manifold.cube([200, 300, 160], true);
  if (walled) return meshOf(box.subtract(m3d.Manifold.cube([164, 264, 124], true)).subtract(cylinder(40, 50, 50, 64).translate(0, 30, 50)));
  const m = meshOf(box.subtract(cylinder(1, 50, 50, 64).translate(0, 30, 79.5)).subtract(cylinder(1, 20, 20, 64).translate(0, -100, 79.5)));
  return pick(m, (i) => {
    const z = [0, 1, 2].reduce((s, k) => s + m.v[3 * m.f[3 * i + k] + 2] / 3, 0);
    return z < 79 || z > 79.99;
  });
}

const survey = (m: Mesh, angle = 25) => inspect(soup(m), "mm", angle);

function hole(m: Mesh, diameter: number, normal: V3): number {
  const found = survey(m).holes.filter((h) => Math.abs(h.diameter_mm - diameter) < 0.05 * diameter && h.normal.reduce((s, x, k) => s + x * normal[k], 0) > 0.9);
  expect(found).toHaveLength(1);
  return found[0].id;
}

const OPTIONS: ImportOptions = { units: "mm", axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], mount: "free", box: [null, null, null], source: null, closeOthers: false, throatZ: null, throatD: null };
const mark = (...patches: Pick[]): Source => ({ edge_angle: 25, patches });
const bring = (m: Mesh, o: Partial<ImportOptions>) => tasks.import(soup(m), { ...OPTIONS, ...o });

const meshed = (b: BemBody): Mesh => ({ v: Float64Array.from(b.mesh.vertices.flat()), f: Uint32Array.from(b.mesh.triangles.flat()) });
/** Centres and normals of the driven triangles. */
function driven(b: BemBody): { c: V3; n: V3 }[] {
  const m = meshed(b), { n } = faceNormals(m);
  return b.mesh.tags.flatMap((t, i) => (t === 2 ? [{ c: [0, 1, 2].map((k) => b.mesh.triangles[i].reduce((s, v) => s + b.mesh.vertices[v][k] / 3, 0)) as V3, n: [...n.slice(3 * i, 3 * i + 3)] as V3 }] : []));
}

/** The solver mesh, after checking that it is one the solver can trust. */
function solverMesh(p: ImportedPart, tier = "quick"): BemBody {
  const b = tasks.bem(p, tier);
  const m = meshed(b), t = topology(m), { area } = faceNormals(m);
  const planes = { xy: [0, 1], x: [0], off: [] }[b.mesh.symmetry];
  // Open only on the mirror planes.
  t.count.forEach((c, h) => {
    if (c === 2) return;
    const a = m.f[h], e = m.f[h % 3 === 2 ? h - 2 : h + 1];
    expect(c).toBe(1);
    expect(planes.some((k) => m.v[3 * a + k] === 0 && m.v[3 * e + k] === 0)).toBe(true);
  });
  expect(t.consistent).toBe(true);
  expect(volume(m)).toBeGreaterThan(0);
  for (const k of planes) expect(bounds(m)[0][k]).toBe(0);
  // No needles.
  for (let i = 0; i < area.length; i++) {
    const long = Math.max(...[0, 1, 2].map((k) => Math.hypot(...[0, 1, 2].map((j) => m.v[3 * m.f[3 * i + k] + j] - m.v[3 * m.f[3 * i + ((k + 1) % 3)] + j]))));
    expect((2 * area[i]) / long ** 2).toBeGreaterThan(0.05);
  }
  // The driven surface has the area it should.
  const got = area.reduce((s, a, i) => s + (b.mesh.tags[i] === 2 ? a : 0), 0) * 2 ** planes.length;
  expect(got / (1e6 * throatArea(b))).toBeCloseTo(1, 1);
  expect(Math.abs(got / (1e6 * throatArea(b)) - 1)).toBeLessThan(0.03);
  return b;
}

describe("what can be marked", () => {
  it("finds rims of openings, not outlines of solid faces", () => {
    const s = survey(horn({ taps: 2 }));
    expect(s.closed).toBe(true);
    expect(s.holes.map((h) => h.kind)).toEqual(Array(6).fill("bore")); // mouth, throat, both ends of each tap
    const throat = s.holes[hole(horn({ taps: 2 }), 2 * R0, [0, 0, -1])];
    const cap: Mesh = { v: Float64Array.from(throat.rim.flat()), f: Uint32Array.from(throat.cap.flat()) };
    const { n, area } = faceNormals(cap);
    expect(area.reduce((a, b) => a + b)).toBeCloseTo(throat.area_mm2, 1);
    expect(n[2]).toBeLessThan(-0.99);
    expect(survey(meshOf(m3d.Manifold.cube([50, 50, 50]).add(cylinder(70, 10, 10, 64).translate(25, 25, 0)))).holes).toEqual([]);
  });

  it("finds gaps, and splits surfaces at the chosen angle", () => {
    const s = survey(sheet());
    expect(s.closed).toBe(false);
    expect(s.holes.map((h) => [h.kind, Math.round(h.diameter_mm)])).toEqual([["open", 120], ["open", 25]]);
    // 24 facets are 15° apart: one surface at 25°, separate ones at 10°.
    const drum = meshOf(cylinder(20, 30, 30, 24));
    expect(new Set(survey(drum).surfaces).size).toBe(3);
    expect(new Set(survey(drum, 10).surfaces).size).toBe(26);
  });

  it("reads units and rejects what is not a mesh", () => {
    const m = horn();
    const metres = soup(m).map((x) => x / 1000);
    expect(inspect(metres, "auto", 25).notes[0]).toMatch(/metres/);
    expect(Math.max(...inspect(metres, "auto", 25).vertices.map((v) => v[2]))).toBeCloseTo(LENGTH, 2);
    expect(() => inspect(new Float32Array(0), "mm", 25)).toThrow(/no triangles/);
    expect(() => inspect(new Float32Array([0, 0, 0, 1, 0, 0, 0, NaN, 0]), "mm", 25)).toThrow(/invalid/);
  });
});

describe("the imported body", { timeout: 60000 }, () => {
  it("finds the throat by itself, in both mounts", () => {
    for (const mount of ["free", "baffle"] as const) {
      const p = bring(horn(), { mount });
      expect(p.fields).toMatchObject({ symmetry: "xy", throat_radius: expect.closeTo(R0, 0) });
      for (const tier of ["quick", "full"]) {
        const b = solverMesh(p, tier);
        expect(b.depth).toBeCloseTo(LENGTH, 0);
        expect(b.summary.mount).toBe(mount);
      }
    }
    expect(() => bring(meshOf(m3d.Manifold.cube([50, 50, 50])), {})).toThrow(/no throat/);
  });

  it("drives all of an oval throat", () => {
    const outer = m3d.CrossSection.circle(1, 96), at = (x: number, y: number, z0: number, z1: number, grow: number) => outer.scale([x, y]).extrude(z1 - z0, 0, 0, [grow, grow]).translate(0, 0, z0);
    const m = meshOf(at(40, 34, 0, 60, 1.8).subtract(at(20, 12, -1, 61, 2.5)));
    for (const mount of ["free", "baffle"] as const) {
      const b = solverMesh(bring(m, { mount }));
      expect(b.mesh.symmetry).toBe("xy");
      expect(Math.max(...driven(b).map(({ c }) => c[0]))).toBeGreaterThan(17);
    }
  });

  it("gives the same body for the marked throat", () => {
    const m = horn();
    const marked = bring(m, { source: mark({ kind: "hole", id: hole(m, 2 * R0, [0, 0, -1]), fires: "in" }) });
    const a = bounds(meshed(solverMesh(bring(m, {})))), b = bounds(meshed(solverMesh(marked)));
    a.flat().forEach((x, i) => expect(Math.abs(x - b.flat()[i])).toBeLessThan(0.5));
    expect(tasks.preview(marked).tags).toContain(2);
  });

  it("drives a marked surface, whichever way the mouth points", () => {
    const up = horn({ closed: true });
    // Mouth along +Y in the file.
    const m: Mesh = { v: up.v.map((_, i) => [up.v[i], up.v[i + 1], -up.v[i - 1]][i % 3]), f: up.f };
    const s = survey(m);
    const face = s.triangles.findIndex((t) => t.every((i) => Math.abs(s.vertices[i][1] - 3) < 0.01));
    const b = solverMesh(bring(m, { axes: [[1, 0, 0], [0, 0, -1], [0, 1, 0]], source: mark({ kind: "surface", id: s.surfaces[face] }) }));
    for (const { c, n } of driven(b)) {
      expect(c[2]).toBeCloseTo(0, 2);
      expect(n[2]).toBeGreaterThan(0.99);
    }
    expect(b.depth).toBeCloseTo(LENGTH - 3, 0);
  });

  it("drives several entries together", () => {
    const m = horn({ taps: 2 });
    const outer = survey(m).holes.filter((h) => h.diameter_mm < 20 && h.normal[0] * h.centre[0] + h.normal[1] * h.centre[1] > 0).map((h): Pick => ({ kind: "hole", id: h.id, fires: "in" }));
    expect(outer).toHaveLength(2);
    const p = bring(m, { source: mark(...outer) });
    expect(p.fields.symmetry).toBe("xy");
    for (const { c, n } of driven(solverMesh(p))) expect(c[0] * n[0] + c[1] * n[1]).toBeLessThan(0); // into the horn
    expect(bring(m, { source: mark(outer[0]) }).fields.symmetry).not.toBe("xy");
    expect(() => bring(m, { mount: "baffle", source: mark(outer[0]) })).toThrow(/sideways|from the front/);
    // The taps run under the horn's wall: not a gap in the front.
    const b = bring(m, { mount: "baffle", source: mark({ kind: "hole", id: hole(m, 2 * R0, [0, 0, -1]) }) });
    expect(b.fields.floor_mm).toBeCloseTo(0, 2);
    expect(split(b.body)).toHaveLength(1);
  });

  it("mounts an open sheet in a baffle, wound either way", () => {
    const throat = mark({ kind: "hole", id: 1 });
    expect(() => bring(sheet(), { source: throat })).toThrow(/still open/);
    for (const m of [sheet(), flipped(sheet())])
      for (const { c, n } of driven(solverMesh(bring(m, { mount: "baffle", source: throat })))) {
        expect(c[2]).toBeCloseTo(0, 2);
        expect(n[2]).toBeGreaterThan(0.99);
      }
  });

  it("plugs screw holes and drops pockets behind a baffle mount", () => {
    const screws = [0, 90, 180, 270].map((a) => cylinder(200, 2.5, 2.5, 24).translate(63, 0, -50).rotate(0, 0, a));
    const plate = cylinder(6, 75).translate(0, 0, LENGTH - 6).subtract(cylinder(8, R1 - 2).translate(0, 0, LENGTH - 7));
    const p = bring(meshOf(screws.reduce((s, c) => s.subtract(c), m3d.Manifold.ofMesh(new m3d.Mesh({ numProp: 3, vertProperties: Float32Array.from(horn().v), triVerts: horn().f })).add(plate))), { mount: "baffle" });
    expect(isClosed(p.body)).toBe(true);
    expect(split(p.body)).toHaveLength(1);
    solverMesh(p);
  });

  it("closes a missing woofer disc, and other openings only when asked", () => {
    for (const m of [cabinet(false), flipped(cabinet(false))]) {
      const source = mark({ kind: "hole", id: 0 });
      expect(() => bring(m, { source })).toThrow(/Ø40 mm/);
      const p = bring(m, { source, closeOthers: true });
      expect(p.fields.size_mm).toEqual([200, 300, 160]);
      expect(p.notes.join()).toMatch(/1 other opening/);
      expect(solverMesh(p).depth).toBeCloseTo(1, 2); // the recess
    }
  });

  it("refuses a source that is not heard, or not in the mesh", () => {
    const m = cabinet();
    const s = survey(m);
    const inner = s.triangles.findIndex((t) => t.every((i) => Math.abs(s.vertices[i][2] + 62) < 0.01));
    const front: Pick = { kind: "hole", id: hole(m, 100, [0, 0, 1]), fires: "out" };
    expect(() => bring(m, { source: mark(front, { kind: "surface", id: s.surfaces[inner] }) })).toThrow(/reaches the outside air/);
    expect(() => bring(m, { source: mark({ kind: "hole", id: 99 }) })).toThrow(/not in this mesh/);
  });

  it("radiates like a monopole at low frequency", () => {
    // A small box: the solve is slow without a worker pool.
    const m = meshOf(m3d.Manifold.cube([90, 90, 80], true).subtract(m3d.Manifold.cube([70, 70, 60], true)).subtract(cylinder(30, 25, 25, 48).translate(0, 0, 20)));
    const p = bring(m, { source: mark({ kind: "hole", id: hole(m, 50, [0, 0, 1]), fires: "out" }) });
    const b = solverMesh(p);
    expect(split(meshed(b))).toHaveLength(1); // the cavity is sealed off
    const f = 30, solver = new Solver(bemProblem(b, 30));
    const r = parseResult(solver.solve(f), 13);
    const level = [...r.pH, ...r.pV].reduce((s, x) => s + Math.hypot(...x) / (2 * 13), 0);
    // ρ ω U / 4π r
    const want = (1.2041 * 2 * Math.PI * f * p.fields.source!.area_mm2 * 1e-6) / (4 * Math.PI * 2);
    expect(Math.abs(level / want - 1)).toBeLessThan(0.05);
  });
});
