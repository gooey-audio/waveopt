// Modal GPU backend: horn-cli with the CUDA solver in GPU sandboxes. Each
// sandbox runs a few `horn-cli wg evaluate-batch --backend cuda` processes
// ("lanes"), and each lane solves one design after another, so the GPU context
// and its compiled kernels are opened once per lane, not once per design.
//
// Several lanes share a GPU because much of a small solve (near-singular
// entries, right-hand side, mesh, score) runs on the CPU. Fine meshes need the
// GPU's memory for themselves, so they are solved last, one lane per sandbox.
//
// Sandboxes stay up between batches (a local-search round is one batch) and are
// billed until `close()`. If this process dies, the lanes exit after
// IDLE_EXIT_S without a request and Modal then stops the idle sandbox.

import { ModalClient, type App, type Image, type Sandbox } from "modal";

import { lastLine, toRecord } from "./local.ts";
import { APP_NAME, PRICES, ensureImage } from "./modal.ts";
import type { SourceInfo } from "./source.ts";
import type { Backend, EvalRecord, EvalRequest } from "./types.ts";

/** GPU list prices, modal.com/pricing, 2026-12, per second. */
export const GPU_PRICES: Record<string, number> = {
  T4: 0.00015,
  L4: 0.000206,
  A10: 0.000275,
  L40S: 0.000553,
  A100: 0.000608, // 40 GB
  "A100-80GB": 0.000747,
  H100: 0.001192,
};
const IDLE_EXIT_S = 300;
/** Below this mesh scale a design gets a GPU to itself. */
export const HEAVY_SCALE = 0.5;

export interface GpuOptions {
  source: SourceInfo;
  /** Modal GPU type, a key of GPU_PRICES. */
  gpu?: string;
  /** Physical cores per sandbox, shared by its lanes. */
  cpu?: number;
  memoryMiB?: number;
  /** horn-cli processes per GPU. */
  lanes?: number;
  /** Most sandboxes (GPUs) at once. */
  maxContainers?: number;
  /** Designs per lane that justify starting another sandbox. */
  designsPerLane?: number;
  /** Per-design timeout (s). */
  timeoutS?: number;
  /** Retries of a design after a GPU or sandbox failure (a design that fails in horn-cli is not retried). */
  retries?: number;
  log?: (msg: string) => void;
}

export interface Job {
  key: string;
  req: EvalRequest;
  attempts: number;
}

/** What a lane talks to: a process that answers each line with one line. */
export interface LineProcess {
  stdin: { writeText(text: string): Promise<void> };
  stdout: ReadableStream<string>;
  stderr: { readText(): Promise<string> };
  /** The exit code. */
  wait(): Promise<number>;
}

/** One evaluate-batch process: a request line in, its result line out. */
export class Lane {
  private reader: { read(): Promise<{ value?: string; done: boolean }> };
  private buffer = "";
  private stderr: Promise<string>;

  constructor(private proc: LineProcess) {
    this.reader = proc.stdout.getReader();
    this.stderr = proc.stderr.readText().catch(() => ""); // drained all along, so it cannot fill up
  }

  /** The output row of a job. Throws when the process ends, times out or reports a GPU failure. */
  async solve(job: Job, timeoutS: number): Promise<{ line: string; error?: string }> {
    const { req } = job;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error(`no result after ${timeoutS} s`)), timeoutS * 1000);
    });
    try {
      const answer = (async () => {
        await this.proc.stdin.writeText(JSON.stringify({ id: job.key, design: req.design, tier: req.tier, scale: req.scale ?? 1, precision: req.precision ?? "f32", probe: req.probe }) + "\n");
        return this.readLine();
      })();
      answer.catch(() => {}); // it may still fail after the timeout won
      const line = await Promise.race([answer, late]);
      const row = JSON.parse(line) as { id?: string; error?: string; infra?: boolean };
      if (row.id !== job.key) throw new Error(`answer for ${row.id} instead of ${job.key}`);
      if (row.infra) throw new Error(row.error);
      return { line, error: row.error };
    } finally {
      clearTimeout(timer);
    }
  }

  private async readLine(): Promise<string> {
    for (;;) {
      const end = this.buffer.indexOf("\n");
      if (end >= 0) {
        const line = this.buffer.slice(0, end);
        this.buffer = this.buffer.slice(end + 1);
        return line;
      }
      const { value, done } = await this.reader.read();
      if (done) {
        const code = await this.proc.wait().catch(() => "unknown"); // 137: killed, by Modal or for memory
        throw new Error(`horn-cli ended with exit code ${code}: ${lastLine(await this.stderr) || "no message"}`);
      }
      this.buffer += value;
    }
  }
}

