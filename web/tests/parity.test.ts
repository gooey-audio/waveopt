// The in-browser solver path (horn-wasm mesh → upstream BEM Wasm → TS metrics)
// against the native studio pipeline (horn-cli → horn-bem → metrics.py).
// Regenerate the fixture with scripts/dev/browser_parity_fixture.py.

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import initGeom, { bem_problem } from "../src/pkg/horn_wasm";
import { Solver } from "./bem_solver";
import { TIERS, analyzeSweep, arcAngles, bemProblem, meshResolution, parseResult, throatArea, type SolvedFreq } from "../src/bem/pipeline";
import { beamEdges, beamwidth } from "../src/bem/metrics";

const fx = JSON.parse(readFileSync(new URL("./fixtures/parity_quick.json", import.meta.url), "utf8"));
const tier = TIERS[fx.tier];
const rows: SolvedFreq[] = fx.rows.map((r: any) => ({ freq: r.freq, splH: r.spl_h, splV: r.spl_v, z: r.z }));

function expectClose(a: any, b: any, tol: number, path = "analysis"): void {
  if (typeof b === "number") {
    if (!Number.isFinite(b)) expect(a, path).toEqual(b);
    else expect(Math.abs(a - b), `${path}: ${a} vs ${b}`).toBeLessThanOrEqual(tol * Math.max(1, Math.abs(b)));
  } else if (Array.isArray(b)) {
    expect(a.length, path).toBe(b.length);
    b.forEach((x, i) => expectClose(a[i], x, tol, `${path}[${i}]`));
  } else if (b && typeof b === "object") {
    for (const k of Object.keys(b)) expectClose(a[k], b[k], tol, `${path}.${k}`);
  } else {
    expect(a, path).toEqual(b);
  }
}

describe("browser solver parity", () => {
  it("builds the browser and native solver from the same main commit", () => {
    const lock = readFileSync(new URL("../../Cargo.lock", import.meta.url), "utf8");
    const revision = readFileSync(new URL("../src/pkg-bem/revision.txt", import.meta.url), "utf8").trim();
    expect(revision).toMatch(/^[0-9a-f]{40}$/);
    const source = `git+https://github.com/gooey-audio/boundary-element-solver?branch=main#${revision}`;
    for (const name of ["boundary-element-solver", "boundary-element-solver-wasm"]) {
      const entry = lock.split("[[package]]").filter(block => block.includes(`name = "${name}"`));
      expect(entry).toHaveLength(1);
      expect(entry[0]).toContain(`source = "${source}"`);
    }
  });

  it("metrics.ts reproduces metrics.py on the same polars", () => {
    const res = meshResolution(fx.mesh, Math.max(...tier.freqs));
    const a = analyzeSweep(rows, tier.step, fx.throat_area_m2, res);
    expectClose(a, fx.analysis, 1e-5);
  });

  it("vertical beam edges agree with metrics.py beamwidths", () => {
    // metrics.py beam_edges mirrors beamEdges; their spread is the beamwidth.
    const a = fx.analysis;
    a.norm_v.forEach((row: number[], i: number) => {
      const [down, up] = beamEdges(row, a.angles);
      expect(down).toBeLessThanOrEqual(0);
      expect(up).toBeGreaterThanOrEqual(0);
      expect(Math.abs(Math.abs(down) + Math.abs(up) - a.beamwidth_v[i])).toBeLessThan(1e-6);
    });
    // A beam aimed 15° down: normalised to 0°, the parabolic (dB) lobe's
    // −6 dB edges stay centred on the aim.
    const ang = arcAngles(5);
    const row = ang.map((x) => -0.004 * ((x + 15) ** 2 - 225));
    const [down, up] = beamEdges(row, ang);
    expect(Math.abs(0.5 * (down + up) + 15)).toBeLessThan(0.5);
    expect(up - down).toBeCloseTo(beamwidth(row, ang), 9);
  });

  it("upstream BEM Wasm matches native horn-bem", async () => {
    await initGeom({ module_or_path: readFileSync(new URL("../src/pkg/horn_wasm_bg.wasm", import.meta.url)) });
    const bem = JSON.parse(bem_problem(JSON.stringify(fx.design), tier.mesh, 1));
    expect(bem.summary.triangles).toBe(fx.mesh.triangles);
    const solver = new Solver(bemProblem(bem, tier.step));
    // Native structural sweeps must not silently become rigid-wall browser solves.
    expect(() => new Solver(JSON.stringify({
      ...JSON.parse(bemProblem(bem, tier.step)), element_velocities_by_frequency: [],
    }))).toThrow(/native horn-bem CLI/);
    const nArc = arcAngles(tier.step).length;
    // Endpoints plus one mid-band frequency keep the test quick.
    for (const want of [rows[0], rows[1], rows[Math.floor(rows.length / 2)]]) {
      const got = parseResult(solver.solve(want.freq), nArc);
      got.splH.forEach((x, i) => expect(Math.abs(x - want.splH[i])).toBeLessThan(0.05));
      got.splV.forEach((x, i) => expect(Math.abs(x - want.splV[i])).toBeLessThan(0.05));
      expect(Math.hypot(got.z[0] - want.z[0], got.z[1] - want.z[1]) / Math.hypot(...want.z)).toBeLessThan(1e-3);
    }
    expect(throatArea(bem)).toBeCloseTo(fx.throat_area_m2, 12);
  }, 120_000);
});
