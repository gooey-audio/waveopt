// TPU mould for casting the whole print body in concrete: a core and two
// bolted halves, printed directly in TPU (no master, no silicone). Twin of
// python/waveopt_studio/mould.py; docs/tpu-mould.md walks through the cast.
//
// Cast mouth-down. The core is a base slab under the faceplate front plus a
// plug that fills the flare and bore; it pulls out of the cast along +z (out of
// the mouth). The halves wrap the outer body, split on x = 0 or y = 0
// (whichever leaves less undercut), and slide off sideways. The rear face
// (driver face) is the open top: fill to the brim and screed. Ears on the sides
// carry the clamp bolts: bolts across the seam flanges hold the halves
// together, bolts through a bottom lip hold them down on the slab. Faceplate
// holes are cast in (pins on the core); holes that do not open on the faceplate
// front are reported for drilling after the cast. Vents run up from the rim of
// the faceplate back, the one big flat ceiling of a mouth-down pour.
//
// For smaller beds the same mould comes in quadrants (split=4): the shell and
// the core are cut on both x = 0 and y = 0 into four bolted quadrants and four
// keyed core quarters (see quadFrame).
//
// A rolled lip (faceplate.style = "roundover") has no flat front to part on:
// the halves part at the lip's widest point instead (see partingZ), and the
// core's slab, thicker by the lip in front of that, moulds the lip's front.
//
// A cradle stand (print.base.kind = "stand") comes with its own one-piece cup
// (see partCup): the stand is cast upside down, its floor face the open top.

import { zipSync } from "fflate";
import type { Manifold, Mat4, Vec3 } from "manifold-3d";
import { type Hole, type M3D, type Part, buildBody, buildPart, holeSolid, stlBytes } from "./print.js";
import { partReport } from "./split.js";

export const MOULD = {
  wall: 12.0, // TPU around the body
  base: 10.0, // core slab under the faceplate front
  ear: 20.0, // how far the clamp ears stand off the block
  flange: 8.0, // seam flange (per half) and bottom lip thickness
  bolt: 5.5, // M5 clearance
  pocket: 14.0, // nut/washer pocket diameter
  boltSpacing: 50.0,
  vent: 3.0, // air vents over the faceplate back
  ventSpacing: 40.0,
  key: 3.0, // registration bump radius
  keyFit: 0.3,
  segments: 32,
};

const TPU_G_CM3 = 1.21;
const TPU_FILL = 0.3; // 2-3 walls + 10-15% gyroid, roughly
const CONCRETE_G_CM3 = 2.3;
const G = 9.81;
const LOCKED_MM3 = 50; // release overlap above this means the piece is stuck
const CEILING_NUP = 0.7; // mould faces within ~45° of facing straight down

// The cup for a separate part (the cradle stand).
export const CUP = {
  wall: 6.0, // TPU around the part's outline
  floor: 5.0, // TPU under the deepest point of the cavity
};
const CONCRETE_MIN_MM = 10.0; // thinner concrete sections chip and crack

type Named = [string, Manifold];

export type MouldSplit = 2 | 4;

export interface MouldResult {
  /** core, half-R, half-L (or core-1..4, quad-1..4) in cast position (design coordinates). */
  parts: Named[];
  /** The concrete cast: the print body with the cast-in holes. */
  cast: Manifold;
  /** The outer envelope of the mould (block, ears, slab), before any cuts. */
  envelope: Manifold;
  /** The plane the halves split on: x = 0 or y = 0; "xy" for quadrants. */
  seam: Seam | "xy";
  report: Record<string, any>;
  /** A cup and its cast per separate part (the cradle stand), in print position. */
  extras: { name: string; cup: Manifold; cast: Manifold }[];
}

function box(M: M3D, x0: number, x1: number, y0: number, y1: number, z0: number, z1: number): Manifold {
  return M.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate(x0, y0, z0);
}

/** Cylinder from a to a + len along a principal axis. */
function rod(M: M3D, axis: "x" | "y" | "z", at: Vec3, len: number, d: number): Manifold {
  const c = M.Manifold.cylinder(len, d / 2, d / 2, MOULD.segments);
  const turned = axis === "x" ? c.rotate([0, 90, 0]) : axis === "y" ? c.rotate([-90, 0, 0]) : c;
  if (axis !== "z") c.delete();
  const moved = turned.translate(at);
  turned.delete();
  return moved;
}

/**
 * Seam flange plus a 45° gusset back to the block, so it prints unsupported.
 * The ear stands off the block face at `Yb` on the x = 0 seam; `swap` mirrors
 * it onto the y = 0 seam, standing off the block face at x = `Yb`.
 */
function seamEar(M: M3D, sx: number, sy: number, Yb: number, Xb: number, z0: number, z1: number, swap = false): Manifold {
  const { ear, flange } = MOULD;
  const reach = Math.min(flange + ear, Xb);
  const pts: [number, number][] = [
    [0, Yb],
    [0, Yb + ear],
    [flange, Yb + ear],
    [reach, Yb + ear - (reach - flange)],
    [reach, Yb],
  ].map(([x, y]) => (swap ? [sx * y, sy * x] : [sx * x, sy * y]) as [number, number]);
  const cs = new M.CrossSection([pts], "NonZero"); // mirroring flips the winding
  const prism = cs.extrude(z1 - z0).translate(0, 0, z0);
  cs.delete();
  return prism;
}

function unionAll(M: M3D, solids: Manifold[]): Manifold {
  const out = M.Manifold.union(solids);
  for (const s of solids) s.delete();
  return out;
}

/** Number of disconnected pieces. */
function count(m: Manifold): number {
  const comps = m.decompose();
  for (const c of comps) c.delete();
  return comps.length;
}

function linspace(a: number, b: number, n: number): number[] {
  if (n === 1) return [(a + b) / 2];
  return Array.from({ length: n }, (_, i) => a + ((b - a) * i) / (n - 1));
}

/** Overlap (mm³) of a piece with the cast after sliding it `d` mm along `dir`. */
function overlap(piece: Manifold, cast: Manifold, dir: Vec3, d: number): number {
  const moved = piece.translate(dir[0] * d, dir[1] * d, dir[2] * d);
  const hit = moved.intersect(cast);
  const v = Math.max(0, hit.volume());
  moved.delete();
  hit.delete();
  return v;
}

