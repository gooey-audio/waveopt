// Batch optimisers (P3): every round proposes a batch of designs per run,
// and all runs' proposals go to the evaluator in one call, so fan-out has
// work to do. Both work in each family's unit cube and maximise an
// objective of a design's results (e.g. the worse of two dome sizes).
//
// - Parallel pattern search (default): every ±step coordinate move from the
//   incumbent at once, then a short line search along the sum of all the
//   improving moves; move to the best point. Steps are per coordinate: wider
//   where a move improved, halved where none did. Deterministic.
// - CMA-ES: population λ around a mean in the unit cube (clamped), σ₀ 0.15.
//   Better for coupled knobs.

import { isRecord, type Evaluator } from "./evaluate.ts";
import { rng } from "./spec.ts";
import type { Design, EvalRecord, EvalRequest, EvalResult } from "./types.ts";

/** What the optimiser needs to know about the search problem. */
export interface Problem {
  /** Unit-cube point → design and its rejection reasons (empty = valid). */
  design(fam: string, u: number[], id: string): { design: Design; reasons: string[] };
  /** The solves one design needs (e.g. one per dome size). */
  requests(d: Design): EvalRequest[];
  /** Objective from those solves (higher is better); null when any failed. */
  objective(results: EvalRecord[]): number | null;
}

export interface Start {
  run: string;
  fam: string;
  u: number[];
  /** Objective at `u` if already known (else it is solved in round 0). */
  value?: number | null;
}

export interface Point {
  run: string;
  round: number;
  id: string;
  fam: string;
  u: number[];
  design: Design;
  rejected: string[];
  /** One result summary per request (score per dome, …); absent when rejected. */
  results?: { key: string; score: number | null; error?: string }[];
  value: number | null;
  move?: string;
}

export interface RunState {
  run: string;
  fam: string;
  method: "pattern" | "cmaes";
  u: number[];
  value: number | null;
  best: { id: string; u: number[]; value: number | null };
  step: number;
  round: number;
  solves: number;
  done: boolean;
  why?: string;
}

export interface OptimiseOptions {
  method?: "pattern" | "cmaes";
  /** Pattern search: initial and final step (unit cube). */
  step0?: number;
  minStep?: number;
  /** Rounds per run. */
  maxRounds?: number;
  /** Solves per run (each request counts). */
  budget?: number;
  /** Pattern search: line search along the round's combined improving direction (default on). */
  lineSearch?: boolean;
  /** Improvement needed to move. */
  tol?: number;
  /** CMA-ES population and initial σ. */
  lambda?: number;
  sigma0?: number;
  seed?: number;
  onRound?: (round: number, runs: RunState[], points: Point[]) => void;
}

const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
const r6 = (x: number) => Math.round(x * 1e6) / 1e6;

/** Solve a set of proposals in one evaluator call and score them. */
async function solvePoints(ev: Evaluator, problem: Problem, points: Point[]): Promise<void> {
  const reqs: EvalRequest[] = [];
  const slots: [Point, number, number][] = [];
  for (const p of points) {
    if (p.rejected.length) continue;
    const rs = problem.requests(p.design);
    slots.push([p, reqs.length, rs.length]);
    reqs.push(...rs);
  }
  const res: EvalResult[] = reqs.length ? await ev.evaluate(reqs) : [];
  for (const [p, i0, n] of slots) {
    const rs = res.slice(i0, i0 + n);
    p.results = rs.map((r, k) =>
      isRecord(r) ? { key: r.key, score: r.analysis.score } : { key: ev.key(reqs[i0 + k]!), score: null, error: (r as Error).message },
    );
    p.value = rs.every(isRecord) ? problem.objective(rs as EvalRecord[]) : null;
  }
}

const better = (a: number | null, b: number | null, tol = 0) => a !== null && (b === null || a > b + tol);

// ------------------------------------------------------------ pattern search
export async function optimise(ev: Evaluator, problem: Problem, starts: Start[], o: OptimiseOptions = {}): Promise<{ runs: RunState[]; points: Point[] }> {
  return (o.method ?? "pattern") === "cmaes" ? cmaes(ev, problem, starts, o) : patternSearch(ev, problem, starts, o);
}

