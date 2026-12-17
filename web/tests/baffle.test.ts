import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import initGeom from "../src/pkg/horn_wasm";
import { Solver } from "./bem_solver";
import { addDriver, decodeSetup, fieldKey, linkMix, MAX_DRIVERS, mixPreset, preset, problem, removeDriver, setMix } from "../src/baffle/model";
import { combine, dips, directivity, estimate, microphones, mix, phaseDifference, weight } from "../src/baffle/acoustics";
import { responseCsv } from "../src/baffle/csv";
import { prepare } from "../src/baffle/solver";

describe("free baffle layouts", () => {
  it("compares normal and wide pairs with the same stimulus and listening conditions", () => {
    const pair = preset("pair");
    const wide = preset("wide");
    expect(wide.signal).toBe("mono");
    expect(wide.signal).toBe(pair.signal);
    expect(estimate(wide)).toEqual(estimate(pair));
    const custom = { ...pair, signal: "stereo" as const, correlation: 0.9, frequency: 1170,
      distance: 3, edge: 20, plane: "vertical" as const };
    const compared = preset("wide", custom);
    expect(compared).toEqual({ ...custom, design: wide.design });
    expect(fieldKey(compared)).toBe(fieldKey(custom));
    expect(preset("pair", compared)).toEqual(custom);
    expect(preset("ms", compared)).toEqual({ ...custom, design: preset("ms").design });
  });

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
    for (const name of ["single", "pair", "vertical", "three", "four", "ms", "wide"]) {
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
    Object.assign(s.design.drivers[0], { delay: 1, mute: true, gain: -6, low: 400, mid: 0, side: 30, invert: true });
    linkMix(s.design, 0, 1);
    s.correlation = -0.75;
    expect(fieldKey(s)).toBe(key);
    for (const change of [{ frequency: 400 }, { distance: 3 }, { edge: 44 }]) expect(fieldKey({ ...s, ...change })).not.toBe(key);
    s.design.drivers[0].x++;
    expect(fieldKey(s)).not.toBe(key);
    s.design.drivers[0].x--;
    s.design.drivers[1].guide = { mouth: 148, depth: 20, tilt: 10, offset: 1, flare: 0 };
    expect(fieldKey(s)).not.toBe(key);
  });
});

describe("Mid/Side gain controls", () => {
  it("upgrades old source names and preserves full-output Left and Right", () => {
    const s = preset("pair");
    const old = { ...s, correlation: undefined, design: { ...s.design,
      drivers: s.design.drivers.map(({ mid, side, ...rest }) => ({ ...rest, route: side > 0 ? "Left" : "Right" })) } };
    expect(decodeSetup(JSON.stringify(old))).toEqual(s);
    old.design.drivers[0].route = "constructor";
    expect(decodeSetup(JSON.stringify(old))).toBeNull();
    for (const change of [{ mid: 201 }, { side: -201 }, { side: "100" }, { mirror: 1 }, { mirror: 0 }]) {
      const bad = preset("pair");
      Object.assign(bad.design.drivers[0], change);
      expect(decodeSetup(JSON.stringify(bad))).toBeNull();
    }
    expect(decodeSetup(JSON.stringify({ ...s, correlation: 1.1 }))).toBeNull();
  });

  it("links in either direction and preserves other DSP settings across removals", () => {
    const { design } = preset("four");
    const right = design.drivers[3];
    right.delay = 0.25;
    linkMix(design, 1, 3);
    setMix(design, 1, 80, 125);
    expect(right).toMatchObject({ mid: 80, side: -125, delay: 0.25 });
    removeDriver(design, 0);
    expect(design.drivers[0].mirror).toBe(2);
    expect(right.mirror).toBe(0);
    setMix(design, 2, 100, -100);
    expect(mixPreset(design.drivers[0])).toBe("Left");
    expect(mixPreset(right)).toBe("Right");
    removeDriver(design, 0);
    expect(right.mirror).toBeUndefined();
  });

  it("applies percentages independently before the output gain and polarity", () => {
    const s = preset("wide");
    const [l, r] = s.design.drivers;
    expect(weight(l, "left", 400)[0]).toBe(1.25);
    expect(weight(r, "left", 400)[0]).toBe(-0.25);
    expect(weight(l, "mono", 400)[0]).toBe(1);
    setMix(s.design, 0, 75, 25);
    expect(weight(l, "left", 400)[0]).toBe(0.5);
    expect(weight(l, "right", 400)[0]).toBe(0.25);
    r.invert = true;
    r.gain = 20 * Math.log10(2);
    expect(weight(r, "side", 400)[0]).toBeCloseTo(0.5);
    expect(weight(r, "mono", 400)[0]).toBeCloseTo(-1.5);
  });

  it("reproduces pure tests at both correlation limits, and uncorrelated L/R lose no power", () => {
    const s = preset("pair");
    const mono = estimate(s);
    const side = estimate({ ...s, signal: "side" });
    s.signal = "stereo";
    const a = estimate({ ...s, correlation: 1 });
    const b = estimate({ ...s, correlation: -1 });
    const uncorr = estimate({ ...s, correlation: 0 });
    for (const i of [0, 60, 90, 120, 180]) {
      expect(a[i].spl).toBeCloseTo(mono[i].spl, 8);
      expect(a[i].loss).toBeCloseTo(mono[i].loss!, 8);
      expect(b[i].spl).toBeCloseTo(side[i].spl, 8);
      expect(b[i].loss).toBeCloseTo(side[i].loss!, 8);
      expect(uncorr[i].loss).toBeCloseTo(0, 8);
      const [x, y] = mono[i].parts.map(p => Math.hypot(...p));
      expect(uncorr[i].spl).toBeCloseTo(20 * Math.log10(Math.hypot(x, y) / 20e-6), 8);
    }
  });

  it("combines the two complex cuts in power, separates input silence from acoustic cancellation and exports both", () => {
    const s = preset("ms");
    s.signal = "stereo";
    const fields = s.design.drivers.map(() => microphones(s.distance).map((): [number, number] => [1, 0]));
    const rows = mix(s, fields);
    expect(rows[0].parts[0][0]).toBe(0);
    expect(rows[0].side!.parts[0][0]).toBe(0.25);
    expect(rows[0].side!.parts[1][0]).toBe(-0.25);
    expect(rows[0].side!.pressure[0]).toBe(0);
    expect(rows[0].spl).toBeCloseTo(20 * Math.log10(Math.sqrt(0.75) / 20e-6));
    const [header, first] = responseCsv(s, rows, "bem").split("\n").map(l => l.split(","));
    expect(header.length).toBe(first.length);
    expect(first[header.indexOf("D2_side_real_pa")]).toBe("-0.25");
    expect(first[header.indexOf("D2_side_pct")]).toBe("-50");
    expect(header).not.toContain("sum_real_pa");
    s.design.drivers[2].mute = true;
    expect(mix(s, fields)[0].loss).toBe(120);
    expect(mix({ ...s, signal: "mono" }, fields)[0].loss).toBeNull();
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
    d.mid = 0;
    d.side = 100;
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