/** Faces the concrete rises under (air traps) and the hydrostatic uplift on the mould. */
function pourLoads(cast: Manifold, zRear: number): { ceiling_area_cm2: number; uplift_N: number; hold_down_kg: number } {
  const mesh = cast.getMesh();
  const p = mesh.vertProperties;
  const n = mesh.numProp;
  const t = mesh.triVerts;
  let ceiling = 0;
  let uplift = 0;
  for (let i = 0; i < t.length; i += 3) {
    const a = [p[t[i] * n], p[t[i] * n + 1], p[t[i] * n + 2]];
    const b = [p[t[i + 1] * n], p[t[i + 1] * n + 1], p[t[i + 1] * n + 2]];
    const c = [p[t[i + 2] * n], p[t[i + 2] * n + 1], p[t[i + 2] * n + 2]];
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const w = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    const nz = u[0] * w[1] - u[1] * w[0];
    const len = Math.hypot(u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], nz);
    if (len < 1e-12) continue;
    const area = len / 2;
    const up = -nz / len; // the cast is mouth-down, so "up" is -z
    const depth = (a[2] + b[2] + c[2]) / 3 - zRear;
    if (up <= 0 || depth < 0.5) continue; // the open top is not a ceiling
    if (up > CEILING_NUP) ceiling += area;
    uplift += CONCRETE_G_CM3 * 1000 * G * (depth / 1000) * (area / 1e6) * up;
  }
  return { ceiling_area_cm2: ceiling / 100, uplift_N: uplift, hold_down_kg: uplift / G };
}

/**
 * Height of the plane where the shell meets the core. A flat faceplate front
 * parts on itself. A rolled lip parts at its widest point, the top of the
 * highest face that looks back (design -z): everything in front of it faces
 * the mouth and comes away with the core, everything behind it with the shell.
 */
function partingZ(body: Manifold, rolled: boolean): number {
  const { min, max } = body.boundingBox();
  if (!rolled) return max[2];
  const mesh = body.getMesh();
  const p = mesh.vertProperties;
  const n = mesh.numProp;
  const t = mesh.triVerts;
  let z = min[2];
  for (let i = 0; i < t.length; i += 3) {
    const [a, b, c] = [t[i] * n, t[i + 1] * n, t[i + 2] * n];
    const u = [p[b] - p[a], p[b + 1] - p[a + 1], p[b + 2] - p[a + 2]];
    const w = [p[c] - p[a], p[c + 1] - p[a + 1], p[c + 2] - p[a + 2]];
    const nz = u[0] * w[1] - u[1] * w[0];
    const len = Math.hypot(u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], nz);
    if (len < 1e-12 || nz / len > -1e-3) continue;
    z = Math.max(z, p[a + 2], p[b + 2], p[c + 2]);
  }
  return Math.min(Math.max(z, min[2] + 1), max[2] - 1);
}

function inside(polys: number[][][], x: number, y: number): boolean {
  let hit = false;
  for (const ring of polys) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [a, b] = [ring[i], ring[j]];
      if (a[1] > y !== b[1] > y && x < a[0] + ((y - a[1]) * (b[0] - a[0])) / (b[1] - a[1])) hit = !hit;
    }
  }
  return hit;
}

/**
 * Vents over the biggest flat ceiling (the faceplate back, cast mouth-down):
 * air under it has nowhere to go, so drill straight up from its outer edge
 * through the halves to the open top, every `ventSpacing` mm.
 */
function vents(M: M3D, body: Manifold, zRear: number): Manifold[] {
  const { vent, ventSpacing } = MOULD;
  const mesh = body.getMesh();
  const p = mesh.vertProperties;
  const n = mesh.numProp;
  const t = mesh.triVerts;
  const byZ = new Map<number, number>();
  for (let i = 0; i < t.length; i += 3) {
    const [a, b, c] = [t[i] * n, t[i + 1] * n, t[i + 2] * n];
    const u = [p[b] - p[a], p[b + 1] - p[a + 1], p[b + 2] - p[a + 2]];
    const w = [p[c] - p[a], p[c + 1] - p[a + 1], p[c + 2] - p[a + 2]];
    const nz = u[0] * w[1] - u[1] * w[0];
    const len = Math.hypot(u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], nz);
    const z = (p[a + 2] + p[b + 2] + p[c + 2]) / 3;
    if (len < 1e-12 || -nz / len < 0.97 || z - zRear < 1) continue;
    const key = Math.round(z * 4) / 4;
    byZ.set(key, (byZ.get(key) ?? 0) + len / 2);
  }
  let zPlate = NaN;
  let most = 500; // mm²: smaller flat ceilings are left to vibration
  for (const [z, area] of byZ) if (area > most) [zPlate, most] = [z, area];
  if (Number.isNaN(zPlate)) return [];

  const r = vent / 2;
  const plate = body.slice(zPlate + 0.3);
  const behind = body.slice(zPlate - 0.3);
  const edge = plate.offset(-(r + 1.5), "Round");
  const keepOut = behind.offset(r + 2, "Round");
  const rings = edge.toPolygons() as number[][][];
  const blocked = keepOut.toPolygons() as number[][][];
  for (const cs of [plate, behind, edge, keepOut]) cs.delete();

  const out: Manifold[] = [];
  const sites: number[][] = [];
  for (const ring of rings) {
    let carry = ventSpacing / 2;
    for (let i = 0; i < ring.length; i++) {
      const [a, b] = [ring[i], ring[(i + 1) % ring.length]];
      const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
      for (let s = carry; s < seg; s += ventSpacing) {
        const x = a[0] + ((b[0] - a[0]) * s) / seg;
        const y = a[1] + ((b[1] - a[1]) * s) / seg;
        if (inside(blocked, x, y) || sites.some(([sx, sy]) => Math.hypot(x - sx, y - sy) < ventSpacing / 2)) continue;
        const v = rod(M, "z", [x, y, zRear - 1], zPlate - zRear + 1.01, vent);
        const clash = v.intersect(body.translate(0, 0, -0.05));
        const ok = clash.volume() < 0.5;
        clash.delete();
        if (ok) {
          sites.push([x, y]);
          out.push(v);
        } else v.delete();
      }
      carry = ((carry - seg) % ventSpacing + ventSpacing) % ventSpacing;
    }
  }
  return out;
}

