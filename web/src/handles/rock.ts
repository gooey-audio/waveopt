// Natural rock on top of an archetype body. Each control mirrors a process
// that shapes real stone (docs/handles-rock.md has the research):
//
//   fracture    joint sets cut the body into a blocky polyhedron (rock fragments
//               average out to cube-like solids: 6 faces, 8 corners); flake scars
//               make those faces concave and shell-like (conchoidal fracture)
//   weathering  corners and edges of joint blocks round first (spheroidal weathering)
//   abrasion    curvature-driven wear: bumps go, hollows stay
//   roughness   self-affine fBm: amplitude grows with wavelength as λ^H (fracture
//               surfaces have H ≈ 0.8; sandstone nearer 0.5); ridged multifractal
//               sharpens crests
//   tafoni      salt-weathering cavities; honeycomb is their small, packed form
//   flutes      rillenkarren: parallel solution grooves down the fall line that
//               start at the crest and wedge out downhill
//   scallops    dish-shaped flow marks, stretched along the flow, steep upstream
//   strata      bedding: alternate hard and soft layers stand proud or recede
//   waves       ripple marks: sharp crests, broad troughs
//   rings       Wallner lines: concentric ripples spreading from a fracture origin
//   symmetry    mirror (x) and n-fold radial symmetry of all the detail
//
// Every detail is a displacement of the distance field (positive adds stone),
// kept below slope ~1 so it never opens hidden voids, and faded out at the
// back so the hold still sits flat.

import type { HandleParams } from "./params";
import type { Field } from "./sdf";

// ---------------------------------------------------------------- noise

function ihash(ix: number, iy: number, iz: number, seed: number): number {
  let h = Math.imul(ix, 0x27d4eb2d) ^ Math.imul(iy, 0x165667b1) ^ Math.imul(iz, 0x1b873593) ^ Math.imul(seed + 0x3c6ef372, 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  h = Math.imul(h ^ (h >>> 12), 0x297a2d39);
  return (h ^ (h >>> 15)) >>> 0;
}

const unit = (h: number) => h / 4294967296;

function gdot(h: number, x: number, y: number, z: number): number {
  // Ken Perlin's 12 edge gradients (plus 4 repeats).
  switch (h & 15) {
    case 0:
      return x + y;
    case 1:
      return -x + y;
    case 2:
      return x - y;
    case 3:
      return -x - y;
    case 4:
      return x + z;
    case 5:
      return -x + z;
    case 6:
      return x - z;
    case 7:
      return -x - z;
    case 8:
      return y + z;
    case 9:
      return -y + z;
    case 10:
      return y - z;
    case 11:
      return -y - z;
    case 12:
      return x + y;
    case 13:
      return -y + z;
    case 14:
      return -x + y;
    default:
      return -y - z;
  }
}

/** Gradient noise, roughly [-1, 1] (σ ≈ 0.3). */
export function perlin3(x: number, y: number, z: number, seed: number): number {
  const X = Math.floor(x);
  const Y = Math.floor(y);
  const Z = Math.floor(z);
  const fx = x - X;
  const fy = y - Y;
  const fz = z - Z;
  const u = fx * fx * fx * (fx * (fx * 6 - 15) + 10);
  const v = fy * fy * fy * (fy * (fy * 6 - 15) + 10);
  const w = fz * fz * fz * (fz * (fz * 6 - 15) + 10);
  const a = gdot(ihash(X, Y, Z, seed), fx, fy, fz);
  const b = gdot(ihash(X + 1, Y, Z, seed), fx - 1, fy, fz);
  const c = gdot(ihash(X, Y + 1, Z, seed), fx, fy - 1, fz);
  const d = gdot(ihash(X + 1, Y + 1, Z, seed), fx - 1, fy - 1, fz);
  const e = gdot(ihash(X, Y, Z + 1, seed), fx, fy, fz - 1);
  const f = gdot(ihash(X + 1, Y, Z + 1, seed), fx - 1, fy, fz - 1);
  const g = gdot(ihash(X, Y + 1, Z + 1, seed), fx, fy - 1, fz - 1);
  const h = gdot(ihash(X + 1, Y + 1, Z + 1, seed), fx - 1, fy - 1, fz - 1);
  const ab = a + (b - a) * u;
  const cd = c + (d - c) * u;
  const ef = e + (f - e) * u;
  const gh = g + (h - g) * u;
  const abcd = ab + (cd - ab) * v;
  const efgh = ef + (gh - ef) * v;
  return abcd + (efgh - abcd) * w;
}

/** Worley (cellular) noise: F1, F2 and the offset to the nearest feature point, in cell units. */
export const cellOut = { f1: 0, f2: 0, dx: 0, dy: 0, dz: 0, id: 0 };
export function worley3(x: number, y: number, z: number, seed: number): typeof cellOut {
  const X = Math.floor(x);
  const Y = Math.floor(y);
  const Z = Math.floor(z);
  let f1 = Infinity;
  let f2 = Infinity;
  let bx = 0;
  let by = 0;
  let bz = 0;
  let id = 0;
  for (let k = -1; k <= 1; k++)
    for (let j = -1; j <= 1; j++)
      for (let i = -1; i <= 1; i++) {
        // One hash, three 10-bit jitters.
        const h = ihash(X + i, Y + j, Z + k, seed);
        const px = X + i + 0.1 + 0.00078201 * (h & 1023);
        const py = Y + j + 0.1 + 0.00078201 * ((h >>> 10) & 1023);
        const pz = Z + k + 0.1 + 0.00078201 * ((h >>> 20) & 1023);
        const dx = x - px;
        const dy = y - py;
        const dz = z - pz;
        const d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < f1) {
          f2 = f1;
          f1 = d2;
          bx = dx;
          by = dy;
          bz = dz;
          id = h;
        } else if (d2 < f2) f2 = d2;
      }
  cellOut.f1 = Math.sqrt(f1);
  cellOut.f2 = Math.sqrt(f2);
  cellOut.dx = bx;
  cellOut.dy = by;
  cellOut.dz = bz;
  cellOut.id = id;
  return cellOut;
}

