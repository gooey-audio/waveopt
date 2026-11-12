// One three.js stage for the design page: the contact-sheet tile renderer
// and the editor viewport share it, in the browser and in headless Chrome.
// Same look as the studio viewer: RoomEnvironment reflections, a key
// light and a hemisphere fill, ACES tone mapping, plus a soft floor shadow.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { build, dispose, type BuildOpts } from "./build";
import type { StyleGenome } from "./genome";

export type Scale = "fit" | "true";

const VIEW_DIR = new THREE.Vector3(0.62, 0.3, 1).normalize();
const FOV = 26;

export class Stage {
  renderer: THREE.WebGLRenderer;
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(FOV, 1, 10, 40000);
  private key: THREE.DirectionalLight;
  private floor: THREE.Mesh;
  private content: THREE.Object3D | null = null;
  controls: OrbitControls | null = null;

  constructor(canvas?: HTMLCanvasElement, background = 0x2d2d2a) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.scene.background = new THREE.Color(background);
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.85;
    this.key = new THREE.DirectionalLight(0xffffff, 1.6);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(1024, 1024);
    this.key.shadow.bias = -0.0004;
    this.key.shadow.normalBias = 1.5;
    this.key.shadow.radius = 4;
    this.scene.add(this.key, this.key.target, new THREE.HemisphereLight(0xffffff, 0x2a2622, 0.35));
    this.floor = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.38 }));
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.receiveShadow = true;
    this.scene.add(this.floor);
  }

  setSize(w: number, h: number, dpr = 1) {
    this.renderer.setPixelRatio(dpr);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  /** Replace the shown object; the previous one's geometry is freed. */
  show(obj: THREE.Object3D, box: THREE.Box3) {
    if (this.content) {
      this.scene.remove(this.content);
      dispose(this.content);
    }
    this.content = obj;
    this.scene.add(obj);
    const size = box.getSize(new THREE.Vector3());
    const c = box.getCenter(new THREE.Vector3());
    const r = Math.max(size.x, size.y, size.z);
    this.floor.scale.set(r * 8, r * 8, 1);
    this.floor.position.set(c.x, 0, c.z);
    // Key light from the upper left front, shadow camera around the object.
    this.key.position.copy(c).add(new THREE.Vector3(-0.55, 1.1, 0.75).multiplyScalar(r * 2));
    this.key.target.position.copy(c);
    const sc = this.key.shadow.camera;
    sc.left = sc.bottom = -r * 1.2;
    sc.right = sc.top = r * 1.2;
    sc.near = r * 0.2;
    sc.far = r * 5;
    sc.updateProjectionMatrix();
  }

  /** Frame `box` from the three-quarter view. `trueRadius` frames every tile alike (true scale). */
  frame(box: THREE.Box3, trueRadius?: number) {
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const r = trueRadius ?? sphere.radius;
    const target = trueRadius ? new THREE.Vector3(0, trueRadius * 0.95, 0) : sphere.center;
    const fit = r / Math.sin(((FOV / 2) * Math.PI) / 180);
    const dist = fit * (this.camera.aspect < 1 ? 1 / this.camera.aspect : 1) * 0.92;
    this.camera.position.copy(target).addScaledVector(VIEW_DIR, dist);
    this.camera.near = dist / 50;
    this.camera.far = dist * 10;
    this.camera.lookAt(target);
    this.camera.updateProjectionMatrix();
    if (this.controls) {
      this.controls.target.copy(target);
      this.controls.update();
    }
  }

  render() {
    this.renderer.render(this.scene, this.camera);
  }

  /** Orbit controls for the editor viewport; calls `onChange` when the view moved. */
  enableControls(onChange: () => void) {
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.addEventListener("change", onChange);
  }
}

export interface TileOpts extends BuildOpts {
  size: number;
  scale: Scale;
  /** Bounding radius used for every tile at true scale. */
  trueRadius?: number;
}

/** Height of the bounding sphere a true-scale sheet needs for these designs (mm). */
export function trueRadiusFor(gs: StyleGenome[]): number {
  let r = 0;
  for (const g of gs) {
    const top = g.form.height + (g.support.kind === "none" ? 0 : g.support.height) + (g.waveguide.mount.startsWith("top") ? g.waveguide.mouth * 1.3 : 0);
    r = Math.max(r, top / 2 + 40, Math.max(g.form.width, g.form.depth) * 0.75);
  }
  return r * 1.05;
}

/** Renders designs one after another on a single WebGL context and copies each into its own canvas. */
export class TileRenderer {
  stage: Stage;
  constructor(private size: number) {
    this.stage = new Stage(document.createElement("canvas"));
    this.stage.setSize(size, size);
  }

  render(g: StyleGenome, o: TileOpts, into?: HTMLCanvasElement): HTMLCanvasElement {
    if (o.size !== this.size) {
      this.size = o.size;
      this.stage.setSize(o.size, o.size);
    }
    const b = build(g, o);
    this.stage.show(b.group, b.box);
    this.stage.frame(b.box, o.scale === "true" ? o.trueRadius : undefined);
    this.stage.render();
    const out = into ?? document.createElement("canvas");
    out.width = out.height = o.size;
    out.getContext("2d")!.drawImage(this.stage.renderer.domElement, 0, 0);
    return out;
  }
}
