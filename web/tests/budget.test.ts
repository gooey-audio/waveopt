import { describe, expect, it } from "vitest";
import { FEM_DOF_BUDGET, femDofs, femSeconds, femVariants } from "../src/fem/budget";

describe("fem budget", () => {
  it("mirrors horn_fem::dof_estimate with the Rust defaults", () => {
    expect(femDofs({})).toBe(3 * 6 * 17 * 17);
    expect(femDofs({ divisions: 10, shelves: [{}, {}] })).toBe(3 * 8 * 11 * 11);
    expect(femDofs({ divisions: 18 })).toBeLessThan(FEM_DOF_BUDGET);
  });

  it("counts the unbraced comparison only when there are braces", () => {
    expect(femVariants({})).toBe(1);
    expect(femVariants({ braces: [{}] })).toBe(2);
    expect(femVariants({ shelves: [{}], compare_unbraced: false })).toBe(1);
  });

  it("estimates the search settings in well under a second", () => {
    // enclosure search M6: divisions 10, modes 48, 24 frequencies, one variant.
    const s = femSeconds({ divisions: 10, modes: 48, n_freqs: 24, braces: [{}], compare_unbraced: false });
    expect(s).toBeGreaterThan(0);
    expect(s).toBeLessThan(1);
  });
});