const clamp = (v: number, a: number, b: number) => (v < a ? a : v > b ? b : v);
const smoothstep = (e0: number, e1: number, x: number) => {
  const t = clamp((x - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
};

// ---------------------------------------------------------------- lithologies

export const LITHOLOGIES = ["custom", "granite", "sandstone", "limestone", "gritstone", "basalt", "flint", "tufa", "river"] as const;
export type Lithology = (typeof LITHOLOGIES)[number];

export const LITHO_HINT: Record<Lithology, string> = {
  custom: "Your own mix of the rock controls",
  granite: "Three near-orthogonal joint sets, weathered round at the corners; coarse crystal grain, a few pits",
  sandstone: "Rounded blocks, bedding ledges, honeycomb and tafoni; low Hurst exponent (≈0.5), soft sandy grain",
  limestone: "Sharp-edged blocks dissolved into pockets, solution flutes and scallops; ridged crests",
  gritstone: "Coarse grit worn into fat rounded slopers: heavy weathering and abrasion, faint bedding",
  basalt: "Columnar jointing (hexagonal facets around the axis), crisp edges, small gas vesicles",
  flint: "Conchoidal flake scars with Wallner ripples, sharp edges, glassy smooth",
  tufa: "Flowstone: warped, drippy ridges and pores; no joints",
  river: "Stream-worn cobble: abrasion has taken every edge, only the faintest texture left",
};

/** Rock controls as a flat record (they live on HandleParams). */
export interface RockParams {
  rock: Lithology;
  facets: number;
  jointSets: number;
  facetDepth: number;
  facetCurve: number;
  weathering: number;
  abrasion: number;
  roughness: number;
  roughScale: number;
  hurst: number;
  ridged: number;
  tafoni: number;
  tafoniSize: number;
  honeycomb: number;
  honeySize: number;
  flutes: number;
  fluteSpacing: number;
  scallops: number;
  scallopSize: number;
  strata: number;
  strataSpacing: number;
  strataDip: number;
  waves: number;
  waveSpacing: number;
  waveAngle: number;
  rings: number;
  ringSpacing: number;
  symmetry: number;
  radial: number;
}

const ZERO: Omit<RockParams, "rock"> = {
  facets: 0,
  jointSets: 2,
  facetDepth: 0.3,
  facetCurve: 0,
  weathering: 0.3,
  abrasion: 0,
  roughness: 0,
  roughScale: 28,
  hurst: 0.8,
  ridged: 0,
  tafoni: 0,
  tafoniSize: 10,
  honeycomb: 0,
  honeySize: 6,
  flutes: 0,
  fluteSpacing: 8,
  scallops: 0,
  scallopSize: 16,
  strata: 0,
  strataSpacing: 5,
  strataDip: 0,
  waves: 0,
  waveSpacing: 10,
  waveAngle: 0,
  rings: 0,
  ringSpacing: 3,
  symmetry: 0,
  radial: 0,
};

/** Rock settings for each lithology; texture/grain and warp ride along (they are part of the look). */
export const LITHO: Record<Lithology, Partial<HandleParams>> = {
  custom: {},
  granite: { ...ZERO, facets: 9, jointSets: 3, facetDepth: 0.42, weathering: 0.3, abrasion: 0.2, roughness: 1.2, roughScale: 30, hurst: 0.8, ridged: 0.2, tafoni: 0.15, tafoniSize: 9, texture: 0.35, grain: 1.3, warp: 2.5, lumps: 1, dimples: 0 },
  sandstone: { ...ZERO, facets: 6, jointSets: 2, facetDepth: 0.32, weathering: 0.5, abrasion: 0.4, roughness: 1.0, roughScale: 24, hurst: 0.5, tafoni: 0.35, tafoniSize: 12, honeycomb: 0.5, honeySize: 6, strata: 0.55, strataSpacing: 4.5, strataDip: 8, waves: 0.15, waveSpacing: 9, texture: 0.3, grain: 0.9, warp: 3, lumps: 1, dimples: 0 },
  limestone: { ...ZERO, facets: 8, jointSets: 2, facetDepth: 0.38, weathering: 0.15, abrasion: 0.1, roughness: 1.5, roughScale: 26, hurst: 0.75, ridged: 0.5, tafoni: 0.4, tafoniSize: 13, flutes: 0.6, fluteSpacing: 9, scallops: 0.3, scallopSize: 18, texture: 0.15, grain: 1.0, warp: 3, lumps: 0, dimples: 0 },
  gritstone: { ...ZERO, facets: 5, jointSets: 2, facetDepth: 0.3, weathering: 0.75, abrasion: 0.6, roughness: 0.9, roughScale: 30, hurst: 0.6, honeycomb: 0.12, honeySize: 7, strata: 0.2, strataSpacing: 9, texture: 0.5, grain: 1.7, warp: 4, lumps: 2, dimples: 0 },
  basalt: { ...ZERO, facets: 6, jointSets: 1, facetDepth: 0.4, weathering: 0.1, abrasion: 0.05, roughness: 0.8, roughScale: 20, hurst: 0.85, ridged: 0.3, tafoni: 0.25, tafoniSize: 4, radial: 6, texture: 0.2, grain: 0.8, warp: 1.5, lumps: 0, dimples: 0 },
  flint: { ...ZERO, facets: 10, jointSets: 3, facetDepth: 0.38, facetCurve: 0.85, weathering: 0.05, roughness: 0.35, roughScale: 18, hurst: 0.9, rings: 0.6, ringSpacing: 2.6, texture: 0.04, grain: 0.8, warp: 2, lumps: 0, dimples: 0 },
  tufa: { ...ZERO, weathering: 0.5, roughness: 2.6, roughScale: 22, hurst: 0.55, ridged: 0.6, tafoni: 0.45, tafoniSize: 6, honeycomb: 0.3, honeySize: 4, flutes: 0.4, fluteSpacing: 6, texture: 0.3, grain: 1.1, warp: 7, warpScale: 35, lumps: 4, dimples: 0 },
  river: { ...ZERO, facets: 5, jointSets: 2, facetDepth: 0.32, weathering: 1, abrasion: 0.9, roughness: 0.35, roughScale: 30, hurst: 0.9, texture: 0.08, grain: 1.0, warp: 2, lumps: 0, dimples: 0 },
};

export const ROCK_DEFAULTS: RockParams = { rock: "custom", ...ZERO };

// ---------------------------------------------------------------- the rock layer

export interface RockLayer {
  /** Fracture and weathering applied to the bare body. */
  fracture: (d: number, x: number, y: number, z: number) => number;
  /** Signed displacement in mm (positive adds stone). */
  detail: Field;
  /** Bound on |detail|, for culling far from the surface. */
  amplitude: number;
  /** Bound on how much stone the detail adds (positive part). */
  outward: number;
  /** Extra steepness the coarse detail adds to the field. */
  lipschitz: number;
  /** Amplitude of the fine, steep detail (bounds differences additively, not per mm). */
  slack: number;
  /** Extra bounds margin. */
  margin: number;
}

interface Plane {
  nx: number;
  ny: number;
  nz: number;
  o: number;
  /** Concave flake scar: sphere centre and radius (r = 0: a flat joint). */
  cx: number;
  cy: number;
  cz: number;
  r: number;
}

/**
 * Build the rock layer for a body. `body` is the archetype after the organic
 * warps, `size` its rough extents, `rand` a seeded generator and `minFeature`
 * the smallest wavelength worth computing (about two mesh cells).
 */
export function rockLayer(p: HandleParams, body: Field, size: [number, number, number], rand: () => number, minFeature: number, keep: { x: number; y: number; r: number; z: number }[] = [], axis: [number, number] = [0, 0]): RockLayer {
  const [L, W, H] = size;
  const seed = (p.seed | 0) * 131 + 17;
  // Centre the joints march from (and the columnar ring turns about): the body's main column.
  const c0: [number, number, number] = [axis[0], axis[1], H * 0.35];
  const small = Math.min(L, W, 2 * H);

  // ---- fracture: joint-set planes, optionally concave flake scars
  const planes: Plane[] = [];
  const radialN = p.radial >= 2 ? Math.round(p.radial) : 0;
  if (p.facets > 0) {
    // Joint families: the first random, the next near-orthogonal to it (blocky fragments).
    const fams: [number, number, number][] = [];
    const rv = (): [number, number, number] => {
      const t = rand() * Math.PI * 2;
      const zz = 0.15 + 0.75 * rand();
      const s = Math.sqrt(1 - zz * zz);
      return [s * Math.cos(t), s * Math.sin(t), zz];
    };
    const norm = (v: [number, number, number]): [number, number, number] => {
      const l = Math.hypot(...v) || 1;
      return [v[0] / l, v[1] / l, v[2] / l];
    };
    const cross = (a: number[], b: number[]): [number, number, number] => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    fams.push(rv());
    if (p.jointSets >= 2) {
      const a = fams[0];
      const r = rv();
      fams.push(norm(cross(a, r)));
    }
    if (p.jointSets >= 3) fams.push(norm(cross(fams[0], fams[1])));
    const n = Math.round(p.facets);
    const rmax = Math.max(L, W, H) * 1.5;
    const add = (nx: number, ny: number, nz: number, depthU: number) => {
      // Only planes that face out of the wall: the back stays whole.
      if (nz < -0.12) {
        nx = -nx;
        ny = -ny;
        nz = -nz;
      }
      // Radial extent of the body along n: march in from outside, then bisect the
      // crossing (warped and approximate fields can overshoot a plain march).
      const at = (t: number) => body(c0[0] + nx * t, c0[1] + ny * t, c0[2] + nz * t);
      let t = rmax;
      let prev = rmax;
      for (let it = 0; it < 200 && t > 0; it++) {
        const dd = at(t);
        if (dd < 0) break;
        prev = t;
        t -= Math.max(0.4, dd * 0.5);
      }
      let lo = Math.max(t, 0);
      let hi = prev;
      for (let it = 0; it < 16; it++) {
        const mid = (lo + hi) / 2;
        if (at(mid) < 0) lo = mid;
        else hi = mid;
      }
      t = lo;
      if (t <= 2) return;
      // Cut depth: a fraction of the extent, capped so small holds keep their size and
      // near-flat cuts do not plane the whole top off.
      const cap = nz > 0.75 ? H * 0.22 : small * 0.32;
      let o = t - Math.min(t * p.facetDepth * (0.25 + 0.75 * depthU), cap);
      // Never cut into the stone around a bolt: its head recess needs a wall all round.
      for (const kp of keep)
        for (let a = 0; a < 12; a++) {
          const qx = kp.x + kp.r * Math.cos((a * Math.PI) / 6) - c0[0];
          const qy = kp.y + kp.r * Math.sin((a * Math.PI) / 6) - c0[1];
          for (const qz of [-c0[2], kp.z - c0[2]]) o = Math.max(o, qx * nx + qy * ny + qz * nz + 1);
        }
      const pl: Plane = { nx, ny, nz, o, cx: 0, cy: 0, cz: 0, r: 0 };
      if (p.facetCurve > 0.02) {
        // Flake scar: the face bows into the stone; tighter radius = deeper scoop.
        const R = small * (0.6 + 3.5 * (1 - p.facetCurve));
        pl.r = R;
        pl.cx = c0[0] + nx * (o + R);
        pl.cy = c0[1] + ny * (o + R);
        pl.cz = c0[2] + nz * (o + R);
      }
      planes.push(pl);
    };
    for (let i = 0; i < n; i++) {
      const f = fams[i % fams.length];
      // ±12° scatter within the family; a family cuts both sides of the block.
      const sgn = Math.floor(i / fams.length) % 2 === 0 ? 1 : -1;
      const j = norm([f[0] * sgn + (rand() - 0.5) * 0.42, f[1] * sgn + (rand() - 0.5) * 0.42, f[2] + (rand() - 0.5) * 0.42]);
      const du = rand();
      if (radialN) {
        // Columnar jointing: a ring of near-vertical column walls around the wall normal,
        // then a ring of steeper bevels where the column top has spalled.
        const ring = i;
        const tilt = ring === 0 ? 0.05 + 0.1 * rand() : 0.55 + 0.3 * rand();
        const turn = rand() * 6;
        for (let k = 0; k < radialN; k++) {
          const a = (2 * Math.PI * (k + rand() * 0.05)) / radialN + turn;
          add(Math.cos(a) * Math.cos(tilt), Math.sin(a) * Math.cos(tilt), Math.sin(tilt), ring === 0 ? 0.6 + 0.4 * rand() : rand());
        }
        if (ring >= 1) break;
      } else {
        add(j[0], j[1], j[2], du);
        if (p.symmetry >= 0.5) add(-j[0], j[1], j[2], du);
      }
    }
  }
  // Spheroidal weathering: joint corners and edges round over a radius.
  const round = p.weathering * small * 0.2 + 0.4;
  // Which surface a point is on: fresh fracture (1) or the weathered rind (0); set by
  // fracture() and read by detail() right after it.
  let fresh = 0;
  const fracture = (d: number, x: number, y: number, z: number) => {
    const d0 = d;
    let top = -Infinity;
    for (const pl of planes) {
      const fd = pl.r > 0 ? pl.r - Math.sqrt((x - pl.cx) ** 2 + (y - pl.cy) ** 2 + (z - pl.cz) ** 2) : (x - c0[0]) * pl.nx + (y - c0[1]) * pl.ny + (z - c0[2]) * pl.nz - pl.o;
      if (fd > top) top = fd;
      if (fd > d - round) {
        const h = Math.max(round - Math.abs(d - fd), 0) / round;
        d = Math.max(d, fd) + h * h * round * 0.25;
      }
    }
    fresh = planes.length ? smoothstep(-round * 0.8, round * 0.3, top - d0) : 0.5;
    return d;
  };

  // ---- self-affine roughness: A(λ) = roughness · (λ / 16 mm)^H
  const oct: { f: number; a: number; s: number }[] = [];
  if (p.roughness > 0) {
    let lam = p.roughScale;
    for (let i = 0; i < 9 && lam >= Math.max(0.6, minFeature); i++) {
      oct.push({ f: 1 / lam, a: p.roughness * Math.pow(lam / 16, p.hurst), s: seed + i * 31 });
      lam /= 2.03;
    }
  }
  const ridged = p.ridged;
  const abr = 1 - 0.85 * p.abrasion;

  // ---- erosion: tafoni (seeded cavities near the surface), honeycomb, flutes, scallops
  const taf: number[] = [];
  const tafN = Math.round(p.tafoni * 18);
  for (let i = 0; i < tafN; i++) {
    const rad = p.tafoniSize * (0.45 + 0.55 * rand()) * 0.5;
    for (let tries = 0; tries < 50; tries++) {
      const x = (rand() * 2 - 1) * L * 0.5;
      const y = (rand() * 2 - 1) * W * 0.55;
      const z = H * (0.12 + 0.95 * rand());
      const d = fracture(body(x, y, z), x, y, z);
      if (d > -rad * 0.05 && d < rad * 0.55 && z > rad + 2.5) {
        taf.push(x, y, z, rad);
        // Tafoni cluster: a smaller cavity inside the larger one, and a neighbour.
        if (rand() < 0.5) taf.push(x + (rand() - 0.5) * rad, y + (rand() - 0.5) * rad, z - rad * 0.3, rad * 0.5);
        break;
      }
    }
  }
  const honeyD = p.honeycomb * p.honeySize * 0.32;
  const scalD = p.scallops * p.scallopSize * 0.16;
  const fluteD = p.flutes * p.fluteSpacing * 0.3;
  const strataA = p.strata * p.strataSpacing * 0.22;
  const waveA = p.waves * p.waveSpacing * 0.09;
  const ringA = p.rings * p.ringSpacing * 0.16;
  const dip = (p.strataDip * Math.PI) / 180;
  const sbx = 0;
  const sby = Math.cos(dip);
  const sbz = Math.sin(dip);
  const wa = (p.waveAngle * Math.PI) / 180;
  const wdx = Math.sin(wa);
  const wdy = Math.cos(wa);
  const crest = W * 0.5;
  // Wallner rings around fracture origins on the surface.
  const rings: number[] = [];
  if (ringA > 0) {
    for (let i = 0; i < 3; i++)
      for (let tries = 0; tries < 50; tries++) {
        const x = (rand() * 2 - 1) * L * 0.45;
        const y = (rand() * 2 - 1) * W * 0.45;
        const z = H * (0.3 + 0.8 * rand());
        if (Math.abs(fracture(body(x, y, z), x, y, z)) < 1.5) {
          rings.push(x, y, z);
          break;
        }
      }
  }

  const sym = p.symmetry;
  const one = (x: number, y: number, z: number): number => {
    let D = 0;
    // fBm / ridged multifractal
    if (oct.length) {
      let prev = 1;
      for (const o of oct) {
        const n = perlin3(x * o.f, y * o.f, z * o.f, o.s);
        let v = n;
        if (ridged > 0) {
          // Musgrave ridged: sharp crests from 1 - |n|, weighted by the previous octave.
          const r = (1 - Math.abs(n) * 1.8) * prev;
          prev = clamp(0.5 + r, 0, 1);
          v = n + (r * 0.55 - n) * ridged;
        }
        D += o.a * v;
      }
      // Fresh breaks are granular, the weathered rind is smoother.
      D *= 0.6 + 0.8 * fresh;
    }
    if (honeyD > 0) {
      const c = worley3(x / p.honeySize, y / p.honeySize, z / p.honeySize, seed + 3);
      // Thin walls between packed cells, patchy across the rock.
      const patch = smoothstep(-0.15, 0.25, perlin3(x / (p.honeySize * 5), y / (p.honeySize * 5), z / (p.honeySize * 5), seed + 5));
      D -= honeyD * Math.pow(smoothstep(0, 0.55, c.f2 - c.f1), 0.6) * patch;
    }
    if (scalD > 0) {
      // Stretched along the flow (down the wall), deepest just downstream of the cell centre.
      const c = worley3(x / p.scallopSize, (y / p.scallopSize) * 0.6, z / p.scallopSize, seed + 9);
      const skew = 1 + 0.45 * clamp(-c.dy * 2.5, -1, 1);
      D -= scalD * smoothstep(0, 0.4, c.f2 - c.f1) * skew;
    }
    if (fluteD > 0) {
      const sp = p.fluteSpacing;
      const u = (x + 0.3 * sp * perlin3(y / (sp * 4), z / (sp * 4), 0.5, seed + 11)) / sp;
      const k = Math.floor(u);
      const t = Math.abs(u - k - 0.5) * 2; // 0 in the trough, 1 on the crest
      const depthK = 0.6 + 0.4 * unit(ihash(k, 3, 0, seed));
      // Rounded troughs, knife crests; strongest at the crest of the hold, wedging out below.
      const below = Math.max(0, crest - y);
      D -= fluteD * depthK * (1 - Math.pow(t, 1.6)) * Math.exp(-below / (sp * 6));
    }
    if (strataA > 0) {
      const sp = p.strataSpacing;
      const s = (x * sbx + y * sby + z * sbz) / sp + 0.35 * perlin3(x / (sp * 6), y / (sp * 6), z / (sp * 6), seed + 13);
      const k = Math.floor(s);
      const t = s - k;
      // Each bed has its own hardness; boundaries blend over a fifth of a bed.
      const hk = unit(ihash(k, 5, 0, seed)) - 0.5;
      const hn = unit(ihash(k + 1, 5, 0, seed)) - 0.5;
      const hp = unit(ihash(k - 1, 5, 0, seed)) - 0.5;
      let hv = hk;
      if (t > 0.8) hv = hk + (hn - hk) * smoothstep(0.8, 1, t) * 0.5;
      else if (t < 0.2) hv = hk + (hp - hk) * (1 - smoothstep(0, 0.2, t)) * 0.5;
      D += strataA * 2 * hv;
    }
    if (waveA > 0) {
      const sp = p.waveSpacing;
      const u = (x * wdx + y * wdy) / sp + 0.4 * perlin3(x / (sp * 3), y / (sp * 3), z / (sp * 3), seed + 17);
      const t = Math.abs(u - Math.floor(u) - 0.5) * 2; // 0 at the crest
      D += waveA * (1 - 2 * Math.pow(t, 0.75));
    }
    if (ringA > 0) {
      for (let i = 0; i < rings.length; i += 3) {
        const r = Math.hypot(x - rings[i], y - rings[i + 1], z - rings[i + 2]);
        const lam = p.ringSpacing * (1 + r / 40);
        D += ringA * Math.sin((2 * Math.PI * r) / lam) * Math.exp(-r / (p.ringSpacing * 9)) * smoothstep(0, p.ringSpacing, r);
      }
    }
    // Abrasion wears what stands out and spares the hollows.
    return D > 0 ? D * (abr + (1 - abr) * fresh * 0.5) : D;
  };

  const folded = (x: number, y: number, z: number): number => {
    if (radialN) {
      // Kaleidoscope fold about the wall normal: n mirrored sectors.
      const r = Math.hypot(x, y);
      const sec = Math.PI / radialN;
      let a = Math.atan2(y, x);
      a = Math.abs(((a % (2 * sec)) + 3 * sec) % (2 * sec) - sec);
      x = r * Math.cos(a);
      y = r * Math.sin(a);
    }
    if (sym > 0) {
      const a = one(x, y, z);
      return a + (one(-x, y, z) - a) * 0.5 * sym;
    }
    return one(x, y, z);
  };

  const detail: Field = (x, y, z) => {
    let D = folded(x, y, z);
    for (let i = 0; i < taf.length; i += 4) {
      const r = taf[i + 3];
      const dd = Math.hypot(x - taf[i], y - taf[i + 1], z - taf[i + 2]) - r;
      if (dd < r * 0.4) D -= Math.max(0, -dd + r * 0.4) * 0.9;
    }
    return D * smoothstep(0.4, 5, z);
  };

  // Amplitude bound for culling. Octaves rarely peak together: use 60 % of their sum
  // (a bump above that is clipped flat, which never happens visibly in practice).
  let fbmAmp = 0;
  for (const o of oct) fbmAmp += o.a * (1 + ridged * 0.3);
  fbmAmp *= 0.6;
  const patterns = honeyD + scalD * 1.45 + fluteD + strataA + waveA + ringA * 3;
  const tafMax = taf.length ? Math.max(...taf.filter((_, i) => i % 4 === 3)) * 1.3 : 0;
  // Each feature counts either as slope (gentle, bounds per mm) or as slack (small but
  // steep, bounds additively): whichever gives the tighter skip test at mesh scale.
  let lip = 0;
  let slack = 0;
  const feature = (amplitude: number, slope: number) => {
    if (amplitude <= 0) return;
    if (slope <= 0.6) lip += slope;
    else slack += amplitude;
  };
  for (const o of oct) feature(o.a * 0.6, o.a * o.f * 1.6);
  feature(honeyD, honeyD / (p.honeySize * 0.25));
  feature(scalD * 1.45, scalD / (p.scallopSize * 0.2));
  feature(fluteD, fluteD / (p.fluteSpacing * 0.3));
  feature(strataA, strataA / (p.strataSpacing * 0.1));
  feature(waveA, waveA / (p.waveSpacing * 0.1));
  feature(ringA * 3, (ringA * 6) / p.ringSpacing);
  if (taf.length) lip += 0.9;
  // Only these add stone; the rest (tafoni, honeycomb, flutes, scallops) only carve.
  const outward = fbmAmp + strataA + waveA + ringA * 3;
  return { fracture, detail, amplitude: fbmAmp + patterns + tafMax, outward, lipschitz: Math.min(lip, 1.5), slack, margin: outward + 2 };
}
