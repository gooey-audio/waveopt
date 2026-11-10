// Material library for the design view: physically based parameters plus
// small deterministic canvas textures (wood grain, stone, felt, brushed
// metal). Without a DOM (vitest, Node) the textures are skipped and the
// flat colours remain, so the builder runs anywhere.

import * as THREE from "three";
import { rng } from "./genome";
import type { StyleGenome } from "./genome";

export interface MatOpts {
  textures: boolean;
}

/** UVs are in mm; textures repeat every this many mm. */
export const UV_MM = 420;

const hasDom = () => typeof document !== "undefined" && typeof document.createElement === "function";

// ---------------------------------------------------------------- noise

/**
 * Value noise that tiles: it repeats every `sx` × `sy` cells, so sampling at
 * (u·sx·k, v·sy·k) for u, v in [0, 1) and integer k gives a seamless texture.
 */
function valueNoise(seed: number, sx: number, sy = sx): (x: number, y: number) => number {
  const r = rng(seed);
  const g = new Float32Array(sx * sy).map(() => r());
  const at = (x: number, y: number) => g[(((y % sy) + sy) % sy) * sx + (((x % sx) + sx) % sx)];
  return (x, y) => {
    const xi = Math.floor(x);
    const yi = Math.floor(y);
    const fx = x - xi;
    const fy = y - yi;
    const ux = fx * fx * (3 - 2 * fx);
    const uy = fy * fy * (3 - 2 * fy);
    const a = at(xi, yi) + (at(xi + 1, yi) - at(xi, yi)) * ux;
    const b = at(xi, yi + 1) + (at(xi + 1, yi + 1) - at(xi, yi + 1)) * ux;
    return a + (b - a) * uy;
  };
}

/** Octaves at integer multiples of the base frequency, so a tiling noise stays tiling. */
function fbm(n: (x: number, y: number) => number, x: number, y: number, oct = 4): number {
  let s = 0;
  let a = 0.5;
  let f = 1;
  for (let i = 0; i < oct; i++) {
    s += a * n(x * f, y * f);
    a *= 0.5;
    f *= 2;
  }
  return s;
}

const hex = (c: string) => new THREE.Color(c);

type Painter = (u: number, v: number, x: number, y: number) => [number, number, number];

function canvasTexture(key: string, size: number, paint: Painter, colorSpace = true): THREE.Texture {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const ctx = c.getContext("2d")!;
  const img = ctx.createImageData(size, size);
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const [r, g, b] = paint(x / size, y / size, x, y);
      const i = 4 * (y * size + x);
      img.data[i] = r * 255;
      img.data[i + 1] = g * 255;
      img.data[i + 2] = b * 255;
      img.data[i + 3] = 255;
    }
  ctx.putImageData(img, 0, 0);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.anisotropy = 4;
  if (colorSpace) t.colorSpace = THREE.SRGBColorSpace;
  t.name = key;
  return t;
}

const mix = (a: THREE.Color, b: THREE.Color, t: number): [number, number, number] => [a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t];

function woodTexture(key: string, light: string, dark: string, rings: number, seed: number): THREE.Texture {
  const warpN = valueNoise(seed, 3, 1);
  const fineN = valueNoise(seed + 1, 128, 4);
  const L = hex(light).convertLinearToSRGB();
  const D = hex(dark).convertLinearToSRGB();
  return canvasTexture(key, 256, (u, v) => {
    // Grain runs along v (vertical): bands across u, warped by low-frequency noise.
    const warp = fbm(warpN, u * 3, v) * 2.2;
    const ring = 0.5 + 0.5 * Math.sin((u * rings + warp) * Math.PI * 2);
    const fine = fineN(u * 128, v * 4) * 0.25;
    return mix(L, D, Math.min(1, Math.pow(ring, 3) * 0.75 + fine));
  });
}

