// Nearest point on a set of triangles (or segments, as flat triangles): a
// bounding volume tree over their boxes. Pure (no wasm, no DOM).

import type { Mesh, V3 } from "./mesh";

export interface Hit {
  distance: number;
  point: V3;
  face: number;
}

const LEAF = 6;

export class Closest {
  private order: Int32Array;
  private box: number[] = [];
  /** Per node: index of its right child (left is next), or -(first + 1) for a leaf. */
  private link: number[] = [];
  private size: number[] = [];

  constructor(private m: Mesh) {
    const n = m.f.length / 3;
    const mid = new Float64Array(3 * n);
    for (let i = 0; i < n; i++)
      for (let k = 0; k < 3; k++) mid[3 * i + k] = (m.v[3 * m.f[3 * i] + k] + m.v[3 * m.f[3 * i + 1] + k] + m.v[3 * m.f[3 * i + 2] + k]) / 3;
    this.order = Int32Array.from({ length: n }, (_, i) => i);
    if (n) this.build(0, n, mid);
  }

  private build(lo: number, hi: number, mid: Float64Array): number {
    const { v, f } = this.m;
    const node = this.link.length;
    const b = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
    const c = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
    for (let i = lo; i < hi; i++) {
      const t = this.order[i];
      for (let k = 0; k < 3; k++) {
        for (let j = 0; j < 3; j++) {
          const x = v[3 * f[3 * t + j] + k];
          if (x < b[k]) b[k] = x;
          if (x > b[k + 3]) b[k + 3] = x;
        }
        const x = mid[3 * t + k];
        if (x < c[k]) c[k] = x;
        if (x > c[k + 3]) c[k + 3] = x;
      }
    }
    this.box.push(...b);
    this.link.push(-(lo + 1));
    this.size.push(hi - lo);
    if (hi - lo <= LEAF) return node;
    let axis = 0;
    for (let k = 1; k < 3; k++) if (c[k + 3] - c[k] > c[axis + 3] - c[axis]) axis = k;
    const half = (c[axis] + c[axis + 3]) / 2;
    let at = lo;
    for (let i = lo; i < hi; i++) {
      const t = this.order[i];
      if (mid[3 * t + axis] < half) {
        this.order[i] = this.order[at];
        this.order[at++] = t;
      }
    }
    if (at === lo || at === hi) at = (lo + hi) >> 1; // all in one place
    this.build(lo, at, mid);
    this.link[node] = this.build(at, hi, mid);
    return node;
  }

  /** Nearest triangle to (x, y, z) closer than `limit`, among those `accept`ed. */
  query(x: number, y: number, z: number, limit = Infinity, accept?: (face: number) => boolean): Hit | null {
    if (!this.link.length) return null;
    const { v, f } = this.m;
    let best = limit * limit, face = -1, px = 0, py = 0, pz = 0;
    const reach = (n: number) => {
      const b = this.box, i = 6 * n;
      const dx = Math.max(b[i] - x, 0, x - b[i + 3]), dy = Math.max(b[i + 1] - y, 0, y - b[i + 4]), dz = Math.max(b[i + 2] - z, 0, z - b[i + 5]);
      return dx * dx + dy * dy + dz * dz;
    };
    const stack = [0];
    const far = [reach(0)];
    while (stack.length) {
      const node = stack.pop()!;
      if (far.pop()! >= best) continue;
      const link = this.link[node];
      if (link > 0) {
        const l = node + 1, a = reach(l), b = reach(link);
        // The nearer child last, so that it is searched first.
        if (a < b) stack.push(link, l), far.push(b, a);
        else stack.push(l, link), far.push(a, b);
        continue;
      }
      const first = -link - 1;
      for (let i = first; i < first + this.size[node]; i++) {
        const t = this.order[i];
        if (accept && !accept(t)) continue;
        const a = 3 * f[3 * t], b = 3 * f[3 * t + 1], c = 3 * f[3 * t + 2];
        // Ericson, Real-Time Collision Detection, 5.1.5.
        const abx = v[b] - v[a], aby = v[b + 1] - v[a + 1], abz = v[b + 2] - v[a + 2];
        const acx = v[c] - v[a], acy = v[c + 1] - v[a + 1], acz = v[c + 2] - v[a + 2];
        const apx = x - v[a], apy = y - v[a + 1], apz = z - v[a + 2];
        const d1 = abx * apx + aby * apy + abz * apz, d2 = acx * apx + acy * apy + acz * apz;
        let s = 0, u = 0; // a + s ab + u ac
        if (d1 > 0 || d2 > 0) {
          const bpx = x - v[b], bpy = y - v[b + 1], bpz = z - v[b + 2];
          const d3 = abx * bpx + aby * bpy + abz * bpz, d4 = acx * bpx + acy * bpy + acz * bpz;
          const cpx = x - v[c], cpy = y - v[c + 1], cpz = z - v[c + 2];
          const d5 = abx * cpx + aby * cpy + abz * cpz, d6 = acx * cpx + acy * cpy + acz * cpz;
          const vc = d1 * d4 - d3 * d2, vb = d5 * d2 - d1 * d6, va = d3 * d6 - d5 * d4;
          if (d3 >= 0 && d4 <= d3) s = 1;
          else if (d6 >= 0 && d5 <= d6) u = 1;
          else if (vc <= 0 && d1 >= 0 && d3 <= 0) s = d1 / (d1 - d3);
          else if (vb <= 0 && d2 >= 0 && d6 <= 0) u = d2 / (d2 - d6);
          else if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) {
            u = (d4 - d3) / (d4 - d3 + (d5 - d6));
            s = 1 - u;
          } else if (va + vb + vc !== 0) {
            const k = 1 / (va + vb + vc);
            s = vb * k;
            u = vc * k;
          }
        }
        const qx = v[a] + s * abx + u * acx, qy = v[a + 1] + s * aby + u * acy, qz = v[a + 2] + s * abz + u * acz;
        const d = (x - qx) ** 2 + (y - qy) ** 2 + (z - qz) ** 2;
        if (d < best) {
          best = d;
          face = t;
          px = qx;
          py = qy;
          pz = qz;
        }
      }
    }
    return face < 0 ? null : { distance: Math.sqrt(best), point: [px, py, pz], face };
  }
}
