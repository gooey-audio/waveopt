import { expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { cacheKey, EvalCache } from "../src/cache.ts";
import { format, report, writeHeartbeat, type Budget } from "../src/status.ts";
import { SPEC, withDome } from "../src/specs/wgs4.ts";

const BUDGET: Budget = { nValid: 3, rescore: 2, localFamilies: 1, localStarts: 1, localRounds: 2, localBudget: 100, refine: 1, fineScale: 0.75, tier: "full" };

test("progress comes from the cache when no process reports it, and the heartbeat overlays it", () => {
  const root = mkdtempSync(join(tmpdir(), "wgsearch-status-"));
  try {
    const dir = join(root, "run");
    const cacheDir = join(root, "cache");
    mkdirSync(dir);
    const source = "test-source";
    const draws = Array.from({ length: 4 }, (_, i) => ({ id: `RR-${i}`, valid: i < 3, design: { name: `d${i}`, depth: 20 + i, print: { tweeter: { dome_diameter: 33 } } } }));
    writeFileSync(join(dir, "samples.json"), JSON.stringify({ n_valid_target: 3, families: { RR: { draws } } }));
    writeFileSync(join(dir, "provenance.json"), JSON.stringify({ budget: BUDGET, source, backend: "local" }));
    // Two of the three screen solves are done.
    const cache = new EvalCache(cacheDir);
    for (const d of draws.slice(0, 2)) cache.put(cacheKey({ design: withDome(d.design, SPEC.domes.low), tier: "full", scale: 1 }, source), { kind: "wg-evaluate" } as any);

    // A finished process (its pid is gone): progress comes from the cache it names.
    writeHeartbeat(dir, {
      pid: 999999999, host: "h", backend: "local", stages: ["screen"], stage: null, stage_started: null, started_at: new Date().toISOString(),
      updated_at: new Date().toISOString(), budget: BUDGET, source, cache: cacheDir, cap_usd: 5, spent_usd: 0, finished: { at: new Date().toISOString(), ok: true },
    });
    const r = report(dir);
    const screen = r.stages.find((s) => s.stage === "screen")!;
    expect([screen.done, screen.total, screen.state]).toEqual([2, 3, "partial"]);
    const rescore = r.stages.find((s) => s.stage === "rescore")!;
    expect(rescore.atMost).toBe(true);
    expect(rescore.total).toBe(2);
    expect(r.process.alive).toBe(false);
    expect(format(r)).toContain("ended OK");

    // A live process reports its own progress for the current stage.
    writeHeartbeat(dir, {
      pid: process.pid, host: "h", backend: "local", stages: ["screen"], stage: "screen", stage_started: new Date().toISOString(), started_at: new Date().toISOString(),
      updated_at: new Date().toISOString(), budget: BUDGET, source, cache: cacheDir, cap_usd: 5, spent_usd: 0, progress: { done: 2, total: 3, cached: 1, failed: 0 },
    });
    const live = report(dir);
    expect(live.process.alive).toBe(true);
    expect(live.stage).toBe("screen");
    expect(live.stages.find((s) => s.stage === "screen")!.state).toBe("running");
    expect(format(live)).toContain(`process ${process.pid} running screen`);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
