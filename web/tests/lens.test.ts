import { describe, expect, it } from "vitest";
import { BROWSER_MAX_UNKNOWNS, TIERS, tagName, tiersFor } from "../src/bem/pipeline";

// Mirrors python/waveopt_studio/jobs.py TIERS (python/tests/test_lens.py).
describe("lens tiers", () => {
  it("stop at 5 and 8 kHz and score over that band", () => {
    for (const [name, top, n] of [["lens-quick", 5000, 16], ["lens-full", 8000, 24]] as const) {
      const t = TIERS[name];
      expect(t.mesh).toBe(name);
      expect(t.freqs).toHaveLength(n);
      expect(Math.max(...t.freqs)).toBeCloseTo(top);
      expect(t.fTop).toBe(top);
    }
  });

  it("are offered first for lens designs only", () => {
    expect(tiersFor({ lens: { enabled: true } })[0]).toBe("lens-quick");
    expect(tiersFor({ lens: { enabled: false } })).toEqual(["quick", "full"]);
    expect(tiersFor({})).toEqual(["quick", "full"]);
  });

  it("name the lens tag and cap browser problems", () => {
    expect(tagName(31)).toBe("lens");
    expect(BROWSER_MAX_UNKNOWNS).toBeGreaterThan(5000);
  });
});
