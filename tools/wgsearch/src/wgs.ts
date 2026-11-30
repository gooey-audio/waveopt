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
//   bun src/wgs.ts all [--backend local|modal] [--dry-run] [--yes] [--out runs/wgsearch/wgs4]
//
// Cloud guard: before every Modal batch the estimated cost (P2 calibration) is checked against
// WGS_MODAL_BUDGET_USD (default $10) for the whole run; above it the run stops unless --yes.

import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { cpus, hostname } from "node:os";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";

import { Evaluator, isRecord } from "./evaluate.ts";
import { optimise, type Problem, type Start } from "./optimize.ts";
import { knobsFor, latinHypercube, rng, valuesOf, type Spec } from "./spec.ts";
import { REPO, sourceInfo } from "./source.ts";
import { SEARCH, SPEC, withDome } from "./specs/wgs4.ts";
import type { Analysis, Design, EvalRecord, EvalRequest, Progress, Tier } from "./types.ts";

// ------------------------------------------------------------------ config
const env = (k: string, d: number) => Number(process.env[k] ?? d);
export const BUDGET = {
  nValid: env("WGS_N_VALID", 400),
  rescore: env("WGS_RESCORE", 20),
  localStarts: env("WGS_LOCAL_STARTS", 3),
  localRounds: env("WGS_LOCAL_ROUNDS", 60),
  refine: env("WGS_REFINE", 3),
  finalists: 2,
  fineScale: 0.75,
  tier: (process.env.WGS_TIER ?? "full") as Tier, // quick only for smoke tests
  seed: 20261130,
};

/** P2 calibration (docs/benchmarks.md, "Modal sandboxes"): dollars per wgs4 Full solve at the default sandbox size. */
const USD_PER_SOLVE = { full: env("WGS_USD_PER_SOLVE", 0.009), fine: env("WGS_USD_PER_FINE_SOLVE", 0.03) };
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
  spent = 0;
  constructor(readonly backend: "local" | "modal", readonly yes: boolean, readonly dryRun: boolean) {
    this.ev = new Evaluator({ backend });
  }

  req(d: Design, dome: number, fine = false): EvalRequest {
    return { design: withDome(d, dome), tier: BUDGET.tier, scale: fine ? BUDGET.fineScale : 1 };
  }

  /** Cost / time guard and progress for one batch. Returns the results in order, or null on a dry run. */
  async solve(stage: string, reqs: EvalRequest[]): Promise<(EvalRecord | Error)[] | null> {
    const misses = this.ev.misses(reqs);
    const fine = misses.filter((r) => (r.scale ?? 1) < 1).length;
    const usd = (misses.length - fine) * USD_PER_SOLVE.full + fine * USD_PER_SOLVE.fine;
    const cap = env("WGS_MODAL_BUDGET_USD", 10);
    const eta = this.backend === "local" ? `${Math.round(misses.length / LOCAL_PER_MIN)} min local` : `$${usd.toFixed(2)} on Modal`;
    log(`[${stage}] ${reqs.length} solves, ${reqs.length - misses.length} cached, ${misses.length} to run (est. ${eta})`);
    if (this.dryRun) return null;
    if (this.backend === "modal" && this.spent + usd > cap && !this.yes) {
      throw new Error(`[${stage}] estimated Modal spend $${(this.spent + usd).toFixed(2)} exceeds WGS_MODAL_BUDGET_USD $${cap}; rerun with --yes or raise the cap`);
    }
    let last = 0;
    const res = await this.ev.evaluate(reqs, {
      onProgress: (pr: Progress) => {
        if (pr.done === pr.total || performance.now() - last > 30_000) {
          last = performance.now();
          log(`[${stage}] ${pr.done}/${pr.total} (${pr.cached} cached, ${pr.failed} failed) ${pr.elapsed_s}s${pr.eta_s !== null ? `, eta ${pr.eta_s}s` : ""}`);
        }
      },
    });
    this.spent += usd;
    return res;
  }
}

