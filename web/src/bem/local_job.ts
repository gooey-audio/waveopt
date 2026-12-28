// Waveguide simulation jobs in the browser: horn-wasm meshes the BEM body,
// the worker pool runs horn-bem, and the job emits the same events as the
// studio server (`status`, `mesh`, `freq`, `analysis`, `done` / `error` /
// `cancelled`) so the results panel does not care where it ran. It adds
// `progress` (a `SweepState`) every second while frequencies are solving.

import { referenceBody } from "./reference";
import { bem_problem } from "../pkg/horn_wasm";
import type { JobEvent } from "../api";
import { Cancelled, WORKER_MATRIX_LIMIT, solveFrequencies } from "./pool";
import { SweepProgress } from "./progress";
import {
  TIERS,
  analyzeSweep,
  arcAngles,
  bemProblem,
  freqEvent,
  meshResolution,
  parseResult,
  progressiveOrder,
  throatArea,
  type BemBody,
  type PolarOrigin,
  type SolvedFreq,
} from "./pipeline";

export const BROWSER_BACKEND = {
  name: "browser",
  label: "horn-bem · this browser",
  family: "horn-bem",
  kind: "local",
  state: "ready",
  message: "Native Rust BEM compiled to WebAssembly; runs on this device's CPU",
};

type Emit = (type: string, payload?: Record<string, unknown>) => void;

/** Finished runs by design + tier + mesh scale + polar origin: replayed instantly (the server caches on disk). */
const cache = new Map<string, { events: Omit<JobEvent, "seq">[]; analysis: any }>();
const CACHE_MAX = 64;

async function simulate(design: any, tier: string, emit: Emit, signal: AbortSignal, scale = 1, origin: PolarOrigin = "mouth"): Promise<any> {
  if (design.kind === "enclosure") throw new Error("cabinet BEM needs the local studio server");
  const t = TIERS[tier];
  if (!t) throw new Error(`unknown tier ${tier}`);
  const key = `${tier}\n${scale}\n${origin}\n${JSON.stringify(design)}`;
  const hit = cache.get(key);
  if (hit) {
    for (const e of hit.events) emit(e.type, e);
    emit("analysis", { analysis: hit.analysis, cached: true });
    return hit.analysis;
  }
  const record: Omit<JobEvent, "seq">[] = [];
  const keep: Emit = (type, payload = {}) => {
    if (type === "mesh" || type === "freq") record.push({ type, ...payload });
    emit(type, payload);
  };

  keep("status", { stage: "meshing", message: "Meshing BEM body…" });
  await new Promise((r) => setTimeout(r)); // let the status paint before meshing blocks
  const bem: BemBody = typeof design.reference === "string"
    ? await referenceBody(design.reference, t.mesh)
    : JSON.parse(bem_problem(JSON.stringify(design), t.mesh, scale));
  if (signal.aborted) throw new Cancelled();
  bem.summary.resolution = meshResolution(bem.summary, Math.max(...t.freqs));
  keep("mesh", { summary: bem.summary, sizing: bem.sizing });

  const area = throatArea(bem);
  const nArc = arcAngles(t.step).length;
  const ordered = progressiveOrder(t.freqs.length).map((i) => t.freqs[i]);
  const unknowns = bem.mesh.triangles.length;
  if (8 * unknowns * unknowns > WORKER_MATRIX_LIMIT) {
    const gb = ((8 * unknowns * unknowns) / 1e9).toFixed(1);
    throw new Error(`mesh × ${scale}: ${unknowns.toLocaleString()} triangles needs a ${gb} GB matrix, too large for the browser solver; use a local server backend or a coarser mesh`);
  }
  keep("status", { stage: "solving", message: `Solving ${t.freqs.length} frequencies in this browser (${unknowns} unknowns)…` });
  const results: SolvedFreq[] = [];
  const t0 = performance.now();
  const sweep = new SweepProgress(unknowns, t.freqs, t0);
  const report = () => emit("progress", { ...sweep.state(performance.now()) });
  const timer = setInterval(report, 1000);
  await solveFrequencies({
    problem: bemProblem(bem, t.step, undefined, undefined, origin),
    unknowns,
    freqs: ordered,
    signal,
    onWorkers: (n) => {
      sweep.setWorkers(n);
      report();
    },
    onStart: (freq) => {
      sweep.start(freq, performance.now());
      report();
    },
    onResult: (json, freq) => {
      const r = parseResult(json, nArc);
      sweep.finish(freq, performance.now());
      results.push(r);
      keep("freq", freqEvent(r, area, results.length, t.freqs.length, (performance.now() - t0) / 1000));
      report();
    },
  }).finally(() => clearInterval(timer));
  const solveS = (performance.now() - t0) / 1000;
  const analysis = analyzeSweep(results, t.step, area, bem.summary.resolution, t.fTop);
  if (cache.size >= CACHE_MAX) cache.delete(cache.keys().next().value!);
  cache.set(key, { events: record, analysis });
  emit("analysis", { analysis, solve_s: Math.round(solveS * 10) / 10 });
  return analysis;
}

/** Run a job, streaming events; returns a stop function (no events follow it). */
export function runLocalJob(design: any, tier: string, onEvent: (e: JobEvent) => void, scale = 1, origin: PolarOrigin = "mouth"): () => void {
  const ctl = new AbortController();
  let seq = 0;
  const emit: Emit = (type, payload = {}) => {
    if (!ctl.signal.aborted) onEvent({ ...payload, type, seq: seq++ } as JobEvent);
  };
  emit("status", { stage: "queued", message: "Waiting for the solver…" });
  simulate(structuredClone(design), tier, emit, ctl.signal, scale, origin).then(
    () => emit("done"),
    (e) => emit("error", { message: String(e?.message ?? e) }),
  );
  return () => ctl.abort();
}

/** Score a design (for the explorer); null if the solve failed. */
export async function scoreLocal(design: any, tier: string, signal: AbortSignal): Promise<number | null> {
  try {
    const a = await simulate(structuredClone(design), tier, () => {}, signal);
    return Number.isFinite(a.score) ? a.score : null;
  } catch (e) {
    if (e instanceof Cancelled) throw e;
    return null;
  }
}
