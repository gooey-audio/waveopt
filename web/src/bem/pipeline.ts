// Waveguide solve pipeline for the in-browser solver: ports of the pieces of
// python/waveopt_studio/jobs.py, rust_bem.py and beat/request.py that turn a
// BEM body (horn-wasm `bem_problem`) into a horn-bem problem and the solver
// output into the studio's job events. Pure functions (no wasm, no DOM).

import { RHO_C, analyze, splOf, type Cx } from "./metrics";

export const C_SOUND = 343.0;
/** Observation arcs: radius (m) from the mouth-plane centre, and the driven source tag and velocity (m/s). */
export const ARC_DISTANCE_M = 2.0;
/** Arc centre on the horn axis: the mouth plane (default) or the throat plane (z = 0 of the design). */
export type PolarOrigin = "mouth" | "throat";
export const SOURCE_TAG = 2;
export const SOURCE_VELOCITY = 1.0;
export const PRECISION = "F32";

const geomspace = (lo: number, hi: number, n: number) =>
  Array.from({ length: n }, (_, i) => (i === 0 ? lo : i === n - 1 ? hi : lo * (hi / lo) ** (i / (n - 1))));

export const TIERS: Record<string, { mesh: string; freqs: number[]; step: number; label: string; fTop?: number }> = {
  quick: { mesh: "quick", freqs: geomspace(400, 16000, 16), step: 5.0, label: "Quick (16 freqs to 16 kHz)" },
  full: { mesh: "full", freqs: geomspace(250, 20000, 32), step: 5.0, label: "Full (32 freqs to 20 kHz)" },
  // Boundary Lab's default sweep, for point-by-point comparisons (polar_export.ts).
  blab: { mesh: "full", freqs: geomspace(200, 20000, 41), step: 5.0, label: "Boundary Lab (41 freqs, 200 Hz–20 kHz)" },
  // Lens plates add unknowns over their whole area, so lens tiers stop lower.
  "lens-quick": { mesh: "lens-quick", freqs: geomspace(300, 5000, 16), step: 5.0, label: "Lens quick (16 freqs to 5 kHz)", fTop: 5000.0 },
  "lens-full": { mesh: "lens-full", freqs: geomspace(250, 8000, 24), step: 5.0, label: "Lens full (24 freqs to 8 kHz)", fTop: 8000.0 },
};

/** Tiers offered for a design: lens designs get the lens tiers first. */
export function tiersFor(design: any): string[] {
  return design?.lens?.enabled ? ["lens-quick", "lens-full", "quick", "full", "blab"] : ["quick", "full", "blab"];
}

/** Finest mesh scale (horn-mesh `MIN_BEM_SCALE`); memory limits bite first on big designs. */
export const MIN_MESH_SCALE = 0.1;

/** horn-cli `wg bem` / horn-wasm `bem_problem` output (mm). */
export interface BemBody {
  depth: number;
  throat_radius: number;
  source_radius?: number;
  sizing: any;
  summary: any;
  mesh: { vertices: number[][]; triangles: number[][]; tags: number[]; symmetry: "off" | "x" | "xy" };
}

const TAG_NAMES: Record<number, string> = { 1: "horn", 2: "source", 3: "enclosure", 4: "front", 5: "outer", 6: "cone", 7: "port", 31: "lens" };

export function tagName(tag: number): string {
  if (TAG_NAMES[tag]) return TAG_NAMES[tag];
  for (const [base, name] of [[10, "cone"], [20, "port"]] as const) {
    if (tag >= base && tag < base + 10) return tag === base ? name : `${name}${tag - base + 1}`;
  }
  return `tag${tag}`;
}

/** Conservative longest-edge guideline (6 elements per wavelength). */
export function meshResolution(summary: any, maxFrequencyHz: number): any {
  const tags = Object.entries(summary.max_edge_mm_by_tag as Record<string, number>)
    .sort((a, b) => +a[0] - +b[0])
    .map(([tag, edgeMm]) => {
      const edgeM = edgeMm / 1000;
      const guideline = C_SOUND / (6 * edgeM);
      return {
        tag: +tag,
        name: tagName(+tag),
        max_edge_mm: edgeMm,
        elements_per_wavelength: C_SOUND / (maxFrequencyHz * edgeM),
        kh: (2 * Math.PI * maxFrequencyHz * edgeM) / C_SOUND,
        guideline_frequency_hz: guideline,
        underresolved: maxFrequencyHz > guideline,
      };
    });
  const coarse = tags.filter((t) => t.underresolved).map((t) => t.name);
  const warning = coarse.length
    ? `Mesh underresolved at ${fmtG(maxFrequencyHz)} Hz on ${coarse.join(", ")} ` +
      "relative to the conservative 6 elements/wavelength guideline (actual longest triangle edges). " +
      "This is a guideline, not a validated accuracy ceiling. " +
      "Accurate quadrature does not ensure discretization accuracy; plots and scores need " +
      "mesh-convergence checks. Requested frequencies are unchanged."
    : null;
  return {
    max_frequency_hz: maxFrequencyHz,
    sound_speed_m_s: C_SOUND,
    guideline_elements_per_wavelength: 6,
    tags,
    underresolved: coarse.length > 0,
    warning,
  };
}

/** Python's `f"{x:g}"` for the magnitudes used here. */
export function fmtG(x: number): string {
  return String(Number(x.toPrecision(6)));
}

