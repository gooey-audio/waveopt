// Local backend: `workers` horn-cli processes at once, each with `threads`
// rayon threads. Each process meshes, solves and scores one design.

import { hostname, cpus } from "node:os";

import type { Backend, EvalRecord, EvalRequest } from "./types.ts";

/** horn-cli `wg evaluate` arguments for a request. */
export function evaluateArgs(req: EvalRequest, threads?: number): string[] {
  if (req.probe) throw new Error("probe requests need evaluate-batch (the modal-gpu backend)");
  const args = ["wg", "evaluate", "-", "--tier", req.tier, "--scale", String(req.scale ?? 1), "--precision", req.precision ?? "f32"];
  if (threads) args.push("--threads", String(threads));
  return args;
}

/** horn-cli's JSON output → the cached record (the raw SPL grids are dropped; the normalised ones stay). */
export function toRecord(stdout: string, key: string, prov: EvalRecord["provenance"]): EvalRecord {
  const out = JSON.parse(stdout);
  if (out.kind === "wg-probe") return { ...out, key, provenance: prov }; // raw pressures, no analysis
  if (out.kind !== "wg-evaluate") throw new Error(`unexpected horn-cli output: ${stdout.slice(0, 200)}`);
  delete out.analysis.spl_h;
  delete out.analysis.spl_v;
  delete out.raw;
  return { ...out, key, provenance: prov };
}

export interface LocalOptions {
  hornCli: string;
  workers: number;
  threads: number;
  source: string;
  commit: string;
  /** Per-solve timeout (s). */
  timeoutS?: number;
}

/** Default split of this machine: from the P0 benchmark (docs/benchmarks.md, "Batch throughput"). */
export function defaultSplit(): { workers: number; threads: number } {
  const n = cpus().length;
  const workers = Number(process.env.WGS_WORKERS ?? Math.max(1, Math.round(n / 6))); // P0: 2×6 on 12 cores
  const threads = Number(process.env.WGS_THREADS ?? Math.max(1, Math.floor(n / workers)));
  return { workers, threads };
}

export class LocalBackend implements Backend {
  name = "local";
  private busyS = 0;
  private solves = 0;
  /** Largest resident set of one horn-cli process (as Bun reports it). */
  maxRss = 0;

  constructor(private o: LocalOptions) {}

  async run(jobs: { key: string; req: EvalRequest }[], onRecord: (key: string, rec: EvalRecord | Error) => void): Promise<void> {
    let next = 0;
    const worker = async () => {
      while (next < jobs.length) {
        const { key, req } = jobs[next++]!;
        onRecord(key, await this.solveOne(key, req));
      }
    };
    await Promise.all(Array.from({ length: Math.min(this.o.workers, jobs.length) }, worker));
  }

  async solveOne(key: string, req: EvalRequest): Promise<EvalRecord | Error> {
    const t0 = performance.now();
    try {
      const proc = Bun.spawn([this.o.hornCli, ...evaluateArgs(req, this.o.threads)], { stdin: "pipe", stdout: "pipe", stderr: "pipe" });
      proc.stdin.write(JSON.stringify(req.design));
      proc.stdin.end();
      const timer = setTimeout(() => proc.kill(), (this.o.timeoutS ?? 600) * 1000);
      const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
      clearTimeout(timer);
      if (code !== 0) return new Error(lastLine(stderr) || `horn-cli exited ${code}`);
      const wall = (performance.now() - t0) / 1000;
      this.maxRss = Math.max(this.maxRss, proc.resourceUsage()?.maxRSS ?? 0);
      this.busyS += wall;
      this.solves++;
      return toRecord(stdout, key, {
        backend: "local",
        host: `${hostname()} ${process.arch} ${cpus().length} cpu, ${this.o.workers}×${this.o.threads}`,
        source: this.o.source,
        commit: this.o.commit,
        solved_at: new Date().toISOString(),
        wall_s: Math.round(wall * 100) / 100,
      });
    } catch (e) {
      return e instanceof Error ? e : new Error(String(e));
    }
  }

  report() {
    return { backend: "local", workers: this.o.workers, threads: this.o.threads, solves: this.solves, busy_s: Math.round(this.busyS), max_rss: this.maxRss };
  }
}

export function lastLine(text: string): string {
  const lines = text.trim().split("\n").filter(Boolean);
  return (lines.at(-1) ?? "").replace(/^Error:\s*/, "");
}
