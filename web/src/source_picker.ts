// The 3D view of the import dialog: shows the file as it will stand in the
// studio (mouth towards +Z), and picks surfaces and holes as the source.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { choose, fires, studioAxes, surfaceInfo, type Candidate, type Mark, type MeshSurvey, type SurfaceInfo, type Vec3 } from "./source_marks";
import { fmtArea, fmtLen } from "./units";

const BODY = new THREE.Color(0xb9bdc4);
const HOVER = new THREE.Color(0x3987e5);
const SOURCE = new THREE.Color(0xd95926); // as the source in the Sim mesh view

type Target = { kind: Mark["kind"]; id: number };
const same = (a: Target | null, b: Target | null) => a?.kind === b?.kind && a?.id === b?.id;

export class SourcePicker {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(35, 1, 1, 20000);
  private controls: OrbitControls;
  /** The file's axes, turned into the studio's. */
  private model = new THREE.Group();
  private arrows = new THREE.Group();
  private body: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial> | null = null;
  private caps: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>[] = [];
  private raycaster = new THREE.Raycaster();
  private survey: MeshSurvey | null = null;
  private info: SurfaceInfo[] = [];
  /** Triangles of each surface. */
  private members: number[][] = [];
  private marks: Mark[] = [];
  private hover: Target | null = null;
  private frameId = 0;
  private radius = 1;
  /** Centre of the file's bounding box, in its own axes. */
  middle: Vec3 = [0, 0, 0];
  axes = studioAxes("+z", false);
  private baffle = true;

