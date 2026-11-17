// Distance field → triangle mesh. Naive surface nets on a regular grid:
// one vertex per cell the surface passes through (the mean of its edge
// crossings), one quad per grid edge that changes sign. Blocks of the grid
// far from the surface are skipped using the field's Lipschitz bound, then
// every vertex is pulled onto the true surface along the field gradient,
// which also gives the normal. The result is closed when the surface stays
// inside the grid.

import type { Field } from "./sdf";

export interface Mesh {
  positions: Float32Array;
  normals: Float32Array;
  /** Triangles (dropIslands may replace it). */
  indices: Uint32Array;
  /** Enclosed volume, mm³. */
  volume: number;
  /** Samples the field was evaluated at (stats). */
  evals: number;
  cell: number;
}

export interface GridSpec {
  min: [number, number, number];
  max: [number, number, number];
  /** Cell size, mm. */
  h: number;
  lipschitz?: number;
  /** Amplitude of fine detail on top of the Lipschitz part: |f(a) - f(b)| ≤ L·|a - b| + 2·slack. */
  slack?: number;
}

/** Cell size that keeps the grid under `budget` samples (never finer than `hMin`). */
export function cellFor(min: number[], max: number[], hMin: number, budget: number): number {
  const v = (max[0] - min[0]) * (max[1] - min[1]) * (max[2] - min[2]);
  return Math.max(hMin, Math.cbrt(v / budget));
}

const B_MAX = 16;
const B_MIN = 2;

/**
 * Shrink conservative bounds to where the surface actually is: sample a
 * coarse grid and keep the cells the Lipschitz bound says the surface may
 * reach. Lets the fine grid spend its budget on the part, not on margins.
 */
export function tighten(f: Field, min: [number, number, number], max: [number, number, number], lipschitz = 1.5, samples = 50_000, slack = 0): [GridSpec["min"], GridSpec["max"]] {
  // Twice: the second pass samples the smaller box more finely.
  const [a, b] = tightenOnce(f, min, max, lipschitz, samples / 2, slack);
  return tightenOnce(f, a, b, lipschitz, samples / 2, slack);
}

function tightenOnce(f: Field, min: [number, number, number], max: [number, number, number], lipschitz: number, samples: number, slack: number): [GridSpec["min"], GridSpec["max"]] {
  const c = Math.max(2, Math.cbrt(((max[0] - min[0]) * (max[1] - min[1]) * (max[2] - min[2])) / samples));
  const lo: [number, number, number] = [Infinity, Infinity, Infinity];
  const hi: [number, number, number] = [-Infinity, -Infinity, -Infinity];
  const reach = lipschitz * c * 0.9 + 2 * slack;
  for (let z = min[2]; z <= max[2] + c; z += c)
    for (let y = min[1]; y <= max[1] + c; y += c)
      for (let x = min[0]; x <= max[0] + c; x += c) {
        if (f(x, y, z) > reach) continue;
        if (x < lo[0]) lo[0] = x;
        if (y < lo[1]) lo[1] = y;
        if (z < lo[2]) lo[2] = z;
        if (x > hi[0]) hi[0] = x;
        if (y > hi[1]) hi[1] = y;
        if (z > hi[2]) hi[2] = z;
      }
  if (lo[0] === Infinity) return [min, max];
  const pad = c + 1;
  return [
    [Math.max(min[0], lo[0] - pad), Math.max(min[1], lo[1] - pad), Math.max(min[2], lo[2] - pad)],
    [Math.min(max[0] + c, hi[0] + pad), Math.min(max[1] + c, hi[1] + pad), Math.min(max[2] + c, hi[2] + pad)],
  ];
}

