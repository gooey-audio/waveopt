// wgs4 search driver (P4). Stages, each resumable (results under the run
// directory, solves in the evaluator cache, so a killed run redoes only the
// misses):
//
//   sample   Latin hypercube per family until N_VALID designs pass WaveOpt's checks (seeded)
//   screen   every valid sample at Full, dome Ø low (25.4 mm)
//   rescore  the top RESCORE per family by screen score at dome Ø high (28.1) and reference (33)
//   local    parallel pattern search from the top LOCAL_STARTS per family on min(score low, score high)
//   refine   the top REFINE per family at mesh scale FINE_SCALE, both domes
//   select   FINALISTS per family by the robust score
//   findings publish to web/public/findings/<run-id> (run.json + points), the /findings explorer
//
//   bun src/wgs.ts all [--backend local|modal|modal-gpu] [--dry-run] [--yes] [--out runs/wgsearch/wgs4]
//
// Cloud guard: the worst case of the whole job is priced before anything is solved (`--dry-run` stops there), for
// both Modal backends. Above WGS_MODAL_BUDGET_USD (default $5) the job is refused unless --yes; without --yes the
// measured spend is also checked before every batch. A workspace budget set on Modal is the hard limit.

import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { cpus, hostname } from "node:os";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";

import { describe, estimate, type CloudKind } from "./estimate.ts";
import { Evaluator, isRecord } from "./evaluate.ts";
import { optimise, type Problem, type Start } from "./optimize.ts";
import { knobsFor, latinHypercube, rng, valuesOf, type Spec } from "./spec.ts";
import { REPO, sourceInfo } from "./source.ts";
import { runDirs, statusCli, writeHeartbeat, type Heartbeat } from "./status.ts";
import { SEARCH, SPEC, withDome } from "./specs/wgs4.ts";
import { BACKENDS, type BackendKind } from "./types.ts";
import type { Analysis, Design, EvalRecord, EvalRequest, Progress, Tier } from "./types.ts";

// ------------------------------------------------------------------ config
const env = (k: string, d: number) => Number(process.env[k] ?? d);
export const BUDGET = {
  nValid: env("WGS_N_VALID", 400),
  rescore: env("WGS_RESCORE", 20),
  /** Local search runs only in the best N families (by robust score after rescore). */
  localFamilies: env("WGS_LOCAL_FAMILIES", 4),
  localStarts: env("WGS_LOCAL_STARTS", 3),
  localRounds: env("WGS_LOCAL_ROUNDS", 60),
  /** Hard cap on solves per local-search run (a round that would pass it is not started). */
  localBudget: env("WGS_LOCAL_BUDGET", 1e9),
  refine: env("WGS_REFINE", 3),
  finalists: 2,
  fineScale: 0.75,
  tier: (process.env.WGS_TIER ?? "full") as Tier, // quick only for smoke tests
  seed: 20261130,
};

/** Most a Modal job may cost. Checked before any solve (worst case of the whole job) and before every batch (measured spend). */
const CAP = () => env("WGS_MODAL_BUDGET_USD", 5);
/** Local Full solves per minute on this machine (P0, best split). */
const LOCAL_PER_MIN = env("WGS_LOCAL_PER_MIN", 6.5);

/** Families to run (WGS_FAMILIES=RR,SE for a partial run); all by default. */
const FAMS = (): string[] => (process.env.WGS_FAMILIES ? process.env.WGS_FAMILIES.split(",") : Object.keys(SPEC.families));

let OUT = resolve(process.env.WGS_OUT ?? join(REPO, "runs", "wgsearch", SPEC.id));
const FINDINGS = resolve(process.env.WGS_FINDINGS ?? join(REPO, "web", "public", "findings"));

// -------------------------------------------------------------------- io
const p = (name: string) => join(OUT, name);
function load<T>(name: string, d?: T): T {
  const f = p(name);
  if (!existsSync(f)) {
    if (d === undefined) throw new Error(`${name} missing: run the earlier stages first`);
    return d;
  }
  return JSON.parse(readFileSync(f, "utf8")) as T;
}
function dump(name: string, obj: unknown, path = p(name)): void {
  mkdirSync(join(path, ".."), { recursive: true });
  writeFileSync(`${path}.tmp`, JSON.stringify(obj, null, 1));
  renameSync(`${path}.tmp`, path);
}
const log = (m: string) => console.log(`${new Date().toTimeString().slice(0, 8)} ${m}`);

// ---------------------------------------------------------------- metrics
export interface Coverage {
  band_hz: [number, number];
  target_deg: [number, number];
  n_freqs: number;
  h: Plane;
  v: Plane;
  error_oct: number;
  unmet: string[];
}
interface Plane { rms_oct: number; mean_oct: number; geo_mean_deg: number; min_deg: number; max_deg: number; within_20pct: number }

