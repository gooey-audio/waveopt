import { describe, expect, it } from "vitest";
import { dispRange, fmtLen, fmtQty, fmtSize, fromDisp, getUnits, setUnits, toDisp, unitLabel } from "../src/units";

describe("display units", () => {
  it("defaults to inches", () => {
    expect(getUnits()).toBe("in");
    expect(unitLabel("mm")).toBe("in");
    expect(unitLabel("Hz")).toBe("Hz");
  });

  it("round-trips lengths, volumes, areas and distances", () => {
    for (const u of ["mm", "L", "cm²", "m"]) expect(fromDisp(toDisp(123.4, u), u)).toBeCloseTo(123.4, 5);
    expect(toDisp(25.4, "mm")).toBeCloseTo(1);
    expect(toDisp(28.316847, "L")).toBeCloseTo(1);
    expect(toDisp(1, "m")).toBeCloseTo(3.2808, 4);
    expect(toDisp(440, "Hz")).toBe(440);
  });

  it("snaps slider steps to round imperial values", () => {
    expect(dispRange({ min: 60, max: 420, step: 1, unit: "mm" })).toEqual({ min: 2.36, max: 16.54, step: 0.02, unit: "in" });
    expect(dispRange({ min: 0, max: 80, step: 0.5, unit: "mm" }).step).toBe(0.01);
    expect(dispRange({ min: 0.1, max: 10, step: 0.01, unit: "m" })).toMatchObject({ min: 0.32, step: 0.02, unit: "ft" });
    expect(dispRange({ min: 1, max: 16, step: 0.01, unit: "Ω" })).toEqual({ min: 1, max: 16, step: 0.01, unit: "Ω" });
  });

  it("formats with extra decimals in imperial", () => {
    expect(fmtLen(180)).toBe("7.09 in");
    expect(fmtQty(50, "L", 1)).toBe("1.77 ft³");
    expect(fmtSize([254, 127, 50.8])).toBe("10.00 × 5.00 × 2.00 in");
    expect(fmtLen(null)).toBe("–");
  });

  it("switches back to metric", () => {
    setUnits("mm");
    expect(fmtLen(180)).toBe("180 mm");
    expect(dispRange({ min: 60, max: 420, step: 1, unit: "mm" })).toEqual({ min: 60, max: 420, step: 1, unit: "mm" });
    setUnits("in");
  });
});
