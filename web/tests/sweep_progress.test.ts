import { expect, it } from "vitest";
import { SweepProgress, fmtDuration, partial, solveCost, sweepMessage } from "../src/bem/progress";

const hz = (f: number) => String(f);

it("advances between results, never backwards, and only completes with the last frequency", () => {
  const freqs = [250, 1000, 5000, 20000], n = 3000;
  const p = new SweepProgress(n, freqs, 0);
  expect(sweepMessage(p.state(0), hz)).toMatch(/^Waiting for the solver/);
  p.setWorkers(1);
  expect(sweepMessage(p.state(500), hz)).toMatch(/^Preparing 1 solver ·/);
  // This device is 4× slower than the model assumes.
  let now = 1000, last = 0;
  for (const f of freqs) {
    p.start(f, now);
    const ms = 4000 * solveCost(n, f);
    for (let i = 1; i <= 10; i++) {
      const s = p.state(now + (ms * i) / 10);
      expect(s.frac).toBeGreaterThanOrEqual(last);
      expect(s.frac).toBeLessThan(1);
      if (i === 1) expect(s.frac).toBeGreaterThan(last);
      last = s.frac;
    }
    now += ms;
    p.finish(f, now);
  }
  const end = p.state(now);
  expect(end.frac).toBeCloseTo(1);
  expect(end).toMatchObject({ done: 4, active: [], slow: false });
});

it("gives a time left only once calibrated and flags overruns", () => {
  const p = new SweepProgress(3000, [1000, 1000.5], 0);
  p.setWorkers(1);
  p.start(1000, 0);
  expect(p.state(1e6)).toMatchObject({ eta_s: null, slow: false });
  p.finish(1000, 60_000);
  p.start(1000.5, 60_000);
  expect(p.state(60_000).eta_s).toBeCloseTo(60, 0);
  expect(sweepMessage(p.state(90_000), hz)).toBe("1/2 frequencies · solving 1000.5 Hz · 1 min 30 s elapsed · ~30 s left");
  expect(sweepMessage(p.state(300_000), hz)).toMatch(/slower than expected/);
});

it("never shows an unfinished solve as complete", () => {
  expect(partial(0.5)).toBe(0.5);
  expect(partial(50)).toBe(0.97);
  expect([8, 83, 5000].map(fmtDuration)).toEqual(["8 s", "1 min 23 s", "1 h 23 min"]);
});
