// three.js objects for a meshed handle: the part, the bolts that hold it on
// and the panel it is mounted to. Rendered with the design page's Stage
// (RoomEnvironment reflections, key light, soft floor shadow).

import * as THREE from "three";
import type { Stage } from "../design/stage";
import { ANTI_SPIN, BOLTS, COLOURS, type HandleParams } from "./params";
import type { BoltReport } from "./sdf";

export type View = "wall" | "table";

export interface ViewOpts {
  view: View;
  xray: boolean;
  bolts: boolean;
  /** Draw the mounting panel (wall view). */
  panel: boolean;
}

export interface MeshData {
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint32Array;
  bolts: BoltReport[];
}

export const PANEL_T = 18;

const steel = new THREE.MeshStandardMaterial({ color: 0xb9bdc4, metalness: 0.92, roughness: 0.32 });
const brass = new THREE.MeshStandardMaterial({ color: 0xc9a14a, metalness: 0.9, roughness: 0.35 });
const walnut = new THREE.MeshStandardMaterial({ color: 0x4a3324, metalness: 0, roughness: 0.62 });
const zinc = new THREE.MeshStandardMaterial({ color: 0xc8ccd0, metalness: 0.85, roughness: 0.45 });
for (const m of [steel, brass, walnut, zinc]) m.userData.shared = true;

/** Stone colours get cast-concrete mottling: cloudy paste, sand flecks (vertex colours). */
const STONE = new Set(["concrete", "sandstone", "granite", "basalt", "chalk", "bone", "graphite", "print grey"]);

function vhash(x: number, y: number, z: number): number {
  let h = Math.imul(x | 0, 0x27d4eb2d) ^ Math.imul(y | 0, 0x165667b1) ^ Math.imul(z | 0, 0x1b873593);
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  return ((h ^ (h >>> 13)) >>> 0) / 4294967296;
}

function vnoise(x: number, y: number, z: number): number {
  const X = Math.floor(x);
  const Y = Math.floor(y);
  const Z = Math.floor(z);
  const fx = x - X;
  const fy = y - Y;
  const fz = z - Z;
  const u = fx * fx * (3 - 2 * fx);
  const v = fy * fy * (3 - 2 * fy);
  const w = fz * fz * (3 - 2 * fz);
  const l = (a: number, b: number, t: number) => a + (b - a) * t;
  return l(
    l(l(vhash(X, Y, Z), vhash(X + 1, Y, Z), u), l(vhash(X, Y + 1, Z), vhash(X + 1, Y + 1, Z), u), v),
    l(l(vhash(X, Y, Z + 1), vhash(X + 1, Y, Z + 1), u), l(vhash(X, Y + 1, Z + 1), vhash(X + 1, Y + 1, Z + 1), u), v),
    w,
  );
}

function mottle(pos: Float32Array): Float32Array {
  const c = new Float32Array(pos.length);
  for (let i = 0; i < pos.length; i += 3) {
    const x = pos[i];
    const y = pos[i + 1];
    const z = pos[i + 2];
    const cloud = 0.6 * vnoise(x / 22, y / 22, z / 22) + 0.4 * vnoise(x / 7 + 3, y / 7, z / 7) - 0.5;
    const g = vhash(Math.floor(x / 0.6), Math.floor(y / 0.6), Math.floor(z / 0.6));
    const fleck = g > 0.94 ? 0.12 : g < 0.05 ? -0.16 : 0;
    const drift = vnoise(x / 70 + 5, y / 70, z / 70) - 0.5;
    const k = 1 + 0.26 * cloud + fleck;
    c[i] = k * (1 + 0.05 * drift);
    c[i + 1] = k;
    c[i + 2] = k * (1 - 0.06 * drift);
  }
  return c;
}

/** Model (x along, y up the wall, z out) → three.js for each view. */
const TABLE = new THREE.Matrix4().set(-1, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 1);

export function holdGeometry(m: Pick<MeshData, "positions" | "normals" | "indices">, stone = false): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(m.positions, 3));
  if (stone) g.setAttribute("color", new THREE.BufferAttribute(mottle(m.positions), 3));
  g.setAttribute("normal", new THREE.BufferAttribute(m.normals, 3));
  g.setIndex(new THREE.BufferAttribute(m.indices, 1));
  g.computeBoundingBox();
  g.computeBoundingSphere();
  return g;
}

function holdMaterial(p: HandleParams, xray: boolean): THREE.Material {
  const stone = STONE.has(p.colour);
  const mat = new THREE.MeshPhysicalMaterial({
    color: new THREE.Color(COLOURS[p.colour] ?? COLOURS.concrete),
    roughness: stone ? 0.93 : 0.8,
    metalness: 0,
    sheen: stone ? 0.15 : 0.4,
    sheenRoughness: 0.9,
    sheenColor: new THREE.Color(0xffffff),
    vertexColors: stone,
  });
  if (xray) {
    mat.transparent = true;
    mat.opacity = 0.32;
    mat.depthWrite = false;
    mat.side = THREE.DoubleSide;
  }
  return mat;
}

/** A cylinder along z from z0 to z1 (radii at each end). */
function rod(x: number, y: number, z0: number, z1: number, r0: number, r1 = r0, mat = steel, seg = 28): THREE.Mesh | null {
  if (z1 - z0 < 0.05) return null;
  const g = new THREE.CylinderGeometry(r1, r0, z1 - z0, seg);
  g.rotateX(Math.PI / 2);
  g.translate(x, y, (z0 + z1) / 2);
  const m = new THREE.Mesh(g, mat);
  m.castShadow = true;
  return m;
}

