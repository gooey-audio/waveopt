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

import { zipSync } from "fflate";
import type { Manifold, Mat4, Vec3 } from "manifold-3d";
import { GeometryError, type Hole, type M3D, buildBody, holeSolid, stlBytes } from "./print.js";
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

type Named = [string, Manifold];

export interface MouldResult {
  /** core, half-R, half-L in cast position (design coordinates). */
  parts: Named[];
  /** The concrete cast: the print body with the cast-in holes. */
  cast: Manifold;
  /** The outer envelope of the mould (block, ears, slab), before any cuts. */
  envelope: Manifold;
  /** The plane the halves split on: x = 0 or y = 0. */
  seam: Seam;
  report: Record<string, any>;
}

function box(M: M3D, x0: number, x1: number, y0: number, y1: number, z0: number, z1: number): Manifold {
  return M.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate(x0, y0, z0);
}

/** Cylinder from a to a + len along a principal axis. */
function rod(M: M3D, axis: "x" | "z", at: Vec3, len: number, d: number): Manifold {
  const c = M.Manifold.cylinder(len, d / 2, d / 2, MOULD.segments);
  const turned = axis === "x" ? c.rotate([0, 90, 0]) : c;
  if (axis === "x") c.delete();
  const moved = turned.translate(at);
  turned.delete();
  return moved;
}

/** Seam flange plus a 45° gusset back to the block, so it prints unsupported. */
function seamEar(M: M3D, sx: number, sy: number, Yb: number, Xb: number, z0: number, z1: number): Manifold {
  const { ear, flange } = MOULD;
  const reach = Math.min(flange + ear, Xb);
  const pts: [number, number][] = [
    [0, Yb],
    [0, Yb + ear],
    [flange, Yb + ear],
    [reach, Yb + ear - (reach - flange)],
    [reach, Yb],
  ].map(([x, y]) => [sx * x, sy * y] as [number, number]);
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
  vents: number;
}

/**
 * The mould in a frame whose seam is the plane x = 0: halves slide off along
 * ±x, the core along +z. `body` is the print body, `cast` the body less the
 * cast-in pins (the pins belong to the core).
 */
function mouldFrame(M: M3D, body: Manifold, cast: Manifold): Frame {
  const { wall, base, ear, flange, bolt, pocket, boltSpacing, key, keyFit } = MOULD;
  const bb = body.boundingBox();
  const [zRear, zFront] = [bb.min[2], bb.max[2]];
  const Xb = Math.max(-bb.min[0], bb.max[0]) + wall;
  const Yb = Math.max(-bb.min[1], bb.max[1]) + wall;
  const Ye = Yb + ear;

  // Envelope: block, seam ears (both halves, both sides), bottom lips, slab.
  // The halves are what the block (no slab) leaves outside the body. The core
  // is the rest, taken by subtraction: splitting at the faceplate plane leaves
  // a zero-thickness skin joining the plug to the halves, and solids that only
  // touch (plug on slab, pins on slab) do not fuse in a union.
  const upperSolids = [box(M, -Xb, Xb, -Yb, Yb, zRear, zFront)];
  for (const sx of [1, -1]) for (const sy of [1, -1]) upperSolids.push(seamEar(M, sx, sy, Yb, Xb, zRear, zFront));
  for (const sy of [1, -1]) upperSolids.push(box(M, -Xb, Xb, sy > 0 ? Yb : -Ye, sy > 0 ? Ye : -Yb, zFront - flange, zFront));
  const upper = unionAll(M, upperSolids);
  const slab = box(M, -Xb, Xb, -Ye, Ye, zFront, zFront + base);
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
  // z bolts through the lip and slab, midway between the gusset and the end.
  const yBolt = Yb + ear / 2;
  const zTop = zRear + pocket / 2 + 2;
  const zBot = zFront - flange - pocket / 2 - 2;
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
      cutters.push(rod(M, "z", [sx * xz, sy * yBolt, zFront - flange - 1], flange + base + 2, bolt));
      cutters.push(rod(M, "z", [sx * xz, sy * yBolt, zFront + base / 2], base / 2 + 1, pocket));
    }
  }
  const airVents = vents(M, body, zRear);
  const ventCount = airVents.length;
  const cutter = unionAll(M, cutters);
  const ventCutter = unionAll(M, airVents);

  // Registration: a bump on R that sits in a socket on L, mid-flange.
  const zKey = nx >= 2 ? (xBoltZ[0] + xBoltZ[1]) / 2 : (zRear + zFront - flange) / 2;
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

