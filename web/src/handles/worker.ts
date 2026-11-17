// Builds and meshes handles off the main thread. One request in, one mesh out
// (buffers transferred); the page keeps at most one request in flight per worker.

import { cellFor, dropIslands, meshField, tighten } from "./mesh";
import { normalize, type HandleParams } from "./params";
import { buildHandle, type BoltReport } from "./sdf";

export type Quality = "thumb" | "draft" | "fine" | "export";

/** Finest cell (mm) and sample budget per quality. */
const QUALITY: Record<Quality, [number, number]> = {
  thumb: [1.5, 90_000],
  draft: [1.1, 280_000],
  fine: [0.6, 1_800_000],
  export: [0.32, 14_000_000],
};

/** Smallest relief wavelength computed per quality (finer than the mesh cannot show). */
const MIN_FEATURE: Record<Quality, number> = { thumb: 3, draft: 2.2, fine: 1, export: 0.65 };

export interface MeshRequest {
  id: number;
  params: HandleParams;
  quality: Quality;
}

export interface MeshResult {
  id: number;
  ok: true;
  quality: Quality;
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint32Array;
  volume: number;
  cell: number;
  ms: number;
  size: [number, number, number];
  bolts: BoltReport[];
  warnings: string[];
  notes: string[];
}

export interface MeshError {
  id: number;
  ok: false;
  error: string;
}

self.onmessage = (e: MessageEvent<MeshRequest>) => {
  const { id, quality } = e.data;
  try {
    const t0 = performance.now();
    const p = normalize(e.data.params);
    const b = buildHandle(p, { minFeature: MIN_FEATURE[quality] });
    const [hMin, budget] = QUALITY[quality];
    const [min, max] = tighten(b.outer, b.min, b.max, b.outerLipschitz, quality === "thumb" || quality === "draft" ? 20_000 : 60_000);
    const h = cellFor(min, max, hMin, budget);
    const m = meshField(b.field, { min, max, h, lipschitz: b.lipschitz, slack: b.slack });
    const islands = dropIslands(m);
    if (islands) b.notes.push(`Dropped ${islands} triangles of loose fragments (they would fall off a casting).`);
    const lo = [Infinity, Infinity, Infinity];
    const hi = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < m.positions.length; i += 3)
      for (let a = 0; a < 3; a++) {
        const v = m.positions[i + a];
        if (v < lo[a]) lo[a] = v;
        if (v > hi[a]) hi[a] = v;
      }
    const out: MeshResult = {
      id,
      ok: true,
      quality,
      positions: m.positions,
      normals: m.normals,
      indices: m.indices,
      volume: m.volume,
      cell: m.cell,
      ms: performance.now() - t0,
      size: [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]],
      bolts: b.bolts,
      warnings: b.warnings,
      notes: b.notes,
    };
    (self as unknown as Worker).postMessage(out, [m.positions.buffer, m.normals.buffer, m.indices.buffer]);
  } catch (err) {
    (self as unknown as Worker).postMessage({ id, ok: false, error: String((err as Error)?.stack ?? err) } satisfies MeshError);
  }
};
