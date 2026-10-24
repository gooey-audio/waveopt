// three.js viewport: the printable part or the BEM body, with section,
// overhang and edge overlays and a surface finish for the part.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import { finishById, finishColor, loadFinish, valueNoise, type FinishState } from "./finish";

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
}

const TAG_COLORS: Record<number, number> = {
  1: 0xd9dde3, // horn wall
  2: 0xd95926, // source (throat piston)
  3: 0x8a8d91, // enclosure
  4: 0xc9ccd1, // faceplate front
  5: 0xa9adb2, // outer body
};

export type ViewMode = "print" | "bem";

export class Viewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private group = new THREE.Group();
  private clipPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
  private framedSize = 0;
  private needsRender = true;
  opts: { clip: boolean; overhang: boolean; wire: boolean; finish: FinishState } = { clip: false, overhang: false, wire: false, finish: loadFinish() };
  mode: ViewMode = "print";
  private last: { mesh: MeshData; holes: Hole[]; mirror: string } | null = null;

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
    new ResizeObserver(() => this.resize()).observe(el);
    this.resize();
    const loop = () => {
      requestAnimationFrame(loop);
      const moved = this.controls.update();
      if (moved || this.needsRender) {
        this.renderer.render(this.scene, this.camera);
        this.needsRender = false;
      }
    };
    loop();
  }

  private resize() {
    const w = this.el.clientWidth || 1;
    const h = this.el.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = w + "px";
    this.renderer.domElement.style.height = h + "px";
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.needsRender = true;
  }

  /** Show a mesh. `mirror` replicates a symmetry-reduced BEM body as ghosts. */
  show(mesh: MeshData, holes: Hole[] = [], mirror: "off" | "x" | "xy" = "off") {
    this.last = { mesh, holes, mirror };
    this.rebuild();
  }

  refresh() {
    if (this.last) this.rebuild();
  }

  private rebuild() {
    const { mesh, holes, mirror } = this.last!;
    for (const c of [...this.group.children]) {
      this.group.remove(c);
      c.traverse((o: any) => {
        o.geometry?.dispose?.();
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
      if (tint) c.copy(tint);
      else c.setHex(TAG_COLORS[mesh.tags[f]] ?? 0xcccccc);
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
    this.group.add(main);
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
        const blind = h.kind === "driver" || h.kind === "tweeter";
        const len = blind ? h.z1 - h.z0 : 1.2;
        const z = blind ? 0.5 * (h.z0 + h.z1) : h.z1 - 1 + 0.4;
        const cyl = new THREE.Mesh(new THREE.CylinderGeometry(h.diameter / 2, h.diameter / 2, len, 24), holeMat);
        cyl.rotation.x = Math.PI / 2;
        cyl.position.set(h.center[0], h.center[1], z);
        this.group.add(cyl);
      }
    }
    // Frame on first show or when the size changes a lot.
    geo.computeBoundingSphere();
    const r = geo.boundingSphere!.radius;
    const center = geo.boundingSphere!.center;
    if (this.framedSize === 0 || Math.abs(r - this.framedSize) / this.framedSize > 0.6) {
      this.framedSize = r;
      this.controls.target.copy(center);
      const dir = new THREE.Vector3(0.45, 0.32, 1).normalize();
      this.camera.position.copy(center).addScaledVector(dir, r * 3.2);
      this.camera.near = r / 50;
      this.camera.far = r * 50;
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
