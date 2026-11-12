// Genome → THREE.Group. Pure geometry (no renderer), so it runs in the
// browser, under vitest and in headless Chrome alike. Every mesh carries
// `userData.part` (body, baffle, driver, waveguide, port, grille, support,
// detail) for picking and per-part export.

import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { isFlatFront, type StyleGenome } from "./genome";
import { material, UV_MM, type MatOpts } from "./materials";
import { bafflePlane, bodyHeight, dimsAt, FRONT_EDGE, frontWidthAt, isEllipsoid, layout, loftRows, modules, sectionAt, type Layout, type PortSpot, type Slot } from "./shape";

export interface BuildOpts extends Partial<MatOpts> {
  /** Mesh for a studio waveguide preset (`waveguide.shape = "studio:<name>"`): positions/indices, throat at z = 0, mouth plane at z = depth. */
  studioWaveguide?: (name: string) => { positions: Float32Array; indices: Uint32Array; depth: number } | null;
}

export interface Built {
  group: THREE.Group;
  layout: Layout;
  /** Outside bounds (mm) including feet and pods. */
  box: THREE.Box3;
}

type Part = "body" | "baffle" | "driver" | "waveguide" | "port" | "grille" | "support" | "detail";

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);

class Ctx {
  root = new THREE.Group();
  /** Body, baffle and everything on it; tilted as one on stands. */
  speaker = new THREE.Group();
  constructor(
    public g: StyleGenome,
    public o: MatOpts,
    public opts: BuildOpts,
  ) {
    this.root.add(this.speaker);
  }
  mat(id: string, side?: THREE.Side) {
    return material(id, this.g, this.o, { side });
  }
  /** Baffle material: "match" means the body's. */
  baffleMat() {
    return material(this.g.materials.baffle, this.g, this.o, { resolveMatch: this.g.materials.body });
  }
  trimMat() {
    return material(this.g.materials.trim, this.g, this.o, { resolveMatch: this.g.materials.body });
  }
  feetMat() {
    return material(this.g.materials.feet, this.g, this.o, { resolveMatch: this.g.materials.body });
  }
  add(parent: THREE.Object3D, geo: THREE.BufferGeometry, mat: THREE.Material, part: Part, shadow = true): THREE.Mesh {
    const m = new THREE.Mesh(geo, mat);
    m.userData.part = part;
    m.castShadow = shadow;
    m.receiveShadow = true;
    parent.add(m);
    return m;
  }
}

// ---------------------------------------------------------------- body loft

interface BodyModule {
  mesh: THREE.Mesh;
  /** Ordered outline (x, y, z) of the open flat front, if any. */
  opening: THREE.Vector3[] | null;
  y0: number;
  y1: number;
}

