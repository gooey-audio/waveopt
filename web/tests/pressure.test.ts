import { describe, expect, it } from "vitest";
import { arcAngles, arcPoints, ARC_DISTANCE_M } from "../src/bem/pipeline";
import { directionalLevel, micDirection, micReading, pressureColor, pressureSlice } from "../src/pressure_plot";

describe("pressure overlay", () => {
  const angles = [-90, -60, -30, 0, 30, 60, 90];
  const row = {
    freq: 1000, z_norm: null,
    spl_h: [97, 90, 98, 100, 92, 99, 87],
    spl_v: [76, 77, 78, 80, 82, 80, 74],
  };

  it("finds the first interpolated drop on each side even when later lobes recover", () => {
    const h = pressureSlice(row, angles, "h");
    expect(h.db).toEqual([-3, -10, -2, 0, -8, -1, -13]);
    expect(h.edges).toEqual([-45, 22.5]);
    expect(h.spl).toEqual(row.spl_h);
  });

  it("uses each plane's own 0° reference and distinguishes a missing crossing from an endpoint", () => {
    const v = pressureSlice(row, angles, "v");
    expect(v.db).toEqual([-4, -3, -2, 0, 2, 0, -6]);
    expect(v.edges[0]).toBeNaN();
    expect(v.edges[1]).toBe(90);
  });

  it("clips colours only at the ends of the scale and distinguishes off-axis gain", () => {
    expect(pressureColor(-36)).toBe(pressureColor(-24));
    expect(pressureColor(-6)).not.toBe(pressureColor(0));
    expect(pressureColor(0)).not.toBe(pressureColor(3));
    expect(pressureColor(10)).toBe(pressureColor(6));
  });

  it("matches solver observation points including the sign of each angle", () => {
    const pts = arcPoints(ARC_DISTANCE_M, 5);
    const angles = arcAngles(5);
    angles.forEach((angle, i) => {
      const p = micDirection(angle, 0).multiplyScalar(ARC_DISTANCE_M);
      p.toArray().forEach((v, j) => expect(v).toBeCloseTo(pts[i][j], 12));
      micDirection(0, angle).multiplyScalar(ARC_DISTANCE_M).toArray().forEach((v, j) => expect(v).toBeCloseTo(pts[angles.length + i][j], 12));
    });
  });

  const pattern = { h: pressureSlice(row, angles, "h"), v: pressureSlice(row, angles, "v") };

  it("preserves all signed H/V readings, including vertical despite arbitrary azimuth at the poles", () => {
    angles.forEach((a, i) => {
      expect(micReading(pattern, micDirection(a, 0))).toEqual({ db: row.spl_h[i] - 100, spl: row.spl_h[i], estimated: false });
      if (a !== 0) {
        expect(micReading(pattern, micDirection(0, a))).toEqual({ db: row.spl_v[i] - 80, spl: row.spl_v[i], estimated: false });
      }
    });
    expect(micReading(pattern, micDirection(-65, 90)).spl).toBe(74);
    expect(directionalLevel(pattern, micDirection(-45, 0))).toBeCloseTo(-6);
    expect(directionalLevel(pattern, micDirection(22.5, 0))).toBeCloseTo(-6);
  });

  it("uses the correct quadrant at a fixed angle off axis and flags interpolated readings", () => {
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) {
      const direction = micDirection(0, 0).set(sx, sy, 0).normalize();
      const r = micReading(pattern, direction);
      expect(r.estimated).toBe(true);
      expect(r.db).toBeCloseTo((pattern.h.db[3 + sx * 3] + pattern.v.db[3 + sy * 3]) / 2);
    }
    expect(micReading(pattern, micDirection(15, 0)).estimated).toBe(true);
  });

  it("keeps the rear hemisphere continuous and does not add peaks between samples", () => {
    const a = arcAngles(5);
    const full = { ...row, spl_h: a.map(x => 90 - x * x / 1000), spl_v: a.map(x => 90 - x * x / 1000) };
    const p = { h: pressureSlice(full, a, "h"), v: pressureSlice(full, a, "v") };
    for (let i = 1; i < a.length; i++) {
      const dir = micDirection(a[i] - 2, 0);
      const db = directionalLevel(p, dir);
      expect(db).toBeGreaterThanOrEqual(Math.min(p.h.db[i - 1], p.h.db[i]));
      expect(db).toBeLessThanOrEqual(Math.max(p.h.db[i - 1], p.h.db[i]));
    }
    expect(micReading(p, micDirection(-180, 0))).toEqual(micReading(p, micDirection(180, 0)));
    expect(micReading(p, micDirection(180, -35)).spl).toBeCloseTo(90 - 145 ** 2 / 1000);
  });
});
