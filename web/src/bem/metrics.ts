// Directivity metrics and the "does it sound decent?" score: a line-for-line
// port of python/waveopt_studio/metrics.py for the in-browser solver. Keep the
// two in step (web/tests/parity.test.ts compares them on a fixture).

export const P_REF = 20e-6;
export const F_TOP = 16500.0;
export const RHO_C = 1.21 * 343.0;

export type Cx = [number, number];

export function splOf(p: Cx): number {
  return 20 * Math.log10(Math.max(Math.hypot(p[0], p[1]), 1e-30) / P_REF);
}

const median = (a: number[]): number => {
  const s = [...a].sort((x, y) => x - y);
  const n = s.length;
  return n % 2 ? s[(n - 1) / 2] : 0.5 * (s[n / 2 - 1] + s[n / 2]);
};
const mean = (a: number[]): number => a.reduce((s, x) => s + x, 0) / a.length;
const std = (a: number[]): number => {
  const m = mean(a);
  return Math.sqrt(mean(a.map((x) => (x - m) ** 2)));
};
const clip = (x: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, x));
/** First index of the sample nearest `a` (np.argmin semantics). */
const nearest = (angles: number[], a: number): number => {
  let best = 0;
  for (let i = 1; i < angles.length; i++) if (Math.abs(angles[i] - a) < Math.abs(angles[best] - a)) best = i;
  return best;
};

/** Energy average of dB curves (rows), per column. */
export function energyMeanDb(curves: number[][], weights?: number[]): number[] {
  const w = weights ?? curves.map(() => 1);
  const ws = w.reduce((s, x) => s + x, 0);
  return curves[0].map((_, j) => 10 * Math.log10(curves.reduce((s, c, i) => s + 10 ** (c[j] / 10) * w[i], 0) / ws));
}

export function normalized(splDb: number[][], angles: number[]): number[][] {
  const i0 = nearest(angles, 0);
  return splDb.map((row) => row.map((v) => v - row[i0]));
}

/** Signed −6 dB crossing (deg) walking from 0° in direction `dir`; ±180 when none. */
function edgeAngle(row: number[], angles: number[], level: number, dir: number): number {
  let i = nearest(angles, 0);
  while (i + dir >= 0 && i + dir < angles.length) {
    const j = i + dir;
    if (row[j] <= level) {
      const t = row[j] === row[i] ? 0 : (level - row[i]) / (row[j] - row[i]);
      return angles[i] + t * (angles[j] - angles[i]);
    }
    i = j;
  }
  return dir * 180.0;
}

/** −6 dB beamwidth (deg): first crossings walking outward from 0°. */
export function beamwidth(row: number[], angles: number[], level = -6.0): number {
  return Math.abs(edgeAngle(row, angles, level, +1)) + Math.abs(edgeAngle(row, angles, level, -1));
}

/** Signed −6 dB edges (deg) [negative side, positive side]. On the vertical
 *  arc that is [down, up]; the beam aims at their mean. */
export function beamEdges(row: number[], angles: number[], level = -6.0): [number, number] {
  return [edgeAngle(row, angles, level, -1), edgeAngle(row, angles, level, +1)];
}

export function controlBand(freqs: number[], bw: number[], tol = 0.22): [number, number] {
  const n = freqs.length;
  let bestLo = n - 1;
  for (let lo = n - 1; lo >= 0; lo--) {
    const band = bw.slice(lo);
    const med = median(band);
    if (band.every((b) => Math.abs(b / med - 1) <= tol)) bestLo = lo;
    else break;
  }
  return [freqs[bestLo], median(bw.slice(bestLo))];
}

export function controlFraction(freqs: number[], bw: number[], fLo = 1000.0, fHi = F_TOP): number {
  const idx = freqs.map((f, i) => [f, i] as const).filter(([f]) => f >= fLo && f <= fHi).map(([, i]) => i);
  if (idx.length < 2) return NaN;
  const ref = freqs.map((f, i) => [f, i] as const).filter(([f]) => f >= 2000.0 && f <= fHi).map(([, i]) => bw[i]);
  const med = median(ref.length >= 2 ? ref : idx.map((i) => bw[i]));
  const wIn = idx.map((i) => clip(1 - (Math.abs(bw[i] / med - 1) - 0.1) / 0.2, 0, 1));
  const lf = idx.map((i) => Math.log(freqs[i]));
  const edges = [lf[0], ...lf.slice(1).map((x, k) => 0.5 * (x + lf[k])), lf[lf.length - 1]];
  const span = edges.slice(1).map((e, k) => e - edges[k]);
  const tot = span.reduce((s, x) => s + x, 0);
  return wIn.reduce((s, w, k) => s + w * span[k], 0) / tot;
}