function loftBody(c: Ctx, y0: number, y1: number): BodyModule {
  const g = c.g;
  const rows = loftRows(g, y0, y1);
  const M = rows[0].pts.length / 2;
  const F = FRONT_EDGE;
  const cols = M + 1;
  const pos: number[] = [];
  const uv: number[] = [];
  for (const r of rows) {
    // Arc length round the section, stretched so it holds a whole number of texture repeats (no seam).
    let perim = 0;
    for (let k = 0; k < M; k++) perim += Math.hypot(r.pts[2 * ((k + 1) % M)] - r.pts[2 * k], r.pts[2 * ((k + 1) % M) + 1] - r.pts[2 * k + 1]);
    const per = perim / Math.max(1, Math.round(perim / UV_MM));
    let s = 0;
    for (let j = 0; j <= M; j++) {
      const k = j % M;
      const x = r.pts[2 * k];
      const z = r.pts[2 * k + 1];
      if (j > 0) {
        const p = (j - 1) % M;
        s += Math.hypot(x - r.pts[2 * p], z - r.pts[2 * p + 1]);
      }
      pos.push(x, r.y, z);
      uv.push(s / per, r.y / UV_MM);
    }
  }
  const flatFront = isFlatFront(g);
  const isFront = (j: number) => j < F || j >= M - F;
  const idx: number[] = [];
  for (let i = 0; i < rows.length - 1; i++) {
    const skipRow = flatFront && rows[i].flat && rows[i + 1].flat;
    for (let j = 0; j < M; j++) {
      if (skipRow && isFront(j)) continue;
      const a = i * cols + j;
      const b = a + 1;
      const d = a + cols;
      const e = d + 1;
      idx.push(a, d, b, b, d, e);
    }
  }
  // Caps: fans from the centroid, with their own (flat) vertices.
  for (const [ri, up] of [
    [0, false],
    [rows.length - 1, true],
  ] as [number, boolean][]) {
    const r = rows[ri];
    const base = pos.length / 3;
    let cx = 0;
    let cz = 0;
    for (let k = 0; k < M; k++) {
      cx += r.pts[2 * k] / M;
      cz += r.pts[2 * k + 1] / M;
    }
    pos.push(cx, r.y, cz);
    uv.push(cx / UV_MM, cz / UV_MM);
    for (let k = 0; k < M; k++) {
      pos.push(r.pts[2 * k], r.y, r.pts[2 * k + 1]);
      uv.push(r.pts[2 * k] / UV_MM, r.pts[2 * k + 1] / UV_MM);
    }
    for (let k = 0; k < M; k++) {
      const a = base + 1 + k;
      const b = base + 1 + ((k + 1) % M);
      // Sections run counter-clockwise seen from below (+x first from the front).
      if (up) idx.push(base, b, a);
      else idx.push(base, a, b);
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  const mesh = c.add(c.speaker, geo, c.mat(g.materials.body), "body");

  let opening: THREE.Vector3[] | null = null;
  if (flatFront) {
    const flat = rows.map((r, i) => (r.flat ? i : -1)).filter((i) => i >= 0);
    if (flat.length >= 2) {
      const lo = flat[0];
      const hi = flat[flat.length - 1];
      const P = (i: number, j: number) => V(rows[i].pts[2 * j], rows[i].y, rows[i].pts[2 * j + 1]);
      opening = [];
      for (let i = lo; i <= hi; i++) opening.push(P(i, F));
      for (let j = F - 1; j >= 1 - F; j--) opening.push(P(hi, (j + M) % M));
      for (let i = hi - 1; i >= lo; i--) opening.push(P(i, M - F));
      for (let j = 1 - F; j <= F - 1; j++) opening.push(P(lo, (j + M) % M));
    }
  }
  return { mesh, opening, y0, y1 };
}

// ---------------------------------------------------------------- baffle frame

/** Basis of the flat front plane: X across, T up the plane, N out. */
function frontFrame(g: StyleGenome) {
  const pl = bafflePlane(g);
  const T = V(0, 1, pl.slope).normalize();
  const N = V(0, -pl.slope, 1).normalize();
  const X = V(1, 0, 0);
  const at = (x: number, y: number) => V(x, y, pl.z0 + pl.slope * y);
  return { T, N, X, at, plane: pl };
}

function placeOnFront(obj: THREE.Object3D, g: StyleGenome, x: number, y: number, offset: number) {
  const f = frontFrame(g);
  obj.matrix.makeBasis(f.X, f.T, f.N);
  obj.matrix.setPosition(f.at(x, y).addScaledVector(f.N, offset));
  obj.matrixAutoUpdate = false;
}

/** Offset of the baffle's front face from the body front plane. */
function faceOffset(g: StyleGenome): number {
  switch (g.baffle.kind) {
    case "inset":
      return -g.baffle.depth;
    case "proud":
      return g.baffle.depth;
    case "panel":
      return g.baffle.depth * 0.5;
    default:
      return 0;
  }
}

// ---------------------------------------------------------------- shapes

/** Superellipse outline (n = 2 ellipse, larger = squarer), as 2D points. */
function superOutline(w: number, h: number, n: number, seg = 64, cx = 0, cy = 0): THREE.Vector2[] {
  const out: THREE.Vector2[] = [];
  for (let i = 0; i < seg; i++) {
    const t = (i / seg) * Math.PI * 2;
    const c = Math.cos(t);
    const s = Math.sin(t);
    out.push(new THREE.Vector2(cx + (w / 2) * Math.sign(c) * Math.abs(c) ** (2 / n), cy + (h / 2) * Math.sign(s) * Math.abs(s) ** (2 / n)));
  }
  return out;
}

function mouthOf(g: StyleGenome, s: Slot): { w: number; h: number; n: number } {
  const shape = g.waveguide.shape;
  return { w: s.d, h: s.h, n: shape === "rect" ? 5 : 2 };
}

/** Hole outline in plane coordinates (u across, v up the plane) for a slot or port. */
function holeFor(g: StyleGenome, s: { kind: "driver" | "waveguide" | "round" | "slot"; x: number; v: number; d: number; h: number; slot?: Slot }): THREE.Path {
  const p = new THREE.Path();
  if (s.kind === "waveguide" && s.slot && g.waveguide.shape.startsWith("studio:")) {
    // A printed studio waveguide: its faceplate sits on the baffle over a smaller cut-out.
    p.absarc(s.x, s.v, s.d * 0.28, 0, Math.PI * 2, true);
    return p;
  }
  if (s.kind === "waveguide" && s.slot) {
    const m = mouthOf(g, s.slot);
    p.setFromPoints(superOutline(m.w, m.h, m.n, 72, s.x, s.v).reverse());
    return p;
  }
  if (s.kind === "slot") {
    p.setFromPoints(superOutline(s.d, s.h, 8, 48, s.x, s.v).reverse());
    return p;
  }
  const r = s.kind === "driver" ? s.d * 0.43 : s.d / 2;
  p.absarc(s.x, s.v, r, 0, Math.PI * 2, true);
  return p;
}

function offsetPolygon(pts: THREE.Vector2[], d: number): THREE.Vector2[] {
  const c = pts.reduce((a, p) => a.add(p), new THREE.Vector2()).multiplyScalar(1 / pts.length);
  // Near-rectangular convex outlines: move each point towards the centroid along x and y independently.
  const xs = pts.map((p) => p.x);
  const ys = pts.map((p) => p.y);
  const hw = (Math.max(...xs) - Math.min(...xs)) / 2;
  const hh = (Math.max(...ys) - Math.min(...ys)) / 2;
  return pts.map((p) => new THREE.Vector2(c.x + (p.x - c.x) * Math.max(0, (hw - d) / hw), c.y + (p.y - c.y) * Math.max(0, (hh - d) / hh)));
}

function uvScale(geo: THREE.BufferGeometry, k = 1 / UV_MM) {
  const uv = geo.getAttribute("uv") as THREE.BufferAttribute | undefined;
  if (!uv) return geo;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * k, uv.getY(i) * k);
  return geo;
}

/** Revolve (r, z) points about the z axis (z out of the baffle). */
function lathe(points: [number, number][], seg = 48): THREE.BufferGeometry {
  const geo = new THREE.LatheGeometry(
    points.map(([r, z]) => new THREE.Vector2(Math.max(0.01, r), z)),
    seg,
  );
  geo.rotateX(Math.PI / 2);
  return geo;
}

/** Wall strip joining a closed outline at z = 0 to the same outline at z = -depth (local plane frame). */
function revealWall(outline: THREE.Vector2[], depth: number): THREE.BufferGeometry {
  const pos: number[] = [];
  const idx: number[] = [];
  const n = outline.length;
  for (const p of outline) pos.push(p.x, p.y, 0, p.x, p.y, -depth);
  for (let i = 0; i < n; i++) {
    const a = 2 * i;
    const b = 2 * ((i + 1) % n);
    idx.push(a, a + 1, b, b, a + 1, b + 1);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  return geo;
}

// ---------------------------------------------------------------- baffle

function buildBaffle(c: Ctx, mod: BodyModule, L: Layout) {
  const g = c.g;
  if (!mod.opening) return;
  const f = frontFrame(g);
  const yc = (mod.y0 + mod.y1) / 2;
  const O = f.at(0, yc);
  const to2 = (p: THREE.Vector3) => new THREE.Vector2(p.x, p.clone().sub(O).dot(f.T));
  const outline = mod.opening.map(to2);
  const vOf = (y: number) => f.at(0, y).sub(O).dot(f.T);
  const inMod = (y: number) => y > mod.y0 && y < mod.y1;

  const holes: THREE.Path[] = [];
  for (const s of L.slots) {
    if (s.face !== "front" || !inMod(s.y)) continue;
    holes.push(holeFor(g, { kind: s.role === "waveguide" ? "waveguide" : "driver", x: s.x, v: vOf(s.y), d: s.d, h: s.h, slot: s }));
  }
  for (const p of L.ports) {
    if (p.face !== "front" || !inMod(p.y)) continue;
    holes.push(holeFor(g, { kind: p.kind === "slot" ? "slot" : "round", x: p.x, v: vOf(p.y), d: p.w, h: p.h }));
  }

  const kind = g.baffle.kind;
  const thick = 18;
  const off = faceOffset(g);
  const group = new THREE.Group();
  group.matrix.makeBasis(f.X, f.T, f.N);
  group.matrix.setPosition(O);
  group.matrixAutoUpdate = false;
  c.speaker.add(group);

  const panel = (pts: THREE.Vector2[], front: number, depth: number, mat: THREE.Material, bevel = false) => {
    const sh = new THREE.Shape(pts);
    sh.holes = holes;
    const geo = new THREE.ExtrudeGeometry(sh, { depth, bevelEnabled: bevel, bevelSize: 1.2, bevelThickness: 1.2, bevelSegments: 2, curveSegments: 24 });
    geo.translate(0, 0, front - depth);
    uvScale(geo);
    c.add(group, shear(geo), mat, "baffle");
  };
  // Depth runs straight back (world -z), not along the tilted normal, so a raked panel stays inside the body.
  const shear = (geo: THREE.BufferGeometry) => {
    const p = geo.getAttribute("position");
    for (let i = 0; i < p.count; i++) p.setY(i, p.getY(i) + Math.min(0, p.getZ(i)) * f.plane.slope);
    geo.computeVertexNormals();
    return geo;
  };
  if (kind === "panel") {
    const gap = 4;
    panel(offsetPolygon(outline, gap), off, thick, c.baffleMat(), true);
    panel(outline, -5, 8, c.mat("void"));
    c.add(group, shear(revealWall(outline, 5)), c.mat(g.materials.body, THREE.DoubleSide), "baffle");
  } else if (kind === "inset") {
    panel(outline, off, thick, c.baffleMat());
    c.add(group, shear(revealWall(outline, -off)), c.mat(g.materials.body, THREE.DoubleSide), "baffle");
  } else {
    panel(outline, off, thick + Math.max(0, off), c.baffleMat(), kind === "proud");
  }
}

// ---------------------------------------------------------------- drivers

function driverGeo(c: Ctx, s: Slot): THREE.Group {
  const g = c.g;
  const grp = new THREE.Group();
  const d = s.d;
  const trim = g.layout.trim;
  const ringMat = trim === "none" ? c.mat("plastic") : trim === "black" ? c.mat("black_metal") : trim === "metal" ? c.trimMat() : c.mat("anodised");
  const ro = trim === "none" ? 0.5 * d : 0.53 * d;
  if (s.role === "tweeter") {
    const r = g.layout.tweeter_d / 2;
    c.add(grp, lathe([[0.001, 3.2], [r * 1.6, 3.2], [ro * 0.92, 2.2], [ro, 0.8], [ro, 0]]), ringMat, "driver");
    c.add(grp, lathe([[r * 1.6, 3.4], [r * 1.25, 3.8], [r * 1.05, 3.5]]), c.mat("surround"), "driver");
    const dome: [number, number][] = [];
    for (let i = 0; i <= 10; i++) {
      const a = (i / 10) * (Math.PI / 2);
      dome.push([r * Math.cos(a), 3.5 + r * 0.55 * Math.sin(a)]);
    }
    c.add(grp, lathe(dome.reverse()), c.mat("dome"), "driver");
    return grp;
  }
  // Woofer / mid / coax: frame ring, surround, cone, cap.
  c.add(grp, lathe([[0.43 * d, 0], [0.43 * d, 2.5], [ro - 2, 3.2], [ro, 1.5], [ro, 0]]), ringMat, "driver");
  const surround: [number, number][] = [];
  for (let i = 0; i <= 8; i++) {
    const a = (i / 8) * Math.PI;
    surround.push([0.4 * d + 0.03 * d * Math.cos(a), 1.5 + 0.025 * d * Math.sin(a)]);
  }
  c.add(grp, lathe(surround), c.mat("surround"), "driver");
  const cone: [number, number][] = [];
  for (let i = 0; i <= 8; i++) {
    const u = i / 8;
    cone.push([0.37 * d - u * 0.25 * d, 1.5 - 0.1 * d * Math.pow(u, 0.8)]);
  }
  c.add(grp, lathe(cone.reverse()), c.mat("cone", THREE.DoubleSide), "driver");
  const capR = 0.12 * d;
  const cap: [number, number][] = [];
  const base = 1.5 - 0.1 * d;
  for (let i = 0; i <= 8; i++) {
    const a = (i / 8) * (Math.PI / 2);
    cap.push([capR * Math.cos(a), base + capR * 0.45 * Math.sin(a)]);
  }
  if (s.role === "coax") {
    // Tweeter in the throat of the cone, with a small phase plug.
    c.add(grp, lathe([[capR * 1.2, base], [capR * 0.7, base + 2], [0.001, base + capR * 0.9]]), c.trimMat(), "driver");
  } else c.add(grp, lathe(cap.reverse()), c.mat(s.role === "mid" ? "dome" : "cone"), "driver");
  return grp;
}

// ---------------------------------------------------------------- waveguide

/** Horn surface: superellipse sections from the throat (z = -depth) to the mouth (z = 0). Returns the geometry. */
function hornGeo(w: number, h: number, n: number, depth: number, conical: boolean, throat = 18): THREE.BufferGeometry {
  const rows = 22;
  const seg = 64;
  const pos: number[] = [];
  const idx: number[] = [];
  for (let i = 0; i <= rows; i++) {
    const s = i / rows;
    const f = conical ? s : Math.pow(s, 1.9);
    const rw = throat + (w / 2 - throat) * f;
    const rh = throat + (h / 2 - throat) * f;
    const nn = 2 + (n - 2) * s;
    const z = -depth * (1 - s);
    for (const p of superOutline(2 * rw, 2 * rh, nn, seg)) pos.push(p.x, p.y, z);
  }
  for (let i = 0; i < rows; i++)
    for (let j = 0; j < seg; j++) {
      const a = i * seg + j;
      const b = i * seg + ((j + 1) % seg);
      idx.push(a, b, a + seg, b, b + seg, a + seg);
    }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  return geo;
}

function waveguideGroup(c: Ctx, w: number, h: number, shell: boolean, wallMat?: THREE.Material): THREE.Group {
  const g = c.g;
  const grp = new THREE.Group();
  const shape = g.waveguide.shape;
  const depth = Math.max(15, g.waveguide.depth * w);
  const studio = shape.startsWith("studio:") ? c.opts.studioWaveguide?.(shape.slice(7)) : null;
  const hornMat = wallMat ?? c.mat("horn");
  let zt = -depth;
  if (studio) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(studio.positions, 3));
    geo.setIndex(new THREE.BufferAttribute(studio.indices, 1));
    geo.computeBoundingBox();
    const bb = geo.boundingBox!;
    const k = Math.min(w / Math.max(1, bb.max.x - bb.min.x), h / Math.max(1, bb.max.y - bb.min.y));
    geo.translate(-(bb.min.x + bb.max.x) / 2, -(bb.min.y + bb.max.y) / 2, -studio.depth);
    geo.scale(k, k, k);
    geo.computeVertexNormals();
    zt = -studio.depth * k;
    c.add(grp, geo, hornMat, "waveguide");
  } else {
    const n = shape === "rect" ? 5 : 2;
    c.add(grp, hornGeo(w, h, n, depth, shape === "conical"), hornMat, "waveguide");
    if (shell) {
      const outer = hornGeo(w + 14, h + 14, n, depth + 6, shape === "conical", 30);
      c.add(grp, outer, c.trimMat(), "waveguide");
      // Mouth lip joining the horn to its shell.
      const lip = new THREE.Shape(superOutline(w + 14, h + 14, n, 72));
      lip.holes = [new THREE.Path(superOutline(w, h, n, 72).reverse())];
      c.add(grp, new THREE.ShapeGeometry(lip, 1), c.trimMat(), "waveguide");
    }
  }
  // Tweeter dome at the throat.
  const r = g.layout.tweeter_d / 2;
  const dome: [number, number][] = [];
  for (let i = 0; i <= 8; i++) {
    const a = (i / 8) * (Math.PI / 2);
    dome.push([r * Math.cos(a), zt + 0.5 + r * 0.5 * Math.sin(a)]);
  }
  if (!studio) c.add(grp, lathe([[0.001, zt], [20, zt], [20, zt + 0.5]]), c.mat("void"), "waveguide");
  c.add(grp, lathe(dome.reverse(), 32), c.mat("dome"), "waveguide");
  return grp;
}

