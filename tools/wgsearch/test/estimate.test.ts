import { expect, test } from "bun:test";

import { describe, estimate, secondsPerFrequency } from "../src/estimate.ts";
import { preset } from "../src/presets.ts";
import type { EvalRequest } from "../src/types.ts";

const reqs = (scale = 1, n = 3): EvalRequest[] => Array.from({ length: n }, () => ({ design: preset("SB26ADC · Round 160"), tier: "full", scale }));

test("solve time passes through the measurements and grows as n³ beyond them", () => {
  const t: [number, number][] = [[1000, 1], [2000, 4]];
  expect(secondsPerFrequency(t, 1000)).toBe(1);
  expect(secondsPerFrequency(t, 2000)).toBeCloseTo(4);
  expect(secondsPerFrequency(t, Math.sqrt(1000 * 2000))).toBeCloseTo(2);
  expect(secondsPerFrequency(t, 4000)).toBeCloseTo(32);
});

test("cost scales with the number of solves, and finer meshes cost more", () => {
  const one = estimate(reqs(), "modal-gpu", 1000);
  const ten = estimate(reqs(), "modal-gpu", 10_000);
  expect(ten.usd / one.usd).toBeGreaterThan(9);
  expect(ten.usd / one.usd).toBeLessThan(10.01);
  const fine = estimate(reqs(0.5), "modal-gpu", 1000);
  expect(fine.median_unknowns).toBeGreaterThan(2 * one.median_unknowns);
  expect(fine.usd).toBeGreaterThan(2 * one.usd);
  expect(estimate([], "modal").usd).toBe(0);
});

test("the report marks the chosen backend and adds the job to this month's spend", () => {
  const e = estimate(reqs(), "modal-gpu", 1000);
  const lines = describe([estimate(reqs(), "modal", 1000), e], "modal-gpu", 3);
  expect(lines[1]).toStartWith("→ modal-gpu");
  expect(lines[2]).toContain(`$3.00 so far, about $${(3 + e.usd).toFixed(2)} after this job`);
  expect(describe([e], "modal-gpu", null)).toHaveLength(1);
});