/** Endpoints first, then a van der Corput refinement of the interior. */
export function progressiveOrder(n: number): number[] {
  if (n <= 2) return Array.from({ length: n }, (_, i) => i);
  const order = [0, n - 1];
  const seen = new Set(order);
  let k = 1;
  while (order.length < n) {
    let x = 0;
    let denom = 1;
    let kk = k;
    while (kk) {
      denom *= 2;
      x += (kk & 1) / denom;
      kk >>= 1;
    }
    const i = Math.round(x * (n - 1));
    if (!seen.has(i)) {
      seen.add(i);
      order.push(i);
    }
    k++;
    if (k > 64 * n) {
      for (let j = 0; j < n; j++) if (!seen.has(j)) order.push(j);
      break;
    }
  }
  return order;
}

/** Observation arc angles, −180..180 in `step` increments (np.arange semantics). */
export function arcAngles(step: number): number[] {
  const n = Math.ceil((360 + 0.5 * step) / step);
  return Array.from({ length: n }, (_, i) => -180 + i * step);
}

/** Horizontal (XZ) then vertical (YZ) arc points at `distance` (m). */
export function arcPoints(distance: number, step: number): number[][] {
  const angles = arcAngles(step);
  const rad = angles.map((a) => (a * Math.PI) / 180);
  return [
    ...rad.map((r) => [distance * Math.sin(r), 0, distance * Math.cos(r)]),
    ...rad.map((r) => [0, distance * Math.sin(r), distance * Math.cos(r)]),
  ];
}

/** Body vertices mm → m, with the polar origin (mouth or throat plane) at z = 0. */
export function solverVertices(bem: BemBody, origin: PolarOrigin = "mouth"): number[][] {
  const z0 = origin === "throat" ? 0 : bem.depth / 1000;
  return bem.mesh.vertices.map((v) => [v[0] * 1e-3, v[1] * 1e-3, v[2] * 1e-3 - z0]);
}

export interface VisualizationRequest {
  observationPoints: number[][];
}

/** horn-bem JSON problem for a waveguide body, throat (tag 2) driven at 1 m/s. */
export function bemProblem(bem: BemBody, step: number, distance = ARC_DISTANCE_M, visualization?: VisualizationRequest, origin: PolarOrigin = "mouth"): string {
  const sym = { off: "Off", x: "X", xy: "XY" }[bem.mesh.symmetry];
  return JSON.stringify({
    mesh: {
      vertices: solverVertices(bem, origin),
      triangles: bem.mesh.triangles,
      tags: bem.mesh.tags,
    },
    velocities: { [SOURCE_TAG]: [SOURCE_VELOCITY, 0] },
    observation_points: [...arcPoints(distance, step), ...(visualization?.observationPoints ?? [])],
    options: { symmetry: sym, precision: PRECISION, ...(visualization ? { compute_surface_pressure: true } : {}) },
  });
}

/** Driven area (m²): the throat piston, or the dome base. */
export function throatArea(bem: BemBody): number {
  return Math.PI * ((bem.source_radius ?? bem.throat_radius) / 1000) ** 2;
}

/** One solved frequency: SPL and complex pressure on both arcs, and the throat impedance. */
export interface SolvedFreq {
  freq: number;
  splH: number[];
  splV: number[];
  pH: Cx[];
  pV: Cx[];
  z: Cx;
  visualization?: { surface: Cx[]; points: Cx[] };
}

/** horn-bem per-frequency JSON → SPL rows and the throat (tag 2) impedance. */
export function parseResult(json: string, nArc: number): SolvedFreq {
  const r = JSON.parse(json);
  const p: Cx[] = r.pressure_at_points;
  const imp: Record<string, Cx> = r.impedance_by_tag ?? {};
  const z = imp["2"] ?? Object.values(imp)[0] ?? [NaN, NaN];
  const pH = p.slice(0, nArc);
  const pV = p.slice(nArc, 2 * nArc);
  return {
    freq: r.frequency_hz,
    splH: pH.map(splOf),
    splV: pV.map(splOf),
    pH,
    pV,
    z,
    ...(r.surface_pressure ? { visualization: { surface: r.surface_pressure, points: p.slice(2 * nArc) } } : {}),
  };
}

const r2 = (x: number) => Math.round(x * 100) / 100;

/** The studio's `freq` event for a solved frequency. */
export function freqEvent(s: SolvedFreq, area: number, done: number, total: number, elapsedS: number) {
  return {
    freq: s.freq,
    spl_h: s.splH.map(r2),
    spl_v: s.splV.map(r2),
    p_h: s.pH,
    p_v: s.pV,
    z_norm: Number.isFinite(s.z[0]) ? [s.z[0] / (RHO_C * area), s.z[1] / (RHO_C * area)] : null,
    done,
    total,
    elapsed_s: r2(elapsedS),
  };
}

/** Score the sweep (jobs.py `_analyze`). */
export function analyzeSweep(results: SolvedFreq[], step: number, area: number, resolution: any, fTop?: number): any {
  const analysis = analyze({
    freqs: results.map((r) => r.freq),
    angles: arcAngles(step),
    splH: results.map((r) => r.splH),
    splV: results.map((r) => r.splV),
    z: results.map((r) => r.z),
    throatAreaM2: area,
  }, fTop);
  analysis.mesh_resolution = resolution;
  if (resolution.warning) analysis.notes_bad.unshift(resolution.warning);
  return analysis;
}