interface Frame {
  parts: Named[];
  envelope: Manifold;
  seamBolts: number;
  /** Hold-down bolt sites (quadrants only). */
  baseSites?: number[][];
  vents: number;
}

/**
 * The mould in a frame whose seam is the plane x = 0: halves slide off along
 * ±x, the core along +z. `body` is the print body, `cast` the body less the
 * cast-in pins (the pins belong to the core). The shell meets the core's slab
 * at `zPart` (see partingZ).
 */
function mouldFrame(M: M3D, body: Manifold, cast: Manifold, zPart: number): Frame {
  const { wall, base, ear, flange, bolt, pocket, boltSpacing, key, keyFit } = MOULD;
  const bb = body.boundingBox();
  const [zRear, zFront] = [bb.min[2], bb.max[2]];
  const Xb = Math.max(-bb.min[0], bb.max[0]) + wall;
  const Yb = Math.max(-bb.min[1], bb.max[1]) + wall;
  const Ye = Yb + ear;
  const zBase = zFront + base; // the slab's underside

  // Envelope: block, seam ears (both halves, both sides), bottom lips, slab.
  // The halves are what the block (no slab) leaves outside the body. The core
  // is the rest, taken by subtraction: splitting at the faceplate plane leaves
  // a zero-thickness skin joining the plug to the halves, and solids that only
  // touch (plug on slab, pins on slab) do not fuse in a union.
  const upperSolids = [box(M, -Xb, Xb, -Yb, Yb, zRear, zPart)];
  for (const sx of [1, -1]) for (const sy of [1, -1]) upperSolids.push(seamEar(M, sx, sy, Yb, Xb, zRear, zPart));
  for (const sy of [1, -1]) upperSolids.push(box(M, -Xb, Xb, sy > 0 ? Yb : -Ye, sy > 0 ? Ye : -Yb, zPart - flange, zPart));
  const upper = unionAll(M, upperSolids);
  const slab = box(M, -Xb, Xb, -Ye, Ye, zPart, zBase);
  const envelope = upper.add(slab);
  slab.delete();

  const around = upper.subtract(body);
  upper.delete();
  const exterior: Manifold[] = [];
  for (const c of around.decompose()) {
    const b = c.boundingBox();
    if (Math.max(-b.min[0], b.max[0]) >= Xb - 1e-3) exterior.push(c);
    else c.delete();
  }
  around.delete();
  if (!exterior.length) throw new Error("mould: no material outside the body");
  const shell = unionAll(M, exterior);
  const inner = envelope.subtract(cast);
  const coreRaw = inner.subtract(shell);
  inner.delete();

  // Clamp bolts. x bolts through the seam flanges, clear of the bottom lip;
  // z bolts through the lip and slab, midway between the gusset and the end,
  // heads in pockets that leave base / 2 of slab under the lip.
  const yBolt = Yb + ear / 2;
  const zTop = zRear + pocket / 2 + 2;
  const zBot = zPart - flange - pocket / 2 - 2;
  const nx = zBot > zTop ? Math.max(2, Math.ceil((zBot - zTop) / boltSpacing) + 1) : 1;
  const xBoltZ = linspace(zTop, Math.max(zTop, zBot), nx);
  const xz = Math.min((flange + ear + Xb) / 2, Xb - pocket / 2 - 1);
  const cutters: Manifold[] = [];
  const xLen = flange + ear + 1;
  for (const sy of [1, -1]) {
    for (const z of xBoltZ) {
      cutters.push(rod(M, "x", [-xLen, sy * yBolt, z], 2 * xLen, bolt));
      cutters.push(rod(M, "x", [flange, sy * yBolt, z], xLen, pocket));
      cutters.push(rod(M, "x", [-flange - xLen, sy * yBolt, z], xLen, pocket));
    }
    for (const sx of [1, -1]) {
      cutters.push(rod(M, "z", [sx * xz, sy * yBolt, zPart - flange - 1], zBase - zPart + flange + 2, bolt));
      cutters.push(rod(M, "z", [sx * xz, sy * yBolt, zPart + base / 2], zBase - zPart - base / 2 + 1, pocket));
    }
  }
  const airVents = vents(M, body, zRear);
  const ventCount = airVents.length;
  const cutter = unionAll(M, cutters);
  const ventCutter = unionAll(M, airVents);

  // Registration: a bump on R that sits in a socket on L, mid-flange.
  const zKey = nx >= 2 ? (xBoltZ[0] + xBoltZ[1]) / 2 : (zRear + zPart - flange) / 2;
  const keyAt = (sy: number, r: number) => M.Manifold.sphere(r, MOULD.segments).translate(0, sy * yBolt, zKey);
  const bumps = unionAll(M, [keyAt(1, key), keyAt(-1, key)]);
  const sockets = unionAll(M, [keyAt(1, key + keyFit), keyAt(-1, key + keyFit)]);

  const bolted = shell.subtract(cutter);
  shell.delete();
  const cut = bolted.subtract(ventCutter);
  bolted.delete();
  ventCutter.delete();
  const [right, left] = cut.splitByPlane([1, 0, 0], 0);
  cut.delete();
  const [, bumpL] = bumps.splitByPlane([1, 0, 0], 0);
  bumps.delete();
  const halfR = right.add(bumpL);
  const halfL = left.subtract(sockets);
  for (const m of [right, left, bumpL, sockets]) m.delete();

  const core = coreRaw.subtract(cutter);
  coreRaw.delete();
  cutter.delete();
  return {
    parts: [
      ["core", core],
      ["half-R", halfR],
      ["half-L", halfL],
    ],
    envelope,
    seamBolts: 2 * nx,
    vents: ventCount,
  };
}

// Quadrant i (counter-clockwise from +x +y, seen from the mouth) and its signs.
const QUAD_SIGNS: [number, number][] = [
  [1, 1],
  [-1, 1],
  [-1, -1],
  [1, -1],
];

/**
 * Bottom lip on all four sides with a 45° chamfer under it back to the
 * block, so the quadrants print rear face down without supports.
 */
