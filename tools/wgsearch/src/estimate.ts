// What a batch will cost before it runs. A few of the actual designs are meshed locally (0.02 s each), and the
// solve time at their size comes from measured runs (docs/benchmarks.md, "GPU sandboxes"). Any search can call
// `Evaluator.estimate(requests)`; from the shell, for designs in a file (a JSON array or JSON lines, each a design
// or an EvalRequest):
//
//   bun src/estimate.ts designs.json [--count 5000] [--tier full] [--scale 1]
//
// `--count` prices that many designs like the ones in the file.

import { readFileSync } from "node:fs";
import { parseArgs } from "node:util";

import { PRICES, modalCpuConfig } from "./modal.ts";
import { GPU_PRICES, HEAVY_SCALE, gpuConfig } from "./modal-gpu.ts";
import { ensureHornCli } from "./source.ts";
import type { BackendKind, EvalRequest, Tier } from "./types.ts";

export type CloudKind = Exclude<BackendKind, "local">;

/** Measured sandbox-seconds per frequency against unknowns: 8 cores, f32, wgs4 half models (2026-12-27). */
const MEASURED: Record<string, [number, number][]> = {
  cpu: [[3026, 0.46], [5118, 1.29], [11096, 7.7]],
  A10: [[3026, 0.162], [5118, 0.292], [11096, 1.2], [24750, 5.35]],
  A100: [[3026, 0.152], [5118, 0.284], [11096, 0.527], [24750, 2.95]],
  L4: [[3026, 0.22]],
};
/** The CUDA solver's index limit. */
const GPU_MAX_UNKNOWNS = 65535;
/** Sandbox start, plus opening the GPU and compiling its kernels (s, billed). */
const START_S = { modal: 2, "modal-gpu": 12 };
/** Designs meshed per tier, scale and precision. */
const SAMPLE = 8;

export interface Estimate {
  backend: CloudKind;
  /** The sandbox priced, e.g. "A10, 8 cores". */
  sandbox: string;
  solves: number;
  usd: number;
  usd_per_solve: number;
  minutes: number;
  sandboxes: number;
  median_unknowns: number;
  /** Why the numbers may be off. */
  notes: string[];
}

/** Seconds per frequency at `n` unknowns: log-log between measurements, n³ (the LU) beyond the last. */
export function secondsPerFrequency(table: [number, number][], n: number): number {
  const [n0, s0] = table[0]!;
  if (n <= n0) return s0 * (n / n0); // conservative: assembly alone falls as n²
  for (let i = 1; i < table.length; i++) {
    const [a, sa] = table[i - 1]!;
    const [b, sb] = table[i]!;
    if (n <= b) return sa * (n / a) ** (Math.log(sb / sa) / Math.log(b / a));
  }
  const [last, s] = table.at(-1)!;
  return s * (n / last) ** 3;
}

function hornCli(args: string[], stdin = ""): any {
  const p = Bun.spawnSync([ensureHornCli(), ...args], { stdin: Buffer.from(stdin), stdout: "pipe", stderr: "pipe" });
  if (p.exitCode !== 0) throw new Error(p.stderr.toString().trim().split("\n").at(-1));
  return JSON.parse(p.stdout.toString());
}

let tiers: Map<string, number> | undefined;
function frequencies(tier: Tier): number {
  tiers ??= new Map((hornCli(["wg", "evaluate", "--tiers", "-"]) as { name: string; freqs: number[] }[]).map((t) => [t.name, t.freqs.length]));
  const n = tiers.get(tier);
  if (!n) throw new Error(`unknown tier ${tier}`);
  return n;
}

const unknownsOf = (r: EvalRequest): number =>
  hornCli(["wg", "bem", "-", "--tier", r.tier, "--scale", String(r.scale ?? 1)], JSON.stringify(r.design)).mesh.triangles.length;

