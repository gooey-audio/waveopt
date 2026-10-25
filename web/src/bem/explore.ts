// "Suggest tweaks" in the browser: port of python/waveopt_studio/explore.py.
// A short coordinate search on acoustic profile parameters, each candidate a
// Quick-tier solve, then the best few confirmed on the Full tier. Reports the
// same summary shape as the server's /api/explore/{id}.

import { fmtG } from "./pipeline";
import { Cancelled } from "./pool";
import { scoreLocal } from "./local_job";

type Knob = [path: string, step: number, min: number, max: number];

const KNOBS: Knob[] = [
  ["profile.guide_fraction", 0.06, 0.45, 1.0],
  ["profile.term_s", 0.15, 0.0, 1.6],
  ["profile.term_n", 1.0, 1.5, 10.0],
  ["profile.os_k", 0.4, 0.3, 5.0],
  ["morph.rate", 1.0, 0.8, 10.0],
];
const THROAT_KNOB: Knob = ["throat.angle_deg", 4.0, 0.0, 20.0];
const MANUAL_KNOBS: Knob[] = [
  ["profile.coverage_h_deg", 6.0, 30.0, 160.0],
  ["profile.coverage_v_deg", 6.0, 30.0, 160.0],
];

function get(d: any, path: string): number {
  for (const k of path.split(".")) d = d[k];
  return d;
}

function put(d: any, path: string, v: number) {
  const keys = path.split(".");
  for (const k of keys.slice(0, -1)) d = d[k];
  d[keys[keys.length - 1]] = v;
}

function knobsFor(design: any, varyThroat: boolean): Knob[] {
  let ks = [...KNOBS, ...(varyThroat ? [THROAT_KNOB] : [])];
  if (design.profile?.coverage_mode === "manual") ks = [...ks.filter((k) => k[0] !== "profile.guide_fraction"), ...MANUAL_KNOBS];
  (design.creases ?? []).forEach((c: any, i: number) => {
    ks.push([`creases.${i}.amplitude_deg`, Math.max(1.0, 0.3 * Math.abs(c.amplitude_deg ?? 0)), -30.0, 30.0]);
  });
  return ks;
}

interface Candidate {
  design: any;
  score: number;
  changes: string[];
  full_score?: number | null;
}

export class LocalExploration {
  state: "running" | "done" | "cancelled" | "error" = "running";
  message = "";
  evaluated = 0;
  budget: number;
  candidates: Candidate[] = [];
  bestScore: number | null = null;
  baseScore: number | null = null;
  baseFull: number | null = null;
  private ctl = new AbortController();
  private started = performance.now();
  private base: any;

  constructor(design: any, private rounds: number, private varyThroat: boolean, private onUpdate: () => void) {
    if (typeof design.reference === "string") throw new Error("reference horns are fixed geometry; nothing to tweak");
    this.base = structuredClone(design);
    this.budget = 1 + rounds * 2 * knobsFor(design, varyThroat).length;
  }

  start(): this {
    this.run().finally(() => this.onUpdate());
    return this;
  }

  cancel() {
    this.ctl.abort();
  }

  summary() {
    const top = [...this.candidates].sort((a, b) => -(a.full_score ?? -1) + (b.full_score ?? -1) || b.score - a.score).slice(0, 6);
    return {
      id: "browser",
      state: this.state,
      message: this.message,
      evaluated: this.evaluated,
      budget: this.budget,
      base_score: this.baseScore,
      base_full: this.baseFull,
      best_score: this.bestScore,
      elapsed_s: Math.round((performance.now() - this.started) / 100) / 10,
      top,
    };
  }

  private async score(design: any, tier = "quick"): Promise<number | null> {
    const s = await scoreLocal(design, tier, this.ctl.signal);
    this.evaluated++;
    this.onUpdate();
    return s;
  }

  private async run() {
    try {
      this.message = "Scoring the current design";
      this.onUpdate();
      let cur = structuredClone(this.base);
      let curScore = await this.score(cur);
      if (curScore === null) throw new Error("baseline simulation failed");
      this.baseScore = this.bestScore = curScore;
      const steps = Object.fromEntries(knobsFor(cur, this.varyThroat).map((k) => [k[0], k[1]]));
      for (let r = 0; r < this.rounds; r++) {
        let improved = false;
        for (const [path, , lo, hi] of knobsFor(cur, this.varyThroat)) {
          let bestLocal: [number, any] | null = null;
          for (const sign of [+1, -1]) {
            const cand = structuredClone(cur);
            const v0 = get(cand, path);
            const v = Math.min(hi, Math.max(lo, Math.round((v0 + sign * steps[path]) * 1e4) / 1e4));
            if (v === v0) {
              this.evaluated++;
              continue;
            }
            put(cand, path, v);
            this.message = `Round ${r + 1}: ${path} ${fmtG(v0)} → ${fmtG(v)}`;
            this.onUpdate();
            const s = await this.score(cand);
            if (s === null) continue;
            this.candidates.push({ design: cand, score: s, changes: this.diff(this.base, cand) });
            if (s > (bestLocal ? bestLocal[0] : curScore) + 0.3) bestLocal = [s, cand];
          }
          if (bestLocal) {
            [curScore, cur] = bestLocal;
            this.bestScore = Math.max(this.bestScore ?? 0, curScore);
            improved = true;
          }
        }
        if (!improved) for (const k in steps) steps[k] *= 0.5;
      }
      // Confirm the best few on the Full tier (denser frequencies catch bumps
      // the 16-frequency Quick sweep can miss); rank by that.
      this.budget += 4;
      this.message = "Confirming the best variants on the Full tier";
      this.baseFull = await this.score(this.base, "full");
      const top = [...this.candidates].sort((a, b) => b.score - a.score).slice(0, 3);
      for (const c of top) c.full_score = await this.score(c.design, "full");
      this.state = "done";
      const bestFull = Math.max(0, ...top.map((c) => c.full_score ?? 0));
      this.message = `Best ${this.bestScore!.toFixed(0)} quick / ${bestFull.toFixed(0)} full vs ${this.baseScore.toFixed(0)} / ${(this.baseFull ?? 0).toFixed(0)} now`;
    } catch (e: any) {
      if (e instanceof Cancelled) {
        this.state = "cancelled";
        this.message = "Stopped";
      } else {
        this.state = "error";
        this.message = String(e?.message ?? e);
      }
    }
  }

  private diff(base: any, cand: any): string[] {
    const out: string[] = [];
    for (const [path] of knobsFor(base, this.varyThroat)) {
      const a = get(base, path);
      const b = get(cand, path);
      if (Math.abs(a - b) > 1e-9) out.push(`${path.split(".").pop()} ${fmtG(a)} → ${fmtG(b)}`);
    }
    return out;
  }
}
