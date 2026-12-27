// Modal backend: horn-cli in Modal sandboxes, one design per exec, many
// sandboxes at once. No Python anywhere: the worker image holds only the
// horn-cli binary, built on Modal from `git archive HEAD` and snapshotted.
//
// Image: a Rust sandbox builds horn-cli (generic x86-64, and x86-64-v3 for
// the P2 comparison) from the committed source; the binary is copied into a
// debian-slim sandbox whose filesystem snapshot becomes the worker image. The
// GPU variant (`cuda`, src/modal-gpu.ts) goes into NVIDIA's CUDA runtime image. The
// image id is cached per source identity in .cache/modal-images.json, so a
// solver change builds a new image and an unchanged one never rebuilds.
//
// Auth: ~/.modal.toml (`modal token new`) or MODAL_TOKEN_ID/MODAL_TOKEN_SECRET.

import { existsSync, mkdirSync, readFileSync, writeFileSync, renameSync, rmSync, chmodSync } from "node:fs";
import { join } from "node:path";
import { ModalClient, type App, type Image, type Sandbox } from "modal";

import { lastLine, toRecord } from "./local.ts";
import { git, type SourceInfo } from "./source.ts";
import type { Backend, EvalRecord, EvalRequest } from "./types.ts";

/** Sandbox (non-preemptible) list prices, modal.com/pricing, 2026-11: per physical core and per GiB, per second. */
export const PRICES = { coreS: 0.00003942, gibS: 0.00000667 };
export const APP_NAME = "wgsearch";
const RUST_IMAGE = "rust:1.96.1-slim-trixie";
const RUNTIME_IMAGE = "debian:trixie-slim";
/** The CUDA build links an older glibc than its runtime image (Ubuntu 24.04) has. The CUDA libraries load at run time. */
const CUDA_RUST_IMAGE = "rust:1.96.1-slim-bookworm";
const CUDA_RUNTIME_IMAGE = "nvidia/cuda:12.8.1-runtime-ubuntu24.04";
const CACHE_DIR = join(import.meta.dir, "..", ".cache");
const IMAGES_FILE = join(CACHE_DIR, "modal-images.json");

export type CpuVariant = "generic" | "v3";
export type Variant = CpuVariant | "cuda";

export interface ModalOptions {
  source: SourceInfo;
  /** Physical cores per sandbox (Modal's `cpu`). */
  cpu?: number;
  /** Memory per sandbox, MiB (default 1 GiB per core, at least 2 GiB). */
  memoryMiB?: number;
  /** Most sandboxes at once. */
  maxContainers?: number;
  /** horn-cli rayon threads per sandbox (default: cpu; a sandbox with cpuLimit = cpu sees that many CPUs). */
  threads?: number;
  variant?: CpuVariant;
  /** Per-solve timeout (s). */
  timeoutS?: number;
  /** Retries of a solve after an infrastructure failure (a design that fails in horn-cli is not retried). */
  retries?: number;
  log?: (msg: string) => void;
}

// ------------------------------------------------------------------ image
type ImageCache = Record<string, { imageId: string; commit: string; built_at: string }>;

function readImages(): ImageCache {
  return existsSync(IMAGES_FILE) ? (JSON.parse(readFileSync(IMAGES_FILE, "utf8")) as ImageCache) : {};
}

export async function run(sb: Sandbox, cmd: string[], opts: { stdin?: string; timeoutMs?: number } = {}): Promise<{ code: number; stdout: string; stderr: string }> {
  const p = await sb.exec(cmd, { stdout: "pipe", stderr: "pipe", timeoutMs: opts.timeoutMs });
  if (opts.stdin !== undefined) {
    await p.stdin.writeText(opts.stdin);
  }
  await p.stdin.close();
  const [stdout, stderr, code] = await Promise.all([p.stdout.readText(), p.stderr.readText(), p.wait()]);
  return { code, stdout, stderr };
}

/** Build commands of a variant, and of the variants worth building in the same sandbox. */
const CPU_BUILD = {
  image: RUST_IMAGE,
  commands: ["cargo build --release --locked -p horn-cli", "RUSTFLAGS='-C target-cpu=x86-64-v3' cargo build --release --locked -p horn-cli --target-dir target-v3"],
  outputs: { generic: "/src/target/release/horn-cli", v3: "/src/target-v3/release/horn-cli" } as Partial<Record<Variant, string>>,
};
const CUDA_BUILD = {
  image: CUDA_RUST_IMAGE,
  commands: ["cargo build --release --locked -p horn-cli --features cuda"],
  outputs: { cuda: "/src/target/release/horn-cli" } as Partial<Record<Variant, string>>,
};

