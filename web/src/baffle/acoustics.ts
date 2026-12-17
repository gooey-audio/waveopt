import { RHO_C, splOf, type Cx } from "../bem/metrics";
import { C_SOUND, arcPoints } from "../bem/pipeline";
import type { Driver, Plane, Setup, Signal } from "./model";

const TAU = 2 * Math.PI;
const FLOW = 0.001; // 1 L/s RMS for a unit input, as in horn-cli box stereo
export const ANGLES = Array.from({ length: 181 }, (_, i) => i - 90);
export const FREQ_MIN = 100, FREQ_MAX = 4000;
export const mapFrequency = (t: number) => FREQ_MIN * (FREQ_MAX / FREQ_MIN) ** t;
export const mapFraction = (hz: number) => Math.log(hz / FREQ_MIN) / Math.log(FREQ_MAX / FREQ_MIN);

interface Component {
  pressure: Cx;
  parts: Cx[];
}
export interface Response extends Component {
  // In an RMS stereo test the main phasors carry Mid and these carry Side.
  // Independent components have no single combined phase.
  side?: Component;
  spl: number;
  // Null means no signal. The ratio is undefined when all contributions vanish.
  loss: number | null;
}

export function microphones(distance: number) {
  const full = arcPoints(distance, 1);
  const half = full.length / 2;
  return [...full.slice(90, 271), ...full.slice(half + 90, half + 271)];
}

const mul = ([a, b]: Cx, [c, d]: Cx): Cx => [a * c - b * d, a * d + b * c];
const polar = (r: number, a: number): Cx => [r * Math.cos(a), r * Math.sin(a)];

// Two cascaded 2nd-order Butterworth sections, with exp(+iωt) convention.
function lr4(x: number, high: boolean): Cx {
  const gain = (high ? x ** 4 : 1) / (1 + x ** 4);
  return polar(gain, -2 * Math.atan2(Math.SQRT2 * x, 1 - x * x));
}

type Coherent = Exclude<Signal, "stereo">;
export function inputMix(d: Driver, signal: Coherent) {
  switch (signal) {
    case "mono": return d.mid / 100;
    case "side": return d.side / 100;
    case "left": return (d.mid + d.side) / 200;
    case "right": return (d.mid - d.side) / 200;
  }
}

export function weight(d: Driver, signal: Coherent, f: number, amplitude = 1): Cx {
  const input = inputMix(d, signal) * amplitude;
  const gain = d.mute ? 0 : input * (d.invert ? -1 : 1) * 10 ** (d.gain / 20);
  let w = polar(gain, -TAU * f * d.delay / 1000);
  if (d.high) w = mul(w, lr4(f / d.high, true));
  if (d.low) w = mul(w, lr4(f / d.low, false));
  return w;
}

function sum(parts: Cx[]): Component {
  let re = 0, im = 0;
  for (const [x, y] of parts) {
    re += x;
    im += y;
  }
  return { pressure: [re, im], parts };
}

function lossDb(rms: number, reference: number) {
  return reference ? -20 * Math.log10(Math.max(1e-6, Math.min(1, rms / reference))) : null;
}

export function combine(parts: Cx[]): Response {
  const c = sum(parts);
  const reference = parts.reduce((acc, p) => acc + Math.hypot(...p), 0);
  return { ...c, spl: splOf(c.pressure), loss: lossDb(Math.hypot(...c.pressure), reference) };
}

// Equal-power L/R with real correlation rho gives independent Mid and Side
// powers (1±rho)/2. Keep the cross terms between drivers within each component.
function mixer(s: Setup, f: number) {
  const { signal, correlation } = s, drivers = s.design.drivers;
  if (signal !== "stereo") {
    const gains = drivers.map(d => weight(d, signal, f));
    return (h: Cx[]) => combine(h.map((p, i) => mul(p, gains[i])));
  }
  const midPower = (1 + correlation) / 2, sidePower = (1 - correlation) / 2;
  const midGains = drivers.map(d => weight(d, "mono", f, Math.sqrt(midPower)));
  const sideGains = drivers.map(d => weight(d, "side", f, Math.sqrt(sidePower)));
  // Bound the power by aligning each pair's cross spectrum. Independent
  // drivers have a zero cross term, so decorrelation alone costs no dB.
  const cross = midGains.map(([a, b], i) => {
    const [c, d] = sideGains[i];
    return midGains.slice(0, i + 1).map(([x, y], j) => {
      const [u, v] = sideGains[j];
      return Math.hypot(a*x + b*y + c*u + d*v, b*x - a*y + d*u - c*v);
    });
  });
  return (h: Cx[]): Response => {
    const mid = sum(h.map((p, i) => mul(p, midGains[i])));
    const side = sum(h.map((p, i) => mul(p, sideGains[i])));
    const rms = Math.hypot(...mid.pressure, ...side.pressure);
    const amps = h.map(p => Math.hypot(...p));
    let reference = 0;
    for (let i = 0; i < amps.length; ++i) {
      reference += amps[i] ** 2 * cross[i][i];
      for (let j = 0; j < i; ++j) reference += 2 * amps[i] * amps[j] * cross[i][j];
    }
    return { ...mid, side, spl: splOf([rms, 0]), loss: lossDb(rms, Math.sqrt(reference)) };
  };
}