/** Error against the target H/V coverage over the band, in octaves (as waveguide_search.coverage). */
export function coverage(a: Analysis, spec: Spec = SPEC): Coverage {
  const { h_deg, v_deg, band_hz: band } = spec.target;
  const idx = a.freqs.map((f, i) => [f, i] as const).filter(([f]) => f >= band[0] && f <= band[1]).map(([, i]) => i);
  const lf = idx.map((i) => Math.log(a.freqs[i]!));
  const edges = [lf[0]!, ...lf.slice(1).map((x, k) => 0.5 * (x + lf[k]!)), lf.at(-1)!];
  const w0 = edges.slice(1).map((e, k) => e - edges[k]!);
  const ws = w0.reduce((s, x) => s + x, 0);
  const w = w0.map((x) => x / ws);
  const plane = (bwAll: number[], target: number): Plane => {
    const bw = idx.map((i) => bwAll[i]!);
    const e = bw.map((b) => Math.log2(b / target));
    const mean = w.reduce((s, x, k) => s + x * e[k]!, 0);
    return {
      rms_oct: Math.sqrt(w.reduce((s, x, k) => s + x * e[k]! ** 2, 0)),
      mean_oct: mean,
      geo_mean_deg: target * 2 ** mean,
      min_deg: Math.min(...bw),
      max_deg: Math.max(...bw),
      within_20pct: w.reduce((s, x, k) => s + (Math.abs(bw[k]! / target - 1) <= 0.2 ? x : 0), 0),
    };
  };
  const h = plane(a.beamwidth_h, h_deg);
  const v = plane(a.beamwidth_v, v_deg);
  const unmet: string[] = [];
  for (const [pl, name, t] of [[h, "horizontal", h_deg], [v, "vertical", v_deg]] as const) {
    if (pl.within_20pct < 0.5)
      unmet.push(`${name} ${t} deg not met: within +/-20% over only ${Math.round(100 * pl.within_20pct)}% of ${band[0] / 1000}-${band[1] / 1000} kHz (mean ${Math.round(pl.geo_mean_deg)} deg, range ${Math.round(pl.min_deg)}-${Math.round(pl.max_deg)})`);
  }
  return { band_hz: band, target_deg: [h_deg, v_deg], n_freqs: idx.length, h, v, error_oct: Math.sqrt(0.5 * (h.rms_oct ** 2 + v.rms_oct ** 2)), unmet };
}

/** The curves the explorer shows (with polars for candidates). */
function curves(r: EvalRecord, polars = false) {
  const a = r.analysis;
  const out: Record<string, unknown> = {
    score: a.score, verdict: a.verdict, subscores: a.subscores, median_beamwidth: a.median_beamwidth,
    pattern_control_hz: a.pattern_control_hz, lobing_db: a.lobing_db, onaxis_dip_db: a.onaxis_dip_db,
    freqs: a.freqs, beamwidth_h: a.beamwidth_h, beamwidth_v: a.beamwidth_v, notes_good: a.notes_good, notes_bad: a.notes_bad,
    coverage: coverage(a), mesh: { triangles: r.mesh.summary.triangles, symmetry: r.mesh.summary.symmetry },
  };
  if (polars) Object.assign(out, { angles: a.angles, norm_h: a.norm_h, norm_v: a.norm_v });
  return out;
}

// ------------------------------------------------------------------ state
interface Sample { id: string; family: string; batch: number; unit: number[]; values: Record<string, number>; design: Design; valid: boolean; rejected: string[] }
/** Everything known about one design: scores per dome (and the fine-mesh check). */
interface Row {
  id: string;
  family: string;
  origin: string; // sample | local
  unit: number[];
  design: Design;
  scores: Record<string, number | null>; // "25.4" | "28.1" | "33" | "fine:25.4" | "fine:28.1"
  errors?: Record<string, string>;
  robust?: number | null;
}

const dkey = (dome: number, fine = false) => `${fine ? "fine:" : ""}${dome}`;

class Run {
  ev: Evaluator;
  constructor(readonly backend: BackendKind, readonly yes: boolean, readonly dryRun: boolean) {
    this.ev = new Evaluator({ backend });
  }

  /** Dollars per solve at the search and fine meshes: WGS_USD_PER_SOLVE and WGS_USD_PER_FINE_SOLVE, else priced
   *  from this run's own samples on this backend (src/estimate.ts). */
  get usdPerSolve(): { full: number; fine: number } {
    if (!this.cloud) return { full: 0, fine: 0 };
    return (this.rates ??= { full: env("WGS_USD_PER_SOLVE", this.price(false)), fine: env("WGS_USD_PER_FINE_SOLVE", this.price(true)) });
  }
  private rates?: { full: number; fine: number };
  private price(fine: boolean): number {
    const s = samples();
    return estimate(s.map((x) => this.req(x.design, SPEC.domes.low, fine)), this.backend as CloudKind).usd_per_solve;
  }

  /** Paid sandboxes: the budget applies. */
  get cloud(): boolean {
    return this.backend !== "local";
  }

  req(d: Design, dome: number, fine = false): EvalRequest {
    return { design: withDome(d, dome), tier: BUDGET.tier, scale: fine ? BUDGET.fineScale : 1 };
  }

  /** Cost / time guard and progress for one batch. Returns the results in order, or null on a dry run. */
  async solve(stage: string, reqs: EvalRequest[]): Promise<(EvalRecord | Error)[] | null> {
    const misses = this.ev.misses(reqs);
    const fine = misses.filter((r) => (r.scale ?? 1) < 1).length;
    const usd = (misses.length - fine) * this.usdPerSolve.full + fine * this.usdPerSolve.fine;
    const cap = CAP();
    const eta = this.backend === "local" ? `${Math.round(misses.length / LOCAL_PER_MIN)} min local` : `$${usd.toFixed(2)} on Modal`;
    log(`[${stage}] ${reqs.length} solves, ${reqs.length - misses.length} cached, ${misses.length} to run (est. ${eta})`);
    if (this.dryRun) return null;
    if (this.cloud && this.measured() + usd > cap && !this.yes) {
      throw new Error(`[${stage}] spend so far $${this.measured().toFixed(2)} + this batch ~$${usd.toFixed(2)} would pass WGS_MODAL_BUDGET_USD $${cap}; stopping (the cache keeps every finished solve)`);
    }
    let last = 0;
    const res = await this.ev.evaluate(reqs, {
      onProgress: (pr: Progress) => {
        beat({ progress: { done: pr.done, total: pr.total, cached: pr.cached, failed: pr.failed }, spent_usd: this.measured() }, pr.done !== pr.total);
        if (pr.done === pr.total || performance.now() - last > 30_000) {
          last = performance.now();
          log(`[${stage}] ${pr.done}/${pr.total} (${pr.cached} cached, ${pr.failed} failed) ${pr.elapsed_s}s${pr.eta_s !== null ? `, eta ${pr.eta_s}s` : ""}`);
        }
      },
    });
    return res;
  }