function lipCollar(M: M3D, Xb: number, Yb: number, Xe: number, Ye: number, zLow: number, zLip: number, zFront: number): Manifold {
  const pts: Vec3[] = QUAD_SIGNS.map(([sx, sy]) => [sx * Xb, sy * Yb, zLow] as Vec3);
  for (const [sx, sy] of QUAD_SIGNS) for (const z of [zLip, zFront]) pts.push([sx * Xe, sy * Ye, z]);
  return M.Manifold.hull(pts);
}

/** Drop the zero-volume slivers coplanar faces leave behind. Consumes `m`. */
function solid(M: M3D, m: Manifold): Manifold {
  const comps = m.decompose();
  m.delete();
  const keep = comps.filter((c) => c.volume() > 1);
  const out = M.Manifold.compose(keep.length ? keep : comps);
  for (const c of comps) c.delete();
  return out;
}

/** Cut on x = 0 and y = 0: quarters counter-clockwise from +x +y. Consumes `m`. */
function splitQuads(m: Manifold): Manifold[] {
  const [right, left] = m.splitByPlane([1, 0, 0], 0);
  const [q1, q4] = right.splitByPlane([0, 1, 0], 0);
  const [q2, q3] = left.splitByPlane([0, 1, 0], 0);
  for (const x of [m, right, left]) x.delete();
  return [q1, q2, q3, q4];
}

/**
 * Site k sits on the seam between quarters k-1 and k (counter-clockwise from
 * +x): a bump on quarter k, a socket in quarter k-1. Every quarter gets one
 * bump and one socket, so a C4 body gives four identical parts.
 */
function addKeys(M: M3D, parts: Manifold[], sites: Vec3[]): void {
  const { key, keyFit, segments } = MOULD;
  sites.forEach((at, i) => {
    const q = i % 4;
    const p = (q + 3) % 4;
    for (const [j, r, op] of [
      [q, key, "add"],
      [p, key + keyFit, "subtract"],
    ] as const) {
      const ball = M.Manifold.sphere(r, segments);
      const placed = ball.translate(at);
      const next = op === "add" ? parts[j].add(placed) : parts[j].subtract(placed);
      for (const x of [ball, placed, parts[j]]) x.delete();
      parts[j] = next;
    }
  });
}

/**
 * The mould cut into quadrants on x = 0 and y = 0, in design coordinates:
 * four core quarters that pull along +z and four shell quadrants bolted
 * together on both seams. Each quadrant is bolted twice through its lip to
 * the slab quarter under it, so every piece is held down on its own.
 */
function quadFrame(M: M3D, body: Manifold, cast: Manifold, zPart: number): Frame {
  const { wall, base, ear, flange, bolt, pocket, boltSpacing } = MOULD;
  const bb = body.boundingBox();
  const [zRear, zFront] = [bb.min[2], bb.max[2]];
  const Xb = Math.max(-bb.min[0], bb.max[0]) + wall;
  const Yb = Math.max(-bb.min[1], bb.max[1]) + wall;
  const [Xe, Ye] = [Xb + ear, Yb + ear];
  const zLip = zPart - flange;
  const zBase = zFront + base;
  const drop = Math.min(ear, zLip - zRear);

  // Envelope: block, seam ears on both seams, the lip collar and the slab.
  // Shell and core as in mouldFrame.
  const upperSolids = [box(M, -Xb, Xb, -Yb, Yb, zRear, zPart)];
  for (const sx of [1, -1]) for (const sy of [1, -1]) upperSolids.push(seamEar(M, sx, sy, Yb, Xb, zRear, zPart));
  for (const sx of [1, -1]) for (const sy of [1, -1]) upperSolids.push(seamEar(M, sx, sy, Xb, Yb, zRear, zPart, true));
  upperSolids.push(lipCollar(M, Xb, Yb, Xe, Ye, zLip - drop, zLip, zPart));
  const upper = unionAll(M, upperSolids);
  const slab = box(M, -Xe, Xe, -Ye, Ye, zPart, zBase);
  const envelope = upper.add(slab);
  slab.delete();

  const around = upper.subtract(body);
  upper.delete();
  const exterior: Manifold[] = [];
  for (const c of around.decompose()) {
    const b = c.boundingBox();
    if (Math.max(-b.min[0], b.max[0]) >= Xb - 1e-3) exterior.push(c);
    else c.delete();
  }
  around.delete();
  if (!exterior.length) throw new Error("mould: no material outside the body");
  const shell = unionAll(M, exterior);
  const inner = envelope.subtract(cast);
  const coreRaw = inner.subtract(shell);
  inner.delete();

  // Clamp bolts across both seams, clear of the collar; two hold-down bolts
  // per quadrant down through the lip and slab, nuts in wells under the lip.
  const [xBolt, yBolt] = [Xb + ear / 2, Yb + ear / 2];
  const zTop = zRear + pocket / 2 + 2;
  const zBot = zLip - drop - pocket / 2 - 2;
  const nx = zBot > zTop ? Math.max(2, Math.ceil((zBot - zTop) / boltSpacing) + 1) : 1;
  const boltZ = linspace(zTop, Math.max(zTop, zBot), nx);
  const xz = Math.min((flange + ear + Xb) / 2, Xb - pocket / 2 - 1);
  const yz = Math.min((flange + ear + Yb) / 2, Yb - pocket / 2 - 1);
  const len = flange + ear + 1;
  const cutters: Manifold[] = [];
  for (const s of [1, -1]) {
    for (const z of boltZ) {
      cutters.push(rod(M, "x", [-len, s * yBolt, z], 2 * len, bolt));
      cutters.push(rod(M, "x", [flange, s * yBolt, z], len, pocket));
      cutters.push(rod(M, "x", [-flange - len, s * yBolt, z], len, pocket));
      cutters.push(rod(M, "y", [s * xBolt, -len, z], 2 * len, bolt));
      cutters.push(rod(M, "y", [s * xBolt, flange, z], len, pocket));
      cutters.push(rod(M, "y", [s * xBolt, -flange - len, z], len, pocket));
    }
  }
  const sites: number[][] = [];
  for (const [sx, sy] of QUAD_SIGNS) sites.push([sx * xz, sy * yBolt], [sx * xBolt, sy * yz]);
  for (const [x, y] of sites) {
    cutters.push(rod(M, "z", [x, y, zLip - 1], zBase - zLip + 2, bolt));
    cutters.push(rod(M, "z", [x, y, zPart + base / 2], zBase - zPart - base / 2 + 1, pocket));
    cutters.push(rod(M, "z", [x, y, zLip - drop - 1], drop + 1, pocket));
  }
  const airVents = vents(M, body, zRear);
  const ventCount = airVents.length;
  const cutter = unionAll(M, cutters);
  const ventCutter = unionAll(M, airVents);

  // Registration: one key mid-flange on each half-seam of the shell, two on
  // each half-seam of the slab (under the ears and halfway to the axis).
  const zKey = nx >= 2 ? (boltZ[0] + boltZ[1]) / 2 : (zRear + zLip - drop) / 2;
  const ring = [
    [xBolt, 0],
    [0, yBolt],
    [-xBolt, 0],
    [0, -yBolt],
  ];
  const mid = [
    [Xb / 2, 0],
    [0, Yb / 2],
    [-Xb / 2, 0],
    [0, -Yb / 2],
  ];
  const zSlab = zFront + base / 2;

  const bolted = shell.subtract(cutter);
  shell.delete();
  const cut = bolted.subtract(ventCutter);
  bolted.delete();
  ventCutter.delete();
  const quads = splitQuads(cut);
  addKeys(M, quads, ring.map(([x, y]) => [x, y, zKey] as Vec3));
  const core = coreRaw.subtract(cutter);
  coreRaw.delete();
  cutter.delete();
  const cores = splitQuads(core);
  addKeys(M, cores, [...ring, ...mid].map(([x, y]) => [x, y, zSlab] as Vec3));
  return {
    parts: [...cores.map((m, i) => [`core-${i + 1}`, solid(M, m)] as Named), ...quads.map((m, i) => [`quad-${i + 1}`, solid(M, m)] as Named)],
    envelope,
    seamBolts: 4 * nx,
    baseSites: sites,
    vents: ventCount,
  };
}