// ---------------------------------------------------------------- surface mounting

const ray = new THREE.Raycaster();

/** Point and outward normal where a ray along -dir from far out hits the body. */
function hit(body: THREE.Mesh[], origin: THREE.Vector3, dir: THREE.Vector3): { p: THREE.Vector3; n: THREE.Vector3 } | null {
  ray.set(origin, dir);
  for (const b of body) b.updateMatrixWorld(true);
  const hits = ray.intersectObjects(body, false);
  if (!hits.length) return null;
  const h = hits[0];
  const n = h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld) : dir.clone().negate();
  if (n.dot(dir) > 0) n.negate();
  return { p: h.point.clone(), n };
}

function orient(obj: THREE.Object3D, p: THREE.Vector3, n: THREE.Vector3, off = 0) {
  const Z = n.clone().normalize();
  const up = Math.abs(Z.y) > 0.95 ? V(0, 0, -1) : V(0, 1, 0);
  const X = up.clone().cross(Z).normalize();
  const Y = Z.clone().cross(X);
  obj.matrix.makeBasis(X, Y, Z);
  obj.matrix.setPosition(p.clone().addScaledVector(Z, off));
  obj.matrixAutoUpdate = false;
}

/** Mount a part on the body surface: cast from +z (front), ±x (sides) or -z (rear). */
function mountOnSurface(c: Ctx, bodies: THREE.Mesh[], obj: THREE.Object3D, face: string, x: number, y: number, r: number, z = 0, withSkirt = true, proud = 4) {
  const far = 4000;
  const dir = face === "rear" ? V(0, 0, 1) : face === "side_r" ? V(-1, 0, 0) : face === "side_l" ? V(1, 0, 0) : V(0, 0, -1);
  const origin = face === "side_r" || face === "side_l" ? V(-dir.x * far, y, z) : V(x, y, -dir.z * far);
  const h = hit(bodies, origin, dir);
  if (!h) return false;
  if (!withSkirt) {
    orient(obj, h.p, h.n, 0.5);
    c.speaker.add(obj);
    return true;
  }
  // Skirt down to the deepest point under the rim so curved walls don't show a gap.
  let sag = 0;
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    const X = V(1, 0, 0);
    const tmp = new THREE.Object3D();
    orient(tmp, h.p, h.n);
    X.applyMatrix4(new THREE.Matrix4().extractRotation(tmp.matrix));
    const Y = V(0, 1, 0).applyMatrix4(new THREE.Matrix4().extractRotation(tmp.matrix));
    const q = h.p.clone().addScaledVector(X, Math.cos(a) * r).addScaledVector(Y, Math.sin(a) * r);
    const hh = hit(bodies, q.clone().addScaledVector(h.n, 400), h.n.clone().negate());
    if (hh) sag = Math.max(sag, -hh.p.clone().sub(h.p).dot(h.n));
  }
  orient(obj, h.p, h.n, proud);
  const len = sag + proud + 2;
  const skirt = new THREE.CylinderGeometry(r, r, len, 48, 1, true);
  skirt.rotateX(Math.PI / 2);
  skirt.translate(0, 0, -len / 2);
  // A floor inside the skirt, so the cone never shows the body through it.
  const floor = new THREE.CircleGeometry(r, 48);
  floor.translate(0, 0, -proud + 1);
  c.add(obj, floor, c.mat("void"), "driver", false);
  const m = c.add(obj, skirt, c.trimMat(), "driver");
  m.castShadow = false;
  c.speaker.add(obj);
  return true;
}

