export type Complex = [number, number];
export interface Drive {
  input: Complex;
  gain: number;
  delayMs: number;
  phaseDeg?: number;
  muted?: boolean;
  inverted: boolean;
  filter?: Record<string, Complex>;
}
export interface Patch {
  tag: number;
  center_mm: [number, number, number];
  normal: [number, number, number];
  area_m2: number;
}
export interface Source {
  id: string;
  area_m2: number;
  tags: number[];
  patches: (Patch & { name: string })[];
}
export interface Row {
  hz: number;
  // drive, distance, plane, angle
  pressure_pa_per_m_s: Complex[][][][];
  reciprocity_relative: number[][];
  elements_per_wavelength: number;
  direct_error?: number;
}
export type Program = Record<string, Drive>;
export function multiply([a, b]: Complex, [c, d]: Complex): Complex {
  return [a * c - b * d, a * d + b * c];
}
export function velocity(d: Drive, hz: number): Complex {
  if (d.muted) return [0, 0];
  const angle = ((d.phaseDeg ?? 0) * Math.PI) / 180 - 2 * Math.PI * hz * d.delayMs * 0.001;
  const gain = 10 ** (d.gain / 20) * (d.inverted ? -1 : 1);
  const h = d.filter?.[hz] ?? [1, 0];
  return multiply(multiply(d.input, h), [gain * Math.cos(angle), gain * Math.sin(angle)]);
}
export function program(sources: Source[], inputs: Record<string, Complex>): Program {
  return Object.fromEntries(
    sources.map(({ id }) => [
      id,
      { input: [...(Object.hasOwn(inputs, id) ? inputs[id] : ([0, 0] as Complex))], gain: 0, delayMs: 0, inverted: false },
    ]),
  );
}
export function mix(columns: Complex[][], weights: Complex[]): Complex[] {
  return columns[0].map((_, i) => {
    let re = 0,
      im = 0;
    for (let j = 0; j < weights.length; j++) {
      const [a, b] = multiply(columns[j][i], weights[j]);
      re += a;
      im += b;
    }
    return [re, im];
  });
}
// E[L R*] for unit-power inputs. No phase is defined for this power result.
export function stereoPower(l: Complex, r: Complex, cross: Complex): number {
  if (Math.hypot(...cross) > 1 + 1e-12) throw new Error("Invalid coherence");
  return Math.max(0, l[0] ** 2 + l[1] ** 2 + r[0] ** 2 + r[1] ** 2 + 2 * multiply(multiply(l, [r[0], -r[1]]), cross)[0]);
}
export function db(p: number) {
  return 20 * Math.log10(Math.max(p, 1e-12));
}
export function windowStats(levels: number[], halfWidth: number) {
  const axis = (levels.length - 1) / 2;
  const centre = levels[axis];
  const window = levels.slice(axis - halfWidth, axis + halfWidth + 1);
  const min = Math.min(...window),
    max = Math.max(...window);
  return { centre, peak: max - centre, dip: min - centre, angle: window.indexOf(min) - halfWidth, span: max - min };
}
