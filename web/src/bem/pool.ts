// Web Worker pool for the in-browser BEM solver. Each worker holds its own
// wasm instance and prepared problem and solves whole frequencies, so a sweep
// spreads across cores without SharedArrayBuffer. Jobs run one at a time.

const MAX_WORKERS = 6;
/** Largest dense matrix one wasm32 worker can hold: Rust caps a single allocation at 2 GiB there. */
export const WORKER_MATRIX_LIMIT = 2 ** 31 - 1;
/** Wasm memory never shrinks, so idle workers with more than this are dropped rather than kept. */
const IDLE_WORKER_BYTES = 64e6;

/** Memory one worker settles at: the f32 complex matrix plus geometry and LU scratch (measured, see docs/studio.md). */
export function workerBytes(unknowns: number): number {
  return 8 * unknowns * unknowns + 14e3 * unknowns + 16e6;
}

/** Memory all workers may use together: 40 % of the device's, or 1.5 GB where the browser does not say (Firefox, Safari). */
export function memoryBudget(): number {
  const gb = (navigator as { deviceMemory?: number }).deviceMemory;
  return gb ? 0.4e9 * gb : 1.5e9;
}

export class Cancelled extends Error {
  constructor() {
    super("cancelled");
  }
}

export interface SolveJob {
  problem: string;
  unknowns: number;
  freqs: number[];
  onResult: (json: string, freq: number) => void;
  /** The job left the queue and has this many workers. */
  onWorkers?: (n: number) => void;
  /** A worker began solving this frequency. */
  onStart?: (freq: number) => void;
  signal: AbortSignal;
}

let idle: Worker[] = [];
let queue: Promise<unknown> = Promise.resolve();
let jobSeq = 0;

export function workerCount(unknowns: number, nFreqs: number): number {
  const cores = Math.max(1, (navigator.hardwareConcurrency || 2) - 1);
  const byMemory = Math.max(1, Math.floor(memoryBudget() / workerBytes(unknowns)));
  return Math.max(1, Math.min(MAX_WORKERS, cores, byMemory, nFreqs));
}

function spawn(): Worker {
  return new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
}

/** Solve every frequency of `job` (results in completion order). Queued behind earlier jobs. */
export function solveFrequencies(job: SolveJob): Promise<void> {
  const run = queue.then(() => runJob(job));
  queue = run.catch(() => {});
  return run;
}

function runJob(job: SolveJob): Promise<void> {
  if (job.signal.aborted) return Promise.reject(new Cancelled());
  const id = ++jobSeq;
  const n = workerCount(job.unknowns, job.freqs.length);
  const workers: Worker[] = [];
  while (workers.length < n) workers.push(idle.pop() ?? spawn());
  job.onWorkers?.(n);
  const pending = [...job.freqs];
  let outstanding = job.freqs.length;
  return new Promise<void>((resolve, reject) => {
    let finished = false;
    const finish = (err?: Error) => {
      if (finished) return;
      finished = true;
      job.signal.removeEventListener("abort", onAbort);
      for (const w of workers) {
        w.onmessage = null;
        w.onerror = null;
        // A worker mid-solve cannot be interrupted: drop it, keep the rest.
        if (err || workerBytes(job.unknowns) > IDLE_WORKER_BYTES) w.terminate();
        else idle.push(w);
      }
      if (err) reject(err);
      else resolve();
    };
    const onAbort = () => finish(new Cancelled());
    job.signal.addEventListener("abort", onAbort);
    const next = (w: Worker) => {
      const f = pending.shift();
      if (f === undefined) return;
      w.postMessage({ type: "solve", job: id, freq: f });
      job.onStart?.(f);
    };
    for (const w of workers) {
      w.onerror = (e) => finish(new Error(e.message || "solver worker crashed (out of memory?)"));
      w.onmessage = (ev) => {
        const m = ev.data;
        if (m.job !== id || finished) return;
        if (m.type === "error") return finish(new Error(m.message));
        if (m.type === "prepared") return next(w);
        if (m.type === "result") {
          try {
            job.onResult(m.json, m.freq);
          } catch (e: any) {
            return finish(e);
          }
          if (--outstanding === 0) return finish();
          next(w);
        }
      };
      w.postMessage({ type: "prepare", job: id, problem: job.problem });
    }
  });
}