/** Design -> frame: the y seam builds in a frame turned -90° about z (design y -> frame x). */
const TURN: Record<Seam, number> = { x: 0, y: -90 };
const turn = (m: Manifold, deg: number) => (deg ? m.rotate([0, 0, deg]) : m.translate(0, 0, 0));
const FRAME_PULLS: Record<string, Vec3> = { core: [0, 0, 1], "half-R": [1, 0, 0], "half-L": [-1, 0, 0] };

export type Seam = "x" | "y";

/** The three mould parts in cast position (design coordinates), the cast, and the report. */
export function buildMould(M: M3D, design: any, seams: Seam[] = ["x", "y"]): MouldResult {
  // The mould parts on the flat faceplate front; a rolled lip has none.
  if (design?.faceplate?.style === "roundover") {
    throw new GeometryError("The TPU mould needs a flat faceplate front. Set Faceplate > Front to Flat flange.");
  }
  const { body, info } = buildBody(M, design);
  const zFront = body.boundingBox().max[2];
  const zRear = body.boundingBox().min[2];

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

  // Halves split on x = 0 or y = 0, whichever leaves less undercut.
  let best: { seam: Seam; frame: Frame; release: Record<string, any>; score: number } | null = null;
  for (const seam of seams) {
    const b = turn(body, TURN[seam]);
    const c = turn(cast, TURN[seam]);
    const frame = mouldFrame(M, b, c);
    const release: Record<string, any> = {};
    let score = 0;
    for (const [name, m] of frame.parts) {
      const at1 = overlap(m, c, FRAME_PULLS[name], 1);
      const at5 = overlap(m, c, FRAME_PULLS[name], 5);
      if (name !== "core") score += at5;
      release[name] = { undercut_cm3_per_mm: at1 / 1000, overlap_5mm_cm3: at5 / 1000, locked: at5 > LOCKED_MM3 };
    }
    b.delete();
    c.delete();
    if (!best || score < best.score - 1) {
      if (best) disposeFrame(best.frame);
      best = { seam, frame, release, score };
    } else disposeFrame(frame);
  }
  const { seam, frame, release } = best!;
  const parts: Named[] = frame.parts.map(([n, m]) => {
    const back = turn(m, -TURN[seam]);
    m.delete();
    return [n, back];
  });
  const envelope = turn(frame.envelope, -TURN[seam]);
  frame.envelope.delete();
  for (const [name, r] of Object.entries(release)) r.pull = designPull(seam, FRAME_PULLS[name]);
  body.delete();

  const tpuCm3 = parts.reduce((s, [, m]) => s + m.volume(), 0) / 1000;
  const castCm3 = cast.volume() / 1000;
  const { flange, base } = MOULD;
  const report = {
    ...info.report,
    mould: true,
    seam,
    parts: {} as Record<string, any>,
    pieces: Object.fromEntries(parts.map(([n, m]) => [n, count(m)])),
    release,
    concrete: { volume_cm3: castCm3, kg: (castCm3 * CONCRETE_G_CM3) / 1000 },
    tpu: { solid_cm3: tpuCm3, est_grams: tpuCm3 * TPU_G_CM3 * TPU_FILL },
    bolts: {
      size: "M5",
      seam: { count: frame.seamBolts, grip_mm: 2 * flange, suggest: "M5 × 25 + 2 washers + nut" },
      base: { count: 4, grip_mm: flange + base / 2, suggest: "M5 × 20 + washer + nut" },
    },
    holes_cast: (info.holes ?? []).length - drill.length,
    holes_drill: drill.map((h) => ({ kind: (h as any).kind, center: h.center, diameter: h.diameter, from_z: h.z0, to_z: h.z1 })),
    pour: { ...pourLoads(cast, zRear), fill_height_mm: zFront - zRear, vents: frame.vents, vent_diameter_mm: MOULD.vent },
  };
  return { parts, cast, envelope, seam, report };
}

