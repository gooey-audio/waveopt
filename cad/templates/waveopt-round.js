// WaveOpt round waveguide: a print body for a compression driver, built as a Replicad solid.
//
// Template: waveopt-round v1 (the WaveOpt CAD proof of concept; see docs/cad.md).
// Frame: millimetres, horn axis on +Z, throat at z = 0, mouth (baffle plane) at z = depth,
// +Y up. The rear face, with the driver holes, is at z = -rearThickness.
//
// The acoustic wall is the OS-SE profile of crates/horn-geometry/src/waveguide/surface.rs
// (oblate spheroid plus superellipse termination, then the morph onto the round mouth),
// sampled and fitted with one B-spline and revolved. The outer body follows
// crates/horn-mesh/src/waveguide_mesh.rs (OuterBody): a shell `wall` thick round the cavity
// that grows outward by at most `maxOverhangDeg` per layer, plus the 45° chamfer under the
// faceplate, the driver boss and the faceplate.
//
// Edit freely: the parameters below are plain literals that WaveOpt Studio reads and rewrites
// in place when you reopen this file there, and everything else (extra features, comments,
// formatting) is kept as you wrote it.

export const units = "mm";

export const defaultParams = {
  depth: 46,
  throatDiameter: 25.4,
  throatAngle: 0,
  mouthDiameter: 130,
  coverageDeg: 90,
  coverageAuto: false,
  guideFraction: 0.82,
  osK: 0.6,
  termN: 5,
  termQ: 0.996,
  termS: 0.2,
  morphFixed: 0,
  morphRate: 4,
  wall: 4,
  maxOverhangDeg: 45,
  ledgeChamfer: true,
  faceMargin: 15,
  faceThickness: 8,
  frontHoleCount: 0,
  frontHoleDiameter: 4.5,
  frontHoleInset: 7,
  frontCountersink: true,
  rearThickness: 8,
  boltCount: 4,
  boltCircle: 140,
  boltAngle: 45,
  boltHoleDiameter: 5.6,
  boltHoleDepth: 9,
};

export const paramRanges = {
  depth: [10, 300],
  throatDiameter: [10, 80],
  throatAngle: [0, 30],
  mouthDiameter: [40, 600],
  coverageDeg: [20, 170],
  guideFraction: [0.3, 1],
  osK: [0.05, 5],
  termN: [1, 12],
  termQ: [0.9, 1],
  termS: [0, 2],
  morphFixed: [0, 0.99],
  morphRate: [0.5, 12],
  wall: [1.2, 20],
  maxOverhangDeg: [45, 90],
  faceMargin: [0, 120],
  faceThickness: [1, 40],
  frontHoleCount: [0, 24],
  frontHoleDiameter: [0, 12],
  frontHoleInset: [2, 60],
  rearThickness: [2, 40],
  boltCount: [0, 12],
  boltCircle: [20, 300],
  boltAngle: [-180, 180],
  boltHoleDiameter: [0, 16],
  boltHoleDepth: [1, 40],
};

// The bore is the one through hole. A faceplate screw hole can pass through the driver boss
// as well as the flange, so with screw holes only the piece count is checked.
export const expect = (p) => (p.frontHoleCount > 0 && p.frontHoleDiameter > 0 ? { pieces: 1 } : { pieces: 1, genus: 1 });

const DEG = Math.PI / 180;
const MIN_ALPHA = 2 * DEG;
const MAX_ALPHA = 85 * DEG;
// Mesh-free tolerances: B-spline fit of the acoustic wall and of the outer body (mm).
const WALL_FIT_TOL = 0.002;
const BODY_FIT_TOL = 0.01;
// Gap kept under a flat ledge (waveguide_mesh.rs BASE_GAP).
const BASE_GAP = 0.2;
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

