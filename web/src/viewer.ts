// three.js viewport: the printable part or the BEM body, with section,
// overhang and edge overlays and a surface finish for the part.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import { finishById, finishColor, loadFinish, valueNoise, type FinishState } from "./finish";
import { fmtDist } from "./units";
import type { PressurePlot } from "./pressure_plot";

export interface MeshData {
  positions: Float32Array;
  indices: Uint32Array;
  tags: Uint8Array;
}

export interface Hole {
  kind: string;
  center: [number, number];
  z0: number;
  z1: number;
  diameter: number;
  /** Printed thread (major diameter, pitch); `diameter` is then the minor. */
  thread?: [number, number];
}

const TAG_COLORS: Record<number, number> = {
  1: 0xd9dde3, // horn wall
  2: 0xd95926, // source (throat piston)
  3: 0x8a8d91, // enclosure
  4: 0xc9ccd1, // faceplate front
  5: 0xa9adb2, // outer body
  6: 0x2f6fbf, // cone (enclosure preview)
  7: 0xd95926, // port / passive radiator (enclosure preview)
  8: 0x141414, // solid cut at export (channel between the legs)
  9: 0xc89a64, // cradle stand (separate part)
  30: 0x6f7780, // steel bracket (preview only)
  31: 0xb08d57, // acoustic lens plates
};

/** Colour for a tag; cabinet BEM meshes use 10+i for cones, 20+j for ports. */
export function tagColor(tag: number): number {
  if (tag in TAG_COLORS && (tag < 10 || tag >= 30)) return TAG_COLORS[tag];
  if (tag >= 10 && tag < 20) return TAG_COLORS[6];
  if (tag >= 20 && tag < 30) return TAG_COLORS[7];
  return TAG_COLORS[tag] ?? 0xcccccc;
}

export interface Pick {
  point: [number, number, number];
  normal: [number, number, number];
}

/** Radiator overlay disk (mm, centre + normal). */
export interface Overlay {
  centre: [number, number, number];
  normal: [number, number, number];
  diameter: number;
  color: number;
}

export type ViewMode = "print" | "bem";

/** Where a waveguide BEM solve listens (mm, viewer coordinates: throat at z = 0). */
export interface BemScene {
  /** Mouth-plane z: the arcs' centre and the 0° reference. */
  depth: number;
  /** Arc radius (mm). */
  distance: number;
}

const ARC_H = 0x3987e5; // horizontal arc (XZ), the polar chart's "Horizontal"
const ARC_V = 0xd95926; // vertical arc (YZ)

/** A camera-facing text label about `px` mm tall. */
function textSprite(text: string, color: string, px: number): THREE.Sprite {
  const c = document.createElement("canvas");
  const ctx = c.getContext("2d")!;
  const font = "600 48px system-ui, sans-serif";
  ctx.font = font;
  c.width = Math.ceil(ctx.measureText(text).width) + 16;
  c.height = 64;
  ctx.font = font;
  ctx.fillStyle = color;
  ctx.textBaseline = "middle";
  ctx.fillText(text, 8, 34);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
  sp.scale.set((px * c.width) / c.height, px, 1);
  sp.renderOrder = 10;
  return sp;
}

/**
 * The solve's observation arcs at true scale (horizontal XZ, vertical YZ,
 * centred on the mouth plane), the horn axis to 0° and the mirror planes of
 * a reduced model.
 */