  /** Modal spend of this job so far, from sandbox lifetimes (the backend's tally). */
  measured(): number {
    return this.ev.reports().reduce((a, r) => a + Number((r as { est_cost_usd?: number }).est_cost_usd ?? 0), 0);
  }
}

function provenance(run: Run) {
  const s = run.ev.source;
  return {
    waveopt_commit: s.commit, source: s.sourceId, dirty: s.dirty.length > 0, backend: run.backend,
    backend_detail: run.cloud ? `horn-bem (native Rust collocation Burton-Miller), f32, in Modal ${run.backend === "modal-gpu" ? "GPU sandboxes (CUDA)" : "sandboxes"}` : `horn-bem (native Rust collocation Burton-Miller), f32, ${hostname()} ${process.arch} ${cpus().length} cpu`,
    evaluator: run.ev.reports(), tier: BUDGET.tier,
  };
}

// ----------------------------------------------------------------- stages
const SAMPLE_BATCH = 50;

export function stageSample(): void {
  const out: { seed: number; n_valid_target: number; families: Record<string, any> } = { seed: BUDGET.seed, n_valid_target: BUDGET.nValid, families: {} };
  for (const fam of FAMS()) {
    const fi = Object.keys(SPEC.families).indexOf(fam); // seed by family, not by position in a partial run
    const ks = knobsFor(SPEC, fam);
    const rand = rng(BUDGET.seed + fi);
    const draws: Sample[] = [];
    let valid = 0;
    // Fixed-size hypercube batches, so a smaller run's samples are the start of a larger one's (and its cache).
    for (let batch = 0; batch < 400 && valid < BUDGET.nValid; batch++) {
      for (const u of latinHypercube(SAMPLE_BATCH, ks.length, rand)) {
        const values = valuesOf(ks, u);
        const d = SPEC.buildDesign(fam, values);
        const id = `${fam}-${String(draws.length).padStart(4, "0")}`;
        d.name = `wgs4 ${id}`;
        const rejected = SPEC.reasons(d);
        const ok = !rejected.length && valid < BUDGET.nValid;
        if (ok) valid++;
        draws.push({ id, family: fam, batch, unit: u.map((x) => Math.round(x * 1e6) / 1e6), values, design: d, valid: ok, rejected });
      }
    }
    const reasons: Record<string, number> = {};
    for (const r of draws) for (const x of r.rejected) reasons[x.split(":")[0]!] = (reasons[x.split(":")[0]!] ?? 0) + 1;
    out.families[fam] = { name: SPEC.families[fam]!.name, knobs: ks, draws, n_drawn: draws.length, n_valid: valid, rejections_by_reason: reasons };
    log(`[sample] ${fam}: ${valid} valid of ${draws.length} drawn; rejections ${JSON.stringify(reasons)}`);
  }
  dump("samples.json", out);
}

function samples(): Sample[] {
  const s = load<{ families: Record<string, { draws: Sample[] }> }>("samples.json");
  return Object.values(s.families).flatMap((f) => f.draws.filter((d) => d.valid));
}

function rows(): Record<string, Row> {
  return load<Record<string, Row>>("rows.json", {});
}

function record(rs: Record<string, Row>, row: Omit<Row, "scores">, key: string, r: EvalRecord | Error): void {
  const x = (rs[row.id] ??= { ...row, scores: {} });
  if (isRecord(r)) x.scores[key] = r.analysis.score;
  else {
    x.scores[key] = null;
    (x.errors ??= {})[key] = r.message.slice(0, 300);
  }
  const lo = x.scores[dkey(SPEC.domes.low)];
  const hi = x.scores[dkey(SPEC.domes.high)];
  x.robust = lo !== undefined && hi !== undefined && lo !== null && hi !== null ? Math.min(lo, hi) : lo === null || hi === null ? null : undefined;
}

export async function stageScreen(run: Run): Promise<void> {
  const ss = samples();
  const res = await run.solve("screen", ss.map((s) => run.req(s.design, SPEC.domes.low)));
  if (!res) return;
  const rs = rows();
  ss.forEach((s, i) => record(rs, { id: s.id, family: s.family, origin: "sample", unit: s.unit, design: s.design }, dkey(SPEC.domes.low), res[i]!));
  dump("rows.json", rs);
  for (const fam of FAMS()) {
    const sc = Object.values(rs).filter((r) => r.family === fam && r.scores[dkey(SPEC.domes.low)] != null).map((r) => r.scores[dkey(SPEC.domes.low)]!);
    log(`[screen] ${fam}: ${sc.length} solved, best ${Math.max(...sc).toFixed(1)}, median ${sc.sort((a, b) => a - b)[sc.length >> 1]?.toFixed(1)}`);
  }
}

const top = (rs: Row[], n: number, by: (r: Row) => number | null | undefined) =>
  rs.filter((r) => by(r) != null).sort((a, b) => by(b)! - by(a)!).slice(0, n);

