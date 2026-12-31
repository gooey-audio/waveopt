// Shapes shared by the evaluator, its backends and the search.

export type Design = Record<string, any>;
export type Tier = "quick" | "full" | "lens-quick" | "lens-full";

/** One design to solve. */
export interface EvalRequest {
  design: Design;
  tier: Tier;
  /** BEM mesh scale, 0.1..1 (smaller is finer). */
  scale?: number;
  precision?: "f32" | "f64";
  /** Return raw pressures instead of a score (`tier` and `scale` are then unused). modal-gpu only. */
  probe?: Probe;
}

/** `evaluate-batch` probe: half-planes, and the parts of the band with the mesh each is solved on. */
export interface Probe {
  bands: { freqs: number[]; sizes: [number, number, number, number] }[];
  planes_deg: number[];
  theta_deg: number[];
  /** Driver velocity shapes (r/a)^0, (r/a)^2, ... solved together. */
  radial_shapes?: number;
}

/** `horn_score::waveguide::Analysis` (metrics.analyze keys). */
export interface Analysis {
  freqs: number[];
  angles: number[];
  norm_h: number[][];
  norm_v: number[][];
  beamwidth_h: number[];
  beamwidth_v: number[];
  pattern_control_hz: [number, number];
  median_beamwidth: [number, number];
  median_beam_edges_v: [number, number];
  lobing_db: number | null;
  onaxis_dip_db: number;
  spin: Record<string, number[]>;
  impedance_norm: { re: number[]; im: number[] } | null;
  subscores: Record<string, number | null>;
  weights: Record<string, number>;
  score: number;
  verdict: string;
  notes_good: string[];
  notes_bad: string[];
  mesh_resolution?: { warning: string | null; underresolved: boolean; tags: unknown[] };
  [k: string]: unknown;
}

/** What the evaluator returns and caches for a solved design. */
export interface EvalRecord {
  kind: "wg-evaluate";
  key: string;
  name: string;
  tier: Tier;
  mesh_scale: number;
  precision: string;
  mesh: { summary: { triangles: number; symmetry: string; max_edge_mm_by_tag: Record<string, number> }; unknowns: number; [k: string]: unknown };
  /** What ran the sweep (horn-cli `wg evaluate --backend`). */
  solver: { backend: "cpu" | "cuda"; device?: string; concurrency: number; lu_threads?: number };
  timings: { mesh_s: number; setup_s: number; solve_s: number; analyze_s: number; total_s: number; threads: number };
  analysis: Analysis;
  /** Where and from what it was solved. */
  provenance: { backend: string; host: string; source: string; commit: string; solved_at: string; wall_s: number };
}

export type EvalResult = EvalRecord | Error;

export interface Progress {
  done: number;
  total: number;
  cached: number;
  failed: number;
  elapsed_s: number;
  eta_s: number | null;
}

/** `modal` is CPU sandboxes, `modal-gpu` the CUDA solver on GPU sandboxes. */
export type BackendKind = "local" | "modal" | "modal-gpu";
export const BACKENDS: readonly BackendKind[] = ["local", "modal", "modal-gpu"];

/** A backend solves cache misses. `onRecord` fires as each one finishes (in any order). */
export interface Backend {
  name: string;
  run(
    jobs: { key: string; req: EvalRequest }[],
    onRecord: (key: string, rec: EvalRecord | Error) => void,
  ): Promise<void>;
  /** Spend and timing summary after `run`. */
  report?(): Record<string, unknown>;
  close?(): Promise<void>;
}
