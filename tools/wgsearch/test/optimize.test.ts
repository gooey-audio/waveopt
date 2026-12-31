import { expect, test } from "bun:test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { Evaluator } from "../src/evaluate.ts";
import { jacobiEigen, optimise, type Problem } from "../src/optimize.ts";
import type { Backend, EvalRecord } from "../src/types.ts";

// A fake backend: "score" is a smooth function of the design's unit point, peaked at TARGET, with a
// coupled term; dome 2 shifts the peak so the min objective sits between the two.
const TARGET = [0.3, 0.7, 0.55, 0.2];
function score(u: number[], dome: number): number {
  const shift = dome === 2 ? 0.08 : 0;
  let s = 0;
  u.forEach((x, i) => (s += (x - TARGET[i]! - (i === 0 ? shift : 0)) ** 2));
  s += 1.2 * (u[1]! - TARGET[1]!) * (u[2]! - TARGET[2]!); // coupled, not degenerate
  return 100 - 100 * s;
}
function fake(): Backend & { calls: number; batches: number[] } {
  return {
    name: "fake",
    calls: 0,
    batches: [],
    async run(jobs, onRecord) {
      this.calls += jobs.length;
      this.batches.push(jobs.length);
      for (const { key, req } of jobs) {
        const sc = score(req.design.u, req.design.dome);
        onRecord(key, { key, analysis: { score: Math.round(sc * 1000) / 1000 } } as unknown as EvalRecord);
      }
    },
  };
}
const problem: Problem = {
  design: (_fam, u, id) => ({ design: { name: id, u, dome: 1 }, reasons: u[3]! > 0.9 ? ["out of the baffle"] : [] }),
  requests: (d) => [1, 2].map((dome) => ({ design: { ...d, dome }, tier: "full" as const })),
  objective: (rs) => Math.min(...rs.map((r) => r.analysis.score)),
};

for (const method of ["pattern", "cmaes"] as const) {
  test(`${method}: batches every run's proposals into one call per round and converges`, async () => {
    const dir = mkdtempSync(join(tmpdir(), "wgsearch-opt-"));
    try {
      const b = fake();
      const ev = new Evaluator({ cacheDir: dir, backend: b });
      const starts = [
        { run: "a", fam: "X", u: [0.9, 0.1, 0.1, 0.85] },
        { run: "b", fam: "Y", u: [0.1, 0.9, 0.9, 0.5] },
      ];
      const { runs, points } = await optimise(ev, problem, starts, { method, maxRounds: method === "cmaes" ? 60 : 60, lambda: 12 });
      // Two runs in every call (rounds are pooled), never one call per design.
      expect(b.batches.length).toBeLessThan(points.length / 4);
      for (const r of runs) {
        expect(r.best.value!).toBeGreaterThan(99.5);
        expect(r.done).toBe(true);
      }
      expect(points.some((p) => p.rejected.length > 0)).toBe(true);
      expect(points.filter((p) => p.rejected.length).every((p) => p.results === undefined)).toBe(true);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
}

test("jacobiEigen reconstructs a symmetric matrix", () => {
  const M = [[4, 1, 0.5], [1, 3, 0.2], [0.5, 0.2, 2]];
  const { values, vectors: V } = jacobiEigen(M);
  for (let i = 0; i < 3; i++)
    for (let j = 0; j < 3; j++) {
      const x = values.reduce((a, l, k) => a + V[i]![k]! * l * V[j]![k]!, 0);
      expect(Math.abs(x - M[i]![j]!)).toBeLessThan(1e-9);
    }
});

test("pattern search never passes its per-run solve budget", async () => {
  const dir = mkdtempSync(join(tmpdir(), "wgsearch-opt-"));
  try {
    const ev = new Evaluator({ cacheDir: dir, backend: fake() });
    for (const budget of [30, 100, 217]) {
      const { runs } = await optimise(ev, problem, [{ run: `b${budget}`, fam: "X", u: [0.5, 0.5, 0.5, 0.5], value: null }], { budget, maxRounds: 60 });
      // Round 0 (the start, 2 solves) plus whole rounds of at most (2·4 + 3)·2 = 22 solves.
      expect(runs[0]!.solves).toBeLessThanOrEqual(budget);
      expect(runs[0]!.why === "budget" || runs[0]!.why?.startsWith("step")).toBe(true);
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