// ---------------------------------------------------------------- ports

function portParts(c: Ctx, p: PortSpot): THREE.Group {
  const grp = new THREE.Group();
  if (p.kind === "pr") {
    c.add(grp, lathe([[0.5 * p.w, 0], [0.5 * p.w, 2], [0.43 * p.w, 2.6]]), c.trimMat(), "port");
    c.add(grp, lathe([[0.43 * p.w, 2.6], [0.001, 3.4]]), c.mat("aluminium"), "port");
    return grp;
  }
  const len = 70;
  if (p.kind === "slot") {
    const tube = new THREE.BoxGeometry(p.w, p.h, len);
    tube.translate(0, 0, -len / 2 - 0.2);
    c.add(grp, tube, c.mat("void"), "port", false);
  } else {
    const tube = new THREE.CylinderGeometry(p.w / 2, p.w / 2, len, 40, 1, true);
    tube.rotateX(Math.PI / 2);
    tube.translate(0, 0, -len / 2);
    c.add(grp, tube, c.mat("void"), "port", false);
    const end = new THREE.CircleGeometry(p.w / 2, 32);
    end.translate(0, 0, -len);
    c.add(grp, end, c.mat("void"), "port", false);
    if (c.g.port.kind === "trumpet") {
      const flare: [number, number][] = [];
      for (let i = 0; i <= 10; i++) {
        const a = (i / 10) * (Math.PI / 2);
        flare.push([p.w / 2 + 10 * (1 - Math.cos(a)), -10 + 10 * Math.sin(a) + 1.5]);
      }
      c.add(grp, lathe(flare), c.trimMat(), "port");
    }
  }
  return grp;
}