/** The acoustic wall radius r(z) of the round horn (surface.rs HornSurface::radius). */
export function hornProfile(p) {
  const r0 = p.throatDiameter / 2;
  const L = p.depth;
  const R = p.mouthDiameter / 2;
  const k = p.osK;
  const tanA0 = Math.tan(p.throatAngle * DEG);
  const n = Math.max(p.termN, 1);
  const q = clamp(p.termQ, 1e-3, 1);
  const s = p.termS;
  const termination = (z) => {
    const x = clamp((q * z) / L, 0, 1);
    const inner = Math.pow(Math.max(1 - Math.pow(x, n), 0), 1 / n);
    return ((s * L) / q) * (1 - inner);
  };
  const os = (z, tanA) => {
    const kr = k * r0;
    return Math.sqrt(Math.max(kr * kr + 2 * kr * z * tanA0 + z * z * tanA * tanA, 0)) + r0 * (1 - k);
  };
  let alpha = clamp((p.coverageDeg / 2) * DEG, MIN_ALPHA, MAX_ALPHA);
  if (p.coverageAuto) {
    const kr = k * r0;
    const a = p.guideFraction * R - r0 * (1 - k) - termination(L);
    const t2 = a > 0 ? (a * a - kr * kr - 2 * kr * L * tanA0) / (L * L) : 0;
    alpha = t2 > 0 ? clamp(Math.atan(Math.sqrt(t2)), MIN_ALPHA, MAX_ALPHA) : MIN_ALPHA;
  }
  const tanAlpha = Math.tan(alpha);
  const osse = (z) => os(z, tanAlpha) + termination(z);
  const fixed = clamp(p.morphFixed, 0, 0.999);
  const rate = Math.max(p.morphRate, 1e-3);
  const mouthGap = R - osse(L);
  return (z) => {
    z = clamp(z, 0, L);
    const t = z / L;
    const w = t <= fixed ? 0 : Math.pow((t - fixed) / (1 - fixed), rate);
    return Math.max(osse(z) + w * mouthGap, 0.05 * r0);
  };
}

/** Axial stations from throat to mouth, clustered where the wall turns (the mouth flare). */
function wallStations(radius, L) {
  // About 0.4 mm of meridian arc per station, and no more than ~300 stations.
  let arc = 0;
  for (let i = 1; i <= 400; i++) arc += Math.hypot(L / 400, radius((i * L) / 400) - radius(((i - 1) * L) / 400));
  const step = Math.max(0.4, arc / 300);
  const zs = [0];
  let z = 0;
  while (z < L) {
    const h = 1e-3 * L;
    const slope = Math.abs(radius(Math.min(z + h, L)) - radius(Math.max(z - h, 0))) / (Math.min(z + h, L) - Math.max(z - h, 0));
    z = Math.min(L, z + clamp(step / Math.sqrt(1 + slope * slope), 0.002, 2 * step));
    zs.push(z);
  }
  return zs;
}

/** Outer body envelope samples [z, r, kind] (kind "fit" | "line"), z from the rear face up to
 *  the faceplate's underside (OuterBody::new for a round design without a base). */
function bodyEnvelope(p, radius) {
  const L = p.depth;
  const tb = p.rearThickness;
  const wall = p.wall;
  const r0 = p.throatDiameter / 2;
  const plateR = p.mouthDiameter / 2 + p.faceMargin;
  const zl = L - p.faceThickness;
  const zb = -tb;
  // Uniform samples about 0.05 mm apart, ending exactly on the faceplate's underside.
  const n = Math.ceil((zl - zb) / 0.05);
  const dz = (zl - zb) / n;
  const zs = Array.from({ length: n + 1 }, (_, i) => (i === n ? zl : zb + i * dz));
  const cavity = (z) => (z <= 0 ? r0 : radius(Math.min(z, L)));
  const reach = Math.ceil(wall / dz);
  const nc = Math.ceil((L - zb) / dz);
  const cav = Array.from({ length: nc + 1 }, (_, i) => cavity(Math.min(L, zb + i * dz)));
  // A ball of radius `wall` rolled along the meridian.
  const offset = zs.map((z, i) => {
    let r = 0;
    for (let j = Math.max(0, i - reach); j <= Math.min(nc, i + reach); j++) {
      const h = Math.min(L, zb + j * dz) - z;
      if (Math.abs(h) <= wall) r = Math.max(r, cav[j] + Math.sqrt(wall * wall - h * h));
    }
    return r;
  });
  const chamfer = (z) => (p.ledgeChamfer ? plateR - (zl - z) : 0);
  const req = zs.map((z, i) => Math.max(offset[i], chamfer(z)));
  const grow = clamp(p.maxOverhangDeg, 45, 90) < 89.99 ? dz * Math.tan(clamp(p.maxOverhangDeg, 45, 90) * DEG) : Infinity;
  for (let i = n - 1; i >= 0; i--) req[i] = Math.max(req[i], req[i + 1] - grow);
  const cap = p.ledgeChamfer ? plateR : Math.max(plateR - BASE_GAP, 0);
  return zs.map((z, i) => {
    const r = Math.min(req[i], cap);
    const kind = r < req[i] - 1e-9 || r > offset[i] + 1e-6 ? "line" : "fit";
    return [z, r, kind];
  });
}

