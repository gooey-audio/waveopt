// Progress of a wgs run, for anyone wondering how long a job still needs.
//
//   bun src/wgs.ts status                 every run under runs/wgsearch
//   bun src/wgs.ts status --out <dir>     one run
//   bun src/wgs.ts status --watch 30      refresh every 30 s
//
// Built from durable state, so it also covers runs started before the heartbeat existed and runs whose
// process died: the samples and rows files, and the solve cache (a design's solve is done when its cache
// file exists; file times give the solve rate). A running `wgs.ts` also writes `status.json` (process id,
// current stage, live progress, local-search rounds, spend), which this overlays.

import { existsSync, readdirSync, readFileSync, renameSync, statSync, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import { join } from "node:path";

import { cacheKey, EvalCache } from "./cache.ts";
import { DEFAULT_CACHE } from "./evaluate.ts";
import { knobsFor } from "./spec.ts";
import { REPO } from "./source.ts";
import { SPEC, withDome } from "./specs/wgs4.ts";
import type { Design, EvalRequest, Tier } from "./types.ts";

export const PIPELINE = ["sample", "screen", "rescore", "local", "refine", "select", "findings"] as const;

/** What a running wgs.ts writes to <run>/status.json. */
export interface Heartbeat {
  pid: number;
  host: string;
  backend: string;
  stages: string[];
  stage: string | null;
  stage_started: string | null;
  started_at: string;
  updated_at: string;
  budget: Budget;
  source: string;
  cache: string;
  cap_usd: number;
  spent_usd: number;
  progress?: { done: number; total: number; cached: number; failed: number };
  local?: { round: number; solves: number; max_solves: number; runs: { run: string; best: number | null; done: boolean }[] };
  finished?: { at: string; ok: boolean; error?: string };
}

export interface Budget {
  nValid: number;
  rescore: number;
  localFamilies: number;
  localStarts: number;
  localRounds: number;
  localBudget: number;
  refine: number;
  fineScale: number;
  tier: Tier;
}

export function writeHeartbeat(dir: string, hb: Heartbeat): void {
  try {
    const p = join(dir, "status.json");
    writeFileSync(`${p}.tmp`, JSON.stringify({ ...hb, updated_at: new Date().toISOString() }, null, 1));
    renameSync(`${p}.tmp`, p);
  } catch {
    // Status is best effort; never fail a run over it.
  }
}

// ------------------------------------------------------------------ derive
interface StageRow {
  stage: string;
  state: "done" | "running" | "pending" | "partial" | "skipped";
  done: number;
  total: number;
  /** total is an upper bound (depends on results not in yet). */
  atMost: boolean;
  cached?: number;
  /** Relative cost of a solve in this stage (finer-mesh solves cost about 4 Full solves). */
  weight: number;
  note?: string;
}

export interface Report {
  dir: string;
  name: string;
  backend: string;
  source: string | null;
  budget: Budget | null;
  process: { pid: number | null; alive: boolean; heartbeat_s: number | null; finished?: Heartbeat["finished"] };
  /** Stages the last process was asked to run. */
  invoked: string[];
  stage: string | null;
  stages: StageRow[];
  /** Weighted solves per minute over the last 30 min of this run's cache writes. */
  rate: number | null;
  lastSolveS: number | null;
  stageLeftMin: number | null;
  jobLeftMin: number | null;
  spent_usd?: number;
  cap_usd?: number;
}

const readJson = <T>(p: string): T | undefined => {
  try {
    return existsSync(p) ? (JSON.parse(readFileSync(p, "utf8")) as T) : undefined;
  } catch {
    return undefined;
  }
};

function alive(pid: number | null): boolean {
  if (!pid) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

interface Row { id: string; family: string; origin: string; design: Design; scores: Record<string, number | null>; robust?: number | null }

export function report(dir: string, now = Date.now()): Report {
  const hb = readJson<Heartbeat>(join(dir, "status.json"));
  const prov = readJson<{ budget?: Budget; source?: string; backend?: string }>(join(dir, "provenance.json"));
  const budget = hb?.budget ?? prov?.budget ?? null;
  const source = hb?.source ?? prov?.source ?? null;
  const cache = new EvalCache(hb?.cache ?? DEFAULT_CACHE);
  const samples = readJson<{ families: Record<string, { draws: { id: string; valid: boolean; design: Design }[] }> }>(join(dir, "samples.json"));
  const rows = readJson<Record<string, Row>>(join(dir, "rows.json")) ?? {};
  const local = readJson<{ runs: { solves: number }[] }>(join(dir, "local.json"));
  const fams = Object.keys(samples?.families ?? {});
  const tier = budget?.tier ?? "full";
  const low = SPEC.domes.low, high = SPEC.domes.high, ref = SPEC.domes.reference;
  const req = (d: Design, dome: number, fine = false): EvalRequest => ({ design: withDome(d, dome), tier, scale: fine ? (budget?.fineScale ?? 0.75) : 1 });
  const mtimes: number[] = [];
  const hits = (reqs: EvalRequest[]) => {
    if (!source) return 0;
    let n = 0;
    for (const r of reqs) {
      const p = cache.path(cacheKey(r, source));
      if (existsSync(p)) {
        n++;
        mtimes.push(statSync(p).mtimeMs);
      }
    }
    return n;
  };
  const top = (rs: Row[], n: number, by: (r: Row) => number | null | undefined) => rs.filter((r) => by(r) != null).sort((a, b) => by(b)! - by(a)!).slice(0, n);
  const stages: StageRow[] = [];

  // sample
  stages.push({ stage: "sample", state: samples ? "done" : "pending", done: samples ? 1 : 0, total: 1, atMost: false, weight: 0, note: samples ? `${fams.length} families × ${budget?.nValid ?? "?"} valid` : undefined });
  // screen: exact from the samples
  const valid = Object.values(samples?.families ?? {}).flatMap((f) => f.draws.filter((d) => d.valid));
  const screenReqs = valid.map((s) => req(s.design, low));
  const screenDone = hits(screenReqs);
  stages.push({ stage: "screen", state: !samples ? "pending" : screenDone === screenReqs.length ? "done" : screenDone ? "partial" : "pending", done: screenDone, total: screenReqs.length, atMost: !samples, weight: 1 });
  // rescore: exact once the screen is in rows.json
  const screened = Object.values(rows).filter((r) => r.scores[String(low)] != null);
  const nRescore = budget?.rescore ?? 0;
  if (screenReqs.length && screened.length >= screenReqs.length - 0) {
    const picks = fams.flatMap((fam) => top(screened.filter((r) => r.family === fam), nRescore, (r) => r.scores[String(low)]));
    const reqs = picks.map((r) => req(r.design, high));
    const d = hits(reqs);
    stages.push({ stage: "rescore", state: d === reqs.length ? "done" : d ? "partial" : "pending", done: d, total: reqs.length, atMost: false, weight: 1 });
  } else {
    stages.push({ stage: "rescore", state: "pending", done: 0, total: fams.length * nRescore, atMost: true, weight: 1 });
  }
  // local: local.json when finished, the heartbeat while running, else the worst case
  const perRun = (fam: string) => Math.min(budget?.localBudget ?? 1e9, (2 * knobsFor(SPEC, fam).length + 3) * 2 * (budget?.localRounds ?? 60));
  const worstLocal = Math.min(budget?.localFamilies ?? 4, fams.length) * (budget?.localStarts ?? 3) * Math.max(0, ...fams.map(perRun));
  if (local) {
    const n = local.runs.reduce((a, r) => a + r.solves, 0);
    stages.push({ stage: "local", state: "done", done: n, total: n, atMost: false, weight: 1, note: `${local.runs.length} runs` });
  } else if (hb?.stage === "local" && hb.local) {
    stages.push({ stage: "local", state: "running", done: hb.local.solves, total: hb.local.max_solves, atMost: true, weight: 1, note: `round ${hb.local.round}; ${hb.local.runs.map((r) => `${r.run} ${r.best ?? "–"}${r.done ? " ✓" : ""}`).join(", ")}` });
  } else {
    stages.push({ stage: "local", state: "pending", done: 0, total: worstLocal, atMost: true, weight: 1 });
  }
  // refine: exact once local is done
  const nRefine = budget?.refine ?? 0;
  if (local) {
    const picks = fams.flatMap((fam) => top(Object.values(rows).filter((r) => r.family === fam), nRefine, (r) => r.robust));
    const fine = picks.flatMap((r) => [req(r.design, low, true), req(r.design, high, true)]);
    const df = hits(fine);
    const dr = hits(picks.map((r) => req(r.design, ref)));
    const total = fine.length + picks.length;
    stages.push({ stage: "refine", state: df + dr === total ? "done" : df + dr ? "partial" : "pending", done: df + dr, total, atMost: false, weight: 3 });
  } else {
    stages.push({ stage: "refine", state: "pending", done: 0, total: fams.length * nRefine * 3, atMost: true, weight: 3 });
  }
  const sel = existsSync(join(dir, "selection.json")) && (!existsSync(join(dir, "rows.json")) || statSync(join(dir, "selection.json")).mtimeMs >= statSync(join(dir, "rows.json")).mtimeMs);
  stages.push({ stage: "select", state: sel ? "done" : "pending", done: sel ? 1 : 0, total: 1, atMost: false, weight: 0 });

  // The live heartbeat refines the current stage.
  const hbAge = hb ? (now - Date.parse(hb.updated_at)) / 1000 : null;
  const running = hb && !hb.finished && alive(hb.pid) ? hb.stage : null;
  for (const s of stages) {
    if (s.stage === running && s.state !== "done") {
      s.state = "running";
      if (hb?.progress && s.stage !== "local") [s.done, s.total, s.atMost, s.cached] = [hb.progress.done, hb.progress.total, false, hb.progress.cached];
    }
  }
  // Rate: weighted solves per minute from this run's cache writes in the last 30 min (a local run's
  // solves are spread evenly; a Modal batch lands in bursts, so the window is wide).
  const recent = mtimes.filter((t) => now - t < 30 * 60_000).sort((a, b) => a - b);
  let rate: number | null = null;
  if (recent.length >= 3) rate = (recent.length - 1) / ((recent.at(-1)! - recent[0]!) / 60_000);
  if (running === "local" && hb?.local && hb.stage_started) {
    const min = (now - Date.parse(hb.stage_started)) / 60_000;
    if (hb.local.solves > 0 && min > 0.5) rate = hb.local.solves / min;
  }
  const lastSolveS = mtimes.length ? Math.round((now - Math.max(...mtimes)) / 1000) : null;
  const left = (s: StageRow) => Math.max(0, s.total - s.done) * s.weight;
  const cur = stages.find((s) => s.state === "running" || s.state === "partial");
  const stageLeftMin = rate && cur ? left(cur) / rate : null;
  const jobLeftMin = rate ? stages.filter((s) => s.state !== "done").reduce((a, s) => a + left(s), 0) / rate : null;
  return {
    dir,
    name: dir.split("/").filter(Boolean).at(-1)!,
    backend: hb?.backend ?? prov?.backend ?? "?",
    source,
    budget,
    process: { pid: hb?.pid ?? null, alive: alive(hb?.pid ?? null), heartbeat_s: hbAge === null ? null : Math.round(hbAge), finished: hb?.finished },
    invoked: hb?.stages ?? [],
    stage: running ?? cur?.stage ?? null,
    stages,
    rate,
    lastSolveS,
    stageLeftMin,
    jobLeftMin,
    spent_usd: hb?.spent_usd,
    cap_usd: hb?.cap_usd,
  };
}

// ------------------------------------------------------------------ format
const dur = (min: number | null) => (min === null ? "?" : min < 1 ? "<1 min" : min < 90 ? `${Math.round(min)} min` : `${(min / 60).toFixed(1)} h`);
const ago = (s: number | null) => (s === null ? "never" : s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${(s / 3600).toFixed(1)} h ago`);
/** "at most 5 min" for an upper bound, "~5 min" for an estimate; under a minute either way reads "under a minute". */
const approx = (bound: boolean, min: number) => (min < 1 ? "under a minute" : `${bound ? "at most " : "~"}${dur(min)}`);
const clock = (min: number) => new Date(Date.now() + min * 60_000).toTimeString().slice(0, 5);
const bar = (f: number, n = 12) => "█".repeat(Math.round(f * n)).padEnd(n, "░");

export function format(r: Report): string {
  const b = r.budget;
  const lines: string[] = [];
  lines.push(`${r.name} · ${r.backend} · ${r.dir.replace(`${REPO}/`, "")}`);
  if (b) lines.push(`  budget: ${b.nValid} valid per family, rescore ${b.rescore}, local ${b.localFamilies} families × ${b.localStarts} starts${b.localBudget < 1e9 ? ` ≤ ${b.localBudget} solves` : ""}, refine ${b.refine}, tier ${b.tier}`);
  const p = r.process;
  const allDone = r.stages.every((s) => s.state === "done");
  const proc = p.finished
    ? `last process (${r.invoked.join(", ")}) ended ${p.finished.ok ? "OK" : `with an error: ${p.finished.error}`} at ${new Date(p.finished.at).toTimeString().slice(0, 5)}${!allDone && p.finished.ok ? "; nothing running unless a script starts the next stage" : ""}`
    : p.pid
      ? p.alive
        ? `process ${p.pid} running${r.stage ? ` ${r.stage}` : ""} (heartbeat ${ago(p.heartbeat_s)})`
        : `process ${p.pid} is gone (last heartbeat ${ago(p.heartbeat_s)}): stopped or between stages`
      : "no heartbeat (started before `status` existed); progress from the cache";
  lines.push(`  ${proc} · last solve ${ago(r.lastSolveS)}${r.rate && !allDone ? ` · ${r.rate.toFixed(1)} solves/min` : ""}${r.spent_usd !== undefined && r.backend === "modal" ? ` · spent $${r.spent_usd.toFixed(2)} of $${r.cap_usd}` : ""}`);
  for (const s of r.stages) {
    const frac = s.total ? s.done / s.total : s.state === "done" ? 1 : 0;
    const prog = s.weight === 0 ? (s.note ?? "") : `${s.atMost && s.state !== "running" ? "≤ " : ""}${s.state === "pending" ? "" : `${s.done}/`}${s.total} solves${s.cached ? ` (${s.cached} cached)` : ""}${s.note && s.weight ? ` · ${s.note}` : ""}`;
    const left = r.rate && s.state !== "done" && s.weight ? approx(s.atMost, (Math.max(0, s.total - s.done) * s.weight) / r.rate) : "";
    lines.push(`  ${s.stage.padEnd(8)} ${s.state.padEnd(8)} ${s.weight && s.state !== "pending" ? bar(frac) + " " : ""}${prog}${left ? `  ${left}` : ""}`);
  }
  if (r.jobLeftMin !== null && r.stages.some((s) => s.state !== "done")) {
    const bound = r.stages.some((s) => s.state !== "done" && s.atMost);
    const cur = r.stages.find((s) => s.stage === r.stage);
    const stagePart = r.stageLeftMin !== null ? `this stage ${approx(!!cur?.atMost, r.stageLeftMin)} (by about ${clock(r.stageLeftMin)}); ` : "";
    lines.push(`  ${stagePart}whole job ${approx(bound, r.jobLeftMin)} (by about ${clock(r.jobLeftMin)}) at the current rate`);
  } else if (allDone) {
    lines.push("  all stages done");
  }
  return lines.join("\n");
}

/** Run directories under runs/wgsearch (those with samples or a heartbeat). */
export function runDirs(root = join(REPO, "runs", "wgsearch")): string[] {
  if (!existsSync(root)) return [];
  return readdirSync(root)
    .map((d) => join(root, d))
    .filter((d) => statSync(d).isDirectory() && (existsSync(join(d, "samples.json")) || existsSync(join(d, "status.json"))));
}

export async function statusCli(dirs: string[], watchS: number | null, json: boolean): Promise<void> {
  const show = () => {
    const reps = dirs.map((d) => report(d));
    if (json) return console.log(JSON.stringify(reps, null, 1));
    if (watchS) process.stdout.write("\x1b[2J\x1b[H");
    console.log(`${new Date().toTimeString().slice(0, 8)} · ${hostname()}\n`);
    console.log(reps.map(format).join("\n\n"));
  };
  show();
  while (watchS) {
    await Bun.sleep(watchS * 1000);
    show();
  }
}
