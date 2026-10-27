// Halves and quarters for the hosted export: a port of
// python/waveopt_studio/split.py (seam cuts at x = 0 and y = 0 through the
// throat axis, dowel sockets cut before the split so both faces match, and a
// C4 check so rotationally symmetric bodies get identical quarters).

import { zipSync } from "fflate";
import type { CrossSection, Manifold, Mat4 } from "manifold-3d";
import { type M3D, buildSolid, stlBytes } from "./print.js";

type Seam = "x" | "y";

/** Seam frames, row-major: u runs across the seam, v is the horn axis z. */
const FRAMES: Record<Seam, number[][]> = {
  x: [
    [0, 1, 0],
    [0, 0, 1],
    [1, 0, 0],
  ],
  y: [
    [1, 0, 0],
    [0, 0, 1],
    [0, -1, 0],
  ],
};

const PIN = { diameter: 3.2, depth: 8.0, perSide: 3, clearance: 1.4, minAxis: 12.0, spacing: 25.0, segments: 24 };
const GRID = 0.5;
const CELL = 8;

const transpose = (r: number[][]) => r[0].map((_, c) => r.map((row) => row[c]));

function mul(m: number[][], v: readonly number[]): [number, number, number] {
  return [
    m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
    m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
    m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
  ];
}

/** Column-major Mat4 from a row-major rotation (manifold applies p' = M·p). */
function mat4(r: number[][]): Mat4 {
  return [r[0][0], r[1][0], r[2][0], 0, r[0][1], r[1][1], r[2][1], 0, r[0][2], r[1][2], r[2][2], 0, 0, 0, 0, 1];
}

function seamWorld(seam: Seam, u: number, v: number): [number, number, number] {
  return mul(transpose(FRAMES[seam]), [u, v, 0]);
}

function section(M: M3D, solid: Manifold, seam: Seam): CrossSection {
  const moved = solid.transform(mat4(FRAMES[seam]));
  const cs = moved.slice(0);
  moved.delete();
  return cs;
}

/** Cylinder of length 2*depth along the seam normal, centred on the seam. */
function pinSolid(M: M3D, seam: Seam, u: number, v: number, diameter: number, depth: number): Manifold {
  const r = diameter / 2;
  return M.Manifold.cylinder(2 * depth, r, r, PIN.segments)
    .translate(u, v, -depth)
    .transform(mat4(transpose(FRAMES[seam])));
}

/** Even-odd filled points of the seam section on a 0.5 mm lattice. */
function insidePoints(polys: number[][][], min: number[], max: number[]): number[][] {
  const out: number[][] = [];
  const rows = Math.floor((max[1] - min[1]) / GRID);
  for (let j = 0; j <= rows; j++) {
    const v = min[1] + j * GRID;
    const xs: number[] = [];
    for (const ring of polys) {
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i];
        const b = ring[(i + 1) % ring.length];
        if (a[1] > v !== b[1] > v) xs.push(a[0] + ((v - a[1]) * (b[0] - a[0])) / (b[1] - a[1]));
      }
    }
    xs.sort((p, q) => p - q);
    for (let k = 0; k + 1 < xs.length; k += 2) {
      const from = Math.ceil((xs[k] - min[0]) / GRID);
      const to = Math.floor((xs[k + 1] - min[0]) / GRID);
      for (let i = from; i <= to; i++) out.push([min[0] + i * GRID, v]);
    }
  }
  return out;
}

/** Distance from each point to the nearest contour segment (capped at `clamp`). */
function distanceToBoundary(polys: number[][][], points: number[][], clamp = 24): number[] {
  const segs: number[][][] = [];
  for (const ring of polys) {
    for (let i = 0; i < ring.length; i++) segs.push([ring[i], ring[(i + 1) % ring.length]]);
  }

  // Bucket segments by the 8 mm cells their bounding box touches.
  const cells = new Map<string, number[]>();
  segs.forEach(([a, b], idx) => {
    for (let ci = Math.floor(Math.min(a[0], b[0]) / CELL); ci <= Math.floor(Math.max(a[0], b[0]) / CELL); ci++) {
      for (let cj = Math.floor(Math.min(a[1], b[1]) / CELL); cj <= Math.floor(Math.max(a[1], b[1]) / CELL); cj++) {
        const k = `${ci},${cj}`;
        const list = cells.get(k);
        if (list) list.push(idx);
        else cells.set(k, [idx]);
      }
    }
  });

  const reach = Math.ceil(clamp / CELL);
  const distance = (p: number[], a: number[], b: number[]) => {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len2 = dx * dx + dy * dy;
    let t = len2 > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2 : 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
  };

  return points.map((p) => {
    const ci = Math.floor(p[0] / CELL);
    const cj = Math.floor(p[1] / CELL);
    let best = clamp;
    const seen = new Set<number>();
    for (let i = ci - reach; i <= ci + reach; i++) {
      for (let j = cj - reach; j <= cj + reach; j++) {
        for (const idx of cells.get(`${i},${j}`) ?? []) {
          if (seen.has(idx)) continue;
          seen.add(idx);
          const d = distance(p, segs[idx][0], segs[idx][1]);
          if (d < best) best = d;
        }
      }
    }
    return best;
  });
}

