// Size the GPU sandboxes and check them against the CPU backend. Each GPU type and lane count solves the wgs4
// benchmark draws in one sandbox with a fresh cache; scores and beamwidths are compared with Modal CPU solves
// of the same source (bar: score within 0.1, median beamwidths within 0.5°).
//   bun src/gpu-bench.ts [--gpus A100,L4] [--lanes 1,2,4] [--cpus 8] [--n 16] [--scale 1] [--presets] [--no-reference]

import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseArgs } from "node:util";

import { benchDesigns } from "./bench.ts";
import { Evaluator, isRecord } from "./evaluate.ts";
import { ModalGpuBackend } from "./modal-gpu.ts";
import { REPO, sourceInfo } from "./source.ts";
import type { EvalRecord, EvalRequest, Tier } from "./types.ts";

const { values } = parseArgs({
  options: {
    gpus: { type: "string", default: "A100,L4" }, lanes: { type: "string", default: "1,2,4" }, cpus: { type: "string", default: "8" }, n: { type: "string", default: "16" },
    scale: { type: "string", default: "1" }, tier: { type: "string", default: "full" }, presets: { type: "boolean", default: false }, "no-reference": { type: "boolean", default: false },
  },
});
const n = Number(values.n);
const scale = Number(values.scale);
const designs = benchDesigns(n).filter((d) => values.presets || d.group === "wgs4").map((d) => d.design);
const reqs: EvalRequest[] = designs.map((design) => ({ design, tier: values.tier as Tier, scale }));
const source = sourceInfo();
const dir = join(REPO, "runs", "wgsearch", "bench");
mkdirSync(dir, { recursive: true });
const median = (v: number[]) => [...v].sort((a, b) => a - b)[v.length >> 1] ?? NaN;
const round = (x: number, d = 2) => Math.round(x * 10 ** d) / 10 ** d;

let reference: (EvalRecord | Error)[] = [];
if (!values["no-reference"]) {
  const ev = new Evaluator({ cacheDir: join(dir, "gpu-reference"), backend: "modal" });
  reference = await ev.evaluate(reqs);
  await ev.close();
  const ok = reference.filter(isRecord);
  console.log(JSON.stringify({ backend: "modal (cpu)", solved: ok.length, median_solve_s: round(median(ok.map((r) => r.timings.total_s))), ...ev.reports()[0] }));
}

const rows: any[] = [];
for (const gpu of values.gpus!.split(",")) {
  for (const cpu of values.cpus!.split(",").map(Number)) {
    for (const lanes of values.lanes!.split(",").map(Number)) {
      const cacheDir = mkdtempSync(join(tmpdir(), "wgsearch-gpu-"));
      const backend = await ModalGpuBackend.create({ source, gpu, cpu, lanes, maxContainers: 1 });
      const ev = new Evaluator({ cacheDir, backend });
      try {
        const t0 = performance.now();
        let first = 0;
        const res = await ev.evaluate(reqs, { onProgress: (p) => { if (p.done && !first) first = (performance.now() - t0) / 1000; } });
        const wall = (performance.now() - t0) / 1000;
        const ok = res.filter(isRecord);
        // Running cost of a design: the share of its sandbox while it was being solved. Each lane's first
        // design also opens the GPU and compiles the kernels, so it is left out.
        const steady = [...ok].sort((a, b) => a.provenance.solved_at.localeCompare(b.provenance.solved_at)).slice(lanes);
        const active = Math.min(lanes, scale < 0.5 ? 1 : lanes);
        const usd = (steady.reduce((a, r) => a + r.provenance.wall_s, 0) / steady.length / active) * backend.ratePerS;
        const d = res.map((r, i) => {
          const c = reference[i];
          if (!isRecord(r) || !isRecord(c)) return null;
          const bw = [0, 1].map((k) => Math.abs(r.analysis.median_beamwidth[k]! - c.analysis.median_beamwidth[k]!));
          return { score: Math.abs(r.analysis.score - c.analysis.score), bw: Math.max(...bw) };
        }).filter((x) => x !== null);
        const row = {
          gpu, cpu, lanes, scale, designs: reqs.length, failed: res.length - ok.length, device: ok[0]?.solver.device,
          median_unknowns: median(ok.map((r) => r.mesh.unknowns)), first_result_s: round(first, 1), wall_s: round(wall, 1),
          median_solve_s: round(median(steady.map((r) => r.timings.total_s))), designs_per_min: round((60 * active * steady.length) / steady.reduce((a, r) => a + r.provenance.wall_s, 0), 1),
          usd_per_design: round(usd, 5), usd_total: backend.report().est_cost_usd, infra_errors: backend.report().infra_errors,
          compared: d.length, max_score_diff: d.length ? round(Math.max(...d.map((x) => x.score)), 3) : null, max_beamwidth_diff: d.length ? round(Math.max(...d.map((x) => x.bw)), 3) : null,
          errors: res.filter((r) => !isRecord(r)).map((r) => (r as Error).message.slice(0, 200)),
        };
        rows.push(row);
        console.log(JSON.stringify(row));
      } catch (e) {
        console.log(JSON.stringify({ gpu, cpu, lanes, error: String(e).slice(0, 300) }));
      } finally {
        await ev.close();
        rmSync(cacheDir, { recursive: true, force: true });
      }
    }
  }
}
const path = join(dir, `gpu-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.json`);
writeFileSync(path, JSON.stringify({ source, rows }, null, 1));
console.log(`wrote ${path}`);
process.exit(rows.some((r) => r.failed || r.max_score_diff > 0.1 || r.max_beamwidth_diff > 0.5) ? 1 : 0);
