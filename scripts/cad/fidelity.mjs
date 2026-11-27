// CAD shape fidelity: the built Replicad solid against the Rust geometry (docs/cad.md).
//
//   node --experimental-strip-types scripts/cad/fidelity.mjs [design.json] [--set name=value ...]
//        [--tolerance mm] [--out dir] [--script part.js]
//
// Builds the part with gooey-3d at a fine mesh tolerance, then:
// - wall: every tessellation vertex on the acoustic wall lies on the B-rep surface, so its
//   radius against HornSurface::radius(z, θ) (crates/horn-geometry, via the wall_samples
//   example) is the CAD surface error at that (off-grid) point; plus planar sections;
// - holes: bolt-circle centres and cut depths from the build report's face table;
// - outer size and volume against `horn-cli wg print`, minimum wall, solid count, validity.
// Prints a JSON summary. Needs `cargo build --release -p horn-cli` and the wall_samples example.

import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { designToParams, paramsToDesign } from "../../web/src/cad/mapping.ts";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const args = process.argv.slice(2);
const opt = (name, dflt) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : dflt;
};
const designPath = args.find((a) => a.endsWith(".json")) ?? path.join(ROOT, "examples/designs/de250-validation-round130.json");
const tolerance = +opt("--tolerance", "0.002");
const script = opt("--script", path.join(ROOT, "cad/templates/waveopt-round.js"));
const out = opt("--out", fs.mkdtempSync(path.join(os.tmpdir(), "cad-fidelity-")));
fs.mkdirSync(out, { recursive: true });
const sets = {};
args.forEach((a, i) => {
  if (a === "--set") {
    const [k, v] = args[i + 1].split("=");
    sets[k] = v === "true" ? true : v === "false" ? false : +v;
  }
});

// The design as the CAD part sees it: overrides go through the same mapping as the UI.
let design = JSON.parse(fs.readFileSync(designPath, "utf8"));
design = paramsToDesign(sets, design);
const params = designToParams(design);
const tmpDesign = path.join(out, "design.json");
fs.writeFileSync(tmpDesign, JSON.stringify(design));

const gooey = process.env.WAVEOPT_GOOEY_3D ?? "gooey-3d";
const t0 = Date.now();
const build = spawnSync(gooey, ["cad", "build", script, "--out", path.join(out, "cad"), "--tolerance", String(tolerance), "--json", ...Object.entries(params).flatMap(([k, v]) => ["--set", `${k}=${v}`])], { encoding: "utf8" });
const buildMs = Date.now() - t0;
if (build.status !== 0) {
  console.error(build.stdout, build.stderr);
  process.exit(1);
}
const cadDir = path.join(out, "cad");
const report = JSON.parse(fs.readFileSync(path.join(cadDir, "report.json"), "utf8"));
const stem = path.basename(script).replace(/\.m?js$/, "");
const stl = fs.readFileSync(path.join(cadDir, `${stem}.stl`));
const stepBytes = fs.statSync(path.join(cadDir, `${stem}.step`)).size;

// ------------------------------------------------------------------ mesh
const n = stl.readUInt32LE(80);
const tri = new Float64Array(9 * n);
for (let t = 0; t < n; t++) for (let k = 0; k < 9; k++) tri[9 * t + k] = stl.readFloatLE(84 + 50 * t + 12 + 4 * k);
const faceOf = new Int32Array(n).fill(-1);
for (const f of report.faces) for (let t = f.start; t < f.start + f.count; t++) faceOf[t] = f.face;

// ------------------------------------------------------------------ Rust reference
const L = design.depth;
const sampler = path.join(ROOT, "target/release/examples/wall_samples");
function rustRadii(queries) {
  const input = queries.map(([z, th]) => `${z} ${th}`).join("\n") + "\n";
  const res = execFileSync(sampler, [tmpDesign], { input, maxBuffer: 1 << 28, encoding: "utf8" });
  return res.trim().split("\n").map(Number);
}