// ---------------------------------------------------------------- grille

function buildGrille(c: Ctx, L: Layout, bodies: THREE.Mesh[]) {
  const g = c.g;
  const kind = g.grille.kind;
  if (kind === "none") return;
  const front = L.slots.filter((s) => s.face === "front" && (g.grille.coverage === "full" || s.role === "woofer" || s.role === "coax"));
  if (!front.length) return;
  const lo = Math.min(...front.map((s) => s.y - s.h / 2)) - 22;
  const hi = Math.max(...front.map((s) => s.y + s.h / 2)) + 22;
  const mat = kind === "fabric" ? c.mat("felt") : material(g.materials.grille, g, c.o);
  if (!isFlatFront(g)) {
    // A fabric sleeve around the whole body over the driver band.
    const pos: number[] = [];
    const idx: number[] = [];
    const H = bodyHeight(g);
    const rows = 12;
    let M = 0;
    for (let i = 0; i <= rows; i++) {
      const y = lo + ((hi - lo) * i) / rows;
      const pts = sectionAt(g, y / H, -6);
      M = pts.length / 2;
      for (let k = 0; k < M; k++) pos.push(pts[2 * k], y, pts[2 * k + 1]);
    }
    for (let i = 0; i < rows; i++)
      for (let j = 0; j < M; j++) {
        const a = i * M + j;
        const b = i * M + ((j + 1) % M);
        idx.push(a, a + M, b, b, a + M, b + M);
      }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setIndex(idx);
    geo.computeVertexNormals();
    c.add(c.speaker, geo, material(kind === "perforated" ? "black_metal" : "felt", g, c.o, { side: THREE.DoubleSide }), "grille");
    void bodies;
    return;
  }
  const yc = (lo + hi) / 2;
  const width = Math.min(...[lo + 10, yc, hi - 10].map((y) => frontWidthAt(g, y))) - 6;
  const grp = new THREE.Group();
  placeOnFront(grp, g, 0, yc, faceOffset(g) + 10);
  c.speaker.add(grp);
  const hgt = hi - lo;
  if (kind === "slats" || kind === "ribs") {
    const pitch = 22;
    const n = Math.floor((kind === "slats" ? width : hgt) / pitch);
    for (let i = 0; i < n; i++) {
      const t = (i - (n - 1) / 2) * pitch;
      const geo = kind === "slats" ? new THREE.BoxGeometry(12, hgt, 10) : new THREE.BoxGeometry(width, 8, 10);
      geo.translate(kind === "slats" ? t : 0, kind === "slats" ? 0 : t, -5);
      uvScale(geo, 1 / UV_MM);
      c.add(grp, geo, mat, "grille");
    }
    return;
  }
  const geo = new RoundedBoxGeometry(width, hgt, 8, 3, 3);
  geo.translate(0, 0, -6);
  const m = kind === "perforated" ? (material(g.materials.grille === "felt" ? "black_metal" : g.materials.grille, g, c.o) as THREE.MeshPhysicalMaterial).clone() : mat;
  if (kind === "perforated") {
    m.transparent = true;
    (m as THREE.MeshPhysicalMaterial).opacity = 0.72;
  }
  c.add(grp, geo, m, "grille");
}

// ---------------------------------------------------------------- pods

