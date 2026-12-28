// Progress of a browser sweep between results. A worker is blocked inside wasm
// for a whole frequency (minutes on fine meshes) and cannot report from there,
// so partial progress is an estimate: a cost model gives the relative cost of
// each frequency, and finished ones calibrate it to this device.

/** Rough seconds for one frequency: assembly (~n², dearer at high frequency) plus dense LU (~n³). */
export function solveCost(unknowns: number, freq: number): number {
  return unknowns ** 2 * (0.5e-6 + 2.5e-6 * Math.min(1, freq / 20000)) + 0.8e-10 * unknowns ** 3;
}

/** Share of a solve done after `x` = elapsed / expected: linear, then easing so an overrun never reads as finished. */
export function partial(x: number): number {
  return x < 0.8 ? Math.max(0, x) : Math.min(0.97, 1 - 0.2 * Math.exp(-(x - 0.8) / 0.2));
}

export interface SweepState {
  /** Estimated share of the whole sweep, never decreasing. */
  frac: number;
  done: number;
  total: number;
  /** Frequencies being solved now, lowest first. */
  active: number[];
  /** Workers in use (0 while queued behind another job). */
  workers: number;
  elapsed_s: number;
  /** Null until a finished frequency has calibrated the estimate. */
  eta_s: number | null;
  /** A solve has taken over 3× its calibrated estimate. */
  slow: boolean;
}

export class SweepProgress {
  private started = new Map<number, number>();
  private finished = new Set<number>();
  private rates: number[] = [];
  private workers = 0;
  private best = 0;

  /** Times are in ms, from any one clock. */
  constructor(private unknowns: number, private freqs: number[], private t0: number) {}

  setWorkers(n: number) {
    this.workers = n;
  }

  start(freq: number, now: number) {
    this.started.set(freq, now);
  }

  finish(freq: number, now: number) {
    const t = this.started.get(freq);
    if (t !== undefined) this.rates.push((now - t) / 1000 / solveCost(this.unknowns, freq));
    this.started.delete(freq);
    this.finished.add(freq);
  }

  state(now: number): SweepState {
    const sorted = [...this.rates].sort((a, b) => a - b);
    const rate = sorted.length ? sorted[sorted.length >> 1] : 1;
    let all = 0, spent = 0, longest = 0, slow = false;
    for (const f of this.freqs) {
      const cost = solveCost(this.unknowns, f) * rate;
      all += cost;
      const t = this.started.get(f);
      if (this.finished.has(f)) spent += cost;
      else if (t !== undefined) {
        const x = (now - t) / 1000 / cost;
        const p = partial(x);
        spent += cost * p;
        longest = Math.max(longest, cost * (1 - p));
        slow ||= sorted.length > 0 && x > 3;
      }
    }
    this.best = Math.max(this.best, all > 0 ? spent / all : 0);
    return {
      frac: this.best,
      done: this.finished.size,
      total: this.freqs.length,
      active: [...this.started.keys()].sort((a, b) => a - b),
      workers: this.workers,
      elapsed_s: (now - this.t0) / 1000,
      eta_s: sorted.length ? Math.max(longest, (all - spent) / Math.max(1, this.workers)) : null,
      slow,
    };
  }
}

/** 8 → "8 s", 83 → "1 min 23 s", 5000 → "1 h 23 min". */
export function fmtDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

/** One line under the progress bar. */
export function sweepMessage(s: SweepState, fmtHz: (f: number) => string): string {
  const time = `${fmtDuration(s.elapsed_s)} elapsed`;
  if (!s.workers) return `Waiting for the solver · ${time}`;
  if (!s.active.length && !s.done) return `Preparing ${s.workers} solver${s.workers > 1 ? "s" : ""} · ${time}`;
  const parts = [`${s.done}/${s.total} frequencies`];
  if (s.active.length) {
    const shown = s.active.slice(0, 3).map((f) => `${fmtHz(f)} Hz`).join(", ");
    parts.push(`solving ${shown}${s.active.length > 3 ? ` +${s.active.length - 3}` : ""}`);
  }
  parts.push(time);
  if (s.slow) parts.push("slower than expected, still solving");
  else if (s.eta_s !== null && s.done < s.total) parts.push(`~${fmtDuration(s.eta_s)} left`);
  return parts.join(" · ");
}