export async function stageRescore(run: Run): Promise<void> {
  const rs = rows();
  const picks = FAMS().flatMap((fam) => top(Object.values(rs).filter((r) => r.family === fam), BUDGET.rescore, (r) => r.scores[dkey(SPEC.domes.low)]));
  // The high dome only: the reference (33 mm) is solved for the designs that reach refine.
  const res = await run.solve("rescore", picks.map((r) => run.req(r.design, SPEC.domes.high)));
  if (!res) return;
  picks.forEach((r, i) => record(rs, r, dkey(SPEC.domes.high), res[i]!));
  dump("rows.json", rs);
  for (const fam of FAMS()) {
    const b = top(Object.values(rs).filter((r) => r.family === fam), 1, (r) => r.robust)[0];
    if (b) log(`[rescore] ${fam}: best robust ${b.id} ${b.robust} (25.4 ${b.scores["25.4"]}, 28.1 ${b.scores["28.1"]})`);
  }
}

const problem: Problem = {
  design(fam, u, id) {
    const d = SPEC.buildDesign(fam, valuesOf(knobsFor(SPEC, fam), u));
    d.name = `wgs4 ${id}`;
    return { design: d, reasons: SPEC.reasons(d) };
  },
  requests: (d) => [SPEC.domes.low, SPEC.domes.high].map((dome) => ({ design: withDome(d, dome), tier: BUDGET.tier })),
  objective: (rs) => Math.min(...rs.map((r) => r.analysis.score)),
};

export async function stageLocal(run: Run): Promise<void> {
  const rs = rows();
  const fams = localFamilies(rs);
  const starts: Start[] = fams.flatMap((fam) =>
    top(Object.values(rs).filter((r) => r.family === fam && r.origin === "sample"), BUDGET.localStarts, (r) => r.robust).map((r, k) => ({ run: `${fam}-L${k}`, fam, u: r.unit, value: r.robust! })),
  );
  const maxPerRun = (fam: string) => Math.min(BUDGET.localBudget, localRoundSolves(fam) * BUDGET.localRounds);
  log(`[local] families by best robust score: ${fams.join(", ")}; ${starts.length} runs, at most ${starts.reduce((a, s) => a + maxPerRun(s.fam), 0)} solves`);
  if (run.dryRun) return;
  const cap = CAP();
  const res = await optimise(run.ev, problem, starts, {
    method: (process.env.WGS_OPTIMISER as "pattern" | "cmaes") ?? "pattern",
    maxRounds: BUDGET.localRounds,
    budget: BUDGET.localBudget,
    onRound(round, runs, batch) {
      const solved = batch.reduce((a, q) => a + (q.results?.length ?? 0), 0);
      beat({
        spent_usd: run.measured(),
        local: {
          round,
          solves: runs.reduce((a, r) => a + r.solves, 0),
          max_solves: starts.reduce((a, s) => a + maxPerRun(s.fam), 0),
          runs: runs.map((r) => ({ run: r.run, best: r.best.value, done: r.done })),
        },
      });
      log(`[local] round ${round}: ${batch.length} proposals, ${solved} solves; ${runs.map((r) => `${r.run} ${r.best.value?.toFixed(1)}${r.done ? "✓" : ` s${r.step.toFixed(3)}`}`).join(" ")} · spent $${run.measured().toFixed(2)}`);
      const next = runs.filter((r) => !r.done).reduce((a, r) => a + localRoundSolves(r.fam), 0) * run.usdPerSolve.full;
      if (run.cloud && next > 0 && run.measured() + next > cap && !run.yes)
        throw new Error(`[local] spend so far $${run.measured().toFixed(2)} + next round ~$${next.toFixed(2)} would pass the $${cap} cap; stopping (the cache keeps every finished solve)`);
    },
  });
  for (const pt of res.points) {
    if (pt.round === 0 || pt.rejected.length || !pt.results) continue;
    const row = { id: pt.id, family: pt.fam, origin: "local", unit: pt.u, design: pt.design };
    pt.results.forEach((x, k) => record(rs, row, dkey(k === 0 ? SPEC.domes.low : SPEC.domes.high), x.score === null ? new Error(x.error ?? "failed") : ({ analysis: { score: x.score } } as EvalRecord)));
  }
  dump("rows.json", rs);
  dump("local.json", { method: res.runs[0]?.method, runs: res.runs, points: res.points.map(({ design: _d, ...q }) => q) });
  for (const r of res.runs) log(`[local] ${r.run}: ${r.best.id} robust ${r.best.value} after ${r.round} rounds, ${r.solves} solves (${r.why})`);
}

/** Most solves one pattern-search round of one run can take: every ±step axis move plus 3 line points, both domes. */
function localRoundSolves(fam: string): number {
  return (2 * knobsFor(SPEC, fam).length + 3) * 2;
}

/** The families local search runs in: the best BUDGET.localFamilies by their best robust score. */
function localFamilies(rs: Record<string, Row>): string[] {
  const best = (fam: string) => Math.max(-Infinity, ...Object.values(rs).filter((r) => r.family === fam && r.robust != null).map((r) => r.robust!));
  return FAMS().sort((a, b) => best(b) - best(a)).slice(0, BUDGET.localFamilies);
}