export interface Pin {
  seam: Seam;
  center: [number, number, number];
  diameter: number;
  depth_each_side: number;
  clearance_mm: number;
}

/**
 * Pick dowel positions on one seam, `perSide` on each side of the axis, keeping
 * `clearance` of material around each hole and staying `minAxis` from the axis.
 * Farthest-point sampling seeded at the thickest spot, as in split.py.
 */
export function placePins(
  M: M3D,
  solid: Manifold,
  seam: Seam,
  diameter = PIN.diameter,
  depth = PIN.depth,
  perSide = PIN.perSide,
): Pin[] {
  const cs = section(M, solid, seam);
  const polys = cs.toPolygons() as number[][][];
  const { min, max } = cs.bounds();
  if (cs.isEmpty() || !polys.length) {
    cs.delete();
    return [];
  }

  const rp = diameter / 2;
  const need = rp + PIN.clearance;
  const lattice = insidePoints(polys, min, max).filter(([u]) => Math.abs(u) >= PIN.minAxis);
  const clear = distanceToBoundary(polys, lattice);
  cs.delete();

  const us: number[] = [];
  const vs: number[] = [];
  const cc: number[] = [];
  lattice.forEach((p, i) => {
    if (clear[i] >= need) {
      us.push(p[0]);
      vs.push(p[1]);
      cc.push(clear[i]);
    }
  });

  const pinVol = Math.PI * rp * rp * 2 * depth;
  const pins: Pin[] = [];

  for (const sign of [1, -1]) {
    const order: number[] = [];
    for (let i = 0; i < us.length; i++) if (Math.sign(us[i]) === sign) order.push(i);
    order.sort((a, b) => cc[b] - cc[a] || a - b);
    const chosen: [number, number][] = [];

    while (chosen.length < perSide && order.length) {
      let at = 0;
      if (chosen.length) {
        let bestD = -1;
        for (let k = 0; k < order.length; k++) {
          const i = order[k];
          let dmin = Infinity;
          for (const [a, b] of chosen) dmin = Math.min(dmin, Math.hypot(us[i] - a, vs[i] - b));
          if (dmin > bestD) {
            bestD = dmin;
            at = k;
          }
        }
        if (bestD < PIN.spacing) break;
      }
      let i = order.splice(at, 1)[0];

      // Re-centre on the thickest spot nearby (mid-plate, not at a face).
      let near = -1;
      for (let k = 0; k < order.length; k++) {
        const j = order[k];
        if (Math.hypot(us[j] - us[i], vs[j] - vs[i]) <= 6 && cc[j] > cc[i] && (near < 0 || cc[j] > cc[near])) near = k;
      }
      if (near >= 0) {
        const j = order.splice(near, 1)[0];
        order.push(i);
        i = j;
      }

      const pin = pinSolid(M, seam, us[i], vs[i], diameter, depth);
      const overlap = pin.intersect(solid).volume();
      pin.delete();
      if (overlap < 0.98 * pinVol) continue; // breaks through a thin wall

      chosen.push([us[i], vs[i]]);
      pins.push({
        seam,
        center: seamWorld(seam, us[i], vs[i]),
        diameter,
        depth_each_side: depth,
        clearance_mm: cc[i],
      });
    }
  }
  return pins;
}

function rotZ(k: number): number[][] {
  const [c, s] = [
    [1, 0],
    [0, 1],
    [-1, 0],
    [0, -1],
  ][((k % 4) + 4) % 4];
  return [
    [c, -s, 0],
    [s, c, 0],
    [0, 0, 1],
  ];
}

/** Dowels by quarter turns, so all four quadrants carry the same sockets. */
function placePinsC4(M: M3D, solid: Manifold, diameter: number, depth: number, perSide: number): Record<Seam, Pin[]> {
  const base = placePins(M, solid, "y", diameter, depth, perSide).filter((p) => p.center[0] > 0);
  const out: Record<Seam, Pin[]> = { x: [], y: [] };
  for (let k = 0; k < 4; k++) {
    for (const p of base) {
      const seam: Seam = k % 2 === 0 ? "y" : "x";
      out[seam].push({ ...p, seam, center: mul(rotZ(k), p.center) });
    }
  }
  return out;
}