function boltObjects(bolts: BoltReport[], p: HandleParams, zFloor: number): THREE.Object3D[] {
  const b = BOLTS[p.bolt];
  const out: (THREE.Mesh | null)[] = [];
  const lo = (z: number) => Math.max(z, zFloor);
  const tail = -PANEL_T - 8;
  for (const s of bolts) {
    const shank = (s.style === "antispin" ? ANTI_SPIN.clear / 2 : b.clear / 2) - 0.45;
    switch (s.style) {
      case "counterbore": {
        const [wd, wt] = s.washer ?? [0, 0];
        out.push(rod(s.x, s.y, lo(tail), s.seat, shank));
        if (wd > 0) out.push(rod(s.x, s.y, s.seat, s.seat + wt, wd / 2 - 0.3, wd / 2 - 0.3, zinc, 40));
        out.push(rod(s.x, s.y, s.seat + wt, s.seat + wt + b.headH, b.head / 2 - 0.2));
        break;
      }
      case "countersink":
        out.push(rod(s.x, s.y, lo(tail), s.seat, shank));
        out.push(rod(s.x, s.y, s.seat, s.seat + (b.csk - b.clear) / 2, shank, b.csk / 2 - 0.3));
        break;
      case "through":
        out.push(rod(s.x, s.y, lo(tail), s.column, shank));
        out.push(rod(s.x, s.y, s.column, s.column + b.headH * 0.7, b.head / 2, b.head / 2, steel, 6));
        break;
      case "insert":
        out.push(rod(s.x, s.y, 0.3, s.grip, s.r - 0.2, s.r - 0.2, brass, 16));
        out.push(rod(s.x, s.y, lo(-PANEL_T - b.headH), lo(-PANEL_T), b.head / 2 - 0.2));
        out.push(rod(s.x, s.y, lo(-PANEL_T), s.grip - 1.5, shank));
        break;
      case "antispin":
        out.push(rod(s.x, s.y, lo(-10), s.seat, shank, shank, steel, 16));
        out.push(rod(s.x, s.y, s.seat, s.seat + (ANTI_SPIN.csk - ANTI_SPIN.clear) / 2, shank, ANTI_SPIN.csk / 2 - 0.3, steel, 16));
        break;
      case "pin":
        out.push(rod(s.x, s.y, lo(-6), s.grip - 0.5, s.r - 0.1, s.r - 0.1, steel, 16));
        break;
    }
  }
  return out.filter((m): m is THREE.Mesh => !!m);
}

/** The handle (and bolts and panel) as one object, in three.js space, resting on y = 0. */
export function handleObject(m: MeshData, p: HandleParams, o: ViewOpts): { group: THREE.Group; box: THREE.Box3 } {
  const inner = new THREE.Group();
  const geo = holdGeometry(m, STONE.has(p.colour));
  const hold = new THREE.Mesh(geo, holdMaterial(p, o.xray));
  hold.castShadow = !o.xray;
  hold.receiveShadow = true;
  hold.renderOrder = 1;
  inner.add(hold);
  if (o.bolts) for (const b of boltObjects(m.bolts, p, o.view === "table" ? 0 : -PANEL_T - 8)) inner.add(b);
  const bb = geo.boundingBox!;
  if (o.view === "wall" && o.panel) {
    const w = Math.max(bb.max.x - bb.min.x, bb.max.y - bb.min.y) * 3 + 200;
    const h = (bb.max.y - bb.min.y) * 2.2 + 160;
    const g = new THREE.BoxGeometry(w, h, PANEL_T);
    g.translate((bb.min.x + bb.max.x) / 2, (bb.min.y + bb.max.y) / 2, -PANEL_T / 2);
    const panel = new THREE.Mesh(g, walnut);
    panel.receiveShadow = true;
    panel.castShadow = true;
    inner.add(panel);
  }
  if (o.view === "table") inner.applyMatrix4(TABLE);
  inner.updateMatrixWorld(true);
  // Rest on the floor: the panel's bottom edge, or the hold's back.
  const all = new THREE.Box3().setFromObject(inner);
  const group = new THREE.Group();
  group.add(inner);
  inner.position.y -= o.view === "table" ? 0 : all.min.y;
  group.updateMatrixWorld(true);
  const box = bb.clone().applyMatrix4(hold.matrixWorld);
  return { group, box };
}

const DIRS: Record<View, THREE.Vector3> = {
  wall: new THREE.Vector3(0.45, 0.62, 1).normalize(),
  table: new THREE.Vector3(0.42, 1.15, 0.8).normalize(),
};

/** Point the stage camera at `box` from the view's three-quarter direction. */
export function frame(stage: Stage, box: THREE.Box3, view: View, zoom = 1) {
  const cam = stage.camera;
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  const fit = sphere.radius / Math.sin(((cam.fov / 2) * Math.PI) / 180);
  const dist = fit * (cam.aspect < 1 ? 1 / cam.aspect : 1) * 0.95 * zoom;
  cam.position.copy(sphere.center).addScaledVector(DIRS[view], dist);
  cam.near = dist / 50;
  cam.far = dist * 20;
  cam.lookAt(sphere.center);
  cam.updateProjectionMatrix();
  if (stage.controls) {
    stage.controls.target.copy(sphere.center);
    stage.controls.update();
  }
}