export async function stageRefine(run: Run): Promise<void> {
  const rs = rows();
  const picks = refinePicks(rs);
  const doms = [SPEC.domes.low, SPEC.domes.high];
  const res = await run.solve("refine", picks.flatMap((r) => refineReqs(run, r)));
  if (!res) return;
  picks.forEach((r, i) => {
    doms.forEach((d, k) => record(rs, r, dkey(d, true), res[3 * i + k]!));
    record(rs, r, dkey(SPEC.domes.reference), res[3 * i + 2]!);
  });
  dump("rows.json", rs);
  for (const r of picks) log(`[refine] ${r.id}: robust ${r.robust}; fine ${r.scores[dkey(SPEC.domes.low, true)]} / ${r.scores[dkey(SPEC.domes.high, true)]}`);
}

/** The designs the refine stage re-solves: the top BUDGET.refine per family by robust score. */
function refinePicks(rs: Record<string, Row>): Row[] {
  return FAMS().flatMap((fam) => top(Object.values(rs).filter((r) => r.family === fam), BUDGET.refine, (r) => r.robust));
}

/** Both domes on the finer mesh, then the reference dome at the search mesh. */
function refineReqs(run: Run, r: Row): EvalRequest[] {
  return [run.req(r.design, SPEC.domes.low, true), run.req(r.design, SPEC.domes.high, true), run.req(r.design, SPEC.domes.reference)];
}

export function stageSelect(): void {
  const rs = rows();
  const sel: any[] = [];
  for (const fam of FAMS()) {
    // Only designs checked on the finer mesh are finalists (an unrefined sibling can hide the same mesh
    // sensitivity). Among them: a fine-mesh drop of more than 2 points ranks last, then by robust score.
    // A family with too few refined designs is filled with unrefined ones, flagged.
    const fine = (r: Row) => [dkey(SPEC.domes.low, true), dkey(SPEC.domes.high, true)].map((k) => r.scores[k]);
    const refined = (r: Row) => fine(r).every((x) => x != null);
    const fineDrop = (r: Row) => (refined(r) ? r.robust! - Math.min(...(fine(r) as number[])) : 0);
    const cands = Object.values(rs).filter((r) => r.family === fam && r.robust != null);
    const ranked = cands.sort(
      (a, b) => Number(!refined(a)) - Number(!refined(b)) || Number(fineDrop(a) > 2) - Number(fineDrop(b) > 2) || b.robust! - a.robust!,
    );
    ranked.slice(0, BUDGET.finalists).forEach((r, k) =>
      sel.push({
        id: r.id, family: fam, rank_in_family: k + 1, robust: r.robust, scores: r.scores, refined: refined(r), fine_drop: Math.round(fineDrop(r) * 10) / 10,
        // The score a finalist can be trusted with: the lower of the search-mesh and finer-mesh robust scores.
        confirmed: refined(r) ? Math.min(r.robust!, ...(fine(r) as number[])) : r.robust,
      }),
    );
  }
  sel.sort((a, b) => b.confirmed - a.confirmed || b.robust - a.robust).forEach((x, i) => (x.rank = i + 1));
  dump("selection.json", {
    rule: `${BUDGET.finalists} per family among the designs re-solved on the finer mesh (×${BUDGET.fineScale}), by the robust score min(Full score at dome Ø ${SPEC.domes.low}, at ${SPEC.domes.high}); a design whose finer-mesh robust score drops by more than 2 points ranks after the others. Ranked by the confirmed score, the lower of the search-mesh and finer-mesh robust scores.`,
    selected: sel,
  });
  for (const x of sel) log(`[select] #${x.rank} ${x.id} robust ${x.robust} (${JSON.stringify(x.scores)})`);
}