function buildTop(c: Ctx, bodies: THREE.Mesh[]) {
  const g = c.g;
  const mount = g.waveguide.mount;
  if (mount !== "top_pod" && mount !== "top_horn") return;
  const H = bodyHeight(g);
  const d1 = dimsAt(g, 1);
  const zc = (d1.zf + d1.zb) / 2;
  const grp = new THREE.Group();
  c.speaker.add(grp);
  const podMat = ["aluminium", "black_metal", "brass", "copper", "anodised"].includes(g.materials.trim) ? c.trimMat() : c.mat(g.materials.body);
  if (mount === "top_horn") {
    const w = g.waveguide.mouth;
    const h = g.waveguide.shape === "oval" ? w * 0.72 : g.waveguide.shape === "rect" ? w * 0.62 : w;
    const depth = Math.max(60, g.waveguide.depth * w);
    const post = new THREE.CylinderGeometry(10, 14, 50, 24);
    post.translate(0, H + 25, zc);
    c.add(grp, post, c.mat("black_metal"), "waveguide");
    const horn = waveguideGroup(c, w, h, true);
    horn.position.set(0, H + 50 + h / 2, zc + depth / 2);
    grp.add(horn);
    const can = new THREE.CylinderGeometry(42, 42, 60, 32);
    can.rotateX(Math.PI / 2);
    can.translate(0, H + 50 + h / 2, zc + depth / 2 - depth - 30);
    c.add(grp, can, c.mat("black_metal"), "waveguide");
    return;
  }
  const w = g.waveguide.mouth;
  const h = g.waveguide.shape === "oval" ? w * 0.72 : g.waveguide.shape === "rect" ? w * 0.62 : w;
  const pod = g.waveguide.pod;
  const R = Math.max(w, h) * 0.62 + 10;
  const neck = pod === "box" || pod === "egg" ? 0 : 26;
  const cy = H + neck + (pod === "disc" ? h / 2 + 12 : pod === "egg" ? R * 1.2 : R);
  let front = zc;
  if (neck) {
    const n = new THREE.CylinderGeometry(11, 15, neck + 4, 24);
    n.translate(0, H + neck / 2, zc);
    c.add(grp, n, c.mat("black_metal"), "waveguide");
  }
  let geo: THREE.BufferGeometry;
  const m = Math.max(w, h) / 2 + 5;
  let lipDepth = 6;
  if (pod === "sphere") {
    geo = new THREE.SphereGeometry(R, 48, 32);
    front = zc + Math.sqrt(Math.max(0, R * R - m * m)) + 2;
    lipDepth = R - (front - zc) + 8;
  } else if (pod === "egg") {
    geo = new THREE.SphereGeometry(R, 48, 32);
    geo.scale(1.05, 1.2, 1.15);
    front = zc + 1.15 * Math.sqrt(Math.max(0, R * R - (m / 1.05) ** 2)) + 2;
    lipDepth = 1.15 * R - (front - zc) + 8;
  } else if (pod === "bullet") {
    const prof: [number, number][] = [];
    for (let i = 0; i <= 16; i++) {
      const u = i / 16;
      prof.push([R * Math.sqrt(Math.max(0, 1 - Math.pow(1 - u, 2.4))), -R * 2.4 + u * R * 2.4]);
    }
    prof.push([R, 0], [0.001, 0]);
    geo = lathe(prof);
    front = zc + R * 0.6;
    geo.translate(0, 0, R * 0.6);
  } else if (pod === "disc") {
    geo = new THREE.CylinderGeometry(R, R, 46, 64);
    geo.rotateX(Math.PI / 2);
    front = zc + 23;
  } else {
    geo = new RoundedBoxGeometry(2 * R, 2 * R * 0.85, 2 * R, 4, 10);
    front = zc + R;
  }
  geo.translate(0, cy, zc);
  c.add(grp, geo, podMat, "waveguide");
  const horn = waveguideGroup(c, w, h, false);
  horn.position.set(0, cy, front + 0.5);
  grp.add(horn);
  // Lip where the horn meets the pod.
  const lip = new THREE.Shape(superOutline(w + 10, h + 10, g.waveguide.shape === "rect" ? 5 : 2, 72));
  lip.holes = [new THREE.Path(superOutline(w, h, g.waveguide.shape === "rect" ? 5 : 2, 72).reverse())];
  const lg = new THREE.ExtrudeGeometry(lip, { depth: lipDepth, bevelEnabled: false, curveSegments: 12 });
  lg.translate(0, cy, front + 1 - lipDepth);
  c.add(grp, lg, podMat, "waveguide");
  void bodies;
}

// ---------------------------------------------------------------- support

function footprint(g: StyleGenome) {
  const d = dimsAt(g, 0);
  return { a: d.a, zf: d.zf, zb: d.zb };
}