/**
 * Core quarters pull along +z. Each shell quadrant tries a diagonal pull and
 * the two seam axes and keeps the diagonal unless an axis leaves clearly less
 * in the way: only the diagonal moves away from both neighbours.
 */
function quadRelease(parts: Named[], cast: Manifold): Record<string, any> {
  const release: Record<string, any> = {};
  for (const [name, m] of parts) {
    let pulls: Record<string, Vec3>;
    if (name.startsWith("core")) pulls = { z: [0, 0, 1] };
    else {
      const [sx, sy] = QUAD_SIGNS[Number(name.slice(-1)) - 1];
      const r = Math.sqrt(0.5);
      pulls = { diag: [sx * r, sy * r, 0], x: [sx, 0, 0], y: [0, sy, 0] };
    }
    const tried: Record<string, number> = {};
    for (const [n, d] of Object.entries(pulls)) tried[n] = overlap(m, cast, d, 5);
    let best = "";
    for (const n of Object.keys(pulls)) if (!best || tried[n] < tried[best] - 1) best = n;
    const at5 = tried[best];
    release[name] = {
      undercut_cm3_per_mm: overlap(m, cast, pulls[best], 1) / 1000,
      overlap_5mm_cm3: at5 / 1000,
      locked: at5 > LOCKED_MM3,
      pull: pulls[best],
    };
    if (Object.keys(pulls).length > 1) release[name].pulls_tried = Object.fromEntries(Object.entries(tried).map(([n, v]) => [n, v / 1000]));
  }
  return release;
}

/** Design -> frame: the y seam builds in a frame turned -90° about z (design y -> frame x). */
const TURN: Record<Seam, number> = { x: 0, y: -90 };
const turn = (m: Manifold, deg: number) => (deg ? m.rotate([0, 0, deg]) : m.translate(0, 0, 0));
const FRAME_PULLS: Record<string, Vec3> = { core: [0, 0, 1], "half-R": [1, 0, 0], "half-L": [-1, 0, 0] };

export type Seam = "x" | "y";

/**
 * The mould parts in cast position (design coordinates), the cast, the
 * envelope and the report. split=2: core and two halves; split=4: four core
 * quarters and four shell quadrants.
 */