/** Douglas-Peucker on [z, r] points: the corners of a piecewise-linear run. */
function corners(pts, tol = 1e-4) {
  if (pts.length <= 2) return pts;
  const [a, b] = [pts[0], pts[pts.length - 1]];
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
  let worst = -1;
  let at = 0;
  for (let i = 1; i < pts.length - 1; i++) {
    const d = Math.abs((b[0] - a[0]) * (a[1] - pts[i][1]) - (a[0] - pts[i][0]) * (b[1] - a[1])) / len;
    if (d > worst) [worst, at] = [d, i];
  }
  if (worst <= tol) return [a, b];
  return [...corners(pts.slice(0, at + 1), tol).slice(0, -1), ...corners(pts.slice(at), tol)];
}

const xz = ([z, r]) => [r, 0, z];

/** A closed (z, r) meridian profile, as edges, revolved about the Z axis. */
function revolveEdges(replicad, edges) {
  const { assembleWire, makeFace, revolution } = replicad;
  return revolution(makeFace(assembleWire(edges)), [0, 0, 0], [0, 0, 1], 360);
}

function line(replicad, a, b) {
  return replicad.makeLine(xz(a), xz(b));
}

function fit(replicad, pts, tolerance) {
  // At most ~240 points (ends kept): enough for a smooth curve, and quick to approximate.
  const every = Math.ceil(pts.length / 240);
  const use = every > 1 ? pts.filter((_, i) => i % every === 0 || i === pts.length - 1) : pts;
  return replicad.makeBSplineApproximation(use.map(xz), { tolerance, degMin: 3, degMax: 8, smoothing: null });
}

/** Outer body: the shell round the cavity, up to the underside of the faceplate. */
export function outerBody(replicad, p, radius) {
  const env = bodyEnvelope(p, radius);
  const rIn = 0.5 * (p.throatDiameter / 2);
  const zb = env[0][0];
  const zt = env[env.length - 1][0];
  const edges = [line(replicad, [zb, rIn], [zb, env[0][1]])];
  // Runs of the same kind: B-spline fits of the offset wall, straight lines elsewhere.
  let start = 0;
  for (let i = 1; i <= env.length; i++) {
    if (i < env.length && env[i][2] === env[start][2]) continue;
    const run = env.slice(start, Math.min(i + 1, env.length)).map(([z, r]) => [z, r]);
    if (run.length >= 2) {
      if (env[start][2] === "fit" && run.length >= 6) edges.push(fit(replicad, run, BODY_FIT_TOL));
      else {
        const c = corners(run);
        for (let j = 1; j < c.length; j++) edges.push(line(replicad, c[j - 1], c[j]));
      }
    }
    start = i;
  }
  edges.push(line(replicad, [zt, env[env.length - 1][1]], [zt, rIn]));
  edges.push(line(replicad, [zt, rIn], [zb, rIn]));
  return revolveEdges(replicad, edges);
}

/** Faceplate (flange): a disc round the mouth, faceThickness deep. */
export function flange(replicad, p) {
  const plateR = p.mouthDiameter / 2 + p.faceMargin;
  return replicad.makeCylinder(plateR, p.faceThickness, [0, 0, p.depth - p.faceThickness]);
}