/** Builds the support under y = 0 and returns how far it lifts the body. */
function buildSupport(c: Ctx): number {
  const g = c.g;
  const S = g.support;
  const mat = c.feetMat();
  const fp = footprint(g);
  const zc = (fp.zf + fp.zb) / 2;
  const grp = new THREE.Group();
  c.root.add(grp);
  const add = (geo: THREE.BufferGeometry) => c.add(grp, uvScale(geo), mat, "support");
  const H = S.height;
  if (isEllipsoid(g)) {
    // A cradle ring the body rests in, on a short foot or a stand.
    const t = g.form.archetype === "sphere" ? 0.16 : 0.12;
    const yr = t * bodyHeight(g);
    const r = Math.max(20, dimsAt(g, t).a);
    const pedestal = S.kind === "tripod" || S.kind === "column" ? Math.max(H, yr + 8) : Math.max(yr + 8, H);
    const lift = pedestal - yr;
    const ring = new THREE.TorusGeometry(r, 5, 12, 64);
    ring.rotateX(Math.PI / 2);
    ring.translate(0, lift + yr, zc);
    add(ring);
    if (S.kind === "tripod") {
      for (let i = 0; i < 3; i++) {
        const a = (i / 3) * Math.PI * 2 + Math.PI / 2;
        const top = V(Math.cos(a) * r, lift + yr, zc + Math.sin(a) * r);
        const bot = V(Math.cos(a) * (r + 70), 7, zc + Math.sin(a) * (r + 70));
        add(rod(top, bot, 7));
      }
    } else {
      const base = new THREE.CylinderGeometry(r * 0.95, r * 1.05, lift + yr, 64);
      base.translate(0, (lift + yr) / 2, zc);
      add(base);
    }
    return lift;
  }
  const inset = 24;
  const corners = [
    [fp.a - inset, fp.zf - inset],
    [-(fp.a - inset), fp.zf - inset],
    [fp.a - inset, fp.zb + inset],
    [-(fp.a - inset), fp.zb + inset],
  ];
  switch (S.kind) {
    case "none":
      return 0;
    case "spikes":
      for (const [x, z] of corners) {
        const cone = new THREE.ConeGeometry(10, H - 4, 24);
        cone.rotateX(Math.PI);
        cone.translate(x, 4 + (H - 4) / 2, z);
        add(cone);
        const cup = new THREE.CylinderGeometry(14, 16, 4, 24);
        cup.translate(x, 2, z);
        add(cup);
      }
      return H;
    case "balls":
      for (const [x, z] of corners) add(new THREE.SphereGeometry(H / 2, 24, 16).translate(x, H / 2, z));
      return H;
    case "pucks":
      for (const [x, z] of corners) add(new THREE.CylinderGeometry(24, 24, H, 32).translate(x, H / 2, z));
      return H;
    case "plinth": {
      const over = 18;
      const t = Math.max(18, Math.min(H * 0.6, H - 8));
      const slab = new RoundedBoxGeometry(2 * fp.a + 2 * over, t, fp.zf - fp.zb + 2 * over, 3, 4);
      slab.translate(0, t / 2, zc);
      add(slab);
      const gap = H - t;
      if (gap > 1) for (const [x, z] of corners) add(new THREE.CylinderGeometry(14, 14, gap, 24).translate(x * 0.8, t + gap / 2, z * 0.8 + zc * 0.2));
      return H;
    }
    case "outrigger": {
      const span = fp.a * 2 + 90;
      for (const z of [fp.zf - 30, fp.zb + 30]) {
        const bar = new RoundedBoxGeometry(span, 18, 34, 2, 4);
        bar.translate(0, H - 9, z);
        add(bar);
        for (const x of [-span / 2 + 14, span / 2 - 14]) {
          const sp = new THREE.ConeGeometry(8, H - 18, 20);
          sp.rotateX(Math.PI);
          sp.translate(x, (H - 18) / 2, z);
          add(sp);
        }
      }
      return H;
    }
    case "column": {
      const top = new RoundedBoxGeometry(2 * fp.a * 0.9, 10, (fp.zf - fp.zb) * 0.9, 2, 3);
      top.translate(0, H - 5, zc);
      add(top);
      const col = new THREE.CylinderGeometry(28, 32, H - 25, 40);
      col.translate(0, 15 + (H - 25) / 2, zc);
      add(col);
      const base = new RoundedBoxGeometry(2 * fp.a * 1.2, 15, (fp.zf - fp.zb) * 1.2, 2, 5);
      base.translate(0, 7.5, zc);
      add(base);
      return H;
    }
    case "tripod": {
      const hub = V(0, H, zc);
      for (let i = 0; i < 3; i++) {
        const a = (i / 3) * Math.PI * 2 - Math.PI / 2;
        const foot = V(Math.cos(a) * (fp.a + 50), 8, zc + Math.sin(a) * ((fp.zf - fp.zb) / 2 + 50));
        add(rod(hub.clone().add(V(Math.cos(a) * 25, 0, Math.sin(a) * 25)), foot, 8));
      }
      const plate = new THREE.CylinderGeometry(fp.a * 0.7, fp.a * 0.7, 8, 40);
      plate.translate(0, H - 4, zc);
      add(plate);
      return H;
    }
    case "sled": {
      for (const x of [fp.a - 10, -(fp.a - 10)]) {
        const a = V(x, 9, fp.zf + 20);
        const b = V(x, 9, fp.zb - 20);
        add(rod(a, b, 9));
        add(rod(a, V(x, H, fp.zf - 30), 9));
        add(rod(b, V(x, H, fp.zb + 30), 9));
      }
      return H;
    }
  }
}

function rod(a: THREE.Vector3, b: THREE.Vector3, r: number): THREE.BufferGeometry {
  const len = a.distanceTo(b);
  const geo = new THREE.CylinderGeometry(r, r, len, 20);
  const dir = b.clone().sub(a).normalize();
  const q = new THREE.Quaternion().setFromUnitVectors(V(0, 1, 0), dir);
  geo.applyQuaternion(q);
  const mid = a.clone().add(b).multiplyScalar(0.5);
  geo.translate(mid.x, mid.y, mid.z);
  return geo;
}

// ---------------------------------------------------------------- details