export async function patternSearch(ev: Evaluator, problem: Problem, starts: Start[], o: OptimiseOptions = {}): Promise<{ runs: RunState[]; points: Point[] }> {
  const step0 = o.step0 ?? 0.12;
  const minStep = o.minStep ?? 0.01;
  const maxRounds = o.maxRounds ?? 60;
  const budget = o.budget ?? Infinity;
  const tol = o.tol ?? 1e-3;
  const points: Point[] = [];
  const runs: RunState[] = starts.map((s) => ({
    run: s.run,
    fam: s.fam,
    method: "pattern",
    u: [...s.u],
    value: s.value ?? null,
    best: { id: `${s.run}-start`, u: [...s.u], value: s.value ?? null },
    step: step0,
    round: 0,
    solves: 0,
    done: false,
  }));
  // Round 0: starting points without a known value.
  const init = runs.filter((_, i) => starts[i]!.value === undefined).map((r) => mk(problem, r, 0, r.u, "start"));
  await solvePoints(ev, problem, init);
  for (const p of init) {
    const r = runs.find((x) => x.run === p.run)!;
    r.value = p.value;
    r.best = { id: p.id, u: p.u, value: p.value };
    r.solves += p.results?.length ?? 0;
    points.push(p);
  }
  // Per-coordinate steps: a coordinate that improved widens (×1.5, up to 0.25), one that did not halves.
  const steps = new Map(runs.map((r) => [r.run, r.u.map(() => step0)]));
  const lineSearch = o.lineSearch ?? true;
  // Solves per design (e.g. one per dome size), for the hard per-run budget.
  const perDesign = new Map(runs.map((r) => [r.run, problem.requests(problem.design(r.fam, r.u, `${r.run}-probe`).design).length]));
  for (let round = 1; round <= maxRounds; round++) {
    // A round that could pass a run's budget is not started: the budget is a hard cap.
    for (const r of runs) {
      const most = (2 * r.u.length + (lineSearch ? 3 : 0)) * perDesign.get(r.run)!;
      if (!r.done && r.solves + most > budget) [r.done, r.why] = [true, "budget"];
    }
    const active = runs.filter((r) => !r.done);
    if (!active.length) break;
    // 1. Every ±step axis move of every run, one call.
    const batch: Point[] = [];
    const axis = new Map<string, { j: number; sign: number; p: Point }[]>();
    for (const r of active) {
      const st = steps.get(r.run)!;
      const moves: { j: number; sign: number; p: Point }[] = [];
      for (let j = 0; j < r.u.length; j++) {
        for (const sign of [1, -1]) {
          const u = [...r.u];
          u[j] = r6(clamp01(u[j]! + sign * st[j]!));
          if (u[j] === r.u[j]) continue;
          const p = mk(problem, r, round, u, `${j}${sign > 0 ? "+" : "-"}${st[j]!.toFixed(4)}`);
          moves.push({ j, sign, p });
          batch.push(p);
        }
      }
      axis.set(r.run, moves);
    }
    await solvePoints(ev, problem, batch);
    // 2. Line search along the sum of every improving axis move (one more call): a round's polls give a
    //    finite-difference direction, so use all of it, not only the single best move.
    const line: Point[] = [];
    const dirs = new Map<string, number[]>();
    for (const r of active) {
      const st = steps.get(r.run)!;
      const d = r.u.map(() => 0);
      for (let j = 0; j < r.u.length; j++) {
        const opts = axis.get(r.run)!.filter((m) => m.j === j && better(m.p.value, r.value, tol));
        const b = opts.sort((x, y) => y.p.value! - x.p.value!)[0];
        if (b) d[j] = b.sign * st[j]!;
      }
      dirs.set(r.run, d);
      if (!lineSearch || d.every((x) => x === 0)) continue;
      const seen = new Set(axis.get(r.run)!.map((m) => m.p.u.join()));
      for (const alpha of [0.5, 1, 2]) {
        const u = r.u.map((x, j) => r6(clamp01(x + alpha * d[j]!)));
        if (seen.has(u.join()) || u.every((x, j) => x === r.u[j])) continue;
        seen.add(u.join());
        line.push(mk(problem, r, round, u, `line ×${alpha}`));
      }
    }
    if (line.length) await solvePoints(ev, problem, line);
    batch.push(...line);
    points.push(...batch);
    for (const r of active) {
      const mine = batch.filter((p) => p.run === r.run);
      const st = steps.get(r.run)!;
      const d = dirs.get(r.run)!;
      r.solves += mine.reduce((a, p) => a + (p.results?.length ?? 0), 0);
      r.round = round;
      const top = mine.filter((p) => p.value !== null).sort((a, b) => b.value! - a.value!)[0];
      if (top && better(top.value, r.value, tol)) {
        r.u = top.u;
        r.value = top.value;
        r.best = { id: top.id, u: top.u, value: top.value };
      }
      for (let j = 0; j < st.length; j++) st[j] = d[j] !== 0 ? Math.min(0.25, st[j]! * 1.5) : st[j]! / 2;
      r.step = Math.max(...st);
      if (r.step < minStep) [r.done, r.why] = [true, `step < ${minStep}`];
      else if (round === maxRounds) [r.done, r.why] = [true, "rounds"];
    }
    o.onRound?.(round, runs, batch);
  }
  return { runs, points };
}