export function meshField(f: Field, spec: GridSpec): Mesh {
  const h = spec.h;
  const lip = spec.lipschitz ?? 1.5;
  const slack2 = 2 * (spec.slack ?? 0);
  // Pad two cells and offset half a cell so no sample sits exactly on z = 0.
  const ox = spec.min[0] - 2 * h;
  const oy = spec.min[1] - 2 * h;
  const oz = spec.min[2] - 2.5 * h;
  const nx = Math.ceil((spec.max[0] - ox) / h) + 3;
  const ny = Math.ceil((spec.max[1] - oy) / h) + 3;
  const nz = Math.ceil((spec.max[2] - oz) / h) + 3;
  const S = nx * ny;
  const g = new Float32Array(S * nz);
  let evals = 0;

  // ---- sample, skipping blocks the surface cannot reach (16 → 8 → 4 cells)
  const block = (bi: number, bj: number, bk: number, size: number) => {
    const ei = Math.min(bi + size, nx);
    const ej = Math.min(bj + size, ny);
    const ek = Math.min(bk + size, nz);
    if (ei <= bi || ej <= bj || ek <= bk) return;
    const ci = (bi + ei - 1) / 2;
    const cj = (bj + ej - 1) / 2;
    const ck = (bk + ek - 1) / 2;
    const hd = 0.5 * h * Math.sqrt((ei - 1 - bi) ** 2 + (ej - 1 - bj) ** 2 + (ek - 1 - bk) ** 2);
    const dc = f(ox + ci * h, oy + cj * h, oz + ck * h);
    evals++;
    // Every sample in the block, and its neighbours, share the centre's sign.
    if (Math.abs(dc) > lip * (hd + 2 * h) + slack2) {
      for (let k = bk; k < ek; k++) for (let j = bj; j < ej; j++) g.fill(dc, bi + nx * (j + ny * k), ei + nx * (j + ny * k));
      return;
    }
    if (size > B_MIN) {
      const s2 = size / 2;
      for (let k = 0; k < 2; k++) for (let j = 0; j < 2; j++) for (let i = 0; i < 2; i++) block(bi + i * s2, bj + j * s2, bk + k * s2, s2);
      return;
    }
    for (let k = bk; k < ek; k++) {
      const z = oz + k * h;
      for (let j = bj; j < ej; j++) {
        const y = oy + j * h;
        const row = nx * (j + ny * k);
        for (let i = bi; i < ei; i++) g[row + i] = f(ox + i * h, y, z);
      }
    }
    evals += (ek - bk) * (ej - bj) * (ei - bi);
  };
  for (let bk = 0; bk < nz; bk += B_MAX) for (let bj = 0; bj < ny; bj += B_MAX) for (let bi = 0; bi < nx; bi += B_MAX) block(bi, bj, bk, B_MAX);

  // ---- surface nets
  const pos: number[] = [];
  const quads: number[] = [];
  const buf = new Int32Array(2 * S).fill(-1);
  const v = new Float64Array(8);
  const corner = [0, 1, nx, nx + 1, S, S + 1, S + nx, S + nx + 1];
  // The 12 cell edges as corner pairs (corner bits: 1 = +x, 2 = +y, 4 = +z).
  const EA = [0, 2, 4, 6, 0, 1, 4, 5, 0, 1, 2, 3];
  const EB = [1, 3, 5, 7, 2, 3, 6, 7, 4, 5, 6, 7];
  for (let k = 0; k < nz - 1; k++) {
    const base = (k & 1) * S;
    const prevOff = ((k + 1) & 1) * S - base;
    for (let j = 0; j < ny - 1; j++) {
      for (let i = 0; i < nx - 1; i++) {
        const gi = i + nx * j + S * k;
        const m = base + i + nx * j;
        let mask = 0;
        for (let c = 0; c < 8; c++) {
          const val = g[gi + corner[c]];
          v[c] = val;
          if (val < 0) mask |= 1 << c;
        }
        if (mask === 0 || mask === 255) {
          buf[m] = -1;
          continue;
        }
        let sx = 0;
        let sy = 0;
        let sz = 0;
        let cnt = 0;
        for (let e = 0; e < 12; e++) {
          const a = EA[e];
          const b = EB[e];
          if (((mask >> a) & 1) === ((mask >> b) & 1)) continue;
          const t = v[a] / (v[a] - v[b]);
          sx += (a & 1) + t * ((b & 1) - (a & 1));
          sy += ((a >> 1) & 1) + t * (((b >> 1) & 1) - ((a >> 1) & 1));
          sz += ((a >> 2) & 1) + t * (((b >> 2) & 1) - ((a >> 2) & 1));
          cnt++;
        }
        buf[m] = pos.length / 3;
        pos.push(ox + (i + sx / cnt) * h, oy + (j + sy / cnt) * h, oz + (k + sz / cnt) * h);

        // A sign change on the edge leaving corner 0 along axis `a` makes a quad
        // with the three other cells around that edge.
        const ijk = [i, j, k];
        for (let a = 0; a < 3; a++) {
          const inside0 = mask & 1;
          const inside1 = (mask >> (1 << a)) & 1;
          if (inside0 === inside1) continue;
          const b = (a + 1) % 3;
          const c = (a + 2) % 3;
          if (ijk[b] === 0 || ijk[c] === 0) continue;
          const du = b === 0 ? -1 : b === 1 ? -nx : prevOff;
          const dv = c === 0 ? -1 : c === 1 ? -nx : prevOff;
          const q0 = buf[m];
          const q1 = buf[m + du];
          const q2 = buf[m + du + dv];
          const q3 = buf[m + dv];
          if (q1 < 0 || q2 < 0 || q3 < 0) continue;
          if (inside0) quads.push(q0, q1, q2, q3);
          else quads.push(q0, q3, q2, q1);
        }
      }
    }
  }

  // ---- project onto the surface; normals from the gradient (tetrahedral differences)
  const nv = pos.length / 3;
  const positions = new Float32Array(nv * 3);
  const normals = new Float32Array(nv * 3);
  const eps = h * 0.06;
  const maxStep = h * 0.75;
  for (let i = 0; i < nv; i++) {
    let x = pos[3 * i];
    let y = pos[3 * i + 1];
    let z = pos[3 * i + 2];
    let gx = 0;
    let gy = 0;
    let gz = 0;
    for (let it = 0; it < 2; it++) {
      const a = f(x + eps, y - eps, z - eps);
      const b = f(x - eps, y - eps, z + eps);
      const c = f(x - eps, y + eps, z - eps);
      const d = f(x + eps, y + eps, z + eps);
      evals += 4;
      gx = a - b - c + d;
      gy = -a - b + c + d;
      gz = -a + b - c + d;
      const gl = Math.hypot(gx, gy, gz) || 1;
      gx /= gl;
      gy /= gl;
      gz /= gl;
      let val = (a + b + c + d) / 4;
      if (val > maxStep) val = maxStep;
      else if (val < -maxStep) val = -maxStep;
      x -= val * gx;
      y -= val * gy;
      z -= val * gz;
    }
    positions[3 * i] = x;
    positions[3 * i + 1] = y;
    positions[3 * i + 2] = z;
    normals[3 * i] = gx;
    normals[3 * i + 1] = gy;
    normals[3 * i + 2] = gz;
  }

  // ---- quads → triangles along the shorter diagonal. Projection can fold a sliver
  // over (it shades as a black speck); try the other diagonal, then pull the
  // quad's corners back toward their unprojected positions until nothing folds.
  const nq = quads.length / 4;
  const indices = new Uint32Array(nq * 6);
  const d2 = (a: number, b: number) => (positions[3 * a] - positions[3 * b]) ** 2 + (positions[3 * a + 1] - positions[3 * b + 1]) ** 2 + (positions[3 * a + 2] - positions[3 * b + 2]) ** 2;
  /** True when triangle abc turned over during projection (faces against its unprojected self). */
  const folded = (a: number, b: number, c: number) => {
    const P = positions;
    const ux = P[3 * b] - P[3 * a];
    const uy = P[3 * b + 1] - P[3 * a + 1];
    const uz = P[3 * b + 2] - P[3 * a + 2];
    const vx = P[3 * c] - P[3 * a];
    const vy = P[3 * c + 1] - P[3 * a + 1];
    const vz = P[3 * c + 2] - P[3 * a + 2];
    const Q = pos;
    const px = Q[3 * b] - Q[3 * a];
    const py = Q[3 * b + 1] - Q[3 * a + 1];
    const pz = Q[3 * b + 2] - Q[3 * a + 2];
    const qx = Q[3 * c] - Q[3 * a];
    const qy = Q[3 * c + 1] - Q[3 * a + 1];
    const qz = Q[3 * c + 2] - Q[3 * a + 2];
    return (uy * vz - uz * vy) * (py * qz - pz * qy) + (uz * vx - ux * vz) * (pz * qx - px * qz) + (ux * vy - uy * vx) * (px * qy - py * qx) <= 0;
  };
  const split = new Uint8Array(nq);
  for (let round = 0; round < 5; round++) {
    const bad: number[] = [];
    for (let q = 0; q < nq; q++) {
      const a = quads[4 * q];
      const b = quads[4 * q + 1];
      const c = quads[4 * q + 2];
      const d = quads[4 * q + 3];
      const ac = !folded(a, b, c) && !folded(a, c, d);
      const bd = !folded(a, b, d) && !folded(b, c, d);
      if (ac && bd) split[q] = d2(a, c) <= d2(b, d) ? 0 : 1;
      else if (ac) split[q] = 0;
      else if (bd) split[q] = 1;
      else bad.push(a, b, c, d);
    }
    if (!bad.length) break;
    const t = round < 4 ? 0.5 : 1;
    for (const v of new Set(bad))
      for (let k = 0; k < 3; k++) positions[3 * v + k] += (pos[3 * v + k] - positions[3 * v + k]) * t;
  }
  let volume = 0;
  const tri = (o: number, a: number, b: number, c: number) => {
    indices[o] = a;
    indices[o + 1] = b;
    indices[o + 2] = c;
    const ax = positions[3 * a];
    const ay = positions[3 * a + 1];
    const az = positions[3 * a + 2];
    const bx = positions[3 * b];
    const by = positions[3 * b + 1];
    const bz = positions[3 * b + 2];
    const cx = positions[3 * c];
    const cy = positions[3 * c + 1];
    const cz = positions[3 * c + 2];
    volume += (ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)) / 6;
  };
  for (let q = 0; q < nq; q++) {
    const a = quads[4 * q];
    const b = quads[4 * q + 1];
    const c = quads[4 * q + 2];
    const d = quads[4 * q + 3];
    if (split[q] === 0) {
      tri(6 * q, a, b, c);
      tri(6 * q + 3, a, c, d);
    } else {
      tri(6 * q, a, b, d);
      tri(6 * q + 3, b, c, d);
    }
  }
  return { positions, normals, indices, volume, evals, cell: h };
}

