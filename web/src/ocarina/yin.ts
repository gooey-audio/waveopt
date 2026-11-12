// YIN pitch detector (de Cheveigné & Kawahara 2002) with parabolic
// interpolation: a pure function so it can be tested off the audio graph.

export interface Pitch {
  hz: number;
  /** 1 − aperiodicity at the chosen lag: near 1 for a clean tone. */
  clarity: number;
}

/** Fundamental of `buf` (mono samples at `rate` Hz) between fMin and fMax, or null. */
export function yin(buf: Float32Array, rate: number, fMin = 150, fMax = 2500, threshold = 0.12): Pitch | null {
  const tauMin = Math.max(2, Math.floor(rate / fMax));
  const tauMax = Math.min(Math.floor(buf.length / 2), Math.ceil(rate / fMin));
  if (tauMax <= tauMin + 2) return null;
  const w = buf.length - tauMax;
  // Difference function d(τ) and its cumulative mean normalisation d'(τ).
  const d = new Float32Array(tauMax + 1);
  for (let tau = 1; tau <= tauMax; tau++) {
    let s = 0;
    for (let i = 0; i < w; i++) {
      const x = buf[i] - buf[i + tau];
      s += x * x;
    }
    d[tau] = s;
  }
  const dn = new Float32Array(tauMax + 1);
  dn[0] = 1;
  let run = 0;
  for (let tau = 1; tau <= tauMax; tau++) {
    run += d[tau];
    dn[tau] = run > 0 ? (d[tau] * tau) / run : 1;
  }
  let tau = -1;
  for (let t = tauMin; t <= tauMax; t++) {
    if (dn[t] < threshold) {
      while (t + 1 <= tauMax && dn[t + 1] < dn[t]) t++;
      tau = t;
      break;
    }
  }
  if (tau < 0) {
    // No dip under the threshold: take the global minimum if it is clear enough.
    let best = tauMin;
    for (let t = tauMin; t <= tauMax; t++) if (dn[t] < dn[best]) best = t;
    if (dn[best] > 0.3) return null;
    tau = best;
  }
  // Parabolic interpolation around the minimum.
  let t = tau;
  if (tau > 1 && tau < tauMax) {
    const a = dn[tau - 1], b = dn[tau], c = dn[tau + 1];
    const den = a - 2 * b + c;
    if (den > 0) t = tau + (0.5 * (a - c)) / den;
  }
  return { hz: rate / t, clarity: 1 - dn[tau] };
}

/** Cents of `f` above `ref`. */
export const cents = (f: number, ref: number) => 1200 * Math.log2(f / ref);

/** Median of a list (NaN when empty). */
export function median(xs: number[]): number {
  if (!xs.length) return NaN;
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : 0.5 * (s[m - 1] + s[m]);
}

/**
 * Steady-note detector: feed pitches as they arrive; once the last `window`
 * seconds hold within `spread` cents, `steady()` returns their median.
 */
export class SteadyNote {
  private hist: { t: number; hz: number }[] = [];
  constructor(private window = 0.6, private spread = 12) {}
  push(t: number, hz: number | null) {
    if (hz === null) {
      this.hist = [];
      return;
    }
    this.hist.push({ t, hz });
    while (this.hist.length && this.hist[0].t < t - this.window - 0.2) this.hist.shift();
  }
  steady(): number | null {
    const h = this.hist;
    if (h.length < 4 || h[h.length - 1].t - h[0].t < this.window) return null;
    const m = median(h.map((p) => p.hz));
    const dev = Math.max(...h.map((p) => Math.abs(cents(p.hz, m))));
    return dev <= this.spread ? m : null;
  }
  reset() {
    this.hist = [];
  }
}