/** Price `count` designs like `reqs` (default: exactly `reqs`) on a cloud backend. */
export function estimate(reqs: EvalRequest[], backend: CloudKind, count = reqs.length): Estimate {
  const gpu = gpuConfig();
  const c = backend === "modal" ? modalCpuConfig() : gpu;
  const notes: string[] = [];
  const rate = c.cpu * PRICES.coreS + (c.memoryMiB / 1024) * PRICES.gibS + (backend === "modal" ? 0 : GPU_PRICES[gpu.gpu]!);
  const table = backend === "modal" ? MEASURED.cpu! : (MEASURED[gpu.gpu] ?? MEASURED.A10!);
  if (backend === "modal-gpu" && !MEASURED[gpu.gpu]) notes.push(`${gpu.gpu} is unmeasured: A10 solve times assumed`);
  if (c.cpu !== 8) notes.push("measured with 8 cores per sandbox");

  // Every tier, scale and precision is its own mesh size: sample each evenly.
  const groups = new Map<string, EvalRequest[]>();
  for (const r of reqs) {
    const k = `${r.tier}|${r.scale ?? 1}|${r.precision ?? "f32"}`;
    groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  let sandboxS = 0;
  const sizes: number[] = [];
  for (const g of groups.values()) {
    const picks = Math.min(SAMPLE, g.length);
    const n = Array.from({ length: picks }, (_, i) => unknownsOf(g[Math.floor((i * g.length) / picks)]!));
    sizes.push(...n);
    const mean = n.reduce((a, x) => a + secondsPerFrequency(table, x), 0) / n.length;
    const f64 = g[0]!.precision === "f64";
    if (f64) notes.push("f64 is unmeasured: twice the f32 time assumed");
    sandboxS += mean * (f64 ? 2 : 1) * frequencies(g[0]!.tier) * g.length;
  }
  if (reqs.length) sandboxS *= count / reqs.length;
  const largest = Math.max(0, ...sizes);
  const measured = table.at(-1)![0];
  if (largest > measured * 1.25) notes.push(`extrapolated: up to ${largest.toLocaleString("en")} unknowns, measured to ${measured.toLocaleString("en")}`);
  if (backend === "modal-gpu" && largest > GPU_MAX_UNKNOWNS) notes.push(`CANNOT RUN: the GPU solver takes at most ${GPU_MAX_UNKNOWNS.toLocaleString("en")} unknowns`);

  const lanes = reqs.some((r) => (r.scale ?? 1) < HEAVY_SCALE) ? 1 : gpu.lanes;
  const perSandbox = backend === "modal" ? 1 : gpu.designsPerLane * lanes;
  const sandboxes = Math.min(c.maxContainers, Math.ceil(count / perSandbox));
  sandboxS += sandboxes * START_S[backend];
  const usd = sandboxS * rate;
  sizes.sort((a, b) => a - b);
  return {
    backend,
    sandbox: `${backend === "modal" ? "" : `${gpu.gpu}, `}${c.cpu} cores`,
    solves: count,
    usd,
    usd_per_solve: count ? usd / count : 0,
    minutes: sandboxes ? sandboxS / sandboxes / 60 : 0,
    sandboxes,
    median_unknowns: sizes[sizes.length >> 1] ?? 0,
    notes: [...new Set(notes)],
  };
}

/** This month's metered Modal spend before credits, from the `modal` CLI; null without it. */
export function modalMonthToDate(): number | null {
  try {
    const p = Bun.spawnSync(["modal", "billing", "summary", "--json"], { stdout: "pipe", stderr: "ignore", timeout: 20_000 });
    const cost = JSON.parse(p.stdout.toString()).metered_cost;
    return cost != null && Number.isFinite(Number(cost)) ? Number(cost) : null;
  } catch {
    return null;
  }
}

const money = (x: number) => `$${x.toFixed(x < 1 ? 3 : 2)}`;

/** Lines to read before a job: its cost on each backend, then what it does to this month's spend. */
export function describe(es: Estimate[], chosen?: BackendKind, month: number | null = modalMonthToDate()): string[] {
  const out = es.map((e) => {
    const time = e.minutes < 90 ? `${Math.max(1, Math.round(e.minutes))} min` : `${(e.minutes / 60).toFixed(1)} h`;
    const notes = e.notes.length ? `; ${e.notes.join("; ")}` : "";
    return `${e.backend === chosen ? "→" : " "} ${e.backend.padEnd(9)} ${money(e.usd).padStart(8)}  ~${time} on ${e.sandboxes} × ${e.sandbox}, ${money(e.usd_per_solve)} per solve at ${e.median_unknowns.toLocaleString("en")} unknowns${notes}`;
  });
  const pick = es.find((e) => e.backend === chosen);
  if (month !== null) out.push(`  Modal this month: ${money(month)} so far${pick ? `, about ${money(month + pick.usd)} after this job` : ""} (before credits)`);
  return out;
}

if (import.meta.main) {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: { count: { type: "string" }, tier: { type: "string", default: "full" }, scale: { type: "string", default: "1" } },
  });
  if (!positionals[0]) {
    console.error("usage: bun src/estimate.ts designs.json|designs.jsonl [--count N] [--tier full] [--scale 1]");
    process.exit(2);
  }
  const text = readFileSync(positionals[0], "utf8").trim();
  const items: any[] = text.startsWith("[") ? JSON.parse(text) : text.split("\n").map((l) => JSON.parse(l));
  const defaults = { tier: values.tier as Tier, scale: Number(values.scale) };
  const reqs: EvalRequest[] = items.map((x) => (x.design ? { ...defaults, ...x } : { ...defaults, design: x }));
  const count = values.count ? Number(values.count) : reqs.length;
  console.log(`${count.toLocaleString("en")} solves, priced from the meshes of ${Math.min(reqs.length, SAMPLE)} designs`);
  for (const line of describe((["modal", "modal-gpu"] as const).map((b) => estimate(reqs, b, count)))) console.log(line);
}
