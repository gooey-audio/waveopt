import { strFromU8, unzipSync } from "fflate";
import { describe, expect, it } from "vitest";
import type { Cx } from "../src/bem/metrics";
import { TIERS, arcAngles, freqEvent, parseResult, solverVertices, type BemBody } from "../src/bem/pipeline";
import { canExportPolars, polarFiles, polarZip } from "../src/polar_export";

const angles = arcAngles(5);
// 6 dB down and a quarter turn ahead at 90°, relative to 10°.
const row = (freq: number) => {
  const p = angles.map((a): Cx => (Math.abs(a) === 90 ? [0, 0.5] : [1, 0]));
  return { freq, p_h: p, p_v: p.map(([re, im]): Cx => [2 * re, 2 * im]) };
};

describe("polar export", () => {
  it("writes Boundary Lab's files: names, columns, 10° reference, ascending frequency", () => {
    const files = polarFiles([row(20000), row(200)], angles);
    expect(Object.keys(files)).toHaveLength(2 * 73);
    expect(files["H 10.txt"]).toBe("200.000000\t0.000\t0.000\n20000.000000\t0.000\t0.000\n");
    expect(files["H -90.txt"].split("\n")[0]).toBe("200.000000\t-6.021\t90.000");
    expect(files["V 90.txt"]).toBe(files["H 90.txt"]); // each arc has its own reference
    expect(files["H 180.txt"]).toBeDefined();
  });

  it("round-trips through the zip", () => {
    const files = polarFiles([row(200)], angles);
    const out = unzipSync(polarZip(files));
    expect(strFromU8(out["V -20.txt"])).toBe(files["V -20.txt"]);
  });

  it("refuses rows without complex pressure", () => {
    expect(canExportPolars([])).toBe(false);
    expect(canExportPolars([{ freq: 200 }])).toBe(false);
    expect(() => polarFiles([{ freq: 200 }], angles)).toThrow(/complex pressure/);
  });

  it("carries unrounded pressure from the solver to the freq event", () => {
    const e = freqEvent(parseResult(JSON.stringify({ frequency_hz: 1, pressure_at_points: [[0.123456789, 1], [2, 3]] }), 1), 1, 1, 1, 0);
    expect(e.p_h).toEqual([[0.123456789, 1]]);
    expect(e.p_v).toEqual([[2, 3]]);
  });
});

describe("Boundary Lab run settings", () => {
  it("matches its default sweep", () => {
    const f = TIERS.blab.freqs;
    expect([f.length, f[0], f[40]]).toEqual([41, 200, 20000]);
    expect(f[1]).toBeCloseTo(224.403690, 5);
  });

  it("centres the arcs on the mouth or the throat plane", () => {
    const bem = { depth: 55, mesh: { vertices: [[1, 2, 55]] } } as unknown as BemBody;
    expect(solverVertices(bem)[0][2]).toBeCloseTo(0, 12);
    expect(solverVertices(bem, "throat")[0][2]).toBeCloseTo(0.055, 12);
  });
});
