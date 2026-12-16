// A polar plot in the solver's observation plane. Only the outside ring is a
// physical radius. Inside it, radius encodes relative SPL, as in the Polar card.
import * as THREE from "three";
import { beamEdges, normalize, type FreqRow } from "./bem/convergence";
import { ARC_DISTANCE_M } from "./bem/pipeline";
import { textSprite } from "./viewer";

export type Plane = "h" | "v";

export function pressureSlice(row: FreqRow, angles: number[], plane: Plane) {
  const spl = plane === "h" ? row.spl_h : row.spl_v;
  const db = normalize(spl, angles);
  const [positive, negative] = beamEdges(db, angles);
  return { spl, db, edges: [-negative, positive] };
}

// Reserve headroom for off-axis peaks. Keep the scale fixed across the sweep.
export const LEVELS = [-24, -18, -12, -6, 0, 6];
const colors = ["#454caa", "#3987e5", "#29d4d0", "#eee45e", "#ff7640", "#ff407c"].map(c => new THREE.Color(c));
const level = (db: number) => THREE.MathUtils.clamp(THREE.MathUtils.inverseLerp(LEVELS[0], LEVELS.at(-1)!, db), 0, 1);
export function pressureColor(db: number) {
  const x = level(db) * (colors.length - 1);
  const i = Math.min(colors.length - 2, Math.floor(x));
  return "#" + new THREE.Color().lerpColors(colors[i], colors[i + 1], x - i).getHexString();
}

const rad = THREE.MathUtils.degToRad;
const radius = (db: number) => .14 + .74 * level(db);
const TAU = 2 * Math.PI;
const CAMERA_RADII = 4.15;

/** Local XZ coordinates, rotated about Z for the vertical plane. */
export function arcPoint(angle: number, r = 1) {
  return new THREE.Vector3(r * Math.sin(rad(angle)), 0, r * Math.cos(rad(angle)));
}

export class PressurePlot extends THREE.Group {
  private canvas = document.createElement("canvas");
  private texture = new THREE.CanvasTexture(this.canvas);
  private disc = new THREE.Mesh(new THREE.PlaneGeometry(2.1, 2.1), new THREE.MeshBasicMaterial({
    map: this.texture, transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false,
  }));
  private mic = new THREE.Group();
  private labels: THREE.Sprite[] = [];