/** One GPU sandbox and its lanes. */
interface Box {
  sandbox: Sandbox;
  lanes: Lane[];
  born: number;
  lastUsed: number;
  broken: boolean;
}

/** The GPU sandbox in use: options, then environment, then defaults. */
export function gpuConfig(o: Partial<GpuOptions> = {}) {
  const gpu = o.gpu ?? process.env.WGS_MODAL_GPU ?? "A10"; // cheapest per design at the search meshes (docs/benchmarks.md)
  if (!(gpu in GPU_PRICES)) throw new Error(`no price for GPU ${gpu}; use one of ${Object.keys(GPU_PRICES).join(", ")}`);
  return {
    gpu,
    cpu: o.cpu ?? Number(process.env.WGS_MODAL_GPU_CPU ?? 8),
    memoryMiB: o.memoryMiB ?? 16384,
    lanes: o.lanes ?? Number(process.env.WGS_MODAL_GPU_LANES ?? 2),
    maxContainers: o.maxContainers ?? Number(process.env.WGS_MODAL_GPU_MAX ?? 10), // Modal's Starter plan allows 10 GPUs
    designsPerLane: o.designsPerLane ?? 4,
  };
}

export class ModalGpuBackend implements Backend {
  name = "modal-gpu";
  private pool = new Map<number, Box>();
  private retiredS = 0;
  private sandboxes = 0;
  private solves = 0;
  private infraErrors = 0;
  readonly gpu: string;
  readonly cpu: number;
  readonly memoryMiB: number;
  readonly lanes: number;
  readonly maxContainers: number;
  private readonly designsPerLane: number;

  constructor(
    private client: ModalClient,
    private app: App,
    private image: Image,
    private o: GpuOptions,
  ) {
    ({ gpu: this.gpu, cpu: this.cpu, memoryMiB: this.memoryMiB, lanes: this.lanes, maxContainers: this.maxContainers, designsPerLane: this.designsPerLane } = gpuConfig(o));
  }

  static async create(o: GpuOptions): Promise<ModalGpuBackend> {
    const log = o.log ?? ((m: string) => console.error(`[modal-gpu] ${m}`));
    if (o.source.dirty.length) throw new Error("Modal runs need a committed solver source (the image is built from HEAD)");
    const client = new ModalClient();
    const app = await client.apps.fromName(APP_NAME, { createIfMissing: true });
    const image = await ensureImage(client, app, o.source, "cuda", log);
    return new ModalGpuBackend(client, app, image, { ...o, log });
  }

  /** Dollars per sandbox-second at this size. */
  get ratePerS(): number {
    return GPU_PRICES[this.gpu]! + this.cpu * PRICES.coreS + (this.memoryMiB / 1024) * PRICES.gibS;
  }

  private log(m: string) {
    (this.o.log ?? ((x: string) => console.error(`[modal-gpu] ${x}`)))(m);
  }

  async run(jobs: { key: string; req: EvalRequest }[], onRecord: (key: string, rec: EvalRecord | Error) => void): Promise<void> {
    const all: Job[] = jobs.map((j) => ({ ...j, attempts: 0 }));
    const heavy = (j: Job) => (j.req.scale ?? 1) < HEAVY_SCALE;
    await this.phase(all.filter((j) => !heavy(j)), this.lanes, onRecord);
    await this.phase(all.filter(heavy), 1, onRecord);
  }

  private async phase(queue: Job[], lanes: number, onRecord: (key: string, rec: EvalRecord | Error) => void): Promise<void> {
    if (!queue.length) return;
    const perBox = lanes * this.designsPerLane;
    const n = Math.min(this.maxContainers, Math.ceil(queue.length / perBox));
    let failure = "";
    const worker = async (w: number) => {
      let failedStarts = 0;
      while (queue.length) {
        let box: Box;
        try {
          box = await this.box(w);
        } catch (e) {
          this.infraErrors++;
          failure = e instanceof Error ? e.message : String(e);
          this.log(`sandbox ${w} did not start: ${failure.slice(0, 200)}`);
          if (++failedStarts > (this.o.retries ?? 2)) return; // the other workers finish the queue
          continue;
        }
        await Promise.all(box.lanes.slice(0, lanes).map((lane) => this.drain(box, lane, queue, onRecord)));
        if (box.broken) await this.retire(w);
      }
    };
    await Promise.all(Array.from({ length: n }, (_, w) => worker(w)));
    if (queue.length) throw new Error(`no GPU sandbox could be started, ${queue.length} designs unsolved: ${failure}`);
  }

