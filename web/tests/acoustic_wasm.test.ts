import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import initGeom, { bem_problem, presets_json } from "../src/pkg/horn_wasm";
import initBem, { Solver } from "../src/pkg-bem/horn_bem_wasm";
import { arcAngles, bemProblem, type BemBody } from "../src/bem/pipeline";
import { expandBody, isAir, sliceBoundary } from "../src/bem/visualization";

it("evaluates real waveguide air points without changing complex microphone outputs", async () => {
  await initGeom({ module_or_path: readFileSync(new URL("../src/pkg/horn_wasm_bg.wasm", import.meta.url)) });
  await initBem({ module_or_path: readFileSync(new URL("../src/pkg-bem/horn_bem_wasm_bg.wasm", import.meta.url)) });
  const design = JSON.parse(presets_json())[0];
  const body: BemBody = JSON.parse(bem_problem(JSON.stringify(design), "quick", 1));
  const ordinary = new Solver(bemProblem(body, 5));
  const field = new Solver(bemProblem(body, 5, 2, { observationPoints: [[0,0,.02],[0,.1,.1]] }));
  try {
    const a = JSON.parse(ordinary.solve(1000)), b = JSON.parse(field.solve(1000));
    const n = 2 * arcAngles(5).length;
    expect(b.pressure_at_points.slice(0,n)).toEqual(a.pressure_at_points);
    expect(b.surface_pressure).toHaveLength(body.mesh.triangles.length);
    expect(a.surface_pressure).toBeUndefined();
    expect(b.pressure_at_points).toHaveLength(n+2);
    for (const plane of ["xz","yz"] as const) {
      const boundary = sliceBoundary(expandBody(body),plane);
      expect(isAir([0,-body.depth/2000],boundary)).toBe(true);
      expect(isAir([0,.02],boundary)).toBe(true);
      expect(boundary.length).toBeGreaterThan(5);
      // Actual solid walls are present, closed and distinguishable from air.
      const wallFound = boundary.some(([p,q]) => {
        const mid: [number,number] = [(p[0]+q[0])/2,(p[1]+q[1])/2];
        const dx = q[0]-p[0], dz=q[1]-p[1], length=Math.hypot(dx,dz);
        const a: [number,number] = [mid[0]+dz/length*1e-5,mid[1]-dx/length*1e-5];
        const b: [number,number] = [mid[0]-dz/length*1e-5,mid[1]+dx/length*1e-5];
        return isAir(a,boundary) !== isAir(b,boundary);
      });
      expect(wallFound).toBe(true);
    }
  } finally { ordinary.free(); field.free(); }
}, 120000);