// --------------------------------------------------------------- findings
export async function stageFindings(run: Run, runId: string): Promise<void> {
  const rs = rows();
  const sel = load<{ rule: string; selected: any[] }>("selection.json");
  const out = join(FINDINGS, runId);
  mkdirSync(out, { recursive: true });
  // Full records come from the cache (every solve is there); re-request without solving.
  const get = async (d: Design, dome: number, fine = false) => {
    const k = run.ev.key(run.req(d, dome, fine));
    return run.ev.cache.get(k);
  };
  const points: any[] = [];
  for (const r of Object.values(rs)) {
    const rec = await get(r.design, SPEC.domes.low);
    if (!rec) continue;
    const cov = coverage(rec.analysis);
    points.push({
      id: r.id, family: r.family, origin: r.origin, score: r.robust ?? rec.analysis.score, score_low: r.scores[dkey(SPEC.domes.low)], score_high: r.scores[dkey(SPEC.domes.high)] ?? null,
      cov: cov.error_oct, bw: rec.analysis.median_beamwidth, geo: [cov.h.geo_mean_deg, cov.v.geo_mean_deg], freqs: rec.analysis.freqs,
      beamwidth_h: rec.analysis.beamwidth_h, beamwidth_v: rec.analysis.beamwidth_v, subscores: rec.analysis.subscores, design: withDome(r.design, SPEC.domes.low),
    });
  }
  const cands = [];
  for (const x of sel.selected) {
    const r = rs[x.id]!;
    const lo = (await get(r.design, SPEC.domes.low))!;
    const xc: Record<string, unknown> = {};
    for (const [key, dome, fine, label] of [
      ["dome_high_full", SPEC.domes.high, false, `dome Ø ${SPEC.domes.high} mm`],
      ["dome_reference_full", SPEC.domes.reference, false, `dome Ø ${SPEC.domes.reference} mm (as shipped presets)`],
      ["fine_low_full", SPEC.domes.low, true, `finer mesh ×${BUDGET.fineScale}, dome Ø ${SPEC.domes.low}`],
      ["fine_high_full", SPEC.domes.high, true, `finer mesh ×${BUDGET.fineScale}, dome Ø ${SPEC.domes.high}`],
    ] as const) {
      const rec = await get(r.design, dome, fine);
      if (rec) xc[key] = { ...curves(rec), label, backend: rec.provenance.backend, mesh_scale: rec.mesh_scale, axis_offset_y: r.design.mount.axis_offset_y };
    }
    const cov = coverage(lo.analysis);
    const chk = SPEC.reasons(r.design);
    cands.push({
      rank: x.rank, id: x.id, family: x.family, pareto: true, utility: x.confirmed, score: x.robust, coverage_error_oct: cov.error_oct, unmet: cov.unmet,
      why: `#${x.rank_in_family} in ${SPEC.families[x.family]!.name} by the robust score (dome ${SPEC.domes.low}: ${r.scores[dkey(SPEC.domes.low)]}, ${SPEC.domes.high}: ${r.scores[dkey(SPEC.domes.high)]}, ${SPEC.domes.reference}: ${r.scores[dkey(SPEC.domes.reference)] ?? "–"}; finer mesh ${r.scores[dkey(SPEC.domes.low, true)] ?? "–"} / ${r.scores[dkey(SPEC.domes.high, true)] ?? "–"}${x.refined ? "" : ", not re-solved on the finer mesh"})`,
      design: withDome(r.design, SPEC.domes.low),
      quick: { score: lo.analysis.score, coverage_error_oct: cov.error_oct },
      full: { ...curves(lo, true) },
      mesh: { triangles: lo.mesh.summary.triangles, symmetry: lo.mesh.summary.symmetry, resolution_warning: lo.analysis.mesh_resolution?.warning ?? null },
      checks: { kind: "printed", valid: chk.length === 0, findings: chk, size_mm: [r.design.rim.width + 2 * r.design.faceplate.margin, r.design.rim.height + 2 * r.design.faceplate.margin, r.design.depth] },
      refinement: null,
      crosscheck: xc,
      frontpair: null,
    });
  }
  const sdata = load<{ families: Record<string, any> }>("samples.json");
  const local = load<{ runs: any[] }>("local.json", { runs: [] });
  const build = {
    title: "SB26ADC 1 in dome · 004 baffle, tweeter 80 mm above centre",
    assumptions: SEARCH.assumptions,
    depth_cap: 65,
    rule: sel.rule,
    candidates: cands,
    finalists: cands.map((c) => ({ id: c.id, family: c.family, why: c.why, pareto: true, utility: c.utility, quick: c.quick, full: c.full })),
    points: "sb26-points.json",
    n_points: points.length,
    localsearch: Object.fromEntries(Object.keys(SPEC.families).map((fam) => [fam, local.runs.filter((r) => r.fam === fam).map((r) => ({ start: r.run, kind: "robust", best: r.best.id, start_objective: null, best_objective: r.best.value, solves: r.solves, rejected: 0 }))])),
    sampling: Object.fromEntries(Object.entries(sdata.families).map(([fam, f]) => [fam, { drawn: f.n_drawn, valid: f.n_valid, rejections: f.rejections_by_reason }])),
    mesh_repairs: 0,
  };
  writeFileSync(join(out, "sb26-points.json"), JSON.stringify(points, round3));
  const runJson = {
    id: runId, title: SPEC.title, generated: new Date().toISOString().slice(0, 10), targets: SPEC.target, bounds: null,
    families: Object.fromEntries(Object.entries(SPEC.families).map(([k, f]) => [k, { name: f.name, blurb: f.blurb }])),
    builds: { sb26: build }, notes: [], spec: SPEC.id, search: searchMeta(), provenance: provenance(run),
  };
  writeFileSync(join(out, "run.json"), JSON.stringify(runJson, round3));
  const idxPath = join(FINDINGS, "index.json");
  const idx = existsSync(idxPath) ? JSON.parse(readFileSync(idxPath, "utf8")) : { runs: [] };
  const m = runJson.search;
  idx.runs = idx.runs.filter((e: any) => e.id !== runId).concat([{
    id: runId, title: runJson.title, generated: runJson.generated, builds: ["sb26"], waveopt_commit: runJson.provenance.waveopt_commit,
    backend: run.backend === "local" ? "rust" : `rust-${run.backend}`, spec: SPEC.id, question: m.question, dates: m.dates, tags: m.tags, n_designs: points.length,
    builds_detail: { sb26: { title: build.title, n_points: points.length, best: cands[0]?.id } }, notes: [], constraints: m.constraints,
    limitations: m.limitations, targets: m.targets, budget: m.budget,
  }]);
  idx.runs.sort((a: any, b: any) => ((a.dates ?? [a.generated]).at(-1) + a.generated < (b.dates ?? [b.generated]).at(-1) + b.generated ? -1 : 1));
  writeFileSync(idxPath, JSON.stringify(idx, null, 1));
  log(`[findings] wrote ${out} (${points.length} points, ${cands.length} candidates). Thumbnails: python/.venv/bin/python scripts/search/library.py --run ${runId}`);
}

