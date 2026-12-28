// P0: local batch throughput. Solves a fixed set of designs with every
// workers × threads split of this machine, each with a fresh cache, and
// prints a table for docs/benchmarks.md ("Batch throughput").
//
//   bun src/bench.ts [--tiers full,quick] [--splits 1x12,2x6,...] [--n 24]

import { mkdtempSync, rmSync, writeFileSync, mkdirSync } from "node:fs";
import { cpus, tmpdir } from "node:os";
import { join } from "node:path";
import { parseArgs } from "node:util";

import { Evaluator, isRecord } from "./evaluate.ts";
import { preset } from "./presets.ts";
import { knobsFor, latinHypercube, rng, valuesOf } from "./spec.ts";
import { REPO } from "./source.ts";
import { SPEC, withDome } from "./specs/wgs4.ts";
import type { Design, EvalRequest, Tier } from "./types.ts";

const DOME_PRESETS = [
  "Dome tweeter round 150",
  "Dome · Rounded square 230",
  "Dome · Superellipse 220",
  "Dome · Round 216",
  "SB26ADC · Rounded square 160",
  "SB26ADC · Round 160",
];

/** The benchmark set: six dome presets at dome Ø 25.4 and 28.1, then valid wgs4 draws (seeded). */
export function benchDesigns(nRandom = 12, seed = 20261130): { design: Design; group: string }[] {
  const out: { design: Design; group: string }[] = [];
  for (const name of DOME_PRESETS) {
    for (const dome of [25.4, 28.1]) out.push({ design: { ...withDome(preset(name), dome), name: `${name} · dome ${dome}` }, group: "preset" });
  }
  const fams = Object.keys(SPEC.families);
  const rand = rng(seed);
  let i = 0;
  while (out.length < DOME_PRESETS.length * 2 + nRandom) {
    const fam = fams[i++ % fams.length]!;
    const ks = knobsFor(SPEC, fam);
    const [u] = latinHypercube(1, ks.length, rand);
    const d = SPEC.buildDesign(fam, valuesOf(ks, u!));
    if (SPEC.reasons(d).length) continue;
    d.name = `wgs4-${fam}-bench${i}`;
    out.push({ design: d, group: "wgs4" });
  }
  return out;
}

const median = (v: number[]) => {
  const s = [...v].sort((a, b) => a - b);
  const n = s.length;
  return n ? (n % 2 ? s[(n - 1) / 2]! : 0.5 * (s[n / 2 - 1]! + s[n / 2]!)) : NaN;
};

async function main() {
  const { values } = parseArgs({
    options: { tiers: { type: "string", default: "full,quick" }, splits: { type: "string" }, n: { type: "string", default: "12" } },
  });
  const n = cpus().length;
  const splits = (values.splits ?? [1, 2, 3, 4, 6, 12].filter((w) => n % w === 0).map((w) => `${w}x${n / w}`).join(","))
    .split(",")
    .map((s) => s.split("x").map(Number) as [number, number]);
  const designs = benchDesigns(Number(values.n));
  const rows: Record<string, unknown>[] = [];
  console.log(`${designs.length} designs (${designs.filter((d) => d.group === "preset").length} presets), splits ${splits.map((s) => s.join("×")).join(" ")}`);
  for (const tier of values.tiers!.split(",") as Tier[]) {
    for (const [workers, threads] of splits) {
      const dir = mkdtempSync(join(tmpdir(), "wgsearch-bench-"));
      const ev = new Evaluator({ cacheDir: dir, backend: "local", workers, threads });
      const reqs: EvalRequest[] = designs.map((d) => ({ design: d.design, tier }));
      const t0 = performance.now();
      const res = await ev.evaluate(reqs);
      const wall = (performance.now() - t0) / 1000;
      const ok = res.filter(isRecord);
      const rep = ev.reports()[0] as any;
      const sum = (f: (r: any) => number) => ok.reduce((a, r) => a + f(r), 0);
      const row = {
        tier,
        split: `${workers}×${threads}`,
        designs: reqs.length,
        failed: res.length - ok.length,
        wall_s: Math.round(wall),
        solves_per_min: Math.round((ok.length / wall) * 60 * 10) / 10,
        median_solve_s: Math.round(median(ok.map((r) => r.timings.total_s)) * 10) / 10,
        median_triangles: median(ok.map((r) => r.mesh.summary.triangles)),
        mesh_s: Math.round(sum((r) => r.timings.mesh_s) * 100) / 100,
        solve_s: Math.round(sum((r) => r.timings.solve_s)),
        analyze_s: Math.round(sum((r) => r.timings.analyze_s) * 1000) / 1000,
        process_overhead_s: Math.round(sum((r) => r.provenance.wall_s - r.timings.total_s) * 100) / 100,
        max_rss_mb: Math.round(rep.max_rss / 1e6),
        groups: Object.fromEntries(
          ["preset", "wgs4"].map((g) => {
            const rs = ok.filter((_, i) => designs[i]!.group === g);
            return [g, { median_s: Math.round(median(rs.map((r) => r.timings.total_s)) * 10) / 10, median_triangles: median(rs.map((r) => r.mesh.summary.triangles)) }];
          }),
        ),
        scores: ok.map((r) => r.analysis.score),
      };
      rows.push(row);
      const { scores: _s, ...show } = row;
      console.log(JSON.stringify(show));
      await ev.close();
      rmSync(dir, { recursive: true, force: true });
    }
  }
  const outDir = join(REPO, "runs", "wgsearch", "bench");
  mkdirSync(outDir, { recursive: true });
  const path = join(outDir, `local-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.json`);
  writeFileSync(path, JSON.stringify({ host: `${process.arch} ${n} cpu`, designs: designs.map((d) => d.design.name), rows }, null, 1));
  console.log(`\n| Tier | workers × threads | solves/min | wall (s) | median solve (s) | peak RSS/worker (MB) |`);
  console.log(`|---|---|---|---|---|---|`);
  for (const r of rows as any[]) console.log(`| ${r.tier} | ${r.split} | ${r.solves_per_min} | ${r.wall_s} | ${r.median_solve_s} | ${r.max_rss_mb} |`);
  console.log(`\nwrote ${path}`);
}

if (import.meta.main) await main();