/** Build the Linux horn-cli for this source and variant on Modal; returns its local path. */
export async function buildBinary(client: ModalClient, app: App, source: SourceInfo, variant: Variant, log: (m: string) => void): Promise<string> {
  const dir = join(CACHE_DIR, "bin", source.sourceId);
  const local = (v: string) => join(dir, v, "horn-cli");
  if (existsSync(local(variant))) return local(variant);
  const build = variant === "cuda" ? CUDA_BUILD : CPU_BUILD;
  if (source.dirty.length) throw new Error("the Modal image is built from the committed source; commit the solver changes first");
  for (const v of Object.keys(build.outputs)) mkdirSync(join(dir, v), { recursive: true });
  const tarball = join(dir, "src.tar.gz");
  git(["archive", "--format=tar.gz", "-o", tarball, source.commit, "Cargo.toml", "Cargo.lock", "crates"]);
  log(`building horn-cli ${source.sourceId} (${source.commit.slice(0, 10)}) on Modal in ${build.image}…`);
  const t0 = performance.now();
  const sb = await client.sandboxes.create(app, client.images.fromRegistry(build.image), { cpu: 16, memoryMiB: 32768, timeoutMs: 60 * 60_000 });
  try {
    await sb.filesystem.copyFromLocal(tarball, "/src.tar.gz");
    const script = [
      "set -e",
      "mkdir -p /src && tar xzf /src.tar.gz -C /src && cd /src",
      ...build.commands,
      "grep -o -m1 'avx2' /proc/cpuinfo || true",
    ].join("\n");
    const r = await run(sb, ["bash", "-c", script], { timeoutMs: 55 * 60_000 });
    if (r.code !== 0) throw new Error(`horn-cli build failed on Modal:\n${r.stderr.slice(-3000)}`);
    for (const [v, remote] of Object.entries(build.outputs)) {
      await sb.filesystem.copyToLocal(remote, `${local(v)}.tmp`);
      chmodSync(`${local(v)}.tmp`, 0o755);
      renameSync(`${local(v)}.tmp`, local(v)); // a cut-off copy is never taken for a build
    }
  } finally {
    await sb.terminate();
  }
  rmSync(tarball, { force: true });
  log(`built in ${Math.round((performance.now() - t0) / 1000)} s`);
  return local(variant);
}

/** The worker image for this source and variant (cached; built on first use). */
export async function ensureImage(client: ModalClient, app: App, source: SourceInfo, variant: Variant, log: (m: string) => void): Promise<Image> {
  const key = `${source.sourceId}:${variant}`;
  const cached = readImages()[key];
  if (cached) {
    try {
      return await client.images.fromId(cached.imageId);
    } catch {
      log(`cached image ${cached.imageId} is gone; rebuilding`);
    }
  }
  const bin = await buildBinary(client, app, source, variant, log);
  const sb = await client.sandboxes.create(app, client.images.fromRegistry(variant === "cuda" ? CUDA_RUNTIME_IMAGE : RUNTIME_IMAGE), { cpu: 1, memoryMiB: 1024, timeoutMs: 15 * 60_000 });
  let image: Image;
  try {
    await sb.filesystem.copyFromLocal(bin, "/usr/local/bin/horn-cli");
    const stamp = JSON.stringify({ source: source.sourceId, commit: source.commit, variant });
    const r = await run(sb, ["sh", "-c", "chmod 755 /usr/local/bin/horn-cli && mkdir -p /opt/wgsearch && cat > /opt/wgsearch/source.json && horn-cli wg presets > /dev/null"], { stdin: stamp });
    if (r.code !== 0) throw new Error(`runtime image check failed: ${r.stderr.slice(-1000)}`);
    image = await sb.snapshotFilesystem();
  } finally {
    await sb.terminate();
  }
  const all = readImages();
  all[key] = { imageId: image.imageId, commit: source.commit, built_at: new Date().toISOString() };
  mkdirSync(CACHE_DIR, { recursive: true });
  writeFileSync(IMAGES_FILE, JSON.stringify(all, null, 1));
  log(`image ${image.imageId} for ${key}`);
  return image;
}

// ---------------------------------------------------------------- backend
interface Job {
  key: string;
  req: EvalRequest;
  attempts: number;
}

/** The CPU sandbox in use: options, then environment, then defaults. */
export function modalCpuConfig(o: Partial<ModalOptions> = {}) {
  const cpu = o.cpu ?? Number(process.env.WGS_MODAL_CPU ?? 8); // P2: cost per solve is flat in cores; 8 gives the shortest rounds
  return { cpu, memoryMiB: o.memoryMiB ?? Math.max(2048, 1024 * cpu), maxContainers: o.maxContainers ?? Number(process.env.WGS_MODAL_MAX ?? 100) };
}

export class ModalBackend implements Backend {
  name = "modal";
  private sandboxS = 0;
  private sandboxes = 0;
  private solves = 0;
  private infraErrors = 0;
  private live = new Set<Sandbox>();
  readonly cpu: number;
  readonly memoryMiB: number;
  readonly maxContainers: number;
  readonly threads: number;

  private constructor(
    private client: ModalClient,
    private app: App,
    private image: Image,
    private o: ModalOptions,
  ) {
    ({ cpu: this.cpu, memoryMiB: this.memoryMiB, maxContainers: this.maxContainers } = modalCpuConfig(o));
    this.threads = o.threads ?? Number(process.env.WGS_MODAL_THREADS ?? this.cpu);
  }