function bemSceneGroup(scene: BemScene, box: THREE.Box3, mirror: string, mics: boolean): THREE.Group {
  const g = new THREE.Group();
  const o = new THREE.Vector3(0, 0, scene.depth);
  const size = box.getSize(new THREE.Vector3());
  const ext = 0.5 * Math.max(size.x, size.y, size.z);
  const line = (pts: THREE.Vector3[], color: number, opacity = 0.9, dashed = false) => {
    const geo = new THREE.BufferGeometry().setFromPoints(pts);
    const mat = dashed
      ? new THREE.LineDashedMaterial({ color, transparent: true, opacity, dashSize: ext / 12, gapSize: ext / 18 })
      : new THREE.LineBasicMaterial({ color, transparent: true, opacity });
    const l = new THREE.Line(geo, mat);
    if (dashed) l.computeLineDistances();
    return l;
  };
  // Horn axis from the throat, through the mouth reference, to 0°.
  const reach = mics ? scene.distance : 1.6 * ext;
  g.add(line([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, scene.depth + reach)], 0xffffff, 0.45, true));
  const ref = new THREE.Mesh(new THREE.SphereGeometry(Math.max(1.5, ext / 60), 16, 12), new THREE.MeshBasicMaterial({ color: 0xffffff }));
  ref.position.copy(o);
  g.add(ref);
  // Mirror planes of the reduced model (x = 0, and y = 0 for a quarter).
  const planeMat = new THREE.MeshBasicMaterial({ color: 0x9fc4f0, transparent: true, opacity: 0.07, side: THREE.DoubleSide, depthWrite: false });
  const pz = box.getCenter(new THREE.Vector3()).z;
  const span = 2.3 * ext;
  if (mirror !== "off") {
    const yz = new THREE.Mesh(new THREE.PlaneGeometry(span, span), planeMat);
    yz.rotation.y = Math.PI / 2;
    yz.position.set(0, 0, pz);
    g.add(yz);
  }
  if (mirror === "xy") {
    const xz = new THREE.Mesh(new THREE.PlaneGeometry(span, span), planeMat);
    xz.rotation.x = Math.PI / 2;
    xz.position.set(0, 0, pz);
    g.add(xz);
  }
  if (!mics) return g;
  const R = scene.distance;
  const dot = new THREE.SphereGeometry(R / 160, 10, 8);
  const label = R / 22;
  for (const [color, css, at] of [
    [ARC_H, "#6aa8ee", (a: number) => new THREE.Vector3(R * Math.sin(a), 0, R * Math.cos(a))],
    [ARC_V, "#ec835a", (a: number) => new THREE.Vector3(0, R * Math.sin(a), R * Math.cos(a))],
  ] as const) {
    const pts: THREE.Vector3[] = [];
    for (let i = 0; i <= 180; i++) pts.push(at((2 * Math.PI * i) / 180).add(o));
    g.add(line(pts, color, 0.8));
    const mat = new THREE.MeshBasicMaterial({ color });
    for (let deg = -165; deg <= 180; deg += 15) {
      const p = at((deg * Math.PI) / 180).add(o);
      const m = new THREE.Mesh(dot, mat);
      m.position.copy(p);
      if (deg % 30 !== 0) m.scale.setScalar(0.6);
      g.add(m);
      if (deg % 30 === 0 && (Math.abs(deg) <= 90 || deg === 180)) {
        const t = textSprite(deg === 180 ? "180°" : `${deg > 0 ? "+" : ""}${deg}°`, css, label);
        t.position.copy(p).addScaledVector(p.clone().sub(o).normalize(), 1.6 * label);
        g.add(t);
      }
    }
  }
  const t = textSprite(fmtDist(R / 1000), "#c3c2b7", label);
  t.position.set(0, 0, scene.depth + 0.5 * R).add(new THREE.Vector3(label, label, 0));
  g.add(t);
  return g;
}