function searchMeta() {
  return {
    ...SEARCH,
    spec: SPEC.id,
    dates: SEARCH.dates ?? [new Date().toISOString().slice(0, 10)],
    targets: SPEC.target,
    builds: { sb26: { title: "SB26ADC 1 in dome · 004 baffle", families: Object.keys(SPEC.families), common_knobs: SPEC.commonKnobs, family_knobs: Object.fromEntries(Object.entries(SPEC.families).map(([k, f]) => [k, f.knobs])) } },
    budget: {
      samples_per_family: BUDGET.nValid, rescore_per_family: BUDGET.rescore, local_starts_per_family: BUDGET.localStarts, local_rounds: BUDGET.localRounds,
      refine_per_family: BUDGET.refine, fine_mesh_scale: BUDGET.fineScale, finalists_per_family: BUDGET.finalists, screen_tier: "full", rescore_tier: "full",
      objective: `min(score at dome Ø ${SPEC.domes.low}, ${SPEC.domes.high})`, optimiser: process.env.WGS_OPTIMISER ?? "pattern",
    },
  };
}

function round3(_k: string, v: unknown) {
  return typeof v === "number" && !Number.isInteger(v) ? (Number.isFinite(v) ? Math.round(v * 1000) / 1000 : null) : v;
}

function ensureSamples(): void {
  const have = load<{ n_valid_target?: number; families?: Record<string, unknown> }>("samples.json", {});
  const fams = Object.keys(have.families ?? {});
  if (have.n_valid_target !== BUDGET.nValid || FAMS().some((f) => !fams.includes(f))) stageSample();
}

/** Worst-case solves and cost of the given stages from the current state: exact cache misses where the designs are
 *  already known (screen; rescore once the screen is solved), upper bounds where they depend on results not yet in
 *  (local search at its hard per-run cap, refine). */
export function preflight(run: Run, stages: string[]): { usd: number; solves: number } {
  ensureSamples();
  const rs = rows();
  const fams = FAMS();
  let usd = 0;
  let solves = 0;
  let fineSolves = 0;
  const add = (stage: string, n: number, rate: number, how: string) => {
    if (!stages.includes(stage)) return;
    usd += n * rate;
    solves += n;
    if (stage === "refine") fineSolves += n; // the only stage added at the fine rate
    const cost = run.cloud ? `$${(n * rate).toFixed(2)}` : `~${Math.round(n / LOCAL_PER_MIN)} min local`;
    log(`[preflight] ${stage.padEnd(7)} ${String(n).padStart(5)} solves ${cost.padStart(8)}  ${how}`);
  };
  const screenReqs = samples().map((s) => run.req(s.design, SPEC.domes.low));
  const screenMiss = run.ev.misses(screenReqs).length;
  add("screen", screenMiss, run.usdPerSolve.full, `exact: ${screenReqs.length} samples, ${screenReqs.length - screenMiss} cached`);
  if (screenMiss === 0) {
    const picks = fams.flatMap((fam) => top(Object.values(rs).filter((r) => r.family === fam), BUDGET.rescore, (r) => r.scores[dkey(SPEC.domes.low)]));
    const m = run.ev.misses(picks.map((r) => run.req(r.design, SPEC.domes.high))).length;
    add("rescore", m, run.usdPerSolve.full, `exact: top ${BUDGET.rescore} per family at dome ${SPEC.domes.high}, ${picks.length - m} cached`);
  } else {
    add("rescore", fams.length * BUDGET.rescore, run.usdPerSolve.full, `at most: top ${BUDGET.rescore} per family at dome ${SPEC.domes.high}`);
  }
  const lf = Math.min(BUDGET.localFamilies, fams.length);
  const perRun = Math.max(...fams.map((f) => Math.min(BUDGET.localBudget, localRoundSolves(f) * BUDGET.localRounds)));
  add("local", lf * BUDGET.localStarts * perRun, run.usdPerSolve.full, `at most: ${lf} families × ${BUDGET.localStarts} starts × ${perRun} solves (cap ${BUDGET.localBudget < 1e9 ? BUDGET.localBudget : "none"}, ≤${BUDGET.localRounds} rounds of ≤${Math.max(...fams.map(localRoundSolves))})`);
  const nRef = fams.length * BUDGET.refine;
  if (stages.includes("refine") && !stages.includes("local") && !stages.includes("rescore")) {
    // The designs to refine are known: count the exact misses.
    const reqs = refinePicks(rs).flatMap((r) => refineReqs(run, r));
    const m = run.ev.misses(reqs);
    const fine = m.filter((r) => (r.scale ?? 1) < 1).length;
    add("refine", fine, run.usdPerSolve.fine, `exact: top ${BUDGET.refine} per family at mesh ×${BUDGET.fineScale}, both domes`);
    usd += (m.length - fine) * run.usdPerSolve.full;
    solves += m.length - fine;
    log(`[preflight] refine  ${String(m.length - fine).padStart(5)} solves ${(run.cloud ? `$${((m.length - fine) * run.usdPerSolve.full).toFixed(2)}` : "").padStart(8)}  exact: the same designs at dome ${SPEC.domes.reference}; ${reqs.length - m.length} of ${reqs.length} cached`);
  } else if (stages.includes("refine")) {
    add("refine", nRef * 2, run.usdPerSolve.fine, `at most: top ${BUDGET.refine} per family at mesh ×${BUDGET.fineScale}, both domes`);
    usd += nRef * run.usdPerSolve.full;
    solves += nRef;
    log(`[preflight] refine  ${String(nRef).padStart(5)} solves ${(run.cloud ? `$${(nRef * run.usdPerSolve.full).toFixed(2)}` : "").padStart(8)}  at most: the same designs at dome ${SPEC.domes.reference} (reference)`);
  }
  const cap = CAP();
  log(`[preflight] total   ${String(solves).padStart(5)} solves ${(run.cloud ? `$${usd.toFixed(2)}` : `~${Math.round(solves / LOCAL_PER_MIN)} min`).padStart(8)}  worst case${run.cloud ? `; cap WGS_MODAL_BUDGET_USD $${cap}` : ""}`);
  if (run.cloud && solves) {
    // The same job on either Modal backend: the solves at the search mesh, then those at the fine mesh.
    const at = (b: CloudKind, fine: boolean, n: number) => estimate(samples().map((x) => run.req(x.design, SPEC.domes.low, fine)), b, n);
    const es = (["modal", "modal-gpu"] as const).map((b) => {
      const [a, f] = [at(b, false, solves - fineSolves), at(b, true, fineSolves)];
      const total = b === run.backend ? usd : a.usd + f.usd; // the stage-by-stage total above, for the backend it priced
      return { ...a, solves, usd: total, usd_per_solve: total / solves, minutes: a.minutes + f.minutes, sandboxes: Math.max(a.sandboxes, f.sandboxes), notes: [...new Set([...a.notes, ...f.notes])] };
    });
    for (const line of describe(es, run.backend)) log(`[preflight] ${line}`);
  }
  return { usd, solves };
}