  constructor(private host: HTMLElement, private label: HTMLElement, private picked: (t: Target) => void) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    const el = this.renderer.domElement;
    host.append(el);
    this.scene.background = new THREE.Color(0x121211);
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(0.4, 0.7, 1);
    this.camera.add(key);
    this.scene.add(this.camera, new THREE.HemisphereLight(0xffffff, 0x555555, 1.6), this.model, this.arrows);
    this.controls = new OrbitControls(this.camera, el);
    this.controls.addEventListener("change", () => this.render());
    let down: { x: number; y: number } | null = null;
    el.addEventListener("pointerdown", (e) => (down = { x: e.clientX, y: e.clientY }));
    el.addEventListener("pointerup", (e) => {
      const click = down && Math.hypot(e.clientX - down.x, e.clientY - down.y) <= 4;
      down = null;
      const t = click ? this.at(e.clientX, e.clientY) : null;
      if (t) this.picked(t);
    });
    let queued = 0;
    el.addEventListener("pointermove", (e) => {
      if (down || queued) return;
      queued = requestAnimationFrame(() => {
        queued = 0;
        this.setHover(this.at(e.clientX, e.clientY));
      });
    });
    el.addEventListener("pointerleave", () => this.setHover(null));
    new ResizeObserver(() => this.resize()).observe(host);
  }

  /** Draw once in the next frame. */
  private render() {
    this.frameId ||= requestAnimationFrame(() => {
      this.frameId = 0;
      this.renderer.render(this.scene, this.camera);
    });
  }

  private resize() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.render();
  }

  show(survey: MeshSurvey | null) {
    this.model.traverse((o) => {
      if (o instanceof THREE.Mesh || o instanceof THREE.LineLoop) {
        o.geometry.dispose();
        (o.material as THREE.Material).dispose();
      }
    });
    this.model.clear();
    this.body = null;
    this.caps = [];
    this.marks = [];
    this.hover = null;
    this.survey = survey;
    this.arrows.clear();
    if (!survey) return this.render();

    this.info = surfaceInfo(survey);
    this.members = this.info.map(() => []);
    survey.surfaces.forEach((r, i) => this.members[r].push(i));
    const pos = new Float32Array(9 * survey.triangles.length);
    survey.triangles.forEach((t, i) => t.forEach((k, j) => pos.set(survey.vertices[k], 9 * i + 3 * j)));
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(pos.length), 3));
    geo.computeVertexNormals();
    geo.computeBoundingBox();
    geo.computeBoundingSphere();
    this.middle = geo.boundingBox!.getCenter(new THREE.Vector3()).toArray();
    this.radius = geo.boundingSphere!.radius;
    this.body = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.75, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
    this.info.forEach((_, i) => this.paint(i));
    this.model.add(this.body);
    for (const h of survey.holes) {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.Float32BufferAttribute(h.rim.flat(), 3));
      const rim = new THREE.LineLoop(g.clone(), new THREE.LineBasicMaterial({ color: HOVER }));
      g.setIndex(h.cap.flat());
      const cap = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: HOVER, transparent: true, side: THREE.DoubleSide, depthWrite: false }));
      this.caps.push(cap);
      this.model.add(cap, rim);
    }
    this.styleCaps();
    this.look("front");
    this.resize();
  }

  /** How the part will stand, which decides where its sources fire. */
  place(mouth: string, rotate: boolean, baffle: boolean) {
    this.axes = studioAxes(mouth, rotate);
    this.baffle = baffle;
    const m = new THREE.Matrix4().makeBasis(...(this.axes.map((a) => new THREE.Vector3(...a)) as [THREE.Vector3, THREE.Vector3, THREE.Vector3])).transpose();
    this.model.quaternion.setFromRotationMatrix(m);
    this.model.position.set(...this.middle).applyMatrix4(m).negate();
    this.model.updateMatrixWorld(true);
    this.drawArrows();
    this.render();
  }

  look(from: "front" | "rear") {
    const z = from === "front" ? 1 : -1;
    this.controls.target.set(0, 0, 0);
    this.camera.position.set(0.45 * z, 0.35, z).normalize().multiplyScalar(3.6 * this.radius);
    this.camera.near = this.radius / 50;
    this.camera.far = this.radius * 50;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.render();
  }

  setMarks(marks: Mark[]) {
    const before = this.marks;
    this.marks = marks;
    for (const m of [...before, ...marks]) if (m.kind === "surface") this.paint(m.id);
    this.styleCaps();
    this.drawArrows();
    this.render();
  }

  /** Highlight a surface or hole, and say what it is. */
  setHover(t: Target | null) {
    if (same(t, this.hover)) return;
    const before = this.hover;
    this.hover = t;
    for (const x of [before, t]) if (x?.kind === "surface") this.paint(x.id);
    this.styleCaps();
    this.label.textContent = t ? this.describe(t) : "";
    this.renderer.domElement.style.cursor = t ? "pointer" : "";
    this.render();
  }

  describe(t: Target): string {
    if (t.kind === "surface") return `Surface · ${fmtArea(this.info[t.id].area / 100, 1)}`;
    const h = this.survey!.holes[t.id];
    return `${h.kind === "open" ? "Open hole" : "Hole"} · Ø${fmtLen(h.diameter_mm, 1)}`;
  }

  private marked(kind: Mark["kind"], id: number) {
    return this.marks.some((m) => m.kind === kind && m.id === id);
  }

  private paint(surface: number) {
    const c = this.marked("surface", surface) ? SOURCE : same(this.hover, { kind: "surface", id: surface }) ? HOVER : BODY;
    const colors = this.body!.geometry.getAttribute("color") as THREE.BufferAttribute;
    for (const f of this.members[surface]) for (let k = 0; k < 3; k++) colors.setXYZ(3 * f + k, c.r, c.g, c.b);
    colors.needsUpdate = true;
  }

  private styleCaps() {
    this.caps.forEach((cap, id) => {
      const on = this.marked("hole", id);
      cap.material.color.copy(on ? SOURCE : HOVER);
      cap.material.opacity = on ? 0.9 : same(this.hover, { kind: "hole", id }) ? 0.6 : 0.12;
    });
  }

  /** The way each marked patch pushes the air. */
  private drawArrows() {
    this.arrows.clear();
    if (!this.survey) return;
    const mouth = this.axes[2];
    for (const m of this.marks) {
      const h = m.kind === "hole" ? this.survey.holes[m.id] : null;
      const at = new THREE.Vector3(...(h ? h.centre : this.info[m.id].centre));
      const dir = new THREE.Vector3(...(h ? h.normal : this.info[m.id].normal));
      // A baffle mount keeps what is seen from the front, so holes fire that way.
      const back = h && (this.baffle ? dir.dot(new THREE.Vector3(...mouth)) < 0 : h.kind === "bore" && fires(m, h, mouth, this.middle) === "in");
      if (back) dir.negate();
      const len = 0.45 * this.radius;
      this.arrows.add(new THREE.ArrowHelper(dir.applyQuaternion(this.model.quaternion), this.model.localToWorld(at), len, 0xfab219, 0.25 * len, 0.13 * len));
    }
  }

  private at(x: number, y: number): Target | null {
    if (!this.body || !this.survey) return null;
    const r = this.renderer.domElement.getBoundingClientRect();
    this.raycaster.setFromCamera(new THREE.Vector2(((x - r.left) / r.width) * 2 - 1, 1 - ((y - r.top) / r.height) * 2), this.camera);
    const hit = this.raycaster.intersectObject(this.body, false)[0];
    const found: Candidate[] = [];
    if (hit?.faceIndex != null) {
      const id = this.survey.surfaces[hit.faceIndex];
      found.push({ kind: "surface", id, area: this.info[id].area, distance: hit.distance });
    }
    this.caps.forEach((cap, id) => {
      const c = this.raycaster.intersectObject(cap, false)[0];
      if (c && c.distance < (hit?.distance ?? Infinity) + 1e-3 * this.radius) found.push({ kind: "hole", id, area: this.survey!.holes[id].area_mm2, distance: c.distance });
    });
    return choose(found);
  }

  /** Where a target is on screen (client pixels), for the browser tests. */
  screenPoint(t: Target): [number, number] {
    const at = new THREE.Vector3(...(t.kind === "hole" ? this.survey!.holes[t.id].centre : this.info[t.id].centre));
    this.model.localToWorld(at).project(this.camera);
    const r = this.renderer.domElement.getBoundingClientRect();
    return [r.left + ((at.x + 1) / 2) * r.width, r.top + ((1 - at.y) / 2) * r.height];
  }
}