/** A ~180 mm banana (mm), lying along x with its belly at y = 0. */
function bananaMesh(): THREE.Group {
  const curve = new THREE.QuadraticBezierCurve3(new THREE.Vector3(-90, 30, 0), new THREE.Vector3(0, -30, 0), new THREE.Vector3(90, 30, 0));
  const N = 48, R = 6;
  const frames = curve.computeFrenetFrames(N, false);
  const verts: number[] = [];
  const idx: number[] = [];
  const p = new THREE.Vector3();
  for (let i = 0; i <= N; i++) {
    const t = i / N;
    curve.getPointAt(t, p);
    const r = Math.max(2, 18 * Math.pow(Math.sin(Math.PI * t), 0.6));
    for (let j = 0; j < R; j++) {
      const a = (2 * Math.PI * j) / R;
      const n = frames.normals[i].clone().multiplyScalar(Math.cos(a)).addScaledVector(frames.binormals[i], Math.sin(a));
      verts.push(p.x + r * n.x, p.y + r * n.y, p.z + r * n.z);
    }
  }
  for (let i = 0; i < N; i++) {
    for (let j = 0; j < R; j++) {
      const a = i * R + j, b = i * R + ((j + 1) % R), c = a + R, d = b + R;
      idx.push(a, c, b, b, c, d);
    }
  }
  // Close both ends with a fan.
  for (const [i, flip] of [[0, true], [N, false]] as const) {
    curve.getPointAt(i / N, p);
    const cv = verts.length / 3;
    verts.push(p.x, p.y, p.z);
    for (let j = 0; j < R; j++) {
      const a = i * R + j, b = i * R + ((j + 1) % R);
      if (flip) idx.push(cv, a, b);
      else idx.push(cv, b, a);
    }
  }
  const body = new THREE.BufferGeometry();
  body.setAttribute("position", new THREE.Float32BufferAttribute(verts, 3));
  body.setIndex(idx);
  body.computeVertexNormals();
  const g = new THREE.Group();
  g.add(new THREE.Mesh(body, new THREE.MeshPhysicalMaterial({ color: 0xf0c020, roughness: 0.55, clearcoat: 0.2, side: THREE.DoubleSide })));
  const brown = new THREE.MeshPhysicalMaterial({ color: 0x5a4325, roughness: 0.8 });
  const stem = new THREE.Mesh(new THREE.CylinderGeometry(3, 4, 16, 8), brown);
  const t0 = curve.getTangentAt(0).negate();
  stem.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), t0);
  stem.position.copy(curve.getPointAt(0)).addScaledVector(t0, 7);
  const tip = new THREE.Mesh(new THREE.SphereGeometry(3, 12, 8), brown.clone());
  tip.position.copy(curve.getPointAt(1));
  g.add(stem, tip);
  return g;
}

/** The banana resting on the part's floor (min y), just off its −x side, flush with its front. */
function bananaFor(geo: THREE.BufferGeometry, mirror: string): THREE.Group {
  geo.computeBoundingBox();
  const box = geo.boundingBox!.clone();
  // Symmetry-reduced sim meshes are drawn with mirrored ghosts: clear those too.
  if (mirror !== "off") box.min.x = -Math.max(Math.abs(box.min.x), Math.abs(box.max.x));
  if (mirror === "xy") box.min.y = -Math.max(Math.abs(box.min.y), Math.abs(box.max.y));
  const banana = bananaMesh();
  const own = new THREE.Box3().setFromObject(banana);
  const gap = Math.max(25, 0.08 * box.getSize(new THREE.Vector3()).length());
  banana.position.set(box.min.x - gap - own.max.x, box.min.y - own.min.y, box.max.z - own.max.z);
  return banana;
}