function provenance(run: Run) {
  const s = run.ev.source;
  return {
    waveopt_commit: s.commit, source: s.sourceId, dirty: s.dirty.length > 0, backend: run.backend,
    backend_detail: run.backend === "modal" ? "horn-bem (native Rust collocation Burton-Miller), f32, in Modal sandboxes" : `horn-bem (native Rust collocation Burton-Miller), f32, ${hostname()} ${process.arch} ${cpus().length} cpu`,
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
  const doms = [SPEC.domes.high, SPEC.domes.reference];
  const res = await run.solve("rescore", picks.flatMap((r) => doms.map((d) => run.req(r.design, d))));
  if (!res) return;
  picks.forEach((r, i) => doms.forEach((d, k) => record(rs, r, dkey(d), res[2 * i + k]!)));
  dump("rows.json", rs);
  for (const fam of FAMS()) {
    const b = top(Object.values(rs).filter((r) => r.family === fam), 1, (r) => r.robust)[0];
    if (b) log(`[rescore] ${fam}: best robust ${b.id} ${b.robust} (25.4 ${b.scores["25.4"]}, 28.1 ${b.scores["28.1"]}, 33 ${b.scores["33"]})`);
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
  const starts: Start[] = FAMS().flatMap((fam) =>
    top(Object.values(rs).filter((r) => r.family === fam && r.origin === "sample"), BUDGET.localStarts, (r) => r.robust).map((r, k) => ({ run: `${fam}-L${k}`, fam, u: r.unit, value: r.robust! })),
  );
  const nk = Math.max(...FAMS().map((f) => knobsFor(SPEC, f).length));
  log(`[local] ${starts.length} pattern-search runs; up to ${starts.length * 2 * nk * 2} solves per round, ${BUDGET.localRounds} rounds at most`);
  if (run.dryRun) {
    const perRound = starts.length * 2 * nk * 2;
    log(`[local] estimate: ~20 rounds typical → ~${perRound * 20} solves (${run.backend === "modal" ? `$${(perRound * 20 * USD_PER_SOLVE.full).toFixed(2)}` : `${Math.round((perRound * 20) / LOCAL_PER_MIN)} min`}); at most ${perRound * BUDGET.localRounds}`);
    return;
  }
  const cap = env("WGS_MODAL_BUDGET_USD", 10);
  const res = await optimise(run.ev, problem, starts, {
    method: (process.env.WGS_OPTIMISER as "pattern" | "cmaes") ?? "pattern",
    maxRounds: BUDGET.localRounds,
    onRound(round, runs, batch) {
      const solved = batch.reduce((a, q) => a + (q.results?.length ?? 0), 0);
      run.spent += solved * USD_PER_SOLVE.full; // upper bound: cached points are counted too
      log(`[local] round ${round}: ${batch.length} proposals, ${solved} solves; ${runs.map((r) => `${r.run} ${r.best.value?.toFixed(1)}${r.done ? "✓" : ` s${r.step.toFixed(3)}`}`).join(" ")}`);
      if (run.backend === "modal" && run.spent > cap && !run.yes) throw new Error(`[local] Modal spend estimate $${run.spent.toFixed(2)} passed the $${cap} cap; rerun with --yes to continue from the cache`);
    },
  });
  for (const pt of res.points) {
    if (pt.round === 0 || pt.rejected.length || !pt.results) continue;
    const row = { id: pt.id, family: pt.fam, origin: "local", unit: pt.u, design: pt.design };
    pt.results.forEach((x, k) => record(rs, row, dkey(k === 0 ? SPEC.domes.low : SPEC.domes.high), x.score === null ? new Error(x.error ?? "failed") : ({ analysis: { score: x.score } } as EvalRecord)));
  }
  dump("rows.json", rs);
  dump("local.json", { method: res.runs[0]?.method, runs: res.runs, points: res.points.map(({ design: _d, ...q }) => q) });
  // Reference dome for every run's best.
  const bests = res.runs.map((r) => rs[r.best.id]).filter((r): r is Row => !!r);
  const ref = await run.solve("local-ref", bests.map((r) => run.req(r.design, SPEC.domes.reference)));
  if (ref) bests.forEach((r, i) => record(rs, r, dkey(SPEC.domes.reference), ref[i]!));
  dump("rows.json", rs);
  for (const r of res.runs) log(`[local] ${r.run}: ${r.best.id} robust ${r.best.value} after ${r.round} rounds, ${r.solves} solves (${r.why})`);
}

export async function stageRefine(run: Run): Promise<void> {
  const rs = rows();
  const picks = FAMS().flatMap((fam) => top(Object.values(rs).filter((r) => r.family === fam), BUDGET.refine, (r) => r.robust));
  const doms = [SPEC.domes.low, SPEC.domes.high];
  const res = await run.solve("refine", picks.flatMap((r) => doms.map((d) => run.req(r.design, d, true))));
  if (!res) return;
  picks.forEach((r, i) => doms.forEach((d, k) => record(rs, r, dkey(d, true), res[2 * i + k]!)));
  dump("rows.json", rs);
  for (const r of picks) log(`[refine] ${r.id}: robust ${r.robust}; fine ${r.scores[dkey(SPEC.domes.low, true)]} / ${r.scores[dkey(SPEC.domes.high, true)]}`);
}

export function stageSelect(): void {
  const rs = rows();
  const sel: any[] = [];
  for (const fam of FAMS()) {
    // Robust score at the search mesh; a fine-mesh drop of more than 2 points ranks a design after the others.
    const cands = Object.values(rs).filter((r) => r.family === fam && r.robust != null);
    const fineDrop = (r: Row) => {
      const f = [dkey(SPEC.domes.low, true), dkey(SPEC.domes.high, true)].map((k) => r.scores[k]);
      return f.every((x) => x != null) ? r.robust! - Math.min(...(f as number[])) : 0;
    };
    const ranked = cands.sort((a, b) => Number(fineDrop(a) > 2) - Number(fineDrop(b) > 2) || b.robust! - a.robust!);
    ranked.slice(0, BUDGET.finalists).forEach((r, k) => sel.push({ id: r.id, family: fam, rank_in_family: k + 1, robust: r.robust, scores: r.scores, fine_drop: Math.round(fineDrop(r) * 10) / 10 }));
  }
  sel.sort((a, b) => b.robust - a.robust).forEach((x, i) => (x.rank = i + 1));
  dump("selection.json", {
    rule: `${BUDGET.finalists} per family by the robust score min(Full score at dome Ø ${SPEC.domes.low}, at ${SPEC.domes.high}); designs whose finer-mesh (×${BUDGET.fineScale}) robust score drops by more than 2 points rank last. Ranked by robust score.`,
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
      rank: x.rank, id: x.id, family: x.family, pareto: true, utility: x.robust, score: x.robust, coverage_error_oct: cov.error_oct, unmet: cov.unmet,
      why: `#${x.rank_in_family} in ${SPEC.families[x.family]!.name} by the robust score (dome ${SPEC.domes.low}: ${r.scores[dkey(SPEC.domes.low)]}, ${SPEC.domes.high}: ${r.scores[dkey(SPEC.domes.high)]}, ${SPEC.domes.reference}: ${r.scores[dkey(SPEC.domes.reference)] ?? "–"})`,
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
    backend: run.backend === "modal" ? "rust-modal" : "rust", spec: SPEC.id, question: m.question, dates: m.dates, tags: m.tags, n_designs: points.length,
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

/** The whole run's solve count and cost from the budget, before any results exist (cache hits not counted). */
function logPlan(backend: string): void {
  const fams = FAMS();
  const nk = Math.max(...fams.map((f) => knobsFor(SPEC, f).length));
  const typical = Math.min(20, BUDGET.localRounds);
  const perRound = fams.length * BUDGET.localStarts * 2 * nk * 2;
  const plan: [string, number, number, number][] = [
    ["screen", fams.length * BUDGET.nValid, fams.length * BUDGET.nValid, USD_PER_SOLVE.full],
    ["rescore", fams.length * BUDGET.rescore * 2, fams.length * BUDGET.rescore * 2, USD_PER_SOLVE.full],
    ["local", perRound * typical, perRound * BUDGET.localRounds, USD_PER_SOLVE.full],
    [`refine (mesh ×${BUDGET.fineScale})`, fams.length * BUDGET.refine * 2, fams.length * BUDGET.refine * 2, USD_PER_SOLVE.fine],
  ];
  let usd = 0;
  let usdMax = 0;
  for (const [st, n, hi, rate] of plan) {
    usd += n * rate;
    usdMax += hi * rate;
    const what = backend === "modal" ? `~$${(n * rate).toFixed(2)}` : `~${Math.round(n / LOCAL_PER_MIN)} min local`;
    log(`[plan] ${st}: ~${n} solves${hi !== n ? ` (at most ${hi}; ~${typical} of ${BUDGET.localRounds} rounds typical)` : ""}, ${what}`);
  }
  if (backend === "modal") log(`[plan] total ~$${usd.toFixed(2)} (at most $${usdMax.toFixed(2)}); cap WGS_MODAL_BUDGET_USD $${env("WGS_MODAL_BUDGET_USD", 10)}`);
}

// -------------------------------------------------------------------- cli
async function main() {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: { backend: { type: "string", default: process.env.WGS_BACKEND ?? "local" }, "dry-run": { type: "boolean", default: false }, yes: { type: "boolean", default: false }, out: { type: "string" }, "run-id": { type: "string", default: SPEC.id } },
  });
  if (values.out) OUT = resolve(values.out);
  const stage = positionals[0] ?? "all";
  const order = ["sample", "screen", "rescore", "local", "refine", "select", "findings"];
  const stages = stage === "all" ? order : [stage];
  if (!stages.every((s) => order.includes(s))) throw new Error(`stage must be one of ${order.join(", ")}, all`);
  sourceInfo(); // refuse a dirty solver tree before anything runs
  const run = new Run(values.backend as "local" | "modal", values.yes!, values["dry-run"]!);
  log(`wgs4 → ${OUT} · backend ${run.backend}${run.dryRun ? " · dry run" : ""} · source ${run.ev.source.sourceId}`);
  if (run.dryRun && stage === "all") {
    logPlan(run.backend);
    return;
  }
  const t0 = performance.now();
  try {
    for (const s of stages) {
      if (s === "sample") {
        const have = load<{ n_valid_target?: number; families?: Record<string, unknown> }>("samples.json", {});
        const fams = Object.keys(have.families ?? {});
        if (have.n_valid_target !== BUDGET.nValid || FAMS().some((f) => !fams.includes(f))) stageSample();
      } else if (s === "screen") await stageScreen(run);
      else if (s === "rescore") await stageRescore(run);
      else if (s === "local") await stageLocal(run);
      else if (s === "refine") await stageRefine(run);
      else if (s === "select") run.dryRun || stageSelect();
      else if (s === "findings") run.dryRun || (await stageFindings(run, values["run-id"]!));
    }
  } finally {
    const reps = run.ev.reports();
    if (reps.length) log(`spend: ${JSON.stringify(reps)}`);
    dump("provenance.json", { ...provenance(run), wall_s: Math.round((performance.now() - t0) / 1000), budget: BUDGET });
    await run.ev.close();
  }
}

if (import.meta.main) await main();
