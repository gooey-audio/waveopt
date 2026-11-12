// The studio's geometry engine, loaded on demand: enclosure presets and
// sync for the bridge, and real waveguide meshes for `studio:<preset>`.

import type { Presets } from "./bridge";

type Wasm = typeof import("../pkg/horn_wasm.js");

let ready: Promise<Wasm> | null = null;

export function wasm(): Promise<Wasm> {
  ready ??= import("../pkg/horn_wasm.js").then(async (m) => {
    await m.default();
    return m;
  });
  return ready;
}

let presets: Presets | null = null;

export async function enclosurePresets(): Promise<Presets> {
  if (presets) return presets;
  const w = await wasm();
  const { drivers, radiators } = JSON.parse(w.driver_presets_json());
  presets = { boxes: JSON.parse(w.enclosure_presets_json()), drivers, radiators };
  return presets;
}

/** `sync` (derive net Vb, port length, clamp positions) and `validate` for enclosure designs. */
export async function enclosureTools(): Promise<{ sync: (d: any) => any; validate: (d: any) => string[] }> {
  const w = await wasm();
  return { sync: (d) => JSON.parse(w.enclosure_sync_json(JSON.stringify(d))), validate: (d) => JSON.parse(w.lem_validate_json(JSON.stringify(d))) };
}

export interface StudioMesh {
  positions: Float32Array;
  indices: Uint32Array;
  depth: number;
}

const meshes = new Map<string, StudioMesh | null>();
let waveguides: any[] | null = null;

/** Load the waveguide presets so `studioWaveguide` can answer synchronously while tiles build. */
export async function loadStudioWaveguides(names: string[]): Promise<void> {
  const w = await wasm();
  waveguides ??= JSON.parse(w.presets_json());
  for (const n of names) {
    if (meshes.has(n)) continue;
    const d = waveguides!.find((p) => p.name === n);
    if (!d) {
      meshes.set(n, null);
      continue;
    }
    try {
      const m = w.print_mesh(JSON.stringify(d), 2.5);
      meshes.set(n, { positions: m.positions, indices: m.indices, depth: d.depth });
      m.free();
    } catch {
      meshes.set(n, null);
    }
  }
}

export function studioWaveguide(name: string): StudioMesh | null {
  return meshes.get(name) ?? null;
}