function mk(problem: Problem, r: RunState, round: number, u: number[], move: string): Point {
  const id = `${r.run}-r${String(round).padStart(2, "0")}-${hashU(u)}`;
  const { design, reasons } = problem.design(r.fam, u, id);
  return { run: r.run, round, id, fam: r.fam, u, design, rejected: reasons, value: null, move };
}

function hashU(u: number[]): string {
  let h = 2166136261;
  for (const x of u) {
    const s = x.toFixed(6);
    for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  }
  return (h >>> 0).toString(36).padStart(7, "0");
}

// --------------------------------------------------- sequential (baseline)
/** The pre-P3 local search (waveguide_search.stage_localsearch): one design at a time, coordinates in a random
 *  order, first improvement taken, steps halved after a pass without one. Kept as the P3 baseline. */
export async function sequentialSearch(ev: Evaluator, problem: Problem, start: Start, o: OptimiseOptions & { budget: number }): Promise<{ run: RunState; points: Point[] }> {
  const rand = rng(o.seed ?? 20261027);
  const tol = o.tol ?? 1e-3;
  const minStep = o.minStep ?? 0.02;
  const r: RunState = { run: start.run, fam: start.fam, method: "pattern", u: [...start.u], value: start.value ?? null, best: { id: `${start.run}-start`, u: [...start.u], value: start.value ?? null }, step: o.step0 ?? 0.12, round: 0, solves: 0, done: false };
  const points: Point[] = [];
  if (r.value === null) {
    const p0 = mk(problem, r, 0, r.u, "start");
    await solvePoints(ev, problem, [p0]);
    points.push(p0);
    r.value = p0.value;
    r.best = { id: p0.id, u: p0.u, value: p0.value };
    r.solves += p0.results?.length ?? 0;
  }
  const n = r.u.length;
  while (r.solves < o.budget && r.step >= minStep) {
    r.round++;
    let improved = false;
    const order = Array.from({ length: n }, (_, i) => i);
    for (let i = n - 1; i > 0; i--) {
      const j = Math.floor(rand() * (i + 1));
      [order[i], order[j]] = [order[j]!, order[i]!];
    }
    for (const j of order) {
      if (r.solves >= o.budget || improved) break;
      for (const sign of rand() < 0.5 ? [1, -1] : [-1, 1]) {
        const u = [...r.u];
        u[j] = r6(clamp01(u[j]! + sign * r.step));
        if (u[j] === r.u[j]) continue;
        const pt = mk(problem, r, r.round, u, `${j}${sign > 0 ? "+" : "-"}${r.step.toFixed(4)}`);
        await solvePoints(ev, problem, [pt]);
        points.push(pt);
        r.solves += pt.results?.length ?? 0;
        o.onRound?.(points.length, [r], [pt]);
        if (better(pt.value, r.value, tol)) {
          [r.u, r.value] = [u, pt.value];
          r.best = { id: pt.id, u, value: pt.value };
          improved = true;
          break;
        }
        if (r.solves >= o.budget) break;
      }
    }
    if (!improved) r.step /= 2;
  }
  r.done = true;
  r.why = r.solves >= o.budget ? "budget" : "step";
  return { run: r, points };
}