function speckleTexture(key: string, base: string, seed: number, amount: number, chips?: string[]): THREE.Texture {
  const lo = valueNoise(seed, 16);
  const hi = valueNoise(seed + 1, 128);
  const r = rng(seed + 9);
  const B = hex(base).convertLinearToSRGB();
  const S = 256;
  const spots = chips ? Array.from({ length: 140 }, () => ({ x: r() * S, y: r() * S, s: 1.5 + r() * 5, c: hex(chips[Math.floor(r() * chips.length)]).convertLinearToSRGB() })) : [];
  const wrapD = (a: number) => Math.min(Math.abs(a), S - Math.abs(a));
  return canvasTexture(key, S, (u, v, x, y) => {
    for (const p of spots) if (wrapD(x - p.x) ** 2 + wrapD(y - p.y) ** 2 < p.s * p.s) return [p.c.r, p.c.g, p.c.b];
    const k = 1 + (fbm(lo, u * 16, v * 16) - 0.5) * amount + (hi(u * 128, v * 128) - 0.5) * amount * 0.6;
    return [B.r * k, B.g * k, B.b * k];
  });
}

function marbleTexture(key: string, seed: number): THREE.Texture {
  const n = valueNoise(seed, 8);
  return canvasTexture(key, 256, (u, v) => {
    const s = Math.abs(Math.sin(Math.PI * 2 * (u + v) + fbm(n, u * 8, v * 8, 5) * 6));
    const k = 0.93 - Math.pow(1 - s, 9) * 0.6;
    return [k, k * 0.985, k * 0.97];
  });
}

function brushedTexture(key: string, seed: number): THREE.Texture {
  const n = valueNoise(seed, 16, 256);
  return canvasTexture(
    key,
    256,
    (u, v) => {
      const k = 0.55 + 0.45 * n(u * 16, v * 256);
      return [k, k, k];
    },
    false,
  );
}

function feltTexture(key: string, seed: number): THREE.Texture {
  const n = valueNoise(seed, 128);
  return canvasTexture(
    key,
    256,
    (u, v) => {
      const k = 0.75 + 0.25 * n(u * 128, v * 128);
      return [k, k, k];
    },
    false,
  );
}

// ---------------------------------------------------------------- library

const cache = new Map<string, THREE.Material>();
const texCache = new Map<string, THREE.Texture>();

function tex(key: string, make: () => THREE.Texture): THREE.Texture {
  let t = texCache.get(key);
  if (!t) texCache.set(key, (t = make()));
  return t;
}

const WOOD: Record<string, [string, string, number]> = {
  walnut: ["#6b4a33", "#2e1c11", 7],
  oak: ["#c49a68", "#8a6238", 9],
  ash: ["#d9c29d", "#a88e68", 6],
  black_ash: ["#36312d", "#121010", 8],
  birch_ply: ["#e0cba5", "#c4a97f", 14],
  bamboo: ["#d2b073", "#a6844a", 22],
};