export function buildMould(M: M3D, design: any, seams: Seam[] = ["x", "y"], split: MouldSplit = 2): MouldResult {
  const rolled = design?.faceplate?.style === "roundover";
  const { body, info } = buildBody(M, design);
  const zFront = body.boundingBox().max[2];
  const zRear = body.boundingBox().min[2];
  const zPart = partingZ(body, rolled);

  // Cast-in holes: the part of each hole that opens on the faceplate front
  // becomes a pin on the core. Anything else is drilled after casting.
  const pins: Manifold[] = [];
  const drill: Hole[] = [];
  for (const h of info.holes ?? []) {
    const cyl = holeSolid(M, h);
    const inBody = cyl.intersect(body);
    cyl.delete();
    const comps = inBody.decompose();
    inBody.delete();
    let castIn = false;
    for (const c of comps) {
      if (c.boundingBox().max[2] >= zFront - 0.01) {
        pins.push(c);
        castIn = true;
      } else c.delete();
    }
    if (!castIn || comps.length > 1) drill.push(h);
  }
  const pinSolid = pins.length ? unionAll(M, pins) : null;
  const cast = pinSolid ? body.subtract(pinSolid) : body.translate(0, 0, 0);
  pinSolid?.delete();

  let seam: Seam | "xy";
  let frame: Frame;
  let release: Record<string, any>;
  let parts: Named[];
  let envelope: Manifold;
  if (split === 4) {
    // Quadrants use both seams: no seam to choose.
    seam = "xy";
    frame = quadFrame(M, body, cast, zPart);
    parts = frame.parts;
    envelope = frame.envelope;
    release = quadRelease(parts, cast);
  } else {
    // Halves split on x = 0 or y = 0: a seam whose parts fit the bed first,
    // then whichever leaves less undercut. The ears stand out along the seam,
    // so on a wide mouth only the seam across the long axis may fit.
    const bed: number[] = design?.print?.bed ?? [256, 256, 256];
    let best: { seam: Seam; frame: Frame; release: Record<string, any>; score: number; fits: boolean } | null = null;
    for (const s of seams) {
      const b = turn(body, TURN[s]);
      const c = turn(cast, TURN[s]);
      const f = mouldFrame(M, b, c, zPart);
      const rel: Record<string, any> = {};
      let score = 0;
      for (const [name, m] of f.parts) {
        const at1 = overlap(m, c, FRAME_PULLS[name], 1);
        const at5 = overlap(m, c, FRAME_PULLS[name], 5);
        if (name !== "core") score += at5;
        rel[name] = { undercut_cm3_per_mm: at1 / 1000, overlap_5mm_cm3: at5 / 1000, locked: at5 > LOCKED_MM3 };
      }
      b.delete();
      c.delete();
      const fits = f.parts.every(([name, m]) => frameFitsBed(name, m, bed));
      if (!best || (fits && !best.fits) || (fits === best.fits && score < best.score - 1)) {
        if (best) disposeFrame(best.frame);
        best = { seam: s, frame: f, release: rel, score, fits };
      } else disposeFrame(f);
    }
    const halves = best!;
    seam = halves.seam;
    frame = halves.frame;
    release = halves.release;
    parts = frame.parts.map(([n, m]) => {
      const back = turn(m, -TURN[halves.seam]);
      m.delete();
      return [n, back];
    });
    envelope = turn(frame.envelope, -TURN[halves.seam]);
    frame.envelope.delete();
    for (const [name, r] of Object.entries(release)) r.pull = designPull(halves.seam, FRAME_PULLS[name]);
  }
  body.delete();

  const tpuCm3 = parts.reduce((s, [, m]) => s + m.volume(), 0) / 1000;
  const castCm3 = cast.volume() / 1000;
  const { flange, base } = MOULD;
  const baseBolts: Record<string, any> = { count: 4, grip_mm: flange + base / 2, suggest: "M5 × 20 + washer + nut" };
  if (frame.baseSites) Object.assign(baseBolts, { count: frame.baseSites.length, sites: frame.baseSites });
  const report: Record<string, any> = {
    ...info.report,
    mould: true,
    split,
    seam,
    parting: { rolled_lip: rolled, z_mm: zPart, below_front_mm: zFront - zPart },
    parts: {} as Record<string, any>,
    pieces: Object.fromEntries(parts.map(([n, m]) => [n, count(m)])),
    release,
    concrete: { volume_cm3: castCm3, kg: (castCm3 * CONCRETE_G_CM3) / 1000 },
    tpu: { solid_cm3: tpuCm3, est_grams: tpuCm3 * TPU_G_CM3 * TPU_FILL },
    bolts: {
      size: "M5",
      seam: { count: frame.seamBolts, grip_mm: 2 * flange, suggest: "M5 × 25 + 2 washers + nut" },
      base: baseBolts,
    },
    holes_cast: (info.holes ?? []).length - drill.length,
    holes_drill: drill.map((h) => ({ kind: (h as any).kind, center: h.center, diameter: h.diameter, from_z: h.z0, to_z: h.z1 })),
    pour: { ...pourLoads(cast, zRear), fill_height_mm: zFront - zRear, vents: frame.vents, vent_diameter_mm: MOULD.vent },
  };
  if (split === 4) report.keys = { shell: 4, core: 8, radius_mm: MOULD.key, fit_mm: MOULD.keyFit };
  return { parts, cast, envelope, seam, report, extras: cups(M, info.parts ?? [], report) };
}

/** Separate parts (the cradle stand) each get a cup of their own. */
function cups(M: M3D, parts: Part[], report: Record<string, any>): MouldResult["extras"] {
  const extras: MouldResult["extras"] = [];
  for (const part of parts) {
    const c = partCup(M, part);
    extras.push({ name: part.name, cup: c.cup, cast: c.cast });
    (report.extras ??= {})[part.name] = c.report;
  }
  return extras;
}

/** The part's shadow on the xy plane, holes filled in. */
function outline(M: M3D, m: Manifold) {
  const shadow = m.project();
  // Outer rings run counter-clockwise (positive area).
  const rings = shadow.toPolygons().filter((r) => r.reduce((s, a, i) => {
    const b = r[(i + 1) % r.length];
    return s + a[0] * b[1] - b[0] * a[1];
  }, 0) > 0);
  shadow.delete();
  return new M.CrossSection(rings, "Positive");
}

/**
 * A one-piece TPU cup for a separate part built floor-down (the cradle
 * stand). The stand is a heightfield over its floor with vertical holes, so it
 * casts upside down: the floor face is the open top (fill to the brim and
 * screed), every cavity face is under the concrete (no air traps, no uplift),
 * and the cast lifts straight out. The screw holes come out of the cut as TPU
 * pins standing up from the cup floor. The cup has a flat bottom and its
 * cavity faces up, so it prints as it is used, without supports. Cup and cast
 * are returned in that (print) position.
 */
function partCup(M: M3D, part: Part): { cup: Manifold; cast: Manifold; report: Record<string, any> } {
  const upright = buildPart(M, part);
  const { min: lo, max: hi } = upright.boundingBox();
  const height = hi[2] - lo[2];
  const top = CUP.floor + height;
  const flipped = upright.rotate([180, 0, 0]);
  const fb = flipped.boundingBox();
  const cast = flipped.translate(-(fb.min[0] + fb.max[0]) / 2, -(fb.min[1] + fb.max[1]) / 2, top - fb.max[2]);
  flipped.delete();
  const shadow = outline(M, cast);
  const ring = shadow.offset(CUP.wall, "Round");
  const outer = ring.extrude(top);
  const cup = solid(M, outer.subtract(cast));
  for (const x of [shadow, ring, outer]) x.delete();

  // Thinnest concrete: the lowest face that looks up when the stand stands on
  // its floor (the saddle bottom, the arm, the feet, the pad).
  const mesh = upright.getMesh();
  const p = mesh.vertProperties;
  const n = mesh.numProp;
  const t = mesh.triVerts;
  let lowest = Infinity;
  for (let i = 0; i < t.length; i += 3) {
    const [a, b, c] = [t[i] * n, t[i + 1] * n, t[i + 2] * n];
    const u = [p[b] - p[a], p[b + 1] - p[a + 1], p[b + 2] - p[a + 2]];
    const w = [p[c] - p[a], p[c + 1] - p[a + 1], p[c + 2] - p[a + 2]];
    const nz = u[0] * w[1] - u[1] * w[0];
    const len = Math.hypot(u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], nz);
    // Within ~40° of straight up: skips the 45° countersinks.
    if (len > 1e-12 && nz / len > 0.75) lowest = Math.min(lowest, p[a + 2], p[b + 2], p[c + 2]);
  }
  const thinnest = Number.isFinite(lowest) ? lowest - lo[2] : height;
  const holes = upright.genus();
  upright.delete();

  const down: Vec3 = [0, 0, -1];
  const at1 = overlap(cup, cast, down, 1);
  const at5 = overlap(cup, cast, down, 5);
  const castCm3 = cast.volume() / 1000;
  const tpuCm3 = cup.volume() / 1000;
  const report = {
    cup: { wall_mm: CUP.wall, floor_mm: CUP.floor },
    fill_height_mm: height,
    concrete: { volume_cm3: castCm3, kg: (castCm3 * CONCRETE_G_CM3) / 1000 },
    tpu: { solid_cm3: tpuCm3, est_grams: tpuCm3 * TPU_G_CM3 * TPU_FILL },
    release: {
      undercut_cm3_per_mm: at1 / 1000,
      overlap_5mm_cm3: at5 / 1000,
      locked: at5 > LOCKED_MM3,
      pull: [0, 0, 1], // the cast lifts out of the cup
    },
    pieces: count(cup),
    holes_cast: holes,
    thinnest_mm: thinnest,
    thin: thinnest < CONCRETE_MIN_MM,
    notes: [...(part.notes ?? [])],
  };
  return { cup, cast, report };
}

