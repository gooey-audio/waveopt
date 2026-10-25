// Surface finishes for the print view: how the part would look printed or
// cast. View-only; kept in localStorage, not in the design.

import * as THREE from "three";

export interface Finish {
  id: string;
  label: string;
  /** Default colour; null keeps the per-surface studio colours. */
  color: string | null;
  /** Colour variation (concrete): 0 = none. */
  mottle?: number;
  material(color: THREE.Color): THREE.MeshPhysicalMaterialParameters;
}

export const FINISHES: Finish[] = [
  {
    id: "studio",
    label: "Studio (by surface)",
    color: null,
    material: () => ({ roughness: 0.32, clearcoat: 0.6, clearcoatRoughness: 0.25 }),
  },
  {
    id: "matte",
    label: "Matte PLA",
    color: "#e9e7e1",
    // Less ambient so the key light models the shape on light colours.
    material: () => ({ roughness: 0.8, specularIntensity: 0.4, envMapIntensity: 0.45 }),
  },
  {
    id: "silk",
    label: "Silk PLA",
    color: "#c9a24f",
    material: (c) => ({
      roughness: 0.3,
      metalness: 0.3,
      sheen: 1,
      sheenRoughness: 0.35,
      sheenColor: c.clone().lerp(new THREE.Color(0xffffff), 0.5),
      clearcoat: 0.3,
      clearcoatRoughness: 0.3,
    }),
  },
  {
    id: "translucent",
    label: "Translucent (PETG / resin)",
    color: "#cfe3e8",
    material: (c) => ({
      roughness: 0.28,
      transmission: 0.92,
      thickness: 8,
      ior: 1.5,
      attenuationColor: c,
      attenuationDistance: 40,
      specularIntensity: 0.8,
    }),
  },
  {
    id: "concrete",
    label: "Cast concrete",
    color: "#8e8b84",
    mottle: 0.3,
    material: () => ({ roughness: 0.95, specularIntensity: 0.2, envMapIntensity: 0.45 }),
  },
  {
    id: "epoxy",
    label: "Cast epoxy",
    color: "#151517",
    material: () => ({ roughness: 0.12, clearcoat: 1, clearcoatRoughness: 0.04 }),
  },
];

/** Common filament colours, offered as swatches in the colour picker. */
export const PLA_COLORS = ["#e9e7e1", "#1d1d1f", "#8a8d91", "#f07f1d", "#c8282c", "#2a5db0", "#2f8f4e", "#c9a24f"];

export interface FinishState {
  id: string;
  /** Last colour picked per finish. */
  colors: Record<string, string>;
}

const KEY = "waveopt.finish";

export function finishById(id: string): Finish {
  return FINISHES.find((f) => f.id === id) ?? FINISHES[0];
}

export function finishColor(st: FinishState): string | null {
  const f = finishById(st.id);
  return f.color === null ? null : (st.colors[f.id] ?? f.color);
}

export function loadFinish(): FinishState {
  try {
    const st = JSON.parse(localStorage.getItem(KEY) ?? "");
    if (typeof st?.id === "string" && typeof st.colors === "object") return { id: finishById(st.id).id, colors: st.colors };
  } catch {
    /* first visit or bad data */
  }
  return { id: "studio", colors: {} };
}

export function saveFinish(st: FinishState) {
  try {
    localStorage.setItem(KEY, JSON.stringify(st));
  } catch {
    /* storage disabled */
  }
}

/** Smooth 3D value noise in [0, 1] (no UVs on the mesh, so colour varies by position). */
export function valueNoise(x: number, y: number, z: number): number {
  const xi = Math.floor(x), yi = Math.floor(y), zi = Math.floor(z);
  const fx = x - xi, fy = y - yi, fz = z - zi;
  const s = (t: number) => t * t * (3 - 2 * t);
  const [u, v, w] = [s(fx), s(fy), s(fz)];
  const h = (i: number, j: number, k: number) => {
    const n = Math.sin((xi + i) * 127.1 + (yi + j) * 311.7 + (zi + k) * 74.7) * 43758.5453;
    return n - Math.floor(n);
  };
  const l = (a: number, b: number, t: number) => a + (b - a) * t;
  return l(
    l(l(h(0, 0, 0), h(1, 0, 0), u), l(h(0, 1, 0), h(1, 1, 0), u), v),
    l(l(h(0, 0, 1), h(1, 0, 1), u), l(h(0, 1, 1), h(1, 1, 1), u), v),
    w,
  );
}