export function reboundDb(row: number[], angles: number[], floor = -15.0): number {
  const i0 = nearest(angles, 0);
  let worst = 0.0;
  for (const dir of [+1, -1]) {
    let runningMin = 0.0;
    let i = i0;
    while (i + dir >= 0 && i + dir < angles.length && Math.abs(angles[i + dir]) <= 90.0) {
      i += dir;
      const val = row[i];
      if (runningMin < floor) break;
      worst = Math.max(worst, val - runningMin);
      runningMin = Math.min(runningMin, val);
    }
  }
  return worst;
}

function soundPowerWeights(thetaDeg: number[], step: number): number[] {
  const h = ((step * Math.PI) / 180) / 2;
  return thetaDeg.map((td) => {
    const t = (td * Math.PI) / 180;
    return Math.cos(clip(t - h, 0, Math.PI)) - Math.cos(clip(t + h, 0, Math.PI));
  });
}

export function spinorama(sh: number[][], sv: number[][], ang: number[]): Record<string, number[]> {
  const col = (m: number[][], a: number) => {
    const i = nearest(ang, a);
    return m.map((r) => r[i]);
  };
  const h = (a: number) => col(sh, a);
  const v = (a: number) => col(sv, a);
  const on = h(0);
  const lw = energyMeanDb([on, v(10), v(-10), h(10), h(-10), h(20), h(-20), h(30), h(-30)]);
  const floor = energyMeanDb([v(-20), v(-30), v(-40)]);
  const ceiling = energyMeanDb([v(40), v(50), v(60)]);
  const front = energyMeanDb([on, h(10), h(-10), h(20), h(-20), h(30), h(-30)]);
  const side = energyMeanDb([40, 50, 60, 70, 80, -40, -50, -60, -70, -80].map(h));
  const rear = energyMeanDb([90, -90, 100, -100, 110, -110, 120, -120, 130, -130, 140, -140, 150, -150, 160, -160, 170, -170, 180].map(h));
  const er = energyMeanDb([floor, ceiling, front, side, rear]);
  const step = median(ang.slice(1).map((a, i) => a - ang[i]));
  const theta = ang.map(Math.abs);
  const w = soundPowerWeights(theta, step).map((x, i) => (theta[i] > 0 && theta[i] < 180 ? x / 2 : x));
  const wSum = w.reduce((s, x) => s + x, 0);
  const sp = sh.map((rh, f) => {
    let lin = 0;
    for (let i = 0; i < w.length; i++) lin += 10 ** (rh[i] / 10) * w[i] + 10 ** (sv[f][i] / 10) * w[i];
    return 10 * Math.log10(lin / (2 * wSum));
  });
  const pir = lw.map((x, i) => 10 * Math.log10(0.12 * 10 ** (x / 10) + 0.44 * 10 ** (er[i] / 10) + 0.44 * 10 ** (sp[i] / 10)));
  return {
    on_axis: on,
    listening_window: lw,
    early_reflections: er,
    sound_power: sp,
    pir,
    spdi: lw.map((x, i) => x - sp[i]),
    erdi: lw.map((x, i) => x - er[i]),
  };
}

