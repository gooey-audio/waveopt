// P3 check: parallel pattern search vs the old sequential coordinate search, same start, same objective
// (min score over the two dome sizes), same solve budget, both on the same backend.
//   bun src/p3-compare.ts [--family RR] [--budget 240] [--tier quick] [--backend modal]

import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseArgs } from "node:util";

import { Evaluator, isRecord } from "./evaluate.ts";
import { cmaes, patternSearch, sequentialSearch, type Problem } from "./optimize.ts";
import { knobsFor, latinHypercube, rng, valuesOf } from "./spec.ts";
import { SPEC, withDome } from "./specs/wgs4.ts";
import type { Tier } from "./types.ts";

const { values } = parseArgs({ options: { family: { type: "string", default: "RR" }, budget: { type: "string", default: "240" }, tier: { type: "string", default: "quick" }, backend: { type: "string", default: "modal" }, starts: { type: "string", default: "24" }, methods: { type: "string", default: "parallel,sequential" }, "no-line": { type: "boolean", default: false } } });
const methods = values.methods!.split(",");
const fam = values.family!;
const tier = values.tier as Tier;
const budget = Number(values.budget);
const ks = knobsFor(SPEC, fam);
const problem: Problem = {
  design(f, u, id) {
    const d = SPEC.buildDesign(f, valuesOf(knobsFor(SPEC, f), u));
    d.name = id;
    return { design: d, reasons: SPEC.reasons(d) };
  },
  requests: (d) => [SPEC.domes.low, SPEC.domes.high].map((dome) => ({ design: withDome(d, dome), tier })),
  objective: (rs) => Math.min(...rs.map((r) => r.analysis.score)),
};
// Start: the best of a small seeded screen (shared by both methods, from one cache).
const cache = mkdtempSync(join(tmpdir(), "wgsearch-p3-"));
const screenEv = new Evaluator({ cacheDir: cache, backend: values.backend as "local" | "modal" });
const pts = latinHypercube(Number(values.starts), ks.length, rng(7)).filter((u) => !problem.design(fam, u, "x").reasons.length);
const sres = await screenEv.evaluate(pts.flatMap((u) => problem.requests(problem.design(fam, u, "s").design)));
const vals = pts.map((_, i) => [sres[2 * i], sres[2 * i + 1]].every(isRecord) ? Math.min(...[sres[2 * i], sres[2 * i + 1]].map((r: any) => r.analysis.score)) : -Infinity);
const bi = vals.indexOf(Math.max(...vals));
const start = { run: `${fam}-p3`, fam, u: pts[bi]!, value: vals[bi]! };
console.log(`start: ${vals[bi]} (best of ${pts.length} valid draws), budget ${budget} solves, tier ${tier}`);
await screenEv.close();

// Each method gets its own cache so neither reuses the other's solves.
const evA = new Evaluator({ cacheDir: mkdtempSync(join(tmpdir(), "wgsearch-p3a-")), backend: values.backend as "local" | "modal" });
let t0 = performance.now();
const par = await patternSearch(evA, problem, [start], { budget, maxRounds: 100, lineSearch: !values["no-line"], onRound: (r, runs) => console.log(`  parallel round ${r}: best ${runs[0]!.best.value} step ${runs[0]!.step.toFixed(4)} solves ${runs[0]!.solves}`) });
const parWall = (performance.now() - t0) / 1000;
await evA.close();
const evB = new Evaluator({ cacheDir: mkdtempSync(join(tmpdir(), "wgsearch-p3b-")), backend: values.backend as "local" | "modal" });
t0 = performance.now();
const seq = !methods.includes("sequential") ? { run: { best: { value: null }, solves: 0, round: 0 } as any } : await sequentialSearch(evB, problem, start, { budget, onRound: (n, runs) => n % 10 === 0 && console.log(`  sequential ${n}: best ${runs[0]!.best.value} solves ${runs[0]!.solves}`) });
const seqWall = (performance.now() - t0) / 1000;
await evB.close();
let cma: any = null;
let cmaWall = 0;
if (methods.includes("cmaes")) {
  const evC = new Evaluator({ cacheDir: mkdtempSync(join(tmpdir(), "wgsearch-p3c-")), backend: values.backend as "local" | "modal" });
  t0 = performance.now();
  cma = (await cmaes(evC, problem, [start], { budget, maxRounds: 100, lambda: 12, onRound: (r, runs) => console.log(`  cmaes gen ${r}: best ${runs[0]!.best.value} sigma ${runs[0]!.step.toFixed(4)} solves ${runs[0]!.solves}`) })).runs[0];
  cmaWall = (performance.now() - t0) / 1000;
  await evC.close();
}
const row = (name: string, r: { best: { value: number | null }; solves: number; round: number }, wall: number) => ({ method: name, best: r.best.value, solves: r.solves, rounds: r.round, wall_s: Math.round(wall) });
console.table([row("parallel pattern", par.runs[0]!, parWall), row("sequential coordinate", seq.run, seqWall), ...(cma ? [row("cma-es", cma, cmaWall)] : [])]);
console.log(JSON.stringify({ start: start.value, parallel: row("parallel", par.runs[0]!, parWall), sequential: row("sequential", seq.run, seqWall), spend: [...evA.reports(), ...evB.reports()] }));
