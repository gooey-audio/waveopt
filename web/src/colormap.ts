// Perceptually ordered colour ramp (viridis-like, sampled at 9 stops) for
// heat maps, plus helpers for a dB window and a CSS legend gradient.

const STOPS: [number, number, number][] = [
  [0.267, 0.005, 0.329],
  [0.283, 0.141, 0.458],
  [0.254, 0.265, 0.53],
  [0.207, 0.372, 0.553],
  [0.164, 0.471, 0.558],
  [0.128, 0.567, 0.551],
  [0.135, 0.659, 0.518],
  [0.478, 0.821, 0.318],
  [0.993, 0.906, 0.144],
];

/** RGB (0..1) at t in 0..1 (clamped). */
export function colorAt(t: number): [number, number, number] {
  const x = Math.min(1, Math.max(0, Number.isFinite(t) ? t : 0)) * (STOPS.length - 1);
  const i = Math.min(STOPS.length - 2, Math.floor(x));
  const f = x - i;
  const a = STOPS[i], b = STOPS[i + 1];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

export function cssGradient(direction = "to right"): string {
  const stops = STOPS.map((c, i) => `rgb(${c.map((v) => Math.round(v * 255)).join(",")}) ${(i / (STOPS.length - 1)) * 100}%`);
  return `linear-gradient(${direction}, ${stops.join(", ")})`;
}

/** Position of `db` in the window [top − span, top]. */
export function dbWindow(db: number, top: number, span = 40): number {
  return (db - (top - span)) / span;
}
