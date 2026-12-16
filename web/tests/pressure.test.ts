import { describe, expect, it } from "vitest";
import { arcAngles, arcPoints, ARC_DISTANCE_M } from "../src/bem/pipeline";
import { arcPoint, pressureColor, pressureSlice } from "../src/pressure_plot";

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
      const p = arcPoint(angle, ARC_DISTANCE_M);
      p.toArray().forEach((v, j) => expect(v).toBeCloseTo(pts[i][j], 12));
      [0, p.x, p.z].forEach((v, j) => expect(v).toBeCloseTo(pts[angles.length + i][j], 12));
    });
  });
});