// -------------------------------------------------------------------- cli
async function main() {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: {
      backend: { type: "string", default: process.env.WGS_BACKEND ?? "local" },
      "dry-run": { type: "boolean", default: false },
      yes: { type: "boolean", default: false },
      out: { type: "string" },
      "run-id": { type: "string", default: SPEC.id },
      watch: { type: "string" },
      json: { type: "boolean", default: false },
    },
  });
  if (values.out) OUT = resolve(values.out);
  const stage = positionals[0] ?? "all";
  if (stage === "status") {
    // Read-only: no build, no dirty-tree check. Every run under runs/wgsearch unless --out names one.
    const dirs = values.out ? [OUT] : runDirs();
    if (!dirs.length) throw new Error("no runs under runs/wgsearch");
    return statusCli(dirs, values.watch ? Number(values.watch) : null, values.json!);
  }
  const order = ["sample", "screen", "rescore", "local", "refine", "select", "findings"];
  const stages = stage === "all" ? order : [stage];
  if (!stages.every((s) => order.includes(s))) throw new Error(`stage must be one of ${order.join(", ")}, all`);
  if (!BACKENDS.includes(values.backend as BackendKind)) throw new Error(`--backend must be one of ${BACKENDS.join(", ")}`);
  sourceInfo(); // refuse a dirty solver tree before anything runs
  const run = new Run(values.backend as BackendKind, values.yes!, values["dry-run"]!);
  log(`wgs4 → ${OUT} · backend ${run.backend}${run.dryRun ? " · dry run" : ""} · source ${run.ev.source.sourceId}`);
  // Validate the whole job's worst-case cost before any solve.
  const pf = preflight(run, stages);
  if (run.dryRun) return;
  if (run.cloud && pf.usd > CAP() && !values.yes) {
    throw new Error(
      `worst case $${pf.usd.toFixed(2)} is above WGS_MODAL_BUDGET_USD $${CAP()}: narrow the job (WGS_LOCAL_FAMILIES, WGS_LOCAL_STARTS, ` +
        "WGS_LOCAL_BUDGET, WGS_RESCORE, WGS_REFINE, WGS_N_VALID) or run one stage at a time; nothing was solved",
    );
  }
  const t0 = performance.now();
  HB = {
    pid: process.pid, host: hostname(), backend: run.backend, stages, stage: null, stage_started: null,
    started_at: new Date().toISOString(), updated_at: new Date().toISOString(), budget: BUDGET, source: run.ev.source.sourceId,
    cache: run.ev.cache.dir, cap_usd: CAP(), spent_usd: 0,
  };
  beat({});
  log(`progress: bun src/wgs.ts status --out ${OUT} --watch 60`);
  let failure: unknown = null;
  try {
    for (const s of stages) {
      beat({ stage: s, stage_started: new Date().toISOString(), progress: undefined, local: undefined });
      if (s === "sample") ensureSamples();
      else if (s === "screen") await stageScreen(run);
      else if (s === "rescore") await stageRescore(run);
      else if (s === "local") await stageLocal(run);
      else if (s === "refine") await stageRefine(run);
      else if (s === "select") run.dryRun || stageSelect();
      else if (s === "findings") run.dryRun || (await stageFindings(run, values["run-id"]!));
    }
  } catch (e) {
    failure = e;
    throw e;
  } finally {
    const reps = run.ev.reports();
    if (reps.length) log(`spend: ${JSON.stringify(reps)}`);
    dump("provenance.json", { ...provenance(run), wall_s: Math.round((performance.now() - t0) / 1000), budget: BUDGET });
    beat({
      stage: null,
      spent_usd: run.measured(),
      finished: { at: new Date().toISOString(), ok: !failure, ...(failure ? { error: failure instanceof Error ? failure.message : String(failure) } : {}) },
    });
    await run.ev.close();
  }
}

// ---------------------------------------------------------------- heartbeat
/** This process's <run>/status.json (read by `wgs.ts status`). */
let HB: Heartbeat | null = null;
let lastBeat = 0;

/** Update the heartbeat. Progress updates (`throttle`) are written at most every 5 s. */
function beat(patch: Partial<Heartbeat>, throttle = false): void {
  if (!HB) return;
  Object.assign(HB, patch);
  if (throttle && performance.now() - lastBeat < 5000) return;
  lastBeat = performance.now();
  writeHeartbeat(OUT, HB);
}

if (import.meta.main) {
  try {
    await main();
  } catch (e) {
    console.error(`wgs: ${e instanceof Error ? e.message : String(e)}`);
    process.exit(2);
  }
}
