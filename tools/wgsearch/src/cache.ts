// The evaluator's result cache: one JSON file per (design, tier, mesh scale,
// precision, solver source). Shared by the local and Modal backends, so a run
// resumes from whatever finished, wherever it ran.

import { mkdirSync, renameSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { RECORD_VERSION } from "./source.ts";
import type { EvalRecord, EvalRequest } from "./types.ts";

/** JSON with object keys sorted at every level (stable across key order). */
export function canonicalJson(x: unknown): string {
  return JSON.stringify(sortKeys(x));
}

function sortKeys(x: unknown): unknown {
  if (Array.isArray(x)) return x.map(sortKeys);
  if (x && typeof x === "object") {
    const o = x as Record<string, unknown>;
    return Object.fromEntries(
      Object.keys(o)
        .filter((k) => o[k] !== undefined)
        .sort()
        .map((k) => [k, sortKeys(o[k])]),
    );
  }
  return x;
}

export function sha256(text: string): string {
  return new Bun.CryptoHasher("sha256").update(text).digest("hex");
}

/** What a solve depends on. The design's `name` is a label, not geometry, so it is left out. */
export function cacheKey(req: EvalRequest, sourceId: string): string {
  const { name: _name, ...geometry } = req.design as Record<string, unknown>;
  return sha256(
    canonicalJson({
      design: geometry,
      tier: req.tier,
      scale: req.scale ?? 1,
      precision: req.precision ?? "f32",
      probe: req.probe, // absent (and so not in the key) for scored solves
      source: sourceId,
      record: RECORD_VERSION,
    }),
  ).slice(0, 24);
}

export class EvalCache {
  constructor(readonly dir: string) {
    mkdirSync(dir, { recursive: true });
  }

  path(key: string): string {
    return join(this.dir, key.slice(0, 2), `${key}.json`);
  }

  get(key: string): EvalRecord | undefined {
    const p = this.path(key);
    if (!existsSync(p)) return undefined;
    try {
      return JSON.parse(readFileSync(p, "utf8")) as EvalRecord;
    } catch {
      return undefined; // a torn write: solve again
    }
  }

  put(key: string, rec: EvalRecord): void {
    const p = this.path(key);
    mkdirSync(join(this.dir, key.slice(0, 2)), { recursive: true });
    const tmp = `${p}.${process.pid}.tmp`;
    writeFileSync(tmp, JSON.stringify(rec, roundFloats));
    renameSync(tmp, p);
  }
}

/** Keep cached floats to 7 significant digits: far below any score or beamwidth tolerance, half the bytes. */
function roundFloats(_k: string, v: unknown): unknown {
  return typeof v === "number" && !Number.isInteger(v) && Number.isFinite(v) ? Number(v.toPrecision(7)) : v;
}
