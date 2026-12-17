import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import initGeom from "../src/pkg/horn_wasm";
import { Solver } from "./bem_solver";
import { addDriver, decodeSetup, fieldKey, MAX_DRIVERS, preset, problem } from "../src/baffle/model";
import { combine, dips, directivity, estimate, microphones, mix, phaseDifference, weight } from "../src/baffle/acoustics";
import { prepare } from "../src/baffle/solver";

describe("free baffle layouts", () => {
  it("places additional drivers without moving the existing ones", () => {
    const s = preset("pair");
    const first = structuredClone(s.design.drivers);
    while (s.design.drivers.length < MAX_DRIVERS) {
      const next = addDriver(s.design, 100);
      expect(next).not.toBeNull();
      s.design.drivers.push(next!);
      expect(problem(s)).toBeNull();
      expect(s.design.drivers.slice(0, 2)).toEqual(first);
    }
    expect(addDriver(s.design, 10)).toBeNull();
  });

  it("checks the mouth, recessed disk, neighbouring disks and both listening planes", () => {
    const s = preset("pair");
    const d = s.design.drivers[0];
    d.guide = { mouth: 130, depth: 24, offset: -8, tilt: -10, flare: 0.5 };
    expect(problem(s)).toBeNull();
    d.guide.tilt = -50;
    expect(problem(s)).toMatch(/depth and tilt/);
    d.guide.tilt = 0;
    d.x = -130;
    expect(problem(s)).toMatch(/clearance/);
    d.x = 40;
    expect(problem(s)).toMatch(/clearance/);
    d.x = -120;
    s.design.height = 1100;
    s.distance = 0.5;
    expect(problem(s)).toMatch(/mic/);
  });

  it("validates all input from shared URLs before drawing or meshing", () => {
    for (const name of ["single", "pair", "vertical", "three", "four"]) {
      const s = preset(name);
      expect(decodeSetup(JSON.stringify(s))).toEqual(s);
      expect(problem(s)).toBeNull();
    }
    const bad = preset("pair");
    bad.design.drivers[1].diameter = -1;
    expect(decodeSetup(JSON.stringify(bad))).toBeNull();
    expect(decodeSetup("not json")).toBeNull();
    expect(decodeSetup('{"design":{}}')).toBeNull();
  });

  it("keeps DSP, plane and signal out of the transfer key", () => {
    const s = preset("three");
    const key = fieldKey(s);
    s.plane = "vertical";
    s.signal = "left";
    Object.assign(s.design.drivers[0], { delay: 1, mute: true, gain: -6, low: 400, route: "Side", invert: true });
    expect(fieldKey(s)).toBe(key);
    for (const change of [{ frequency: 400 }, { distance: 3 }, { edge: 44 }]) expect(fieldKey({ ...s, ...change })).not.toBe(key);
    s.design.drivers[0].x++;
    expect(fieldKey(s)).not.toBe(key);
    s.design.drivers[0].x--;
    s.design.drivers[1].guide = { mouth: 148, depth: 20, tilt: 10, offset: 1, flare: 0 };
    expect(fieldKey(s)).not.toBe(key);
  });
});

describe("complex interference", () => {
  it("resolves the one-wavelength null, rotates it with the array and steers it with a delay", () => {
    const s = preset("pair");
    const rows = estimate(s);
    expect(dips(rows).sort((a, b) => a - b)).toEqual([60, 120]);
    expect(rows[120].loss).toBeGreaterThan(25);
    expect(rows[90].loss).toBeCloseTo(0);
    expect(dips(estimate(preset("vertical")))).toEqual(dips(rows));
    expect(dips(estimate({ ...s, plane: "vertical" }))).toEqual([]);
    s.design.drivers[1].delay = 0.15;
    expect(dips(estimate(s)).some(i => i > 120)).toBe(true);
    s.signal = "left";
    expect(dips(estimate(s))).toEqual([]);
  });

  it("preserves the sign of piston lobes and distinguishes silence from destructive interference", () => {
    expect(directivity(0)).toBe(1);
    expect(directivity(3.831706)).toBeCloseTo(0, 6);
    expect(directivity(5)).toBeCloseTo(-0.13103166, 6);
    expect(combine([[0,0], [0,0]]).loss).toBeNull();
    expect(combine([[0,1], [0,-1]]).loss).toBe(120);
    expect(phaseDifference([0,1], [1,0])).toBeCloseTo(90);
    expect(phaseDifference([0,0], [1,0])).toBeNull();
    const s = preset("pair");
    s.signal = "side";
    expect(estimate(s)[90].loss).toBe(120);
    s.design.drivers[0].invert = true;
    expect(estimate(s)[90].loss).toBeCloseTo(0);
  });

  it("uses signed Mid/Side, negative delay phase and phase-matched LR4 sections", () => {
    const d = preset("single").design.drivers[0];
    expect(weight(d, "left", 1000)[0]).toBe(0.5);
    expect(weight(d, "side", 1000)[0]).toBe(0);
    d.route = "Side";
    expect(weight(d, "right", 1000)[0]).toBe(-0.5);
    expect(weight(d, "mono", 1000)[0]).toBe(0);
    d.delay = 0.25;
    expect(weight(d, "side", 1000)[1]).toBeCloseTo(-1);
    d.delay = 0;
    for (const f of [100, 600, 900, 2400]) {
      const lo = weight({ ...d, low: 600 }, "side", f);
      const hi = weight({ ...d, high: 600 }, "side", f);
      expect(Math.hypot(lo[0] + hi[0], lo[1] + hi[1])).toBeCloseTo(1, 9);
      if (f === 600) expect(lo[0]).toBeCloseTo(-0.5);
    }
  });

  it("samples both 181-point arcs front to back in the established coordinate frame", () => {
    const points = microphones(2);
    expect(points).toHaveLength(362);
    expect(points[0][0]).toBeCloseTo(-2);
    expect(points[90]).toEqual([0,0,2]);
    expect(points[271]).toEqual([0,0,2]);
    expect(points[361][1]).toBeCloseTo(2);
  });
});

it("matches native horn-cli complex transfers on a finite cabinet and recovers the 27° dip", async () => {
  await initGeom({ module_or_path: readFileSync(new URL("../src/pkg/horn_wasm_bg.wasm", import.meta.url)) });
  // horn-cli box stereo specs/stereo-pair.toml --flat --freqs 1400 --spacing-mm 245
  const s = preset("pair");
  Object.assign(s.design, { width: 392, height: 196, depth: 120 });
  s.design.drivers.forEach(d => { d.diameter = 64; });
  s.distance = 4;
  s.edge = 24;
  const { problems, triangles } = prepare(s);
  expect(triangles).toBe(1968);
  expect(problems).toHaveLength(2);
  const fields = problems.map(json => {
    const solver = new Solver(json);
    try { return JSON.parse(solver.solve(1400)).pressure_at_points; }
    finally { solver.free(); }
  });
  const rows = mix(s, fields);
  const native = [[-0.20927910, -0.55559125], [0.19482356, 0.41006181]];
  rows[117].parts.forEach((p, i) => p.forEach((v, j) => expect(v).toBeCloseTo(native[i][j], 4)));
  expect(rows[117].loss).toBeCloseTo(17.103, 2);
  expect(dips(rows)).toContain(117);
  s.plane = "vertical";
  const vertical = mix(s, fields);
  expect(vertical[90].spl).toBeCloseTo(rows[90].spl, 5);
  expect(vertical.every(r => r.loss! < 1e-4)).toBe(true);
}, 120000);