/** Driver boss: a cylinder over the bolt circle up to above the inserts, then a 45° cone inward. */
export function driverMount(replicad, p) {
  if (!(p.boltCount > 0 && p.boltHoleDiameter > 0)) return null;
  const zb = -p.rearThickness;
  const zm = Math.min(zb + p.boltHoleDepth + p.wall, p.depth - p.faceThickness - 1);
  const rm = p.boltCircle / 2 + p.boltHoleDiameter / 2 + p.wall;
  const rIn = 0.5 * (p.throatDiameter / 2);
  // The cone ends inside the faceplate (it never reaches past the body's top).
  const zc = Math.min(zm + rm - rIn, p.depth - p.faceThickness);
  const pts = [[zb, rIn], [zb, rm], [zm, rm], [zc, rm - (zc - zm)]];
  if (rm - (zc - zm) > rIn + 1e-6) pts.push([zc, rIn]);
  return revolveEdges(replicad, pts.map((a, i) => line(replicad, a, pts[(i + 1) % pts.length])));
}

/** The acoustic cavity to cut: the throat bore through the rear plate, then the horn wall. */
export function acousticWall(replicad, p, radius) {
  const L = p.depth;
  const r0 = p.throatDiameter / 2;
  const R = radius(L);
  const zb = -p.rearThickness - 1;
  const wall = wallStations(radius, L).map((z) => [z, radius(z)]);
  const edges = [
    line(replicad, [zb, 0], [zb, r0]),
    line(replicad, [zb, r0], [0, r0]),
    fit(replicad, wall, WALL_FIT_TOL),
    line(replicad, [L, R], [L + 1, R]),
    line(replicad, [L + 1, R], [L + 1, 0]),
    line(replicad, [L + 1, 0], [zb, 0]),
  ];
  return revolveEdges(replicad, edges);
}

/** Driver insert holes, blind from the rear face. */
export function driverHoles(replicad, p) {
  const out = [];
  if (!(p.boltCount > 0 && p.boltHoleDiameter > 0)) return out;
  const zb = -p.rearThickness;
  for (let i = 0; i < p.boltCount; i++) {
    const a = p.boltAngle * DEG + (2 * Math.PI * i) / p.boltCount;
    const c = [(p.boltCircle / 2) * Math.cos(a), (p.boltCircle / 2) * Math.sin(a)];
    out.push(replicad.makeCylinder(p.boltHoleDiameter / 2, p.boltHoleDepth + 1, [c[0], c[1], zb - 1]));
  }
  return out;
}

/** Faceplate screw holes, through, with an optional countersink at the front face. */
export function frontHoles(replicad, p) {
  const out = [];
  if (!(p.frontHoleCount > 0 && p.frontHoleDiameter > 0)) return out;
  const L = p.depth;
  const zb = -p.rearThickness - 1;
  const rc = p.mouthDiameter / 2 + p.faceMargin - p.frontHoleInset;
  const d = p.frontHoleDiameter;
  for (let k = 0; k < p.frontHoleCount; k++) {
    const a = (2 * Math.PI * (k + 0.5)) / p.frontHoleCount;
    const c = [rc * Math.cos(a), rc * Math.sin(a)];
    let hole = replicad.makeCylinder(d / 2, L + 1 - zb, [c[0], c[1], zb]);
    if (p.frontCountersink) {
      // 2d across at the front face, d deep (print.ts holeSolid).
      const sink = [[L - d, 0], [L - d, d / 2], [L + 0.01, d], [L + 1, d], [L + 1, 0]];
      const cone = revolveEdges(replicad, sink.map((a, i) => line(replicad, a, sink[(i + 1) % sink.length])));
      hole = hole.fuse(cone.translate([c[0], c[1], 0]));
    }
    out.push(hole);
  }
  return out;
}

export function main(replicad, p) {
  const radius = hornProfile(p);
  let body = outerBody(replicad, p, radius).fuse(flange(replicad, p));
  const boss = driverMount(replicad, p);
  if (boss) body = body.fuse(boss);
  body = body.cut(acousticWall(replicad, p, radius));
  for (const hole of [...driverHoles(replicad, p), ...frontHoles(replicad, p)]) body = body.cut(hole);
  return body;
}