function disposeFrame(f: Frame): void {
  for (const [, m] of f.parts) m.delete();
  f.envelope.delete();
}

/** A frame pull direction in design coordinates. */
function designPull(seam: Seam, v: Vec3): Vec3 {
  return seam === "x" ? v : [-v[1], v[0], v[2]];
}

/** Lay each part on the bed: halves parting-face up, core slab down. */
function printPose(name: string, design: Manifold, seam: Seam): Manifold {
  const m = turn(design, TURN[seam]);
  // Column-major: x' = z, z' = -x (R) / x' = -z, z' = x (L) / flip about x (core).
  const R: Mat4 = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1];
  const L: Mat4 = [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 0, 1];
  const C: Mat4 = [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1];
  const turned = m.transform(name === "half-R" ? R : name === "half-L" ? L : C);
  m.delete();
  const { min, max } = turned.boundingBox();
  const out = turned.translate(-(min[0] + max[0]) / 2, -(min[1] + max[1]) / 2, -min[2]);
  turned.delete();
  return out;
}

function readme(stem: string, rep: Record<string, any>): string {
  const f = (v: number, d = 0) => v.toFixed(d);
  const locked = Object.entries(rep.release).filter(([, r]: any) => r.locked).map(([n]) => n);
  const drill = rep.holes_drill as any[];
  return [
    `TPU concrete mould for ${stem}`,
    "",
    "Parts (STLs are already in print orientation):",
    `  ${stem}-mould-core.stl    slab down; the plug fills the flare and bore`,
    `  ${stem}-mould-half-R.stl  outer face down, parting face up (has the key bumps)`,
    `  ${stem}-mould-half-L.stl  outer face down, parting face up (has the key sockets)`,
    "",
    "Print: TPU 95A (85A demoulds easier but prints harder), 2-3 walls, 10-15% gyroid,",
    `about ${f(rep.tpu.est_grams)} g of TPU in total.`,
    "",
    "Hardware:",
    `  ${rep.bolts.seam.count} x ${rep.bolts.seam.suggest} (seam flanges)`,
    `  ${rep.bolts.base.count} x ${rep.bolts.base.suggest} (bottom lips to the slab; heads in the slab pockets)`,
    "",
    "Cast (mouth down, rear face is the open top):",
    "  1. Coat every cavity face with release (form oil, vegetable oil or Vaseline).",
    "  2. Wipe a thin film of Vaseline on the parting faces to seal them.",
    "  3. Stand the core slab-down on a level surface. Press the halves together round it",
    "     (bumps into sockets), bolt the seam flanges, then bolt the lips to the slab.",
    `  4. Pour ${f(rep.concrete.kg, 2)} kg of fine concrete (pancake-batter consistency) to the brim,`,
    `     ${f(rep.pour.fill_height_mm)} mm deep. Tap/vibrate the mould to raise air, then screed the top flat:`,
    "     it becomes the driver face.",
    "  5. Cure 24-48 h, keeping it damp. Unbolt, slide the halves off sideways, then lift the cast off the core.",
    "",
    `Air traps: ${f(rep.pour.ceiling_area_cm2)} cm² of mould face points within 45° of straight down; vibrate well.`,
    ...(rep.pour.vents
      ? [`${rep.pour.vents} × Ø${rep.pour.vent_diameter_mm} mm vents run up from the faceplate back's rim: concrete showing in them means the rim is full. Snap the sprues off the cast.`]
      : []),
    `Uplift on the mould at full fill: ${f(rep.pour.uplift_N, 1)} N; the base bolts carry it.`,
    `Halves split on the ${rep.seam} = 0 plane.`,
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
    "",
  ].join("\n");
}

export interface MouldExport {
  zip: Uint8Array;
  report: Record<string, any>;
}

/** The mould as a zip of print-ready STLs plus a README. */
export function exportMould(M: M3D, design: any, stem: string): MouldExport {
  const { parts, cast, envelope, seam, report } = buildMould(M, design);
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
  cast.delete();
  envelope.delete();
  files[`${stem}-mould-README.txt`] = new TextEncoder().encode(readme(stem, report));
  return { zip: zipSync(files, { level: 6 }), report };
}