function disposeFrame(f: Frame): void {
  for (const [, m] of f.parts) m.delete();
  f.envelope.delete();
}

/** A frame pull direction in design coordinates. */
function designPull(seam: Seam, v: Vec3): Vec3 {
  return seam === "x" ? v : [-v[1], v[0], v[2]];
}

/**
 * Whether a halves part, in the seam frame, fits the bed in its print pose
 * (printPose): the core lies slab down, each half lies on its outer face.
 */
function frameFitsBed(name: string, m: Manifold, bed: number[]): boolean {
  const { min, max } = m.boundingBox();
  const [dx, dy, dz] = [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
  const [foot, height] = name.startsWith("half-") ? [[dz, dy], dx] : [[dx, dy], dz];
  const f = [...foot].sort((a, b) => a - b);
  const b = [bed[0], bed[1]].sort((a, b) => a - b);
  return f[0] <= b[0] && f[1] <= b[1] && height <= bed[2];
}

/**
 * Lay each part on the bed: halves parting-face up, core (and core quarters)
 * slab down, quadrants rear face down as cast.
 */
function printPose(name: string, design: Manifold, seam: Seam | "xy"): Manifold {
  let turned: Manifold;
  if (name.startsWith("quad-")) turned = design.translate(0, 0, 0);
  else {
    const m = turn(design, seam === "xy" ? 0 : TURN[seam]);
    // Column-major: x' = z, z' = -x (R) / x' = -z, z' = x (L) / flip about x (core).
    const R: Mat4 = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1];
    const L: Mat4 = [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 0, 1];
    const C: Mat4 = [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1];
    turned = m.transform(name === "half-R" ? R : name === "half-L" ? L : C);
    m.delete();
  }
  const { min, max } = turned.boundingBox();
  const out = turned.translate(-(min[0] + max[0]) / 2, -(min[1] + max[1]) / 2, -min[2]);
  turned.delete();
  return out;
}

/** A quadrant's pull: diagonal (+x +y), along +x, ... */
function pullLabel(v: number[]): string {
  const axes = ["x", "y"].flatMap((a, i) => (Math.abs(v[i]) > 1e-9 ? [`${v[i] > 0 ? "+" : "-"}${a}`] : []));
  return axes.length === 2 ? `diagonal (${axes.join(" ")})` : `along ${axes[0]}`;
}