function buildDetails(c: Ctx) {
  const g = c.g;
  const H = bodyHeight(g);
  const ring = (y: number, height: number, out: number, mat: THREE.Material) => {
    const pos: number[] = [];
    const idx: number[] = [];
    let M = 0;
    for (const yy of [y - height / 2, y + height / 2]) {
      const pts = sectionAt(g, yy / H, -out);
      M = pts.length / 2;
      for (let k = 0; k < M; k++) pos.push(pts[2 * k], yy, pts[2 * k + 1]);
    }
    for (let j = 0; j < M; j++) {
      const b = (j + 1) % M;
      idx.push(j, j + M, b, b, j + M, b + M);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setIndex(idx);
    geo.computeVertexNormals();
    c.add(c.speaker, geo, mat, "detail");
  };
  if (g.details.band) ring(g.details.band_at * H, 14, 1.2, c.mat("anodised", THREE.DoubleSide));
  if (g.details.fluting === "horizontal") {
    const pitch = 26;
    for (let y = 40; y < H - 40; y += pitch) {
      const pts = sectionAt(g, y / H, -1);
      const curve = new THREE.CatmullRomCurve3(
        Array.from({ length: pts.length / 2 }, (_, k) => V(pts[2 * k], y, pts[2 * k + 1])).filter((_p, k, arr) => k % 2 === 0 || k === arr.length - 1),
        true,
      );
      // Ribs on the sides and back only, so the baffle stays clean.
      const geo = new THREE.TubeGeometry(curve, 160, 2.6, 6, true);
      const pos = geo.getAttribute("position");
      const d = dimsAt(g, y / H);
      for (let i = 0; i < pos.count; i++) if (pos.getZ(i) > d.zf - 6) pos.setZ(i, d.zf - 6);
      geo.computeVertexNormals();
      c.add(c.speaker, geo, c.trimMat(), "detail");
    }
  } else if (g.details.fluting === "vertical") {
    for (const side of [1, -1])
      for (let k = 1; k <= 5; k++) {
        const pts: THREE.Vector3[] = [];
        for (let i = 0; i <= 16; i++) {
          const y = 30 + ((H - 60) * i) / 16;
          const d = dimsAt(g, y / H);
          const z = d.zb + ((d.zf - d.zb) * k) / 6;
          const zm = (d.zf + d.zb) / 2;
          const tailK = z < zm ? Math.max(0.02, 1 - g.form.tail * ((zm - z) / Math.max(1, zm - d.zb)) ** 1.6) : 1;
          pts.push(V(side * (d.a * tailK + 1.5), y, z));
        }
        c.add(c.speaker, new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 32, 3, 8, false), c.trimMat(), "detail");
      }
  }
}

// ---------------------------------------------------------------- build

export function build(g: StyleGenome, opts: BuildOpts = {}): Built {
  const o: MatOpts = { textures: opts.textures ?? true };
  const c = new Ctx(g, o, opts);
  const L = layout(g);
  const mods = modules(g).map(([y0, y1]) => loftBody(c, y0, y1));
  const bodies = mods.map((m) => m.mesh);
  // A dark core across the split gap.
  if (mods.length === 2) {
    const H = bodyHeight(g);
    const a = mods[0].y1 - 1;
    const b = mods[1].y0 + 1;
    const pos: number[] = [];
    const idx: number[] = [];
    let M = 0;
    for (const y of [a, b]) {
      const pts = sectionAt(g, y / H, 5);
      M = pts.length / 2;
      for (let k = 0; k < M; k++) pos.push(pts[2 * k], y, pts[2 * k + 1]);
    }
    for (let j = 0; j < M; j++) {
      const k = (j + 1) % M;
      idx.push(j, j + M, k, k, j + M, k + M);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setIndex(idx);
    geo.computeVertexNormals();
    c.add(c.speaker, geo, c.mat("void"), "body");
  }
  for (const m of mods) buildBaffle(c, m, L);

  const flat = isFlatFront(g);
  const off = faceOffset(g);
  for (const s of L.slots) {
    if (s.face === "bottom") continue;
    const part = s.role === "waveguide" ? waveguideGroup(c, s.d, s.h, !flat, g.waveguide.mount === "integrated" ? c.baffleMat() : undefined) : driverGeo(c, s);
    if (flat && s.face === "front") {
      placeOnFront(part, g, s.x, s.y, off);
      c.speaker.add(part);
    } else {
      const r = s.role === "waveguide" ? Math.max(s.d, s.h) / 2 + 7 : s.role === "tweeter" ? s.d * 0.5 : s.d * 0.53;
      const zMid = (dimsAt(g, s.y / bodyHeight(g)).zf + dimsAt(g, s.y / bodyHeight(g)).zb) / 2;
      // Cones dip ~0.1 d behind their frame: stand the driver proud so the skirt holds it.
      const proud = s.role === "woofer" || s.role === "mid" || s.role === "coax" ? 0.11 * s.d + 4 : 4;
      mountOnSurface(c, bodies, part, s.face, s.x, s.y, r, zMid, true, proud);
    }
  }
  for (const p of L.ports) {
    const part = portParts(c, p);
    if (flat && p.face === "front") {
      placeOnFront(part, g, p.x, p.y, off);
      c.speaker.add(part);
    } else if (p.kind === "slot" && p.face !== "front") {
      // Side slot: a dark recess on the side wall near the front.
      const d = dimsAt(g, p.y / bodyHeight(g));
      const grp = new THREE.Group();
      c.add(grp, new RoundedBoxGeometry(p.w, p.h, 6, 2, Math.min(p.w, 8) / 2.2), c.mat("void"), "port", false);
      mountOnSurface(c, bodies, grp, p.face, 0, p.y, 0, d.zf - 40, false);
    } else {
      const m = new THREE.Group();
      const disc = new THREE.CircleGeometry(p.w / 2, 40);
      if (p.kind !== "pr") c.add(m, disc, c.mat("void"), "port", false);
      m.add(part);
      const d = dimsAt(g, p.y / bodyHeight(g));
      mountOnSurface(c, bodies, m, p.face, p.x, p.y, p.w / 2 + 3, (d.zf + d.zb) / 2);
    }
  }
  buildGrille(c, L, bodies);
  buildTop(c, bodies);
  buildDetails(c);

  const lift = buildSupport(c);
  c.speaker.position.y = lift;
  if (g.support.tilt_deg) {
    // Lean back about the rear bottom edge, so nothing dips below the stand.
    const pivot = new THREE.Group();
    const zb = dimsAt(g, 0).zb;
    pivot.position.set(0, lift, zb);
    c.speaker.position.set(0, 0, -zb);
    pivot.add(c.speaker);
    pivot.rotation.x = (-g.support.tilt_deg * Math.PI) / 180;
    c.root.add(pivot);
  }
  c.root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(c.root, true);
  return { group: c.root, layout: L, box };
}

/** Free a built group's geometry (materials are shared and cached). */
export function dispose(obj: THREE.Object3D) {
  obj.traverse((o) => {
    const m = o as THREE.Mesh;
    if (m.geometry) m.geometry.dispose();
    const mat = m.material as THREE.Material | undefined;
    if (mat && !mat.userData?.shared) mat.dispose();
  });
}
