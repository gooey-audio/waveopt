// The batch evaluator: "solve these designs". Every search stage calls this
// once per batch. Cache first, dedupe, send the misses to a backend (local
// processes or Modal sandboxes), write results back as they arrive and
// return them in input order. A failed design returns its Error and does
// not sink the batch.

import { join } from "node:path";

import { EvalCache, cacheKey } from "./cache.ts";
import { estimate, type CloudKind, type Estimate } from "./estimate.ts";
import { LocalBackend, defaultSplit } from "./local.ts";
import { REPO, ensureHornCli, sourceInfo } from "./source.ts";
import type { Backend, BackendKind, EvalRecord, EvalRequest, EvalResult, Progress } from "./types.ts";

export interface EvaluateOptions {
  /** Cache directory (default: runs/wgsearch/cache). */
  cacheDir?: string;
  /** "local" (default), "modal" (CPU sandboxes), "modal-gpu", or a ready backend. */
  backend?: BackendKind | Backend;
  workers?: number;
  threads?: number;
  onProgress?: (p: Progress) => void;
  /** Called for every result as it becomes available (cached ones first). */
  onResult?: (index: number, r: EvalResult) => void;
}

export const DEFAULT_CACHE = join(REPO, "runs", "wgsearch", "cache");

export class Evaluator {
  readonly cache: EvalCache;
  readonly source = sourceInfo();
  private backends = new Map<string, Backend>();

  constructor(readonly opts: EvaluateOptions = {}) {
    this.cache = new EvalCache(opts.cacheDir ?? process.env.WGS_CACHE ?? DEFAULT_CACHE);
  }

  key(req: EvalRequest): string {
    return cacheKey(req, this.source.sourceId);
  }

  /** Requests not in the cache (deduplicated): what a batch would solve. */
  misses(reqs: EvalRequest[]): EvalRequest[] {
    const seen = new Set<string>();
    return reqs.filter((r) => {
      const k = this.key(r);
      if (seen.has(k) || this.cache.get(k)) return false;
      seen.add(k);
      return true;
    });
  }

  /** What solving `reqs` would cost on a cloud backend, cached designs excluded. Nothing is solved. */
  estimate(reqs: EvalRequest[], backend: CloudKind): Estimate {
    return estimate(this.misses(reqs), backend);
  }

  async backend(kind: BackendKind | Backend = this.opts.backend ?? "local"): Promise<Backend> {
    if (typeof kind !== "string") {
      this.backends.set(kind.name, kind);
      return kind;
    }
    let b = this.backends.get(kind);
    if (!b) {
      if (kind === "local") {
        const d = defaultSplit();
        b = new LocalBackend({
          hornCli: ensureHornCli(),
          workers: this.opts.workers ?? d.workers,
          threads: this.opts.threads ?? d.threads,
          source: this.source.sourceId,
          commit: this.source.commit,
        });
      } else if (kind === "modal-gpu") {
        const { ModalGpuBackend } = await import("./modal-gpu.ts");
        b = await ModalGpuBackend.create({ source: this.source });
      } else {
        const { ModalBackend } = await import("./modal.ts");
        b = await ModalBackend.create({ source: this.source });
      }
      this.backends.set(kind, b);
    }
    return b;
  }

  async evaluate(reqs: EvalRequest[], opts: Pick<EvaluateOptions, "onProgress" | "onResult" | "backend"> = {}): Promise<EvalResult[]> {
    const t0 = performance.now();
    const keys = reqs.map((r) => this.key(r));
    const out: (EvalResult | undefined)[] = new Array(reqs.length);
    const byKey = new Map<string, number[]>();
    keys.forEach((k, i) => byKey.set(k, [...(byKey.get(k) ?? []), i]));
    const todo: { key: string; req: EvalRequest }[] = [];
    let cached = 0;
    for (const [k, idx] of byKey) {
      const hit = this.cache.get(k);
      if (hit) {
        for (const i of idx) {
          out[i] = hit;
          cached++;
          (opts.onResult ?? this.opts.onResult)?.(i, hit);
        }
      } else {
        todo.push({ key: k, req: reqs[idx[0]!]! });
      }
    }
    let done = cached;
    let failed = 0;
    let solved = 0;
    const report = (opts.onProgress ?? this.opts.onProgress);
    const progress = (): Progress => {
      const el = (performance.now() - t0) / 1000;
      const left = todo.length - solved;
      return { done, total: reqs.length, cached, failed, elapsed_s: Math.round(el), eta_s: solved ? Math.round((el / solved) * left) : null };
    };
    report?.(progress());
    if (todo.length) {
      const backend = await this.backend(opts.backend ?? this.opts.backend);
      await backend.run(todo, (k, rec) => {
        solved++;
        if (!(rec instanceof Error)) this.cache.put(k, rec);
        for (const i of byKey.get(k)!) {
          out[i] = rec;
          done++;
          if (rec instanceof Error) failed++;
          (opts.onResult ?? this.opts.onResult)?.(i, rec);
        }
        report?.(progress());
      });
    }
    return out.map((r, i) => r ?? new Error(`no result for request ${i}`));
  }

  async close(): Promise<void> {
    for (const b of this.backends.values()) await b.close?.();
  }

  reports(): Record<string, unknown>[] {
    return [...this.backends.values()].map((b) => b.report?.() ?? { backend: b.name });
  }
}

/** One-shot helper: evaluate a batch with a throwaway Evaluator. */
export async function evaluate(reqs: EvalRequest[], opts: EvaluateOptions = {}): Promise<EvalResult[]> {
  const ev = new Evaluator(opts);
  try {
    return await ev.evaluate(reqs, opts);
  } finally {
    await ev.close();
  }
}

export function isRecord(r: EvalResult | undefined): r is EvalRecord {
  return !!r && !(r instanceof Error);
}