  static async create(o: ModalOptions): Promise<ModalBackend> {
    const log = o.log ?? ((m: string) => console.error(`[modal] ${m}`));
    if (o.source.dirty.length) throw new Error("Modal runs need a committed solver source (the image is built from HEAD)");
    const client = new ModalClient();
    const app = await client.apps.fromName(APP_NAME, { createIfMissing: true });
    const variant = o.variant ?? ((process.env.WGS_MODAL_VARIANT as CpuVariant) || "generic");
    const image = await ensureImage(client, app, o.source, variant, log);
    return new ModalBackend(client, app, image, { ...o, variant, log });
  }

  /** Dollars per sandbox-second at this size. */
  get ratePerS(): number {
    return this.cpu * PRICES.coreS + (this.memoryMiB / 1024) * PRICES.gibS;
  }

  private log(m: string) {
    (this.o.log ?? ((x: string) => console.error(`[modal] ${x}`)))(m);
  }

  async run(jobs: { key: string; req: EvalRequest }[], onRecord: (key: string, rec: EvalRecord | Error) => void): Promise<void> {
    const queue: Job[] = jobs.map((j) => ({ ...j, attempts: 0 }));
    const retries = this.o.retries ?? 1;
    const n = Math.min(this.maxContainers, queue.length);
    const worker = async (w: number) => {
      let sb: Sandbox | undefined;
      let born = 0;
      const retire = async () => {
        if (!sb) return;
        const s = sb;
        sb = undefined;
        this.live.delete(s);
        this.sandboxS += (performance.now() - born) / 1000;
        await s.terminate().catch(() => {});
      };
      try {
        while (queue.length) {
          const job = queue.shift()!;
          try {
            if (!sb) {
              born = performance.now();
              sb = await this.client.sandboxes.create(this.app, this.image, {
                cpu: this.cpu,
                cpuLimit: this.cpu,
                memoryMiB: this.memoryMiB,
                timeoutMs: 6 * 60 * 60_000,
                idleTimeoutMs: 10 * 60_000,
                tags: { wgsearch: "worker", source: this.o.source.sourceId },
              });
              this.live.add(sb);
              this.sandboxes++;
            }
            onRecord(job.key, await this.solveOne(sb, job));
          } catch (e) {
            // Infrastructure failure (sandbox gone, exec timeout): drop the sandbox, retry the job elsewhere.
            this.infraErrors++;
            await retire();
            const msg = e instanceof Error ? e.message : String(e);
            if (job.attempts++ < retries) {
              this.log(`worker ${w}: ${msg.slice(0, 160)}; retrying ${job.req.design.name ?? job.key}`);
              queue.push(job);
            } else {
              onRecord(job.key, new Error(`modal: ${msg}`));
            }
          }
        }
      } finally {
        await retire();
      }
    };
    await Promise.all(Array.from({ length: n }, (_, w) => worker(w)));
  }

  private async solveOne(sb: Sandbox, job: Job): Promise<EvalRecord | Error> {
    const { req } = job;
    const t0 = performance.now();
    const args = ["horn-cli", "wg", "evaluate", "-", "--tier", req.tier, "--scale", String(req.scale ?? 1), "--precision", req.precision ?? "f32", "--threads", String(this.threads), "--max-memory-gb", String(Math.round(((0.6 * this.memoryMiB) / 1024) * 10) / 10)];
    const r = await run(sb, args, { stdin: JSON.stringify(req.design), timeoutMs: (this.o.timeoutS ?? 600) * 1000 });
    if (r.code !== 0) return new Error(lastLine(r.stderr) || `horn-cli exited ${r.code}`);
    this.solves++;
    return toRecord(r.stdout, job.key, {
      backend: "modal",
      host: `modal ${this.o.variant} x86-64, ${this.cpu} cores, ${this.threads} threads`,
      source: this.o.source.sourceId,
      commit: this.o.source.commit,
      solved_at: new Date().toISOString(),
      wall_s: Math.round(((performance.now() - t0) / 1000) * 100) / 100,
    });
  }

  /** Run a shell command in a fresh worker sandbox (diagnostics: nproc, cpuinfo). */
  async probe(cmd: string): Promise<string> {
    const sb = await this.client.sandboxes.create(this.app, this.image, { cpu: this.cpu, cpuLimit: this.cpu, memoryMiB: this.memoryMiB, timeoutMs: 5 * 60_000 });
    const t0 = performance.now();
    try {
      const r = await run(sb, ["sh", "-c", cmd]);
      return r.stdout + r.stderr;
    } finally {
      this.sandboxS += (performance.now() - t0) / 1000;
      await sb.terminate();
    }
  }

  report() {
    return {
      backend: "modal",
      variant: this.o.variant,
      cpu: this.cpu,
      memory_mib: this.memoryMiB,
      threads: this.threads,
      sandboxes: this.sandboxes,
      solves: this.solves,
      infra_errors: this.infraErrors,
      sandbox_s: Math.round(this.sandboxS),
      est_cost_usd: Math.round(this.sandboxS * this.ratePerS * 100) / 100,
    };
  }

  async close(): Promise<void> {
    await Promise.all([...this.live].map((s) => s.terminate().catch(() => {})));
    this.live.clear();
  }
}