// 2 J1(x) / x. The supported 500 mm, 4 kHz maximum gives x <= 18.32.
// A small interpolated table avoids a series expansion per heatmap pixel.
function pistonFactor(x: number) {
  let term = 1, sum = 1;
  for (let k = 1; k < 48; ++k) {
    term *= -0.25 * x * x / (k * (k + 1));
    sum += term;
    if (Math.abs(term) < 1e-15) break;
  }
  return sum;
}
const pattern = Float64Array.from({ length: 20001 }, (_, i) => pistonFactor(i / 1000));
export function directivity(x: number) {
  const i = Math.floor(x * 1000);
  return pattern[i] + (x * 1000 - i) * (pattern[i + 1] - pattern[i]);
}

export interface Path { distance: number; radial: number }
export function paths(s: Setup): Path[][] {
  const points = microphones(s.distance);
  return ANGLES.map((_, i) => {
    const [x, y, z] = points[i + (s.plane === "horizontal" ? 0 : ANGLES.length)];
    return s.design.drivers.map(d => {
      const dx = x - d.x / 1000, dy = y - d.y / 1000, dz = z + (d.guide?.depth ?? 0) / 1000;
      const tilt = (d.guide?.tilt ?? 0) * Math.PI / 180;
      const distance = Math.hypot(dx, dy, dz);
      const cos = (dx * Math.sin(tilt) + dz * Math.cos(tilt)) / distance;
      return { distance, radial: d.diameter / 2000 * Math.sqrt(Math.max(0, 1 - cos * cos)) };
    });
  });
}

// Approximate direct field of circular pistons in a half space, using exact
// spherical path lengths. Diffraction and guide walls require the BEM solve.
export function estimate(s: Setup, rays = paths(s), f = s.frequency): Response[] {
  const k = TAU * f / C_SOUND;
  const apply = mixer(s, f);
  return rays.map(ray => apply(ray.map(({ distance, radial }) => {
    const p = f * RHO_C / C_SOUND * FLOW * directivity(k * radial) / distance;
    return polar(p, Math.PI / 2 - k * distance);
  })));
}

// [driver][horizontal followed by vertical], complex Pa per 1 L/s
export type Fields = Cx[][];
export function mix(s: Setup, fields: Fields): Response[] {
  const apply = mixer(s, s.frequency);
  const start = s.plane === "horizontal" ? 0 : ANGLES.length;
  return ANGLES.map((_, i) => apply(fields.map(field => field[start + i])));
}

export function phaseDifference(a: Cx, b: Cx): number | null {
  if (!Math.hypot(...a) || !Math.hypot(...b)) return null;
  return Math.atan2(a[1] * b[0] - a[0] * b[1], a[0] * b[0] + a[1] * b[1]) * 360 / TAU;
}

/** Local maxima of cancellation loss including the two edges. Ignore shallow
 * ripples and plateaux such as the on-axis null of a vertical differential pair. */
export function dips(rows: Response[]): number[] {
  return rows.flatMap(({ loss }, i) => {
    if (loss === null || loss < 3) return [];
    const a = rows[i - 1]?.loss ?? loss, b = rows[i + 1]?.loss ?? loss;
    return loss >= a && loss >= b && (loss - a > 1e-5 || loss - b > 1e-5) ? [i] : [];
  }).sort((a, b) => rows[b].loss! - rows[a].loss!);
}

export const planeLabel = (plane: Plane) => plane === "horizontal" ? "Horizontal" : "Vertical";
