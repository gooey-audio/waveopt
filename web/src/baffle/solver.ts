import init, { baffle_mesh } from "../pkg/horn_wasm";
import { C_SOUND, PRECISION } from "../bem/pipeline";
import { Cancelled, solveFrequencies, WORKER_MATRIX_LIMIT } from "../bem/pool";
import { microphones, type Fields } from "./acoustics";
import { meshInput, problem, type Setup } from "./model";

interface Cabinet {
  vertices: number[][];
  triangles: number[][];
  tags: number[];
  radiators: { tag: number; area_mesh_m2: number }[];
  stats: { max_edge_mm: number; warnings: string[] };
}
export interface Solution { fields: Fields; triangles: number; guideline: number; warnings: string[] }

export function cabinetMesh(s: Setup) {
  const reason = problem(s);
  if (reason) throw new Error(reason);
  const { width: w, height: h, depth: d } = s.design;
  // Guard large panel grids before triangulation on the UI thread.
  const limit = 6000;
  if (4 * (w * h + h * d + d * w) / (s.edge * s.edge) > limit)
    throw new Error("Cabinet too large at this resolution. Choose a coarser mesh or reduce the dimensions.");
  const cabinet: Cabinet = JSON.parse(baffle_mesh(JSON.stringify(meshInput(s))));
  const n = cabinet.triangles.length;
  if (n > limit || 8 * n * n > WORKER_MATRIX_LIMIT)
    throw new Error(n.toLocaleString() + " triangles exceed the 6,000 triangle interactive limit. Choose a coarser mesh or simplify guides.");
  return cabinet;
}

export function prepare(s: Setup) {
  const { vertices, triangles, tags, radiators, stats } = cabinetMesh(s);
  const mesh = { vertices: vertices.map(p => p.map(v => v / 1000)), triangles, tags };
  const observation_points = microphones(s.distance);
  const options = { symmetry: "Off", precision: PRECISION, sound_speed: C_SOUND, density: 1.21 };
  return {
    triangles: triangles.length, guideline: C_SOUND * 1000 / (6 * stats.max_edge_mm), warnings: stats.warnings,
    problems: radiators.map(r => JSON.stringify({
      mesh, observation_points, options, velocities: { [r.tag]: [0.001 / r.area_mesh_m2, 0] },
    })),
  };
}

export async function solve(s: Setup, signal: AbortSignal, progress: (text: string) => void): Promise<Solution> {
  await init();
  if (signal.aborted) throw new Cancelled();
  const { problems, ...info } = prepare(s);
  const fields: Fields = [];
  // The shared Wasm worker takes a single excitation. Solve all sources once,
  // including muted drivers so any subsequent DSP edits can be applied locally.
  for (const problem of problems) {
    progress("Solving D" + (fields.length + 1) + " of " + problems.length + " · " + info.triangles.toLocaleString() + " triangles");
    await solveFrequencies({
      problem, unknowns: info.triangles, freqs: [s.frequency], signal,
      onResult: json => {
        const result = JSON.parse(json);
        fields.push(result.pressure_at_points);
      },
    });
  }
  return { fields, ...info };
}
