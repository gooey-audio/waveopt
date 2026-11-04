import { describe, expect, it } from "vitest";
import { arcPoints, bemProblem, parseResult, solverVertices, type BemBody } from "../src/bem/pipeline";
import { buildSlices, expandBody, fieldKey, isAir, makeFrame, nearestFrequency, pressureAtPhase, sliceBoundary, touchesCell } from "../src/bem/visualization";

function box(symmetry: "off" | "x" | "xy" = "off"): BemBody {
  const x0 = symmetry === "off" ? -100 : 0, y0 = symmetry === "xy" ? 0 : -100;
  const vertices = [[x0,y0,0],[100,y0,0],[100,100,0],[x0,100,0],[x0,y0,100],[100,y0,100],[100,100,100],[x0,100,100]];
  const faces = [[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]];
  const triangles = faces.filter((t) => !(symmetry !== "off" && t.every((i) => vertices[i][0] === 0)) && !(symmetry === "xy" && t.every((i) => vertices[i][1] === 0)));
  return { depth: 100, throat_radius: 10, sizing: {}, summary: {}, mesh: { vertices, triangles, tags: triangles.map(() => 1), symmetry } };
}

describe("acoustic field geometry and data", () => {
  it("keeps the microphone arcs and solver transform unchanged with optional visualization", () => {
    const b = box("xy"), samples = [[.15, 0, -.05], [0, .2, .1]];
    const ordinary = JSON.parse(bemProblem(b, 90));
    const field = JSON.parse(bemProblem(b, 90, 2, { observationPoints: samples }));
    expect(ordinary.observation_points).toEqual(arcPoints(2, 90));
    expect(field.observation_points).toEqual([...ordinary.observation_points, ...samples]);
    expect(field.mesh).toEqual(ordinary.mesh);
    expect(field.options.compute_surface_pressure).toBe(true);
    expect(ordinary.options.compute_surface_pressure).toBeUndefined();
    expect(solverVertices(b)[0]).toEqual([0,0,-.1]);
    const row = parseResult(JSON.stringify({ frequency_hz: 1000, pressure_at_points: Array(10).fill([1,2]).concat(samples), surface_pressure: [[3,4]], impedance_by_tag: { 2: [5,6] } }), 5);
    expect(row.splH).toEqual(row.splV);
    expect(row.visualization).toEqual({ surface: [[3,4]], points: samples });
  });

  for (const symmetry of ["off", "x", "xy"] as const) it(`expands ${symmetry} with correct triangle mapping, winding and solid mask`, () => {
    const body = box(symmetry), mesh = expandBody(body);
    mesh.triangles.forEach((tri, i) => {
      const v = tri.map((j) => mesh.vertices[j]);
      const a = v[1].map((x,d) => x-v[0][d]), b = v[2].map((x,d) => x-v[0][d]);
      const normal = [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
      const center = v[0].map((_,d) => (v[0][d]+v[1][d]+v[2][d])/3 - (d===2 ? -.05 : 0));
      expect(normal.reduce((s,x,d) => s+x*center[d],0)).toBeGreaterThan(0);
      expect(mesh.sourceTriangles[i]).toBe(i % body.mesh.triangles.length);
    });
    for (const plane of ["xz","yz"] as const) {
      const boundary = sliceBoundary(mesh, plane);
      expect(isAir([0,-.05], boundary)).toBe(false);
      expect(isAir([.1,-.05], boundary)).toBe(false);
      expect(isAir([.101,-.05], boundary)).toBe(true);
      expect(isAir([0,.01], boundary)).toBe(true);
    }
    const { slices, maxDisplayHz } = buildSlices(mesh, 20000, 32);
    expect(slices[0].width).toBeLessThanOrEqual(32);
    expect(slices[0].height).toBeLessThanOrEqual(32);
    expect(maxDisplayHz).toBeLessThan(20000);
    expect(slices[0].valid.some((x) => x === 0)).toBe(true);
  });

  it("does not bridge thin walls with slice cells, even with all four nodes in air", () => {
    const segments: [[number,number],[number,number]][] = [[[.499,0],[.499,1]],[[.501,0],[.501,1]]];
    for (const s of segments) expect(touchesCell(s,[0,0],[1,1])).toBe(true);
    expect(touchesCell([[2,0],[2,1]],[0,0],[1,1])).toBe(false);
    const mesh = expandBody(box());
    const { slices } = buildSlices(mesh, 3000, 32);
    for (const s of slices) for (let i = 0; i < s.indices.length; i += 3) {
      const nodes = Array.from(s.indices.slice(i,i+3));
      expect(nodes.every((n) => s.valid[n])).toBe(true);
      const p = nodes.map((n) => [s.positions[3*n+(s.plane === "xz" ? 0:1)],s.positions[3*n+2]]);
      for (const boundary of sliceBoundary(mesh,s.plane)) expect(touchesCell(boundary, [Math.min(...p.map((v)=>v[0])),Math.min(...p.map((v)=>v[1]))], [Math.max(...p.map((v)=>v[0])),Math.max(...p.map((v)=>v[1]))])).toBe(false);
    }
  });

  it("masks a whole coplanar solid face without treating its triangulation diagonal as a wall", () => {
    const body = box();
    body.mesh.vertices.forEach((v) => { v[0] += 100; });
    const boundary = sliceBoundary(expandBody(body), "yz");
    expect(isAir([0,-.05],boundary)).toBe(false);
    expect(isAir([-.2,-.05],boundary)).toBe(true);
    expect(isAir([.2,-.05],boundary)).toBe(true);
    expect(isAir([0,.05],boundary)).toBe(true);
  });

  it("holds complex data and a phase-independent common peak, and rejects mismatched results", () => {
    const { slices, observationPoints, maxDisplayHz } = buildSlices(expandBody(box()), 1000, 12);
    const points: [number,number][] = observationPoints.map(() => [3,4]);
    const f = makeFrame(1000, [[6,8]], points, 1, slices, maxDisplayHz);
    expect(f.peak).toBe(10);
    expect(Array.from(f.surface)).toEqual([6,8]);
    expect(f.slices[0][2*slices[0].samples.findIndex((s)=>s>=0)]).toBe(3);
    expect(()=>makeFrame(1000, [], points, 1, slices, maxDisplayHz)).toThrow(/triangle count/);
    expect(()=>makeFrame(1000, [[1,0]], [], 1, slices, maxDisplayHz)).toThrow(/missing/);
    expect(nearestFrequency([{...f,frequency:400,supported:true},{...f,frequency:1100,supported:true},{...f,frequency:16000,supported:false}])).toBe(1);
    const r = { design: {name:"A"},tier:"quick",meshScale:1,frequencies:[400,1000] };
    expect(fieldKey(r)).not.toBe(fieldKey({...r,meshScale:.5}));
    expect(fieldKey(r)).not.toBe(fieldKey({...r,frequencies:[500,1000]}));
    expect(fieldKey(r)).not.toBe(fieldKey({...r,design:{name:"B"}}));
  });

  it("uses exp(+i phase) and moves outgoing wave crests away from the source", () => {
    expect(pressureAtPhase([3,4],0)).toBe(3);
    expect(pressureAtPhase([3,4],Math.PI/2)).toBeCloseTo(-4);
    const k = 20, r = .3, delta = .02, phase = k*r;
    const outgoing = (radius: number): [number,number] => [Math.cos(-k*radius),Math.sin(-k*radius)];
    expect(pressureAtPhase(outgoing(r),phase)).toBeCloseTo(1);
    expect(pressureAtPhase(outgoing(r+delta),phase+k*delta)).toBeCloseTo(1);
    expect(pressureAtPhase(outgoing(r+delta),phase)).toBeLessThan(1);
  });
});
