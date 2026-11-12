// A dedicated sweep; never reads or populates the ordinary simulation cache.
import { requireAcousticFieldAccess } from "../server";
import { bem_problem } from "../pkg/horn_wasm";
import { ARC_DISTANCE_M, TIERS, arcAngles, bemProblem, meshResolution, parseResult, progressiveOrder, type BemBody } from "./pipeline";
import { Cancelled, solveFrequencies, WORKER_MATRIX_LIMIT } from "./pool";
import { buildSlices, expandBody, fieldKey, makeFrame, type FieldRun, type PreparedField } from "./visualization";

export async function prepareField(run: FieldRun, signal: AbortSignal, progress: (done: number, total: number, message: string) => void): Promise<PreparedField> {
  const check = () => { if (signal.aborted) throw new Cancelled(); };
  check();
  await requireAcousticFieldAccess(signal);
  check();
  if (run.design.reference || run.design.kind === "enclosure") throw new Error("Acoustic field supports parametric waveguides in this browser");
  const tier = TIERS[run.tier];
  if (!tier || !run.frequencies.length || run.frequencies.some((f) => !Number.isFinite(f) || f <= 0)) throw new Error("Invalid acoustic field sweep");
  const t0 = performance.now();
  progress(0, run.frequencies.length, "Meshing the analyzed design and masking both air slices…");
  await new Promise((r) => setTimeout(r));
  check();
  const body: BemBody = JSON.parse(bem_problem(JSON.stringify(run.design), tier.mesh, run.meshScale));
  const unknowns = body.mesh.triangles.length;
  if (8 * unknowns * unknowns > WORKER_MATRIX_LIMIT) throw new Error("Mesh is too large for the browser solver; use a coarser mesh");
  const resolution = meshResolution(body.summary, Math.max(...run.frequencies));
  const mesh = expandBody(body);
  const { slices, observationPoints, maxDisplayHz } = buildSlices(mesh, Math.max(...run.frequencies));
  const frames: PreparedField["frames"] = [];
  check();
  progress(0, run.frequencies.length, `Waiting for the browser solver · ${observationPoints.length.toLocaleString()} air samples per frequency…`);
  await solveFrequencies({
    problem: bemProblem(body, tier.step, ARC_DISTANCE_M, { observationPoints }), unknowns,
    freqs: progressiveOrder(run.frequencies.length).map((i) => run.frequencies[i]), signal,
    onResult: (json) => {
      check();
      const r = parseResult(json, arcAngles(tier.step).length);
      if (!r.visualization || r.visualization.points.length !== observationPoints.length) throw new Error("Solver omitted acoustic field outputs");
      frames.push(makeFrame(r.freq, r.visualization.surface, r.visualization.points, unknowns, slices, maxDisplayHz));
      progress(frames.length, run.frequencies.length, `${frames.length}/${run.frequencies.length} frequencies prepared · ${((performance.now() - t0) / 1000).toFixed(1)} s`);
    },
  });
  check();
  frames.sort((a, b) => a.frequency - b.frequency);
  return { key: fieldKey(run), run: structuredClone(run), body, mesh, slices, frames, peak: Math.max(...frames.map((f) => f.peak)), maxDisplayHz, warning: resolution.warning, preparationMs: performance.now() - t0 };
}
