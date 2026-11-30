// P2 parity: the same designs at Full on Modal (x86-64) and locally (this
// machine), in separate caches. Different CPUs change f32 rounding, so the
// bar is: score within 0.1 and median beamwidths within 0.5°.
//
//   bun src/modal-parity.ts [--variant generic|v3]

import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { parseArgs } from "node:util";

import { Evaluator, isRecord } from "./evaluate.ts";
import { ModalBackend, type CpuVariant } from "./modal.ts";
import { preset } from "./presets.ts";
import { knobsFor, latinHypercube, rng, valuesOf } from "./spec.ts";
import { REPO, sourceInfo } from "./source.ts";
import { SPEC, withDome } from "./specs/wgs4.ts";
import type { Design, EvalRecord } from "./types.ts";

const { values } = parseArgs({ options: { variant: { type: "string", default: "generic" } } });
const PRESETS = ["Dome tweeter round 150", "Dome · Rounded square 230", "Dome · Superellipse 220", "Dome · Round 216", "SB26ADC · Rounded square 160", "SB26ADC · Round 160"];
const designs: Design[] = PRESETS.map((n) => withDome(preset(n), 25.4));
const rand = rng(424242);
const fams = Object.keys(SPEC.families);
for (let i = 0; designs.length < 12; i++) {
  const fam = fams[i % fams.length]!;
  const ks = knobsFor(SPEC, fam);
  const d = SPEC.buildDesign(fam, valuesOf(ks, latinHypercube(1, ks.length, rand)[0]!));
  if (!SPEC.reasons(d).length) designs.push({ ...d, name: `parity ${fam} ${i}` });
}
const source = sourceInfo();
const dir = join(REPO, "runs", "wgsearch", "parity");
const reqs = designs.map((design) => ({ design, tier: "full" as const }));
const local = new Evaluator({ cacheDir: join(dir, "local"), backend: "local" });
const modal = new Evaluator({ cacheDir: join(dir, `modal-${values.variant}`), backend: await ModalBackend.create({ source, variant: values.variant as CpuVariant, maxContainers: 12 }) });
const [a, b] = await Promise.all([local.evaluate(reqs), modal.evaluate(reqs)]);
const rows = designs.map((d, i) => {
  const [x, y] = [a[i], b[i]];
  if (!isRecord(x) || !isRecord(y)) return { name: d.name, error: String((x as Error)?.message ?? (y as Error)?.message) };
  const bw = (r: EvalRecord) => r.analysis.median_beamwidth;
  return {
    name: d.name,
    triangles: x.mesh.summary.triangles,
    local: x.analysis.score,
    modal: y.analysis.score,
    d_score: Math.round((y.analysis.score - x.analysis.score) * 100) / 100,
    d_bw_h: Math.round((bw(y)[0] - bw(x)[0]) * 100) / 100,
    d_bw_v: Math.round((bw(y)[1] - bw(x)[1]) * 100) / 100,
    ok: Math.abs(y.analysis.score - x.analysis.score) <= 0.1 && Math.abs(bw(y)[0] - bw(x)[0]) <= 0.5 && Math.abs(bw(y)[1] - bw(x)[1]) <= 0.5,
  };
});
console.table(rows);
const pass = rows.every((r: any) => r.ok);
console.log(pass ? "PARITY OK" : "PARITY FAILED", JSON.stringify(modal.reports()));
mkdirSync(dir, { recursive: true });
writeFileSync(join(dir, `parity-${values.variant}.json`), JSON.stringify({ source, variant: values.variant, pass, rows, modal: modal.reports() }, null, 1));
await modal.close();
process.exit(pass ? 0 : 1);
