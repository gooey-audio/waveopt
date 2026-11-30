import { expect, test } from "bun:test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { Evaluator, isRecord } from "../src/evaluate.ts";
import { preset } from "../src/presets.ts";
import { ensureHornCli } from "../src/source.ts";
import type { EvalRequest } from "../src/types.ts";

const NAMES = ["SB26ADC · Rounded square 160", "Round OS", "Rectangle 240×150"];

function direct(name: string): any {
  const p = Bun.spawnSync([ensureHornCli(), "wg", "evaluate", `preset:${name}`, "--tier", "quick"], { stdout: "pipe" });
  return JSON.parse(p.stdout.toString());
}

test("batch evaluate matches horn-cli, dedupes, and a second call is all cache hits", async () => {
  const dir = mkdtempSync(join(tmpdir(), "wgsearch-"));
  try {
    const ev = new Evaluator({ cacheDir: dir, backend: "local", workers: 2, threads: 4 });
    const reqs: EvalRequest[] = NAMES.map((n) => ({ design: preset(n), tier: "quick" }));
    // A renamed duplicate is the same geometry: one solve.
    reqs.push({ design: { ...preset(NAMES[0]!), name: "copy" }, tier: "quick" });
    expect(ev.misses(reqs).length).toBe(3);
    let last: any;
    const first = await ev.evaluate(reqs, { onProgress: (p) => (last = p) });
    expect(last.done).toBe(4);
    expect(last.cached).toBe(0);
    for (const [i, n] of NAMES.entries()) {
      const r = first[i]!;
      if (!isRecord(r)) throw r;
      const d = direct(n);
      expect(Math.abs(r.analysis.score - d.analysis.score)).toBeLessThanOrEqual(0.1);
      expect(r.mesh.summary.triangles).toBe(d.mesh.summary.triangles);
      expect(r.provenance.backend).toBe("local");
    }
    expect((first[3] as any).key).toBe((first[0] as any).key);
    const second = await ev.evaluate(reqs, { onProgress: (p) => (last = p) });
    expect(last.cached).toBe(4);
    expect(second.map((r: any) => r.analysis.score)).toEqual(first.map((r: any) => r.analysis.score));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}, 120_000);

test("a failing design returns its error without sinking the batch", async () => {
  const dir = mkdtempSync(join(tmpdir(), "wgsearch-"));
  try {
    const ev = new Evaluator({ cacheDir: dir, backend: "local", workers: 2, threads: 2 });
    const bad = { ...preset("Round OS"), depth: -5 };
    const res = await ev.evaluate([{ design: bad, tier: "quick" }, { design: preset("Round OS"), tier: "quick" }]);
    expect(res[0]).toBeInstanceOf(Error);
    expect(isRecord(res[1])).toBe(true);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}, 120_000);