function readme(stem: string, rep: Record<string, any>): string {
  const standCups = Object.entries(rep.extras ?? {}).flatMap(([name, r]) => ["", ...cupReadme(stem, name, r)]);
  const f = (v: number, d = 0) => v.toFixed(d);
  const locked = Object.entries(rep.release).filter(([, r]: any) => r.locked).map(([n]) => n);
  const drill = rep.holes_drill as any[];
  const quads = rep.split === 4;
  const parts = quads
    ? [
        `  ${stem}-mould-core-1..4.stl  slab down; each carries a quarter of the plug and its pins`,
        `  ${stem}-mould-quad-1..4.stl  rear (open-top) face down, lips up; no supports needed`,
        "Quarters are numbered counter-clockwise from +x +y, seen from the mouth; core-N sits under quad-N.",
        "Each part has a key bump on one seam face and a key socket on the other.",
      ]
    : [
        `  ${stem}-mould-core.stl    slab down; the plug fills the flare and bore`,
        `  ${stem}-mould-half-R.stl  outer face down, parting face up (has the key bumps)`,
        `  ${stem}-mould-half-L.stl  outer face down, parting face up (has the key sockets)`,
      ];
  const hardware = quads
    ? [
        `  ${rep.bolts.seam.count} x ${rep.bolts.seam.suggest} (seam flanges, both seams)`,
        `  ${rep.bolts.base.count} x ${rep.bolts.base.suggest} (two per quadrant through its lip and its slab quarter; heads in the slab pockets, nuts in the wells under the lip)`,
      ]
    : [
        `  ${rep.bolts.seam.count} x ${rep.bolts.seam.suggest} (seam flanges)`,
        `  ${rep.bolts.base.count} x ${rep.bolts.base.suggest} (bottom lips to the slab; heads in the slab pockets)`,
      ];
  const assemble = quads
    ? [
        "  3. Lay the four core quarters slab-down on a level surface, keys engaged, and check the plug",
        "     quarters meet along their full height (tape across the plug's top face holds them). Stand quad-N",
        "     on core-N, bumps into sockets, bolt both seams, then bolt each lip to its slab quarter.",
      ]
    : [
        "  3. Stand the core slab-down on a level surface. Press the halves together round it",
        "     (bumps into sockets), bolt the seam flanges, then bolt the lips to the slab.",
      ];
  const demould = quads
    ? [
        "  5. Cure 24-48 h, keeping it damp. Unbolt, take each quadrant off along its pull (below), lift the cast",
        "     off the core, then draw the core quarters out of the mouth one at a time.",
      ]
    : ["  5. Cure 24-48 h, keeping it damp. Unbolt, slide the halves off sideways, then lift the cast off the core."];
  const pulls = Object.entries(rep.release)
    .filter(([n]) => n.startsWith("quad-"))
    .map(([n, r]: [string, any]) => `${n} ${pullLabel(r.pull)}`);
  return [
    `TPU concrete mould for ${stem}` + (quads ? " (quadrants)" : ""),
    "",
    "Parts (STLs are already in print orientation):",
    ...parts,
    "",
    "Print: TPU 95A (85A demoulds easier but prints harder), 2-3 walls, 10-15% gyroid,",
    `about ${f(rep.tpu.est_grams)} g of TPU in total.`,
    "",
    "Hardware:",
    ...hardware,
    "",
    "Cast (mouth down, rear face is the open top):",
    "  1. Coat every cavity face with release (form oil, vegetable oil or Vaseline).",
    "  2. Wipe a thin film of Vaseline on the parting faces to seal them.",
    ...assemble,
    `  4. Pour ${f(rep.concrete.kg, 2)} kg of fine concrete (pancake-batter consistency) to the brim,`,
    `     ${f(rep.pour.fill_height_mm)} mm deep. Tap/vibrate the mould to raise air, then screed the top flat:`,
    "     it becomes the driver face.",
    ...demould,
    "",
    `Air traps: ${f(rep.pour.ceiling_area_cm2)} cm² of mould face points within 45° of straight down; vibrate well.`,
    ...(rep.pour.vents
      ? [`${rep.pour.vents} × Ø${rep.pour.vent_diameter_mm} mm vents run up from the faceplate back's rim: concrete showing in them means the rim is full. Snap the sprues off the cast.`]
      : []),
    `Uplift on the mould at full fill: ${f(rep.pour.uplift_N, 1)} N; the base bolts carry it.`,
    ...(quads
      ? [
          `Quadrants split on the x = 0 and y = 0 planes. Pulls: ${pulls.join(", ")}.`,
          "The core seams cross the faceplate front and the flare: seal them with Vaseline and sand off any fin.",
        ]
      : [`Halves split on the ${rep.seam} = 0 plane.`]),
    ...(rep.parting?.rolled_lip
      ? [
          `Rolled lip: the ${quads ? "quadrants" : "halves"} meet the core ${f(rep.parting.below_front_mm)} mm behind the lip's front, at its widest point;`,
          "the core's slab moulds the front of the lip. Sand off the fin the seam leaves round the lip.",
        ]
      : []),
    ...(locked.length
      ? locked.map(
          (n) =>
            `Undercut: ${n} does not slide straight off (${f(rep.release[n].undercut_cm3_per_mm, 2)} cm³ in the way per mm of pull). ` +
            "Shallow undercuts flex out of TPU; a few cm³/mm or more (a dome pocket, a strong twist) will trap it.",
        )
      : ["Release check: every part slides straight off."]),
    `Holes cast in: ${rep.holes_cast}.`,
    ...(drill.length
      ? [`Drill after casting (${drill.length}):`, ...drill.map((h) => `  ${h.kind} Ø${f(h.diameter, 1)} at (${f(h.center[0], 1)}, ${f(h.center[1], 1)}), z ${f(h.from_z, 1)}..${f(h.to_z, 1)}`)]
      : []),
    ...standCups,
    "",
  ].join("\n");
}

function cupReadme(stem: string, name: string, r: any): string[] {
  const f = (v: number, d = 0) => v.toFixed(d);
  const label = name === "stand" ? "cradle stand" : name;
  return [
    `${label[0].toUpperCase()}${label.slice(1)} mould: one piece, cast upside down`,
    `  ${stem}-mould-${name}.stl  flat bottom on the bed, cavity up; no supports needed`,
    `  About ${f(r.tpu.est_grams)} g of TPU, same settings as above. No bolts.`,
    "  1. Coat the cavity and the pins with release; stand the cup on a level surface.",
    `  2. Pour ${f(r.concrete.kg, 2)} kg of fine concrete to the brim, ${f(r.fill_height_mm)} mm deep at the deepest.`,
    "     Tap/vibrate, then screed the top flat: it becomes the face that sits on the cabinet.",
    "  3. Cure 24-48 h, keeping it damp. Flex the walls out and lift the cast straight up.",
    `  Screw holes cast in (TPU pins): ${r.holes_cast}.`,
    ...(r.release.locked
      ? [`  Undercut: the cast does not lift straight out (${f(r.release.undercut_cm3_per_mm, 2)} cm³ in the way per mm); flex the cup off it.`]
      : []),
    ...(r.thin
      ? [`  Thin concrete: the thinnest section is ${f(r.thinnest_mm, 1)} mm (below ${CONCRETE_MIN_MM} mm chips and cracks). Raise Foot thickness, Arm height or Base below plate.`]
      : []),
    ...r.notes.map((n: string) => `  ${n}`),
  ];
}

export interface MouldExport {
  zip: Uint8Array;
  report: Record<string, any>;
}

/** The mould (halves or quadrants) as a zip of print-ready STLs plus a README. */
export function exportMould(M: M3D, design: any, stem: string, split: MouldSplit = 2): MouldExport {
  const { parts, cast, envelope, seam, report, extras } = buildMould(M, design, undefined, split);
  const bed: number[] = design?.print?.bed ?? report.bed ?? [256, 256, 256];
  const files: Record<string, Uint8Array> = {};
  for (const [name, m] of parts) {
    const posed = printPose(name, m, seam);
    const mesh = posed.getMesh();
    files[`${stem}-mould-${name}.stl`] = stlBytes(mesh.vertProperties, mesh.triVerts);
    report.parts[name] = partReport(posed, bed);
    posed.delete();
    m.delete();
  }
  for (const { name, cup, cast: c } of extras) {
    const mesh = cup.getMesh(); // already in print position
    files[`${stem}-mould-${name}.stl`] = stlBytes(mesh.vertProperties, mesh.triVerts);
    report.parts[name] = partReport(cup, bed);
    cup.delete();
    c.delete();
  }
  cast.delete();
  envelope.delete();
  files[`${stem}-mould-README.txt`] = new TextEncoder().encode(readme(stem, report));
  return { zip: zipSync(files, { level: 6 }), report };
}
