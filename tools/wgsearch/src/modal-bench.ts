// P2: size the Modal sandboxes. Solves the benchmark designs (12 dome presets + 8 wgs4 draws) at Full with
// each cores-per-sandbox and CPU variant, one sandbox per design, fresh cache each, and prints solves per dollar.
//   bun src/modal-bench.ts [--cpus 2,4,8] [--variants generic,v3] [--n 8]

import { mkdtempSync, rmSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseArgs } from "node:util";

import { benchDesigns } from "./bench.ts";
import { Evaluator, isRecord } from "./evaluate.ts";
import { ModalBackend, type CpuVariant } from "./modal.ts";
import { REPO, sourceInfo } from "./source.ts";

const { values } = parseArgs({ options: { cpus: { type: "string", default: "2,4,8" }, variants: { type: "string", default: "generic,v3" }, n: { type: "string", default: "8" }, tier: { type: "string", default: "full" } } });
const designs = benchDesigns(Number(values.n));
const source = sourceInfo();
const rows: any[] = [];
const median = (v: number[]) => { const s = [...v].sort((a, b) => a - b); const n = s.length; return n % 2 ? s[(n - 1) / 2]! : 0.5 * (s[n / 2 - 1]! + s[n / 2]!); };
for (const variant of values.variants!.split(",") as CpuVariant[]) {
  for (const cpu of values.cpus!.split(",").map(Number)) {
    const dir = mkdtempSync(join(tmpdir(), "wgsearch-mb-"));
    const backend = await ModalBackend.create({ source, variant, cpu, maxContainers: designs.length });
    const ev = new Evaluator({ cacheDir: dir, backend });
    const t0 = performance.now();
    const res = await ev.evaluate(designs.map((d) => ({ design: d.design, tier: values.tier as any })));
    const wall = (performance.now() - t0) / 1000;
    const ok = res.filter(isRecord);
    const rep = backend.report();
    const row = {
      variant, cpu, designs: designs.length, failed: res.length - ok.length, wall_s: Math.round(wall),
      median_solve_s: Math.round(median(ok.map((r) => r.timings.total_s)) * 10) / 10,
      median_wgs4_s: Math.round(median(ok.filter((_, i) => designs[i]!.group === "wgs4").map((r) => r.timings.total_s)) * 10) / 10,
      median_exec_s: Math.round(median(ok.map((r) => r.provenance.wall_s)) * 10) / 10,
      sandbox_s: rep.sandbox_s, est_cost_usd: rep.est_cost_usd,
      solves_per_usd: Math.round(ok.length / Math.max(rep.est_cost_usd, 1e-6)),
      cost_per_wgs4_solve_usd: null as number | null,
      scores: ok.map((r) => r.analysis.score),
      errors: res.filter((r) => !isRecord(r)).map((r) => (r as Error).message.slice(0, 200)),
    };
    // Cost of a wgs4 solve alone: its share of sandbox time at this size (one sandbox per design).
    row.cost_per_wgs4_solve_usd = Math.round(median(ok.filter((_, i) => designs[i]!.group === "wgs4").map((r) => r.provenance.wall_s)) * backend.ratePerS * 1e5) / 1e5;
    rows.push(row);
    const { scores: _s, ...show } = row;
    console.log(JSON.stringify(show));
    await ev.close();
    rmSync(dir, { recursive: true, force: true });
  }
}
const out = join(REPO, "runs", "wgsearch", "bench");
mkdirSync(out, { recursive: true });
const path = join(out, `modal-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.json`);
writeFileSync(path, JSON.stringify({ source, designs: designs.map((d) => d.design.name), rows }, null, 1));
console.log(`| variant | cores | wall (s) | median solve (s) | median wgs4 solve (s) | $ per wgs4 solve | solves per $ |`);
console.log(`|---|---|---|---|---|---|---|`);
for (const r of rows) console.log(`| ${r.variant} | ${r.cpu} | ${r.wall_s} | ${r.median_solve_s} | ${r.median_wgs4_s} | ${r.cost_per_wgs4_solve_usd} | ${r.solves_per_usd} |`);
console.log(`wrote ${path}`);