// ------------------------------------------------------------------ CMA-ES
/** (μ/μ_w, λ)-CMA-ES in the unit cube (samples clamped), one instance per start, all instances batched per generation. */
export async function cmaes(ev: Evaluator, problem: Problem, starts: Start[], o: OptimiseOptions = {}): Promise<{ runs: RunState[]; points: Point[] }> {
  const maxRounds = o.maxRounds ?? 40;
  const budget = o.budget ?? Infinity;
  const points: Point[] = [];
  const rand = rng(o.seed ?? 20261130);
  const gauss = () => {
    const a = Math.max(rand(), 1e-12);
    return Math.sqrt(-2 * Math.log(a)) * Math.cos(2 * Math.PI * rand());
  };
  const states = starts.map((s) => newCma(s.u, o.sigma0 ?? 0.15, o.lambda));
  const runs: RunState[] = starts.map((s, i) => ({
    run: s.run,
    fam: s.fam,
    method: "cmaes",
    u: [...s.u],
    value: s.value ?? null,
    best: { id: `${s.run}-start`, u: [...s.u], value: s.value ?? null },
    step: states[i]!.sigma,
    round: 0,
    solves: 0,
    done: false,
  }));
  for (let round = 1; round <= maxRounds; round++) {
    const active = runs.map((r, i) => [r, states[i]!] as const).filter(([r]) => !r.done);
    if (!active.length) break;
    const batch: Point[] = [];
    const draws = new Map<string, { z: number[][]; y: number[][]; pts: Point[] }>();
    for (const [r, st] of active) {
      const z: number[][] = [];
      const y: number[][] = [];
      const pts: Point[] = [];
      for (let k = 0; k < st.lambda; k++) {
        const zk = st.mean.map(() => gauss());
        const yk = st.B.map((row) => row.reduce((a, b, j) => a + b * st.D[j]! * zk[j]!, 0));
        const u = st.mean.map((m, j) => r6(clamp01(m + st.sigma * yk[j]!)));
        z.push(zk);
        y.push(yk);
        const p = mk(problem, r, round, u, `cma g${round}`);
        pts.push(p);
        batch.push(p);
      }
      draws.set(r.run, { z, y, pts });
    }
    await solvePoints(ev, problem, batch);
    points.push(...batch);
    for (const [r, st] of active) {
      const { y, pts } = draws.get(r.run)!;
      r.solves += pts.reduce((a, p) => a + (p.results?.length ?? 0), 0);
      r.round = round;
      // Rejected or failed samples rank last.
      const order = pts.map((p, k) => [p.value ?? -Infinity, k] as const).sort((a, b) => b[0] - a[0]);
      const top = pts[order[0]![1]]!;
      if (better(top.value, r.best.value)) r.best = { id: top.id, u: top.u, value: top.value };
      r.value = r.best.value;
      r.u = r.best.u;
      updateCma(st, order.slice(0, st.mu).map(([, k]) => y[k]!));
      r.step = st.sigma;
      if (st.sigma < (o.minStep ?? 0.005)) [r.done, r.why] = [true, "sigma"];
      else if (r.solves >= budget) [r.done, r.why] = [true, "budget"];
      else if (round === maxRounds) [r.done, r.why] = [true, "rounds"];
    }
    o.onRound?.(round, runs, batch);
  }
  return { runs, points };
}

interface Cma {
  n: number;
  lambda: number;
  mu: number;
  w: number[];
  mueff: number;
  cc: number;
  cs: number;
  c1: number;
  cmu: number;
  damps: number;
  chiN: number;
  mean: number[];
  sigma: number;
  pc: number[];
  ps: number[];
  C: number[][];
  B: number[][];
  D: number[];
  gen: number;
}

function newCma(x0: number[], sigma: number, lambda?: number): Cma {
  const n = x0.length;
  const lam = lambda ?? 4 + Math.floor(3 * Math.log(n));
  const mu = Math.floor(lam / 2);
  const raw = Array.from({ length: mu }, (_, i) => Math.log(mu + 0.5) - Math.log(i + 1));
  const s = raw.reduce((a, b) => a + b, 0);
  const w = raw.map((x) => x / s);
  const mueff = 1 / w.reduce((a, b) => a + b * b, 0);
  const cc = (4 + mueff / n) / (n + 4 + (2 * mueff) / n);
  const cs = (mueff + 2) / (n + mueff + 5);
  const c1 = 2 / ((n + 1.3) ** 2 + mueff);
  const cmu = Math.min(1 - c1, (2 * (mueff - 2 + 1 / mueff)) / ((n + 2) ** 2 + mueff));
  const damps = 1 + 2 * Math.max(0, Math.sqrt((mueff - 1) / (n + 1)) - 1) + cs;
  const I: number[][] = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => (i === j ? 1 : 0)));
  return {
    n, lambda: lam, mu, w, mueff, cc, cs, c1, cmu, damps,
    chiN: Math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n)),
    mean: [...x0], sigma, pc: new Array(n).fill(0), ps: new Array(n).fill(0),
    C: I.map((r) => [...r]), B: I.map((r) => [...r]), D: new Array(n).fill(1), gen: 0,
  };
}

