// Polar text exports in Boundary Lab's format (also read by REW and
// VituixCAD): one file per angle, "H 10.txt" / "V -20.txt", with
// tab-separated frequency (Hz), SPL (dB) and phase (deg). SPL and phase are
// relative to the reference angle of the same arc. Pure (no DOM).

import { strToU8, zipSync } from "fflate";
import type { Cx } from "./bem/metrics";

/** Boundary Lab's default normalization angle (deg). */
export const POLAR_REF_DEG = 10;

export interface PolarRow {
  freq: number;
  p_h?: Cx[];
  p_v?: Cx[];
}

/** Every row carries complex pressure, so SPL and phase can be written. */
export function canExportPolars(rows: PolarRow[]): boolean {
  return rows.length > 0 && rows.every((r) => r.p_h && r.p_v);
}

function relative(p: Cx, ref: Cx): [db: number, deg: number] {
  // p · conj(ref) has the phase of p / ref.
  const re = p[0] * ref[0] + p[1] * ref[1];
  const im = p[1] * ref[0] - p[0] * ref[1];
  return [20 * Math.log10(Math.hypot(p[0], p[1]) / Math.hypot(ref[0], ref[1])), (Math.atan2(im, re) * 180) / Math.PI];
}

/** toFixed without "-0.000". */
const fixed = (x: number, digits: number) => {
  const s = x.toFixed(digits);
  return Number(s) === 0 ? (0).toFixed(digits) : s;
};

/** File name → contents for both arcs, frequencies ascending. */
export function polarFiles(rows: PolarRow[], angles: number[], refDeg = POLAR_REF_DEG): Record<string, string> {
  if (!canExportPolars(rows)) throw new Error("this run has no complex pressure to export");
  const ref = angles.findIndex((a) => Math.abs(a - refDeg) < 1e-6);
  if (ref < 0) throw new Error(`no ${refDeg}° sample on the arcs`);
  const sorted = [...rows].sort((a, b) => a.freq - b.freq);
  const files: Record<string, string> = {};
  for (const [plane, key] of [["H", "p_h"], ["V", "p_v"]] as const) {
    angles.forEach((angle, i) => {
      files[`${plane} ${Number(angle.toFixed(6))}.txt`] = sorted
        .map((r) => {
          const [db, deg] = relative(r[key]![i], r[key]![ref]);
          return `${r.freq.toFixed(6)}\t${fixed(db, 3)}\t${fixed(deg, 3)}\n`;
        })
        .join("");
    });
  }
  return files;
}

export function polarZip(files: Record<string, string>): Uint8Array {
  return zipSync(Object.fromEntries(Object.entries(files).map(([name, text]) => [name, strToU8(text)])));
}
