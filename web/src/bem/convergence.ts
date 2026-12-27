// Polar helpers and the mesh-convergence comparison: how much the results
// move between two runs of one design at different mesh densities.

export interface FreqRow {
  freq: number;
  spl_h: number[];
  spl_v: number[];
  z_norm: [number, number] | null;
  /** Complex pressure on the arcs (Pa, exp(+iωt)), for polar exports. */
  p_h?: [number, number][];
  p_v?: [number, number][];
}

/** Angles of the −6 dB (or `level`) points either side of on-axis; NaN where the level is never reached. */
export function beamEdges(row: number[], angles: number[], level = -6): [number, number] {
  const i0 = angles.indexOf(0) >= 0 ? angles.indexOf(0) : Math.floor(angles.length / 2);
  const edge = (dir: number) => {
    let i = i0;
    while (i + dir >= 0 && i + dir < angles.length) {
      const j = i + dir;
      if (row[j] <= level) {
        const t = row[j] === row[i] ? 0 : (level - row[i]) / (row[j] - row[i]);
        return Math.abs(angles[i] + t * (angles[j] - angles[i]));
      }
      i = j;
    }
    return NaN;
  };
  return [edge(1), edge(-1)];
}

/** −6 dB (or `level`) full beamwidth of a normalized polar row, degrees (180 per side that never drops). */
export function beamwidth(row: number[], angles: number[], level = -6): number {
  return beamEdges(row, angles, level).reduce((s, e) => s + (Number.isNaN(e) ? 180 : e), 0);
}

export function normalize(row: number[], angles: number[]): number[] {
  const i0 = angles.indexOf(0);
  return row.map((v) => v - row[i0]);
}

export interface FreqDelta {
  freq: number;
  /** |Δ beamwidth|, degrees; NaN where either run never drops 6 dB on a side (beamwidth undefined). */
  bw_h: number;
  bw_v: number;
  /** RMS over angles of the normalized-SPL difference, dB. */
  rms_h: number;
  rms_v: number;
  /** |Δ Z| / |Z| of the finer run, or null without impedance. */
  z_rel: number | null;
}

export interface MeshDelta {
  rows: FreqDelta[];
  median_bw: number;
  max_bw: number;
  max_rms: number;
  max_rms_freq: number;
}

function median(xs: number[]): number {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** Per-frequency differences between two runs at the frequencies they share (null if none). */
export function meshDelta(a: FreqRow[], b: FreqRow[], angles: number[]): MeshDelta | null {
  const byFreq = new Map(a.map((r) => [r.freq, r]));
  const rows: FreqDelta[] = [];
  const rms = (x: number[], y: number[]) => {
    const p = normalize(x, angles);
    const q = normalize(y, angles);
    return Math.sqrt(p.reduce((s, v, i) => s + (v - q[i]) ** 2, 0) / p.length);
  };
  for (const rb of [...b].sort((x, y) => x.freq - y.freq)) {
    const ra = byFreq.get(rb.freq);
    if (!ra) continue;
    const bw = (x: number[], y: number[]) => {
      const [p, q] = [beamEdges(normalize(x, angles), angles), beamEdges(normalize(y, angles), angles)];
      return Math.abs(p[0] + p[1] - q[0] - q[1]); // NaN propagates
    };
    let z_rel: number | null = null;
    if (ra.z_norm && rb.z_norm) {
      const mag = Math.hypot(rb.z_norm[0], rb.z_norm[1]);
      if (mag > 0) z_rel = Math.hypot(ra.z_norm[0] - rb.z_norm[0], ra.z_norm[1] - rb.z_norm[1]) / mag;
    }
    rows.push({ freq: rb.freq, bw_h: bw(ra.spl_h, rb.spl_h), bw_v: bw(ra.spl_v, rb.spl_v), rms_h: rms(ra.spl_h, rb.spl_h), rms_v: rms(ra.spl_v, rb.spl_v), z_rel });
  }
  if (!rows.length) return null;
  const bws = rows.flatMap((r) => [r.bw_h, r.bw_v]).filter((x) => !Number.isNaN(x));
  let worst = rows[0];
  for (const r of rows) if (Math.max(r.rms_h, r.rms_v) > Math.max(worst.rms_h, worst.rms_v)) worst = r;
  return { rows, median_bw: bws.length ? median(bws) : NaN, max_bw: bws.length ? Math.max(...bws) : NaN, max_rms: Math.max(worst.rms_h, worst.rms_v), max_rms_freq: worst.freq };
}