/** One CMA-ES update from the selected steps y (best first; y = (x - mean) / σ before clamping). */
function updateCma(s: Cma, ySel: number[][]): void {
  const { n, w } = s;
  const yw = Array.from({ length: n }, (_, j) => ySel.reduce((a, y, i) => a + w[i]! * y[j]!, 0));
  s.mean = s.mean.map((m, j) => clamp01(m + s.sigma * yw[j]!));
  // C^{-1/2} yw = B D^{-1} Bᵀ yw
  const bty = s.B[0]!.map((_, k) => s.B.reduce((a, row, i) => a + row[k]! * yw[i]!, 0));
  const invsq = s.B.map((row) => row.reduce((a, b, k) => a + (b * bty[k]!) / s.D[k]!, 0));
  s.ps = s.ps.map((p, j) => (1 - s.cs) * p + Math.sqrt(s.cs * (2 - s.cs) * s.mueff) * invsq[j]!);
  s.gen++;
  const psn = Math.sqrt(s.ps.reduce((a, b) => a + b * b, 0));
  const hsig: number = psn / Math.sqrt(1 - (1 - s.cs) ** (2 * s.gen)) / s.chiN < 1.4 + 2 / (n + 1) ? 1 : 0;
  s.pc = s.pc.map((p, j) => (1 - s.cc) * p + hsig * Math.sqrt(s.cc * (2 - s.cc) * s.mueff) * yw[j]!);
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const rankMu = ySel.reduce((a, y, k) => a + w[k]! * y[i]! * y[j]!, 0);
      s.C[i]![j] =
        (1 - s.c1 - s.cmu) * s.C[i]![j]! +
        s.c1 * (s.pc[i]! * s.pc[j]! + (1 - hsig) * s.cc * (2 - s.cc) * s.C[i]![j]!) +
        s.cmu * rankMu;
    }
  }
  s.sigma *= Math.exp((s.cs / s.damps) * (psn / s.chiN - 1));
  s.sigma = Math.min(s.sigma, 0.5);
  const { values, vectors } = jacobiEigen(s.C);
  s.D = values.map((v) => Math.sqrt(Math.max(v, 1e-20)));
  s.B = vectors;
}

/** Eigen-decomposition of a symmetric matrix (cyclic Jacobi): columns of `vectors` are eigenvectors. */
export function jacobiEigen(M: number[][]): { values: number[]; vectors: number[][] } {
  const n = M.length;
  const A = M.map((r) => [...r]);
  const V: number[][] = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => (i === j ? 1 : 0)));
  for (let sweep = 0; sweep < 100; sweep++) {
    let off = 0;
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) off += A[i]![j]! ** 2;
    if (off < 1e-22) break;
    for (let p = 0; p < n; p++) {
      for (let q = p + 1; q < n; q++) {
        if (Math.abs(A[p]![q]!) < 1e-300) continue;
        const theta = (A[q]![q]! - A[p]![p]!) / (2 * A[p]![q]!);
        const t = Math.sign(theta || 1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1));
        const c = 1 / Math.sqrt(t * t + 1);
        const sn = t * c;
        for (let k = 0; k < n; k++) {
          const akp = A[k]![p]!, akq = A[k]![q]!;
          A[k]![p] = c * akp - sn * akq;
          A[k]![q] = sn * akp + c * akq;
        }
        for (let k = 0; k < n; k++) {
          const apk = A[p]![k]!, aqk = A[q]![k]!;
          A[p]![k] = c * apk - sn * aqk;
          A[q]![k] = sn * apk + c * aqk;
        }
        for (let k = 0; k < n; k++) {
          const vkp = V[k]![p]!, vkq = V[k]![q]!;
          V[k]![p] = c * vkp - sn * vkq;
          V[k]![q] = sn * vkp + c * vkq;
        }
      }
    }
  }
  return { values: A.map((r, i) => r[i]!), vectors: V };
}