export class Viewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private group = new THREE.Group();
  private clipPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
  private framedSize = 0;
  private frameSpan = new THREE.Vector2(1, 1);
  private framedBanana = false;
  private framedMics = false;
  private bemScene: BemScene | null = null;
  private bemGuides: THREE.Group | null = null;
  private pressure: PressurePlot | null = null;
  private needsRender = true;
  opts: { clip: boolean; overhang: boolean; wire: boolean; banana: boolean; mics: boolean; finish: FinishState } = { clip: false, overhang: false, wire: false, banana: false, mics: false, finish: loadFinish() };
  mode: ViewMode = "print";
  private last: { mesh: MeshData; holes: Hole[]; mirror: string } | null = null;
  private overlays: Overlay[] = [];
  private pickCb: ((p: Pick) => void) | null = null;
  private raycaster = new THREE.Raycaster();

  constructor(private el: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.localClippingEnabled = true;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    el.appendChild(this.renderer.domElement);
    this.scene.background = new THREE.Color(0x121211);
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    const key = new THREE.DirectionalLight(0xffffff, 1.1);
    key.position.set(300, 500, 700);
    this.scene.add(key, new THREE.HemisphereLight(0xffffff, 0x222222, 0.35));
    this.camera = new THREE.PerspectiveCamera(35, 1, 1, 20000);
    this.camera.position.set(260, 180, 420);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.addEventListener("change", () => (this.needsRender = true));
    this.scene.add(this.group);
    // Click picking: ignore pointer-ups after the camera moved (orbit drags).
    let down: { x: number; y: number } | null = null;
    this.renderer.domElement.addEventListener("pointerdown", (e) => (down = { x: e.clientX, y: e.clientY }));
    this.renderer.domElement.addEventListener("pointerup", (e) => {
      if (!down || !this.pickCb) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4;
      down = null;
      if (!moved) this.pick(e.clientX, e.clientY);
    });
    new ResizeObserver(() => this.resize()).observe(el);
    this.resize();
    const loop = () => {
      requestAnimationFrame(loop);
      const moved = this.controls.update();
      if (moved || this.needsRender) {
        this.renderer.render(this.scene, this.camera);
        this.pressure?.updateLabels(this.camera, this.el.clientWidth, this.el.clientHeight);
        this.needsRender = false;
      }
    };
    loop();
  }

  private resize() {
    const w = this.el.clientWidth || 1;
    const h = this.el.clientHeight || 1;
    // Supersample thin contours on 1× displays, bounded for large windows.
    const ratio = Math.min(2, Math.max(window.devicePixelRatio, this.pressure ? Math.sqrt(4e6 / (w * h)) : 1));
    if (ratio !== this.renderer.getPixelRatio()) this.renderer.setPixelRatio(ratio);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = w + "px";
    this.renderer.domElement.style.height = h + "px";
    this.camera.aspect = w / h;
    if (this.pressure) this.pressure.resize(this.camera, w, h, ratio);
    else this.fitZoom();
    this.camera.updateProjectionMatrix();
    this.needsRender = true;
  }

  // Fit the original view in either orientation without changing the user's
  // orbit or scroll zoom (OrbitControls changes the camera distance).
  private fitZoom() {
    this.camera.zoom = 0.86 * Math.min(this.camera.aspect / this.frameSpan.x, 1 / this.frameSpan.y);
  }

  /** Centre the projected silhouette, including the depth of the driver. */
  private framePart(positions: Float32Array) {
    const camera = this.camera;
    camera.lookAt(this.controls.target);
    camera.updateMatrixWorld();
    const bounds = new THREE.Box2();
    const p = new THREE.Vector3();
    const xy = new THREE.Vector2();
    for (let i = 0; i < positions.length; i += 3) {
      p.fromArray(positions, i).applyMatrix4(camera.matrixWorldInverse);
      bounds.expandByPoint(xy.set(p.x / -p.z, p.y / -p.z));
    }
    bounds.getSize(this.frameSpan).divideScalar(2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
    bounds.getCenter(xy).multiplyScalar(camera.position.distanceTo(this.controls.target));
    const offset = p.set(xy.x, xy.y, 0).applyQuaternion(camera.quaternion);
    this.controls.target.add(offset);
    camera.position.add(offset);
  }

  /** Show a mesh. `mirror` replicates a symmetry-reduced BEM body as ghosts. */
  show(mesh: MeshData, holes: Hole[] = [], mirror: "off" | "x" | "xy" = "off") {
    this.last = { mesh, holes, mirror };
    this.rebuild();
  }

  refresh() {
    if (this.last) this.rebuild();
  }

  /** Orbit the polar plot independently of the user's modelling camera. */
  showPressure(plot: PressurePlot | null) {
    // Flush any remaining orbit damping before saving or restoring a pose.
    this.controls.enableDamping = false;
    this.controls.update();
    this.controls.enableDamping = true;
    if (plot !== this.pressure) {
      if (plot) {
        this.controls.saveState();
        this.scene.add(plot);
      } else if (this.pressure) {
        this.scene.remove(this.pressure);
        this.controls.reset();
      }
      this.pressure = plot;
      if (this.bemGuides) this.bemGuides.visible = !plot;
    }
    if (plot) {
      this.controls.target.copy(plot.position);
      this.camera.position.copy(plot.cameraPosition());
      this.controls.update();
    }
    const size = plot?.scale.x ?? (this.framedSize || 1);
    this.camera.near = size / 50;
    this.camera.far = size * 50;
    this.resize();
  }

  requestRender() {
    this.needsRender = true;
  }

  /** Call `cb` with the surface point and normal under a click (null to stop). */
  onPick(cb: ((p: Pick) => void) | null) {
    this.pickCb = cb;
    this.renderer.domElement.style.cursor = cb ? "crosshair" : "";
  }

  /** Observation arcs, axis and mirror planes for the Sim mesh view (null: none). Applied on the next show(). */
  setBemScene(s: BemScene | null) {
    this.bemScene = s;
  }

  /** Translucent disks marking placed radiators. */
  setOverlays(o: Overlay[]) {
    this.overlays = o;
    this.refresh();
  }

  private pick(cx: number, cy: number) {
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    const target = this.group.children.find((c) => (c as any).userData?.pickable);
    if (!target) return;
    const hit = this.raycaster.intersectObject(target, false)[0];
    if (!hit || !hit.face) return;
    const n = hit.face.normal.clone().transformDirection(target.matrixWorld);
    // Faces are double-sided: make the normal face the camera.
    if (n.dot(this.raycaster.ray.direction) > 0) n.negate();
    this.pickCb?.({ point: [hit.point.x, hit.point.y, hit.point.z], normal: [n.x, n.y, n.z] });
  }

  private rebuild() {
    const { mesh, holes, mirror } = this.last!;
    for (const c of [...this.group.children]) {
      this.group.remove(c);
      c.traverse((o: any) => {
        o.geometry?.dispose?.();
        o.material?.map?.dispose?.();
        o.material?.dispose?.();
      });
    }
    const base = new THREE.BufferGeometry();
    base.setAttribute("position", new THREE.BufferAttribute(mesh.positions, 3));
    base.setIndex(new THREE.BufferAttribute(mesh.indices, 1));
    const geo = toCreasedNormals(base, (35 * Math.PI) / 180);
    base.dispose();
    // Per-face colours (non-indexed after creasing: 3 vertices per face).
    const nFaces = mesh.indices.length / 3;
    const colors = new Float32Array(nFaces * 9);
    const pos = geo.getAttribute("position") as THREE.BufferAttribute;
    const c = new THREE.Color();
    const a = new THREE.Vector3(), b = new THREE.Vector3(), d = new THREE.Vector3();
    const zFloor = this.zMin(mesh) + 1e-3;
    // Sim mesh keeps the per-surface colours: they are diagnostic there.
    const finish = finishById(this.mode === "print" ? this.opts.finish.id : "studio");
    const hex = this.mode === "print" ? finishColor(this.opts.finish) : null;
    const tint = hex === null ? null : new THREE.Color(hex);
    const mottle = finish.mottle ?? 0;
    for (let f = 0; f < nFaces; f++) {
      // The finish tints the part; enclosure cone/port tags keep their colours.
      if (tint && mesh.tags[f] < 6) c.copy(tint);
      else c.setHex(tagColor(mesh.tags[f]));
      if (this.opts.overhang && this.mode === "print") {
        a.fromBufferAttribute(pos, 3 * f);
        b.fromBufferAttribute(pos, 3 * f + 1).sub(a);
        d.fromBufferAttribute(pos, 3 * f + 2).sub(a);
        const n = b.cross(d).normalize();
        if (n.z < -Math.SQRT1_2) {
          const zmin = Math.min(pos.getZ(3 * f), pos.getZ(3 * f + 1), pos.getZ(3 * f + 2));
          if (zmin > zFloor) c.setHex(0xe34948);
        }
      }
      for (let k = 0; k < 3; k++) {
        if (mottle > 0 && c.equals(tint!)) {
          // Cast-concrete look: broad blotches plus fine speckle.
          a.fromBufferAttribute(pos, 3 * f + k);
          const n = 0.7 * valueNoise(a.x / 18, a.y / 18, a.z / 18) + 0.3 * valueNoise(a.x / 2.5, a.y / 2.5, a.z / 2.5);
          const m = 1 + mottle * (2 * n - 1);
          colors.set([c.r * m, c.g * m, c.b * m], 9 * f + 3 * k);
        } else colors.set([c.r, c.g, c.b], 9 * f + 3 * k);
      }
    }
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    const mat = new THREE.MeshPhysicalMaterial({
      vertexColors: true,
      metalness: 0.0,
      ...finish.material(tint ?? new THREE.Color(0xffffff)),
      side: THREE.DoubleSide,
      clippingPlanes: this.opts.clip ? [this.clipPlane] : [],
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
    const main = new THREE.Mesh(geo, mat);
    main.userData.pickable = true;
    this.group.add(main);
    for (const o of this.overlays) {
      const disk = new THREE.Mesh(
        new THREE.CircleGeometry(o.diameter / 2, 48),
        new THREE.MeshBasicMaterial({ color: o.color, transparent: true, opacity: 0.55, side: THREE.DoubleSide, depthWrite: false }),
      );
      const n = new THREE.Vector3(...o.normal).normalize();
      disk.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
      disk.position.set(...o.centre).addScaledVector(n, 0.8);
      this.group.add(disk);
    }
    if (this.opts.wire || this.mode === "bem") {
      const wire = new THREE.LineSegments(
        new THREE.WireframeGeometry(geo),
        new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: this.mode === "bem" ? 0.35 : 0.18, clippingPlanes: this.opts.clip ? [this.clipPlane] : [] }),
      );
      this.group.add(wire);
    }
    if (mirror !== "off") {
      const ghostMat = new THREE.MeshStandardMaterial({ color: 0x6d7178, transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false });
      const flips: [number, number][] = mirror === "x" ? [[-1, 1]] : [[-1, 1], [1, -1], [-1, -1]];
      for (const [sx, sy] of flips) {
        const ghost = new THREE.Mesh(geo, ghostMat);
        ghost.scale.set(sx, sy, 1);
        this.group.add(ghost);
      }
    }
    if (this.mode === "print") {
      const holeMat = new THREE.MeshBasicMaterial({ color: 0x050505, clippingPlanes: this.opts.clip ? [this.clipPlane] : [] });
      for (const h of holes) {
        const blind = h.kind === "driver" || h.kind === "driver_nut" || h.kind === "tweeter";
        const len = blind ? h.z1 - h.z0 : 1.2;
        const z = blind ? 0.5 * (h.z0 + h.z1) : h.z1 - 1 + 0.4;
        const r = (h.thread?.[0] ?? h.diameter) / 2;
        const cyl = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, 24), holeMat);
        cyl.rotation.x = Math.PI / 2;
        cyl.position.set(h.center[0], h.center[1], z);
        this.group.add(cyl);
      }
    }
    // Frame on first show or when the size changes a lot.
    geo.computeBoundingSphere();
    const sphere = geo.boundingSphere!.clone();
    if (mirror !== "off") new THREE.Box3().setFromObject(this.group).getBoundingSphere(sphere);
    if (this.opts.banana) {
      const banana = bananaFor(geo, mirror);
      this.group.add(banana);
      sphere.union(new THREE.Box3().setFromObject(banana).getBoundingSphere(new THREE.Sphere()));
    }
    const mics = this.mode === "bem" && !!this.bemScene && this.opts.mics;
    this.bemGuides = null;
    if (this.mode === "bem" && this.bemScene) {
      geo.computeBoundingBox();
      const box = geo.boundingBox!.clone();
      if (mirror !== "off") box.min.x = -Math.max(Math.abs(box.min.x), Math.abs(box.max.x));
      if (mirror === "xy") box.min.y = -Math.max(Math.abs(box.min.y), Math.abs(box.max.y));
      this.bemGuides = bemSceneGroup(this.bemScene, box, mirror, mics);
      this.bemGuides.visible = !this.pressure;
      this.group.add(this.bemGuides);
      if (mics) sphere.union(new THREE.Sphere(new THREE.Vector3(0, 0, this.bemScene.depth), 1.08 * this.bemScene.distance));
    }
    const r = sphere.radius;
    const center = sphere.center;
    // Toggling the banana or the mics also re-frames, so they land in view.
    if (!this.pressure && (this.framedSize === 0 || Math.abs(r - this.framedSize) / this.framedSize > 0.6 || this.opts.banana !== this.framedBanana || mics !== this.framedMics)) {
      this.framedSize = r;
      this.framedBanana = this.opts.banana;
      this.framedMics = mics;
      this.controls.target.copy(center);
      const dir = new THREE.Vector3(0.45, 0.32, 1).normalize();
      this.camera.position.copy(center).addScaledVector(dir, r * 3.2);
      this.camera.near = r / 50;
      this.camera.far = r * 50;
      // Use the enclosing sphere when there are extra objects beyond the mesh.
      if (mirror === "off" && !mics && !this.opts.banana) this.framePart(mesh.positions);
      else this.frameSpan.set(1.05, 1.05);
      this.fitZoom();
      this.camera.updateProjectionMatrix();
    }
    this.needsRender = true;
  }

  private zMin(mesh: MeshData): number {
    let z = Infinity;
    for (let i = 2; i < mesh.positions.length; i += 3) z = Math.min(z, mesh.positions[i]);
    return z;
  }

  /** Re-frame the camera on the next mesh shown. */
  resetFrame() {
    this.framedSize = 0;
  }

  screenshot(): string {
    this.renderer.render(this.scene, this.camera);
    return this.renderer.domElement.toDataURL("image/png");
  }
}
