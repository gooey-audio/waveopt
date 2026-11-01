// The traditional FEM contour spectrum (blue → cyan → green → yellow → red,
// the nine legend colours of ANSYS-style result plots), sampled smoothly or
// as discrete contour bands, plus helpers for a dB window and CSS legends.

export const STOPS: [number, number, number][] = [
  [0, 0, 1],
  [0, 0.7, 1],
  [0, 1, 1],
  [0, 1, 0.7],
  [0, 1, 0],
  [0.7, 1, 0],
  [1, 1, 0],
  [1, 0.7, 0],
  [1, 0, 0],
];

/** Number of contour bands (one per legend colour). */
export const BANDS = STOPS.length;

/** RGB (0..1) at t in 0..1 (clamped); `banded` snaps to the nine legend colours. */
export function colorAt(t: number, banded = false): [number, number, number] {
  const c = Math.min(1, Math.max(0, Number.isFinite(t) ? t : 0));
  if (banded) return [...STOPS[Math.min(BANDS - 1, Math.floor(c * BANDS))]];
  const x = c * (BANDS - 1);
  const i = Math.min(BANDS - 2, Math.floor(x));
  const f = x - i;
  const a = STOPS[i], b = STOPS[i + 1];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

export function css(c: [number, number, number]): string {
  return `rgb(${c.map((v) => Math.round(v * 255)).join(",")})`;
}

export function cssGradient(direction = "to right"): string {
  return `linear-gradient(${direction}, ${STOPS.map((c, i) => `${css(c)} ${(i / (BANDS - 1)) * 100}%`).join(", ")})`;
}

/** Position of `db` in the window [top − span, top]. */
export function dbWindow(db: number, top: number, span = 36): number {
  return (db - (top - span)) / span;
}
