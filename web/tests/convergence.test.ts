// Mesh-convergence deltas between two runs of one design.

import { describe, expect, it } from "vitest";
import { meshDelta, type FreqRow } from "../src/bem/convergence";

const angles = Array.from({ length: 73 }, (_, i) => -180 + 5 * i);
// A beam narrowing with frequency: −6 dB at ±w degrees.
const lobe = (w: number) => angles.map((a) => -6 * (a / w) ** 2);
const row = (freq: number, w: number, z: [number, number] | null = [1, 0.2]): FreqRow => ({ freq, spl_h: lobe(w), spl_v: lobe(w * 0.8), z_norm: z });

describe("meshDelta", () => {
  it("is zero for identical runs", () => {
    const a = [row(1000, 60), row(4000, 40)];
    const d = meshDelta(a, structuredClone(a), angles)!;
    expect(d.rows).toHaveLength(2);
    expect(d.max_bw).toBe(0);
    expect(d.max_rms).toBe(0);
    expect(d.rows.every((r) => r.z_rel === 0)).toBe(true);
  });

  it("compares only shared frequencies and finds the worst one", () => {
    const a = [row(1000, 60), row(4000, 40), row(8000, 30)];
    const b = [row(4000, 40), row(8000, 25, [1.1, 0.2]), row(16000, 20)];
    const d = meshDelta(a, b, angles)!;
    expect(d.rows.map((r) => r.freq)).toEqual([4000, 8000]);
    expect(d.rows[0].bw_h).toBe(0);
    expect(d.rows[1].bw_h).toBeCloseTo(10, 0);
    expect(d.max_rms_freq).toBe(8000);
    expect(d.rows[1].z_rel).toBeCloseTo(0.1 / Math.hypot(1.1, 0.2), 6);
  });

  it("leaves beamwidth undefined where a run never drops 6 dB", () => {
    const flat = (f: number): FreqRow => ({ ...row(f, 60), spl_h: angles.map(() => 0) });
    const d = meshDelta([flat(500), row(1000, 60)], [row(500, 60), row(1000, 50)], angles)!;
    expect(d.rows[0].bw_h).toBeNaN();
    expect(d.rows[0].rms_h).toBeGreaterThan(0);
    expect(d.max_bw).toBeCloseTo(20, 0);
  });

  it("is null without shared frequencies", () => {
    expect(meshDelta([row(1000, 60)], [row(1250, 60)], angles)).toBeNull();
  });
});