// Unique vertices in 0 <= z <= L.
const seen = new Map();
for (let t = 0; t < n; t++) for (let k = 0; k < 3; k++) {
  const [x, y, z] = [tri[9 * t + 3 * k], tri[9 * t + 3 * k + 1], tri[9 * t + 3 * k + 2]];
  if (z < -1e-6 || z > L + 1e-6) continue;
  const key = `${x},${y},${z}`;
  if (!seen.has(key)) seen.set(key, { x, y, z, face: faceOf[t] });
}
const verts = [...seen.values()];
const ref = rustRadii(verts.map((v) => [Math.min(Math.max(v.z, 0), L), Math.atan2(v.y, v.x)]));
const wall = [];
verts.forEach((v, i) => {
  const r = Math.hypot(v.x, v.y);
  const d = r - ref[i];
  if (Math.abs(d) < 0.5) wall.push({ ...v, r, ref: ref[i], err: d, theta: Math.atan2(v.y, v.x) });
});
const worst = (pts) => pts.reduce((a, b) => (Math.abs(b.err) > Math.abs(a.err) ? b : a), { err: 0 });
const throat = wall.filter((p) => p.z <= Math.min(2, 0.05 * L));
const along = wall.filter((p) => p.z > Math.min(2, 0.05 * L));
const fmt = (p) => p && { err_mm: +p.err.toFixed(5), z: +p.z.toFixed(3), theta_deg: +((p.theta * 180) / Math.PI).toFixed(1), r: +p.r.toFixed(4), ref: +p.ref.toFixed(4) };
const wallFace = (() => {
  const counts = new Map();
  for (const p of along) counts.set(p.face, (counts.get(p.face) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
})();

// Planar sections through the wall face at chosen depths.
function section(z0) {
  const pts = [];
  for (let t = 0; t < n; t++) {
    if (faceOf[t] !== wallFace) continue;
    const p = [0, 1, 2].map((k) => [tri[9 * t + 3 * k], tri[9 * t + 3 * k + 1], tri[9 * t + 3 * k + 2]]);
    for (let k = 0; k < 3; k++) {
      const a = p[k];
      const b = p[(k + 1) % 3];
      if ((a[2] - z0) * (b[2] - z0) > 0 || a[2] === b[2]) continue;
      const u = (z0 - a[2]) / (b[2] - a[2]);
      pts.push([a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])]);
    }
  }
  if (!pts.length) return null;
  const refs = rustRadii(pts.map(([x, y]) => [z0, Math.atan2(y, x)]));
  const errs = pts.map(([x, y], i) => Math.hypot(x, y) - refs[i]);
  return { z: +z0.toFixed(3), points: pts.length, ref_radius: +refs[0].toFixed(4), max_abs_err_mm: +Math.max(...errs.map(Math.abs)).toFixed(5), mean_err_mm: +(errs.reduce((a, b) => a + b, 0) / errs.length).toFixed(5) };
}
const sections = [0.002, 0.25, 0.5, 0.75, 0.9, 0.97, 0.995].map((f) => section(f * L)).filter(Boolean);

// ------------------------------------------------------------------ holes and outer body
const p = params;
const boltR = p.boltCircle / 2;
const bolts = [];
for (let i = 0; i < p.boltCount; i++) {
  const a = ((p.boltAngle + (360 * i) / p.boltCount) * Math.PI) / 180;
  const want = [boltR * Math.cos(a), boltR * Math.sin(a)];
  const cyl = report.faces.filter((f) => f.type === "cylinder").map((f) => ({ f, d: Math.hypot(f.center[0] - want[0], f.center[1] - want[1]) })).sort((a, b) => a.d - b.d)[0];
  const floor = report.faces.filter((f) => f.type === "plane" && f.normal[2] < -0.99 && Math.hypot(f.center[0] - want[0], f.center[1] - want[1]) < 0.5)[0];
  bolts.push({ want: want.map((x) => +x.toFixed(4)), centre_err_mm: cyl ? +cyl.d.toFixed(5) : null, floor_z: floor ? floor.center[2] : null, want_floor_z: -p.rearThickness + p.boltHoleDepth });
}

const rust = JSON.parse(execFileSync(path.join(ROOT, "target/release/horn-cli"), ["wg", "print", tmpDesign, "--no-mesh"], { encoding: "utf8", maxBuffer: 1 << 26 }));
const holeVol = rust.holes.reduce((s, h) => {
  const inside = Math.min(h.z1, L) - Math.max(h.z0, -p.rearThickness);
  return s + Math.PI * (h.diameter / 2) ** 2 * Math.max(inside, 0);
}, 0);