/** Least-squares quadratic fit (np.polyfit(x, y, 2)), evaluated at x. */
function quadFit(x: number[], y: number[]): number[] {
  const xm = mean(x);
  const u = x.map((v) => v - xm);
  // Normal equations on centred x: [n Σu Σu²; Σu Σu² Σu³; Σu² Σu³ Σu⁴] c = [Σy Σuy Σu²y].
  const S = (k: number) => u.reduce((s, v) => s + v ** k, 0);
  const T = (k: number) => u.reduce((s, v, i) => s + v ** k * y[i], 0);
  const A = [
    [S(0), S(1), S(2)],
    [S(1), S(2), S(3)],
    [S(2), S(3), S(4)],
  ];
  const b = [T(0), T(1), T(2)];
  // Gaussian elimination with partial pivoting (3×3).
  for (let c = 0; c < 3; c++) {
    let p = c;
    for (let r = c + 1; r < 3; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    [A[c], A[p]] = [A[p], A[c]];
    [b[c], b[p]] = [b[p], b[c]];
    for (let r = c + 1; r < 3; r++) {
      const k = A[r][c] / A[c][c];
      for (let j = c; j < 3; j++) A[r][j] -= k * A[c][j];
      b[r] -= k * b[c];
    }
  }
  const coef = [0, 0, 0];
  for (let r = 2; r >= 0; r--) {
    let s = b[r];
    for (let j = r + 1; j < 3; j++) s -= A[r][j] * coef[j];
    coef[r] = s / A[r][r];
  }
  return u.map((v) => coef[0] + coef[1] * v + coef[2] * v * v);
}

/** RMS deviation from a quadratic fit in log2(f). */
function roughness(freqs: number[], y: number[], fLo: number, fHi: number): number {
  const idx = freqs.map((f, i) => [f, i] as const).filter(([f]) => f >= fLo && f <= fHi).map(([, i]) => i);
  if (idx.length < 5) return NaN;
  const x = idx.map((i) => Math.log2(freqs[i]));
  const ym = idx.map((i) => y[i]);
  const fit = quadFit(x, ym);
  return Math.sqrt(mean(ym.map((v, k) => (v - fit[k]) ** 2)));
}

function ramp(x: number, good: number, bad: number): number {
  if (!Number.isFinite(x)) return 0.5;
  return clip((x - bad) / (good - bad), 0, 1);
}

/** Python's `f"{x:.Nf}"`. */
const f = (x: number, n = 0) => x.toFixed(n);

export interface PolarInput {
  freqs: number[];
  angles: number[];
  /** SPL (dB) on the horizontal / vertical arcs, one row per frequency. */
  splH: number[][];
  splV: number[][];
  /** Radiation impedance (N s/m) per frequency; NaN when unknown. */
  z: Cx[];
  throatAreaM2: number;
}

/** `fTop`: top of the judged band (lens tiers stop at 5 or 8 kHz). */
export function analyze(input: PolarInput, fTop = F_TOP): any {
  const order = input.freqs.map((_, i) => i).sort((a, b) => input.freqs[a] - input.freqs[b]);
  const fq = order.map((i) => input.freqs[i]);
  const sh = order.map((i) => input.splH[i]);
  const sv = order.map((i) => input.splV[i]);
  const z = order.map((i) => input.z[i]);
  const ang = input.angles;
  const nh = normalized(sh, ang);
  const nv = normalized(sv, ang);
  const bwH = nh.map((r) => beamwidth(r, ang));
  const bwV = nv.map((r) => beamwidth(r, ang));
  const bandIdx = fq.map((x, i) => [x, i] as const).filter(([x]) => x <= fTop).map(([, i]) => i);
  const [fcH, medH] = controlBand(bandIdx.map((i) => fq[i]), bandIdx.map((i) => bwH[i]));
  const [fcV, medV] = controlBand(bandIdx.map((i) => fq[i]), bandIdx.map((i) => bwV[i]));
  // Vertical −6 dB edges: a defined-coverage horn aims off axis. Fixed
  // 1.5 kHz–F_TOP band (as for constancy): above the control band a narrow
  // throat often pulls the beam back on axis.
  const edgesV = nv.map((r) => beamEdges(r, ang));
  const bandV = bandIdx.filter((i) => fq[i] >= 1500.0);
  const medEdgesV = [median(bandV.map((i) => edgesV[i][0])), median(bandV.map((i) => edgesV[i][1]))];

  const bandStd = (bw: number[]) => {
    const m = fq.map((x, i) => [x, i] as const).filter(([x]) => x >= 1500.0 && x <= fTop).map(([, i]) => Math.log2(bw[i]));
    return m.length >= 3 ? std(m) : NaN;
  };
  const stdH = bandStd(bwH);
  const stdV = bandStd(bwV);
  const rebH = nh.map((r) => reboundDb(r, ang));
  const rebV = nv.map((r) => reboundDb(r, ang));
  const hfLo = Math.max(1000.0, Math.min(fcH, fcV));
  const hf = fq.map((x, i) => [x, i] as const).filter(([x]) => x >= hfLo && x <= fTop).map(([, i]) => i);
  const lobing = hf.length ? mean(hf.map((i) => Math.max(rebH[i], rebV[i]))) : NaN;
  const near = ang.map((a, i) => [a, i] as const).filter(([a]) => Math.abs(a) <= 30).map(([, i]) => i);
  const onaxisDip = fq.map((_, k) => Math.max(...near.map((i) => nh[k][i]), ...near.map((i) => nv[k][i])));
  const worstDip = hf.length ? Math.max(...hf.map((i) => onaxisDip[i])) : 0.0;

  const spin = spinorama(sh, sv, ang);
  const diRough = roughness(fq, spin.spdi, 1000.0, 16000.0);

  const zNorm = z.map(([re, im]) => [re / (RHO_C * input.throatAreaM2), im / (RHO_C * input.throatAreaM2)] as Cx);
  const zRough = roughness(fq, zNorm.map((c) => c[0]), 1000.0, 12000.0);

  const sub: Record<string, number> = {
    pattern_control: 0.5 * (controlFraction(fq, bwH, 1000.0, fTop) + controlFraction(fq, bwV, 1000.0, fTop)),
    constant_directivity: 0.5 * (ramp(stdH, 0.05, 0.35) + ramp(stdV, 0.05, 0.35)),
    lobing: ramp(lobing, 0.3, 3.0) * ramp(worstDip, 0.5, 3.0) ** 0.5,
    di_smoothness: ramp(diRough, 0.4, 2.5),
    impedance: ramp(zRough, 0.03, 0.25),
  };
  const weights: Record<string, number> = { pattern_control: 25, constant_directivity: 25, lobing: 20, di_smoothness: 15, impedance: 15 };
  const score = Object.keys(weights).reduce((s, k) => s + weights[k] * sub[k], 0);

  const bandLabel = fTop < F_TOP ? `1–${f(fTop / 1000)} kHz` : "1–16 kHz";
  const good: string[] = [];
  const bad: string[] = [];
  const pct = 100 * sub.pattern_control;
  if (sub.pattern_control > 0.75) {
    good.push(`Beamwidth stays on target over ${f(pct)}% of ${bandLabel} (strictly constant from H ${f(fcH)} Hz / V ${f(fcV)} Hz).`);
  } else {
    bad.push(`Beamwidth stays on target over only ${f(pct)}% of ${bandLabel} (strictly constant from H ${f(fcH)} Hz / V ${f(fcV)} Hz). A larger mouth or wider coverage lowers this.`);
  }
  if (sub.constant_directivity > 0.7) good.push(`Beamwidth is steady at about ${f(medH)}° H × ${f(medV)}° V.`);
  else bad.push(`Beamwidth wanders (σ log2 H ${f(stdH, 2)}, V ${f(stdV, 2)}): look for narrowing or waistbanding in the beamwidth plot.`);
  if (sub.lobing < 0.6) {
    let msg = `Off-axis lobing/fingering averages ${f(lobing, 1)} dB`;
    if (worstDip > 1.0) msg += `, and the response is ${f(worstDip, 1)} dB louder off-axis than on-axis at some frequencies`;
    bad.push(msg + ". Sharp creases, a short termination or an abrupt morph are typical causes.");
  } else {
    good.push("Polars fall off cleanly with little lobing.");
  }
  if (Number.isFinite(diRough)) (sub.di_smoothness > 0.7 ? good : bad).push(`DI ripple ${f(diRough, 1)} dB RMS (${bandLabel}).`);
  if (Number.isFinite(zRough)) {
    (sub.impedance > 0.7 ? good : bad).push(
      `Throat impedance ripple ${f(zRough, 2)} (normalized Re, RMS), which indicates ${sub.impedance > 0.7 ? "low" : "noticeable"} mouth reflections.`,
    );
  }
  const above = fq.map((x, i) => [x, i] as const).filter(([x]) => x > fTop).map(([, i]) => i);
  if (above.length) {
    const top = [Math.min(...above.map((i) => bwH[i])), Math.min(...above.map((i) => bwV[i]))];
    if (Math.min(...top) < 0.7 * Math.min(medH, medV)) {
      bad.push(`Above ${f(fTop / 1000, 1)} kHz the beam narrows to ${f(top[0])}° H / ${f(top[1])}° V (throat-limited; often acceptable).`);
    }
  }
  const verdict = score >= 80 ? "Excellent" : score >= 65 ? "Good" : score >= 50 ? "Fair" : "Problematic";
  return {
    freqs: fq,
    angles: ang,
    spl_h: sh,
    spl_v: sv,
    norm_h: nh,
    norm_v: nv,
    beamwidth_h: bwH,
    beamwidth_v: bwV,
    pattern_control_hz: [fcH, fcV],
    median_beamwidth: [medH, medV],
    beam_edges_v: edgesV,
    median_beam_edges_v: medEdgesV,
    lobing_db: lobing,
    onaxis_dip_db: worstDip,
    spin,
    impedance_norm: { re: zNorm.map((c) => c[0]), im: zNorm.map((c) => c[1]) },
    subscores: sub,
    weights,
    score: Math.round(score * 10) / 10,
    verdict,
    notes_good: good,
    notes_bad: bad,
  };
}