  /** Solve queued designs on one lane until none are left or the sandbox breaks. */
  private async drain(box: Box, lane: Lane, queue: Job[], onRecord: (key: string, rec: EvalRecord | Error) => void): Promise<void> {
    while (queue.length && !box.broken) {
      const job = queue.shift()!;
      const t0 = performance.now();
      try {
        const { line, error } = await lane.solve(job, this.o.timeoutS ?? 1800);
        box.lastUsed = performance.now();
        if (error) {
          onRecord(job.key, new Error(error));
          continue;
        }
        this.solves++;
        onRecord(
          job.key,
          toRecord(line, job.key, {
            backend: "modal-gpu",
            host: `modal ${this.gpu}, ${this.cpu} cores, ${this.lanes} lanes`,
            source: this.o.source.sourceId,
            commit: this.o.source.commit,
            solved_at: new Date().toISOString(),
            wall_s: Math.round((performance.now() - t0) / 10) / 100,
          }),
        );
      } catch (e) {
        // The sandbox or its GPU failed. Drop the sandbox; only the design that hit it first uses up an attempt.
        const msg = e instanceof Error ? e.message : String(e);
        if (!box.broken) {
          box.broken = true;
          job.attempts++;
          this.infraErrors++;
          this.log(`${job.req.design.name ?? job.key}: ${msg.slice(0, 200)}`);
          await box.sandbox.terminate().catch(() => {}); // unblocks the other lanes
        }
        if (job.attempts > (this.o.retries ?? 2)) onRecord(job.key, new Error(`modal-gpu: ${msg}`));
        else queue.push(job);
      }
    }
  }

  /** Worker `w`'s sandbox: the running one, or a new one. */
  private async box(w: number): Promise<Box> {
    const have = this.pool.get(w);
    // Lanes exit after IDLE_EXIT_S; replace a sandbox that may be about to.
    if (have && !have.broken && performance.now() - have.lastUsed < (IDLE_EXIT_S - 60) * 1000) return have;
    if (have) await this.retire(w);
    const born = performance.now();
    const sandbox = await this.client.sandboxes.create(this.app, this.image, {
      gpu: this.gpu,
      cpu: this.cpu,
      cpuLimit: this.cpu,
      memoryMiB: this.memoryMiB,
      timeoutMs: 6 * 60 * 60_000,
      idleTimeoutMs: 60_000,
      tags: { wgsearch: "gpu-worker", source: this.o.source.sourceId },
    });
    const box: Box = { sandbox, lanes: [], born, lastUsed: born, broken: false };
    this.pool.set(w, box);
    this.sandboxes++;
    try {
      const threads = Math.max(1, Math.floor(this.cpu / this.lanes));
      const args = ["horn-cli", "wg", "evaluate-batch", "--backend", "cuda", "--threads", String(threads), "--idle-exit", String(IDLE_EXIT_S)];
      for (let i = 0; i < this.lanes; i++) box.lanes.push(new Lane(await sandbox.exec(args, { stdout: "pipe", stderr: "pipe" })));
    } catch (e) {
      await this.retire(w);
      throw e;
    }
    box.lastUsed = performance.now();
    return box;
  }

  private async retire(w: number): Promise<void> {
    const box = this.pool.get(w);
    if (!box) return;
    this.pool.delete(w);
    await box.sandbox.terminate().catch(() => {});
    this.retiredS += (performance.now() - box.born) / 1000;
  }

  report() {
    const now = performance.now();
    const seconds = this.retiredS + [...this.pool.values()].reduce((a, b) => a + (now - b.born) / 1000, 0);
    return {
      backend: "modal-gpu",
      gpu: this.gpu,
      cpu: this.cpu,
      memory_mib: this.memoryMiB,
      lanes: this.lanes,
      sandboxes: this.sandboxes,
      solves: this.solves,
      infra_errors: this.infraErrors,
      sandbox_s: Math.round(seconds),
      est_cost_usd: Math.round(seconds * this.ratePerS * 1000) / 1000,
    };
  }

  async close(): Promise<void> {
    await Promise.all([...this.pool.keys()].map((w) => this.retire(w)));
  }
}