/** Area mismatch of the +x half of the y section against the +y half of the x section. */
function seamMismatch(M: M3D, solid: Manifold): number {
  const half = M.CrossSection.square([1e5, 2e5], false).translate(0, -1e5);
  const a = section(M, solid, "y").intersect(half);
  const b = section(M, solid, "x").intersect(half);
  const both = a.intersect(b);
  const ratio = (a.area() + b.area() - 2 * both.area()) / Math.max(a.area(), 1e-9);
  half.delete();
  a.delete();
  b.delete();
  both.delete();
  return ratio;
}

function cutPins(M: M3D, pins: Pin[]): Manifold {
  const solids = pins.map((p) => {
    const [u, v] = mul(FRAMES[p.seam], p.center);
    return pinSolid(M, p.seam, u, v, p.diameter, p.depth_each_side);
  });
  const joined = M.Manifold.union(solids);
  for (const s of solids) s.delete();
  return joined;
}

function splitSolid(M: M3D, solid: Manifold, parts: number, pins: Record<Seam, Pin[]>): [string, Manifold][] {
  if (parts === 1) return [["full", solid]];
  const seams: Seam[] = parts === 2 ? ["x"] : ["x", "y"];
  const all = seams.flatMap((s) => pins[s] ?? []);

  let body = solid;
  if (all.length) {
    const cutter = cutPins(M, all);
    body = solid.subtract(cutter);
    cutter.delete();
    solid.delete();
  }

  const [right, left] = body.splitByPlane([1, 0, 0], 0);
  if (all.length) body.delete();
  if (parts === 2) return [["half-R", right], ["half-L", left]];

  const out: [string, Manifold][] = [];
  for (const [name, half] of [["R", right], ["L", left]] as const) {
    const [top, bottom] = half.splitByPlane([0, 1, 0], 0);
    half.delete();
    out.push([`${name}T`, top], [`${name}B`, bottom]);
  }
  // Quadrant numbering: counter-clockwise from +x +y, viewed from the mouth.
  const order: Record<string, number> = { RT: 1, LT: 2, LB: 3, RB: 4 };
  return out.sort((a, b) => order[a[0]] - order[b[0]]).map(([n, m]) => [`quarter-${order[n]}`, m] as [string, Manifold]);
}

export function partReport(solid: Manifold, bed?: number[]): Record<string, any> {
  const { min, max } = solid.boundingBox();
  const size = [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
  const rep: Record<string, any> = {
    size_mm: size,
    volume_cm3: solid.volume() / 1000,
    genus: solid.genus(),
    triangles: solid.numTri(),
    valid: String(solid.status()).includes("NoError"),
  };
  if (bed) {
    const [a, b] = [...size.slice(0, 2)].sort((x, y) => x - y);
    const [c, d] = [...bed.slice(0, 2)].sort((x, y) => x - y);
    rep.fits_bed = a <= c && b <= d && size[2] <= bed[2];
  }
  return rep;
}

export interface PartsResult {
  zip: Uint8Array;
  report: Record<string, any>;
}

/** Halves (2) or quarters (4) with dowel sockets, as a zip of STLs. */
export function exportParts(M: M3D, design: any, parts: number, stem: string): PartsResult {
  const { solid, info } = buildSolid(M, design);
  const bed: number[] = design?.print?.bed ?? info.report?.bed ?? [256, 256, 256];
  const c4 = parts === 4 && seamMismatch(M, solid) < 0.02;
  const seams: Seam[] = parts === 2 ? ["x"] : ["x", "y"];
  const pins: Record<Seam, Pin[]> = c4
    ? placePinsC4(M, solid, PIN.diameter, PIN.depth, PIN.perSide)
    : (Object.fromEntries(seams.map((s) => [s, placePins(M, solid, s)])) as Record<Seam, Pin[]>);

  const pieces = splitSolid(M, solid, parts, pins);
  const files: Record<string, Uint8Array> = {};
  const partReports: Record<string, any> = {};
  for (const [name, m] of pieces) {
    const mesh = m.getMesh();
    files[`${stem}-${name}.stl`] = stlBytes(mesh.vertProperties, mesh.triVerts);
    partReports[name] = partReport(m, bed);
  }
  for (const [, m] of pieces) m.delete();

  return {
    zip: zipSync(files, { level: 6 }),
    report: {
      ...info.report,
      holes: (info.holes ?? []).length,
      split: parts,
      c4,
      pins: { count: seams.reduce((n, s) => n + pins[s].length, 0), diameter: PIN.diameter, depth_each_side: PIN.depth },
      parts: partReports,
    },
  };
}