/**
 * Drop floating islands: connected pieces smaller than `minFraction` of the
 * largest (a knob cut off by a joint, a crumb of relief). They would fall out
 * of a casting or print as loose debris. Returns how many triangles went.
 */
export function dropIslands(m: Mesh, minFraction = 0.02): number {
  const nv = m.positions.length / 3;
  const parent = new Int32Array(nv).map((_, i) => i);
  const find = (a: number): number => {
    while (parent[a] !== a) {
      parent[a] = parent[parent[a]];
      a = parent[a];
    }
    return a;
  };
  const I = m.indices;
  for (let t = 0; t < I.length; t += 3) {
    const a = find(I[t]);
    const b = find(I[t + 1]);
    const c = find(I[t + 2]);
    parent[b] = a;
    parent[c] = a;
  }
  const count = new Map<number, number>();
  for (let t = 0; t < I.length; t += 3) {
    const r = find(I[t]);
    count.set(r, (count.get(r) ?? 0) + 1);
  }
  if (count.size < 2) return 0;
  const big = Math.max(...count.values());
  const keep: number[] = [];
  let dropped = 0;
  for (let t = 0; t < I.length; t += 3) {
    if ((count.get(find(I[t])) ?? 0) >= big * minFraction) keep.push(I[t], I[t + 1], I[t + 2]);
    else dropped++;
  }
  if (dropped) m.indices = Uint32Array.from(keep);
  return dropped;
}