  constructor(depth: number, private onAngle: (angle: number) => void) {
    super();
    this.position.z = depth;
    this.scale.setScalar(ARC_DISTANCE_M * 1000);
    this.canvas.width = this.canvas.height = 1536;
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.disc.rotation.x = -Math.PI / 2;
    this.add(this.disc, this.mic);
    for (let a = -150; a <= 180; a += 30) {
      const label = textSprite(`${a > 0 && a < 180 ? "+" : ""}${a}°`, a === 0 ? "#ffffff" : "#cbcbd2", 1);
      label.position.copy(arcPoint(a));
      label.material.toneMapped = false;
      label.material.sizeAttenuation = false;
      this.labels.push(label);
      this.add(label);
    }
    // A white probe, with its capsule centred on the sampled position.
    const white = new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false });
    const capsule = new THREE.Mesh(new THREE.SphereGeometry(.035, 20, 12), white);
    capsule.position.z = 1;
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(.017, .017, .07, 12), white);
    stem.rotation.x = Math.PI / 2;
    stem.position.z = 1.055;
    const ray = new THREE.Line(new THREE.BufferGeometry().setFromPoints([arcPoint(0, 0), arcPoint(0)]),
      new THREE.LineBasicMaterial({ color: 0xffffff, toneMapped: false, transparent: true, depthWrite: false }));
    ray.renderOrder = 1;
    this.mic.add(capsule, stem, ray);
  }

  cameraPosition(plane: Plane) {
    const dir = plane === "h" ? new THREE.Vector3(0, .72, .7) : new THREE.Vector3(.82, 0, .57);
    return this.position.clone().addScaledVector(dir.normalize(), CAMERA_RADII * this.scale.x);
  }

  /** Keep labels readable even when a 4 m orbit fits in a narrow column. */
  resize(camera: THREE.PerspectiveCamera, width: number, height: number) {
    const half = Math.min(width, height) / 2;
    const ring = Math.max(1, Math.min(.8 * half, half - 40));
    const pixels = ring * CAMERA_RADII;
    camera.zoom = pixels * 2 * Math.tan(rad(camera.fov) / 2) / height;
    const size = 15 / (this.scale.x * pixels);
    for (const label of this.labels) {
      label.scale.set(size * label.scale.x / label.scale.y, size, 1);
      label.position.setLength(1 + Math.max(.13, 24 / ring));
    }
  }

  setMic(angle: number) {
    this.mic.rotation.y = rad(angle);
  }

  pick(ray: THREE.Raycaster) {
    const uv = ray.intersectObject(this.disc, false)[0]?.uv;
    if (!uv) return;
    const r = Math.hypot(uv.x - .5, uv.y - .5) * 2.1;
    if (r < .14 || r > 1.05) return;
    this.onAngle(THREE.MathUtils.radToDeg(Math.atan2(uv.x - .5, .5 - uv.y)));
  }

  // Only repaint the texture when the frequency or observation plane changes.
  draw(plane: Plane, angles: number[], { db, edges }: ReturnType<typeof pressureSlice>) {
    this.rotation.z = plane === "h" ? 0 : Math.PI / 2;
    const ctx = this.canvas.getContext("2d")!;
    const half = this.canvas.width / 2;
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.save();
    ctx.translate(half, half);
    ctx.scale(half / 1.05, half / 1.05);
    const circle = (r: number) => { ctx.beginPath(); ctx.arc(0, 0, r, 0, TAU); };
    const spoke = (angle: number, inner: number, outer: number) => {
      const { x, z } = arcPoint(angle);
      ctx.beginPath();
      ctx.moveTo(x * inner, z * inner);
      ctx.lineTo(x * outer, z * outer);
      ctx.stroke();
    };
    ctx.strokeStyle = "#fff3";
    ctx.lineWidth = .004;
    for (const l of LEVELS) { circle(radius(l)); ctx.stroke(); }
    for (let a = -150; a <= 180; a += 30) spoke(a, .14, .9);

    // Canvas +Y maps to solver +Z. Interpolate dB between neighbours on
    // this arc only, including narrow nulls that cross several colour stops.
    const gradient = ctx.createConicGradient(-Math.PI / 2, 0, 0);
    ctx.beginPath();
    for (let i = angles.length - 1; i > 0; i--) {
      const steps = Math.ceil(angles[i] - angles[i - 1]);
      for (let j = 0; j < steps; j++) {
        const a = THREE.MathUtils.lerp(angles[i], angles[i - 1], j / steps);
        const value = THREE.MathUtils.lerp(db[i], db[i - 1], j / steps);
        gradient.addColorStop((180 - a) / 360, pressureColor(value));
        const p = arcPoint(a, radius(value));
        ctx.lineTo(p.x, p.z);
      }
    }
    gradient.addColorStop(1, pressureColor(db[0]));
    ctx.closePath();
    ctx.lineWidth = .014;
    ctx.strokeStyle = gradient;
    ctx.stroke();
    ctx.moveTo(.14, 0);
    ctx.arc(0, 0, .14, 0, TAU);
    ctx.globalAlpha = .36;
    ctx.fillStyle = gradient;
    ctx.fill("evenodd");
    ctx.globalAlpha = 1;
    circle(.955);
    ctx.lineWidth = .09;
    ctx.stroke();
    ctx.strokeStyle = "#fffa";
    ctx.lineWidth = .006;
    for (const a of angles) spoke(a, a % 30 === 0 ? .95 : .99, 1.02);

    ctx.strokeStyle = ctx.fillStyle = "#fff";
    ctx.setLineDash([.034, .024]);
    ctx.lineWidth = .009;
    for (const a of edges.filter(Number.isFinite)) {
      spoke(a, .14, 1);
      const p = arcPoint(a, .955);
      ctx.beginPath();
      ctx.arc(p.x, p.z, .021, 0, TAU);
      ctx.fill();
    }
    ctx.restore();
    this.texture.needsUpdate = true;
  }

  dispose() {
    this.texture.dispose();
    for (const label of this.labels) label.material.map?.dispose();
    this.traverse(o => {
      if (o instanceof THREE.Mesh || o instanceof THREE.Line) o.geometry.dispose();
      if (o instanceof THREE.Mesh || o instanceof THREE.Line || o instanceof THREE.Sprite) o.material.dispose();
    });
  }
}
