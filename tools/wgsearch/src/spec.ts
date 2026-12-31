// Search specs: families, unit-cube knobs, design construction and validity.

import { ensureHornCli } from "./source.ts";
import type { Design } from "./types.ts";

/** [dotted path (or a derived name such as "aspect"), low, high]. */
export type Knob = [string, number, number];

export interface Family {
  name: string;
  blurb: string;
  knobs: Knob[];
  rim: Record<string, unknown>;
}

export interface Spec {
  id: string;
  title: string;
  target: { h_deg: number; v_deg: number; band_hz: [number, number] };
  families: Record<string, Family>;
  commonKnobs: Knob[];
  buildDesign(fam: string, values: Record<string, number>): Design;
  reasons(d: Design): string[];
  domes: { low: number; high: number; reference: number };
}

export function knobsFor(spec: Spec, fam: string): Knob[] {
  return [...spec.commonKnobs, ...spec.families[fam]!.knobs];
}

/** Unit-cube point → knob values. */
export function valuesOf(knobs: Knob[], u: number[]): Record<string, number> {
  return Object.fromEntries(knobs.map(([k, lo, hi], i) => [k, round(lo + u[i]! * (hi - lo), 5)]));
}

export function round(x: number, digits: number): number {
  const s = 10 ** digits;
  return Math.round(x * s) / s;
}

export function setPath(obj: Record<string, any>, path: string, value: unknown): void {
  const parts = path.split(".");
  let o = obj;
  for (const p of parts.slice(0, -1)) o = o[p] ??= {};
  o[parts.at(-1)!] = value;
}

export interface Finding {
  level: "error" | "warn" | "info";
  code: string;
  message: string;
}

/** `horn-cli wg check`: WaveOpt's instant checks (geometry, baffle fit, printability). */
export function checkDesign(d: Design): Finding[] {
  const p = Bun.spawnSync([ensureHornCli(), "wg", "check", "-"], { stdin: Buffer.from(JSON.stringify(d)), stdout: "pipe", stderr: "pipe" });
  if (p.exitCode !== 0) return [{ level: "error", code: "check", message: p.stderr.toString().trim().split("\n").at(-1) ?? "check failed" }];
  return JSON.parse(p.stdout.toString()).findings as Finding[];
}

// ------------------------------------------------------------- sampling
/** Seeded PRNG (mulberry32). */
export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Latin hypercube: n points in [0,1]^d, one per stratum in every dimension. */
export function latinHypercube(n: number, d: number, rand: () => number): number[][] {
  const cols = Array.from({ length: d }, () => {
    const perm = Array.from({ length: n }, (_, i) => i);
    for (let i = n - 1; i > 0; i--) {
      const j = Math.floor(rand() * (i + 1));
      [perm[i], perm[j]] = [perm[j]!, perm[i]!];
    }
    return perm.map((p) => (p + rand()) / n);
  });
  return Array.from({ length: n }, (_, i) => cols.map((c) => c[i]!));
}