// Minimum wall: horn wall vertices to the outer revolved faces (point-to-triangle).
// The throat bore (radius r0, below z = 0) is the inside too, not the outer surface.
const faceRadius = (f) => {
  let r = 0;
  for (let t = f.start; t < f.start + f.count; t++) r += Math.hypot(tri[9 * t], tri[9 * t + 1]);
  return r / f.count;
};
const outerFaces = new Set(report.faces.filter((f) => f.face !== wallFace && ["cone", "cylinder", "revolution", "bspline"].includes(f.type) && Math.hypot(f.center[0], f.center[1]) < 1 && faceRadius(f) > p.throatDiameter / 2 + 0.5).map((f) => f.face));
const outerTris = [];
for (let t = 0; t < n; t++) if (outerFaces.has(faceOf[t])) outerTris.push(t);
function pointTri(px, py, pz, t) {
  // Distance from a point to a triangle (Ericson, Real-Time Collision Detection 5.1.5).
  const a = [tri[9 * t], tri[9 * t + 1], tri[9 * t + 2]], b = [tri[9 * t + 3], tri[9 * t + 4], tri[9 * t + 5]], c = [tri[9 * t + 6], tri[9 * t + 7], tri[9 * t + 8]];
  const sub = (u, v) => [u[0] - v[0], u[1] - v[1], u[2] - v[2]];
  const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  const pp = [px, py, pz];
  const ab = sub(b, a), ac = sub(c, a), ap = sub(pp, a);
  const d1 = dot(ab, ap), d2 = dot(ac, ap);
  let q;
  if (d1 <= 0 && d2 <= 0) q = a;
  else {
    const bp = sub(pp, b), d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0 && d4 <= d3) q = b;
    else {
      const vc = d1 * d4 - d3 * d2;
      if (vc <= 0 && d1 >= 0 && d3 <= 0) { const v = d1 / (d1 - d3); q = [a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2]]; }
      else {
        const cp = sub(pp, c), d5 = dot(ab, cp), d6 = dot(ac, cp);
        if (d6 >= 0 && d5 <= d6) q = c;
        else {
          const vb = d5 * d2 - d1 * d6;
          if (vb <= 0 && d2 >= 0 && d6 <= 0) { const w = d2 / (d2 - d6); q = [a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2]]; }
          else {
            const va = d3 * d6 - d5 * d4;
            if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { const w = (d4 - d3) / (d4 - d3 + (d5 - d6)); q = [b[0] + w * (c[0] - b[0]), b[1] + w * (c[1] - b[1]), b[2] + w * (c[2] - b[2])]; }
            else { const den = 1 / (va + vb + vc), v = vb * den, w = vc * den; q = [a[0] + ab[0] * v + ac[0] * w, a[1] + ab[1] * v + ac[1] * w, a[2] + ab[2] * v + ac[2] * w]; }
          }
        }
      }
    }
  }
  return Math.hypot(px - q[0], py - q[1], pz - q[2]);
}
let minWall = { d: Infinity };
const zl = L - p.faceThickness;
for (const v of along.filter((_, i) => i % 7 === 0)) {
  if (v.z > zl - p.wall) continue; // the flange closes the shell near the mouth
  for (const t of outerTris) {
    const d = pointTri(v.x, v.y, v.z, t);
    if (d < minWall.d) minWall = { d, z: v.z, theta: v.theta };
  }
}

const summary = {
  design: path.basename(designPath),
  overrides: sets,
  engine: report.versions,
  build_seconds_cli: buildMs / 1000,
  worker_seconds: report.seconds,
  mesh_tolerance_mm: report.tolerance,
  triangles: n,
  brep_faces: report.brep_faces,
  face_types: report.faces.reduce((m, f) => ((m[f.type] = (m[f.type] ?? 0) + 1), m), {}),
  step_bytes: stepBytes,
  valid: report.valid,
  closed: report.closed,
  pieces: report.pieces,
  genus: report.genus,
  wall: {
    vertices_checked: wall.length,
    throat_max_abs_err_mm: fmt(worst(throat)),
    wall_max_abs_err_mm: fmt(worst(along)),
    limits_mm: { throat: 0.05, wall: 0.1 },
    pass: Math.abs(worst(throat).err) <= 0.05 && Math.abs(worst(along).err) <= 0.1,
  },
  sections,
  bolts,
  outer: {
    cad_size_mm: report.size_mm,
    rust_size_mm: rust.report.size_mm,
    cad_volume_mm3: report.volume_mm3,
    rust_volume_mm3_before_holes: +(rust.report.volume_cm3 * 1000).toFixed(1),
    rust_volume_minus_holes_mm3: +(rust.report.volume_cm3 * 1000 - holeVol).toFixed(1),
    volume_diff_pct: +((100 * (report.volume_mm3 - (rust.report.volume_cm3 * 1000 - holeVol))) / (rust.report.volume_cm3 * 1000)).toFixed(3),
  },
  min_wall: { mm: +minWall.d.toFixed(4), z: +(minWall.z ?? 0).toFixed(2), design_wall_mm: p.wall },
  out,
};
console.log(JSON.stringify(summary, null, 2));