/** Binary STL of a mesh (mm, z up: the flat back lies on the print bed). */
export function toStl(m: Pick<Mesh, "positions" | "indices">, header = "waveopt handle"): ArrayBuffer {
  const nt = m.indices.length / 3;
  const out = new ArrayBuffer(84 + nt * 50);
  const dv = new DataView(out);
  const hb = new TextEncoder().encode(header.slice(0, 79));
  new Uint8Array(out, 0, 80).set(hb);
  dv.setUint32(80, nt, true);
  const p = m.positions;
  let o = 84;
  for (let t = 0; t < nt; t++) {
    const a = 3 * m.indices[3 * t];
    const b = 3 * m.indices[3 * t + 1];
    const c = 3 * m.indices[3 * t + 2];
    const ux = p[b] - p[a];
    const uy = p[b + 1] - p[a + 1];
    const uz = p[b + 2] - p[a + 2];
    const vx = p[c] - p[a];
    const vy = p[c + 1] - p[a + 1];
    const vz = p[c + 2] - p[a + 2];
    let nx = uy * vz - uz * vy;
    let ny = uz * vx - ux * vz;
    let nz = ux * vy - uy * vx;
    const l = Math.hypot(nx, ny, nz) || 1;
    nx /= l;
    ny /= l;
    nz /= l;
    dv.setFloat32(o, nx, true);
    dv.setFloat32(o + 4, ny, true);
    dv.setFloat32(o + 8, nz, true);
    o += 12;
    for (const i of [a, b, c]) {
      dv.setFloat32(o, p[i], true);
      dv.setFloat32(o + 4, p[i + 1], true);
      dv.setFloat32(o + 8, p[i + 2], true);
      o += 12;
    }
    o += 2;
  }
  return out;
}