/** Physically based parameters for a material id (colours from the genome). */
function params(id: string, g: StyleGenome, o: MatOpts): THREE.MeshPhysicalMaterialParameters {
  const T = o.textures && hasDom();
  const M = g.materials;
  if (id in WOOD) {
    const [l, d, rings] = WOOD[id];
    return { color: T ? 0xffffff : hex(l).lerp(hex(d), 0.45), map: T ? tex(`wood:${id}`, () => woodTexture(id, l, d, rings, rings * 31)) : null, roughness: 0.62, clearcoat: 0.15, clearcoatRoughness: 0.5 };
  }
  switch (id) {
    case "lacquer":
      return { color: hex(M.paint), roughness: 0.5, clearcoat: 0.15 };
    case "lacquer_gloss":
      return { color: hex(M.paint), roughness: 0.18, clearcoat: 1, clearcoatRoughness: 0.05 };
    case "ceramic":
      return { color: hex(M.paint), roughness: 0.12, clearcoat: 0.8, clearcoatRoughness: 0.1 };
    case "concrete":
      return { color: T ? 0xffffff : 0x8f8c86, map: T ? tex("concrete", () => speckleTexture("concrete", "#9a968f", 5, 0.35)) : null, roughness: 0.92 };
    case "terrazzo":
      return { color: T ? 0xffffff : 0xe2ddd3, map: T ? tex(`terrazzo:${M.accent}`, () => speckleTexture("terrazzo", "#e6e1d8", 11, 0.1, ["#7a7068", "#b0533a", "#2f3a4a", M.accent, "#c9b79a"])) : null, roughness: 0.35, clearcoat: 0.3 };
    case "marble":
      return { color: T ? 0xffffff : 0xe8e5df, map: T ? tex("marble", () => marbleTexture("marble", 3)) : null, roughness: 0.2, clearcoat: 0.6 };
    case "aluminium":
      return { color: 0xc9cacc, metalness: 1, roughness: 0.32, roughnessMap: T ? tex("brushed", () => brushedTexture("brushed", 4)) : null };
    case "anodised":
      return { color: hex(M.accent), metalness: 0.9, roughness: 0.3, roughnessMap: T ? tex("brushed", () => brushedTexture("brushed", 4)) : null };
    case "black_metal":
      return { color: 0x1d1d1e, metalness: 0.8, roughness: 0.42 };
    case "brass":
      return { color: 0xc9a14a, metalness: 1, roughness: 0.28 };
    case "copper":
      return { color: 0xb87333, metalness: 1, roughness: 0.3 };
    case "cork":
      return { color: T ? 0xffffff : 0xa8794e, map: T ? tex("cork", () => speckleTexture("cork", "#b08457", 21, 0.6)) : null, roughness: 0.95 };
    case "felt":
      return { color: hex(M.fabric), roughness: 1, sheen: 1, sheenRoughness: 0.8, sheenColor: hex(M.fabric).lerp(new THREE.Color(0xffffff), 0.35), roughnessMap: T ? tex("felt", () => feltTexture("felt", 8)) : null };
    case "leather":
      return { color: 0x4a2e20, roughness: 0.55, roughnessMap: T ? tex("felt", () => feltTexture("felt", 8)) : null, clearcoat: 0.2 };
    case "rubber":
      return { color: 0x1a1a1a, roughness: 0.9 };
    case "epoxy":
      return { color: hex(M.accent), roughness: 0.08, clearcoat: 1, transparent: true, opacity: 0.82 };
    // Fixed parts of drivers and ports.
    case "cone":
      return { color: 0x232324, roughness: 0.75 };
    case "dome":
      return { color: 0x121212, roughness: 0.55, sheen: 0.4 };
    case "surround":
      return { color: 0x161616, roughness: 0.85 };
    case "plastic":
      return { color: 0x161617, roughness: 0.6 };
    case "void":
      return { color: 0x050505, roughness: 1, side: THREE.DoubleSide };
    case "horn":
      return { color: 0x1c1c1d, roughness: 0.55, side: THREE.DoubleSide };
    default:
      return { color: 0x888888, roughness: 0.6 };
  }
}

/** The material for an id, shared between tiles (resolved per genome colours). */
export function material(id: string, g: StyleGenome, o: MatOpts, extra?: { side?: THREE.Side; resolveMatch?: string }): THREE.Material {
  const real = id === "match" ? extra?.resolveMatch ?? g.materials.body : id;
  const M = g.materials;
  const colourKey = ["lacquer", "lacquer_gloss", "ceramic"].includes(real) ? M.paint : real === "felt" ? M.fabric : ["anodised", "epoxy", "terrazzo"].includes(real) ? M.accent : "";
  const key = `${real}|${colourKey}|${extra?.side ?? 2}|${o.textures && hasDom() ? 1 : 0}`;
  let m = cache.get(key);
  if (!m) {
    const p = params(real, g, o);
    m = new THREE.MeshPhysicalMaterial({ ...p, side: extra?.side ?? p.side ?? THREE.DoubleSide });
    m.userData.shared = true;
    cache.set(key, m);
  }
  return m;
}
