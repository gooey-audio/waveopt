import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { cssGradient } from "./colormap";
import { P_REF } from "./bem/metrics";
import { prepareField } from "./bem/prepare";
import { fieldKey, nearestFrequency, sliceBoundary, type FieldRun, type PreparedField } from "./bem/visualization";

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function select(label: string, options: [string, string][]) {
  const node = el("select");
  node.setAttribute("aria-label", label);
  for (const [value, text] of options) { const o = el("option", "", text); o.value = value; node.append(o); }
  return node;
}
function range(label: string, max: number) {
  const node = el("input");
  Object.assign(node, { type: "range", min: "0", max: String(max), step: "1", value: "0" });
  node.setAttribute("aria-label", label);
  return node;
}
const hz = (f: number) => f < 1000 ? `${Math.round(f)} Hz` : `${(f / 1000).toFixed(2)} kHz`;

const vertexShader = `
attribute vec2 pressure;
uniform float phase;
varying float instantPressure;
varying float pressureMagnitude;
varying vec3 fieldPosition;
void main() {
  instantPressure = pressure.x * cos(phase) - pressure.y * sin(phase);
  pressureMagnitude = length(pressure);
  fieldPosition = position;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;
const fragmentShader = `
uniform float peak;
uniform float level;
uniform float cut;
uniform float cutAxis;
varying float instantPressure;
varying float pressureMagnitude;
varying vec3 fieldPosition;
vec3 contour(float t) {
  float x = min(8.0, floor(clamp(t, 0.0, 1.0) * 9.0));
  if (x < 1.0) return vec3(0.,0.,1.);
  if (x < 2.0) return vec3(0.,.7,1.);
  if (x < 3.0) return vec3(0.,1.,1.);
  if (x < 4.0) return vec3(0.,1.,.7);
  if (x < 5.0) return vec3(0.,1.,0.);
  if (x < 6.0) return vec3(.7,1.,0.);
  if (x < 7.0) return vec3(1.,1.,0.);
  if (x < 8.0) return vec3(1.,.7,0.);
  return vec3(1.,0.,0.);
}
void main() {
  if (cut > .5 && mix(fieldPosition.y, fieldPosition.x, cutAxis) > 0.000001) discard;
  vec3 color;
  if (level > .5) {
    float dbBelow = 20.0 * log(max(pressureMagnitude / peak, 1.e-20)) / log(10.0);
    color = contour((dbBelow + 36.0) / 36.0);
  } else {
    float signedPressure = clamp(instantPressure / peak, -1., 1.);
    vec3 white = vec3(.96, .96, .94);
    color = mix(white, signedPressure < 0. ? vec3(.12,.35,.9) : vec3(.9,.15,.12), abs(signedPressure));
  }
  gl_FragColor = vec4(color, 1.0);
}`;

export class AcousticFieldView {
  readonly element = el("div", "acoustic-view");
  private stage = el("div", "acoustic-stage");
  private legend = el("div", "acoustic-legend");
  private frequency = range("Acoustic field frequency", 0);
  private frequencyLabel = el("strong");
  private phase = range("Phase", 360);
  private phaseLabel = el("span", "", "0°");
  private play = el("button", "", "Play");
  private display = select("Field display", [["both", "Both"], ["surface", "Surface"], ["slice", "Slice"]]);
  private plane = select("Slice plane", [["xz", "Horizontal XZ"], ["yz", "Vertical YZ"]]);
  private pressure = select("Pressure display", [["oscillating", "Oscillating pressure"], ["level", "Pressure level"]]);
  private scale = select("Pressure scale", [["frequency", "Scale: this frequency"], ["sweep", "Scale: whole sweep"]]);
  private cutaway = el("input");
  private expand = el("button", "", "Expand");
  private renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(38, 1, 0.001, 100);
  private controls: OrbitControls;
  private painted: THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>[] = [];
  private boundaries: THREE.LineSegments[] = [];
  private resizeObserver: ResizeObserver;
  private intersectionObserver: IntersectionObserver;
  private index = 0;
  private radians = 0;
  private playing = false;
  private visible = false;
  private frame = 0;
  private previousTime = 0;
  private disposed = false;
  private uniforms = { phase: { value: 0 }, peak: { value: 1 }, level: { value: 0 }, cutAxis: { value: 0 } };
  private visibilityChanged = () => { this.previousTime = 0; this.requestRender(); };
  private documentKeys = (e: KeyboardEvent) => { if (!this.element.contains(e.target as Node)) this.onKey(e); };

  constructor(readonly data: PreparedField) {
    this.frequency.max = String(Math.max(0, data.frames.filter((f) => f.supported).length - 1));
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.scene.background = new THREE.Color(0x20242b);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = false;
    this.controls.addEventListener("change", () => this.requestRender());
    this.stage.tabIndex = 0;
    this.stage.setAttribute("aria-label", "Acoustic field: drag to orbit, scroll to zoom, arrow keys change frequency");
    this.stage.append(this.renderer.domElement, this.legend);
    this.stage.addEventListener("pointerdown", () => this.stage.focus({ preventScroll: true }));
    const toolbar = el("div", "acoustic-toolbar");
    this.cutaway.type = "checkbox";
    this.cutaway.checked = true;
    this.cutaway.setAttribute("aria-label", "Cutaway");
    const cutLabel = el("label", "chk");
    cutLabel.append(this.cutaway, document.createTextNode(" Cutaway"));
    toolbar.append(this.display, this.plane, this.pressure, this.scale, cutLabel, this.expand);
    const frequencyRow = el("div", "acoustic-frequency");
    const prev = el("button", "", "◀"), next = el("button", "", "▶");
    prev.setAttribute("aria-label", "Previous field frequency");
    next.setAttribute("aria-label", "Next field frequency");
    prev.onclick = () => this.step(-1);
    next.onclick = () => this.step(1);
    frequencyRow.append(prev, this.frequency, next, this.frequencyLabel);
    const phaseRow = el("div", "acoustic-phase");
    phaseRow.append(this.play, this.phase, this.phaseLabel, el("span", "muted", "Slowed visualization · one phase cycle every 2 s"));
    this.element.append(toolbar, frequencyRow, this.stage, phaseRow,
      el("p", "muted acoustic-hint", "Steady-state harmonic pressure; the mesh stays stationary. Outlined edges mark the solid boundary; the mouth is z = 0 and radiation travels toward +z. ← → / ↑ ↓ change frequency, Shift ×5, Home/End jump. Drag to orbit; scroll to zoom."));
    const limit = data.frames.filter((f) => !f.supported);
    if (limit.length) this.element.append(el("p", "acoustic-warning", `${limit.map((f) => hz(f.frequency)).join(", ")} disabled: the slice grid is limited to ${hz(data.maxDisplayHz)} at 8 samples/wavelength (256 samples/axis).`));
    this.frequency.oninput = () => this.setIndex(+this.frequency.value);
    this.phase.oninput = () => {
      this.setPlaying(false);
      this.radians = +this.phase.value * Math.PI / 180;
      this.updatePhase(); this.requestRender();
    };
    this.play.onclick = () => this.setPlaying(!this.playing);
    for (const node of [this.display, this.plane, this.pressure, this.scale, this.cutaway]) node.onchange = () => this.update();
    this.expand.onclick = () => this.setExpanded(!this.element.classList.contains("expanded"));
    this.element.addEventListener("keydown", (e) => this.onKey(e));
    document.addEventListener("visibilitychange", this.visibilityChanged);
    this.build();
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(this.stage);
    this.intersectionObserver = new IntersectionObserver(([entry]) => {
      this.visible = entry.isIntersecting;
      this.previousTime = 0;
      if (!this.visible && this.frame) { cancelAnimationFrame(this.frame); this.frame = 0; }
      this.requestRender();
    });
    this.intersectionObserver.observe(this.stage);
    this.index = Math.max(0, nearestFrequency(data.frames));
    this.update();
  }

  private build() {
    const positions = this.data.mesh.triangles.flatMap((tri) => tri.flatMap((i) => this.data.mesh.vertices[i]));
    const surface = new THREE.BufferGeometry();
    surface.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    surface.setAttribute("pressure", new THREE.BufferAttribute(new Float32Array(positions.length / 3 * 2), 2));
    const geometries = [surface, ...this.data.slices.map((slice) => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(slice.positions, 3));
      geo.setIndex(new THREE.BufferAttribute(slice.indices, 1));
      geo.setAttribute("pressure", new THREE.BufferAttribute(new Float32Array(slice.valid.length * 2), 2));
      return geo;
    })];
    geometries.forEach((geometry, i) => {
      const material = new THREE.ShaderMaterial({ vertexShader, fragmentShader, side: THREE.DoubleSide,
        uniforms: { ...this.uniforms, cut: { value: i === 0 && this.cutaway.checked ? 1 : 0 } },
        polygonOffset: i === 0, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
      const mesh = new THREE.Mesh(geometry, material);
      this.painted.push(mesh); this.scene.add(mesh);
    });
    for (const plane of ["xz", "yz"] as const) {
      const positions = sliceBoundary(this.data.mesh, plane).flatMap((segment) => segment.flatMap(([u, z]) => plane === "xz" ? [u, 0, z] : [0, u, z]));
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
      const lines = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: 0x414956, depthWrite: false, depthTest: false }));
      lines.renderOrder = 2;
      this.boundaries.push(lines); this.scene.add(lines);
    }
    const bounds = new THREE.Box3().setFromBufferAttribute(surface.getAttribute("position") as THREE.BufferAttribute);
    for (const slice of this.data.slices) bounds.union(new THREE.Box3().setFromBufferAttribute(new THREE.BufferAttribute(slice.positions, 3)));
    const center = bounds.getCenter(new THREE.Vector3()), size = bounds.getSize(new THREE.Vector3()).length();
    this.controls.target.copy(center);
    const distance = size * .55 / Math.sin(THREE.MathUtils.degToRad(this.camera.fov / 2));
    this.camera.position.copy(center).add(new THREE.Vector3(.35, .9, .65).normalize().multiplyScalar(distance));
    this.camera.near = size / 1000; this.camera.far = size * 20;
    this.camera.updateProjectionMatrix();
    this.controls.update();
  }

  private update() {
    const f = this.data.frames[this.index];
    this.frequency.value = String(this.index);
    this.frequencyLabel.textContent = `${hz(f.frequency)}${f.supported ? "" : " · display disabled"}`;
    this.frequency.setAttribute("aria-valuetext", `${hz(f.frequency)}${f.supported ? "" : ", disabled by slice sampling limit"}`);
    const surface = this.painted[0].geometry.getAttribute("pressure") as THREE.BufferAttribute;
    this.data.mesh.sourceTriangles.forEach((source, t) => {
      for (let v = 0; v < 3; v++) surface.setXY(3 * t + v, f.surface[2 * source], f.surface[2 * source + 1]);
    });
    surface.needsUpdate = true;
    for (let i = 0; i < 2; i++) {
      const attr = this.painted[i + 1].geometry.getAttribute("pressure") as THREE.BufferAttribute;
      (attr.array as Float32Array).set(f.slices[i]); attr.needsUpdate = true;
    }
    this.painted[0].visible = f.supported && this.display.value !== "slice";
    this.painted[1].visible = f.supported && this.display.value !== "surface" && this.plane.value === "xz";
    this.painted[2].visible = f.supported && this.display.value !== "surface" && this.plane.value === "yz";
    this.boundaries.forEach((lines, i) => { lines.visible = this.painted[i + 1].visible; });
    this.painted[0].material.uniforms.cut.value = this.cutaway.checked ? 1 : 0;
    this.uniforms.cutAxis.value = this.plane.value === "xz" ? 0 : 1;
    this.uniforms.peak.value = Math.max(1e-20, this.scale.value === "sweep" ? this.data.peak : f.peak);
    const level = this.pressure.value === "level";
    this.uniforms.level.value = level ? 1 : 0;
    if (level || !f.supported) this.setPlaying(false);
    this.play.disabled = this.phase.disabled = level || !f.supported;
    const peak = this.uniforms.peak.value;
    this.legend.replaceChildren();
    if (!f.supported) this.legend.textContent = "Frequency exceeds slice sampling limit";
    else {
      this.legend.append(el("strong", "", level ? "Pressure level · dB re 20 µPa" : "Instantaneous pressure · Pa"));
      const ramp = el("div", "acoustic-ramp");
      ramp.style.background = level ? cssGradient() : "linear-gradient(to right, #1f59e6, #f5f5f0, #e6261f)";
      const labels = el("div", "acoustic-scale");
      const db = 20 * Math.log10(peak / P_REF);
      labels.append(el("span", "", level ? (db - 36).toFixed(1) : `−${peak.toPrecision(3)}`), el("span", "", level ? db.toFixed(1) : `+${peak.toPrecision(3)}`));
      this.legend.append(ramp, labels, el("span", "", this.scale.value === "sweep" ? "Shared scale · whole sweep" : "Shared scale · this frequency"));
    }
    this.requestRender();
  }
  private setIndex(index: number) { this.index = Math.max(0, Math.min(+this.frequency.max, index)); this.update(); }
  private step(delta: number) { this.setIndex(this.index + delta); }
  private updatePhase() {
    this.uniforms.phase.value = this.radians;
    const degrees = this.radians * 180 / Math.PI;
    this.phase.value = String(degrees);
    this.phaseLabel.textContent = `${Math.round(degrees)}°`;
  }
  private setPlaying(on: boolean) {
    this.playing = on && this.pressure.value !== "level" && this.data.frames[this.index].supported;
    this.play.textContent = this.playing ? "Pause" : "Play";
    this.previousTime = 0;
    this.requestRender();
  }
  private requestRender() {
    if (this.disposed || this.frame || !this.visible || document.hidden) return;
    this.frame = requestAnimationFrame((time) => {
      this.frame = 0;
      if (this.disposed || !this.visible || document.hidden) return;
      if (this.playing) {
        if (this.previousTime) this.radians = (this.radians + (time - this.previousTime) * Math.PI / 1000) % (2 * Math.PI);
        this.previousTime = time; this.updatePhase();
      }
      this.renderer.render(this.scene, this.camera);
      if (this.playing) this.requestRender();
    });
  }
  private resize() {
    const width = this.stage.clientWidth, height = this.stage.clientHeight;
    if (!width || !height) return;
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height; this.camera.updateProjectionMatrix();
    this.requestRender();
  }
  private setExpanded(on: boolean) {
    this.element.classList.toggle("expanded", on);
    this.expand.textContent = on ? "Close" : "Expand";
    document.body.classList.toggle("acoustic-open", on);
    if (on) { document.addEventListener("keydown", this.documentKeys); this.stage.focus({ preventScroll: true }); }
    else document.removeEventListener("keydown", this.documentKeys);
    this.resize();
  }
  private onKey(e: KeyboardEvent) {
    if (e.key === "Escape") { this.setExpanded(false); return; }
    if (e.altKey || e.ctrlKey || e.metaKey || e.target instanceof HTMLSelectElement || (e.target instanceof HTMLInputElement && e.target.type !== "checkbox")) return;
    const amount = e.shiftKey ? 5 : 1;
    if (["ArrowLeft", "ArrowDown"].includes(e.key)) this.step(-amount);
    else if (["ArrowRight", "ArrowUp"].includes(e.key)) this.step(amount);
    else if (e.key === "Home") this.setIndex(0);
    else if (e.key === "End") this.setIndex(this.data.frames.length - 1);
    else return;
    e.preventDefault(); e.stopPropagation();
  }
  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.setExpanded(false);
    this.resizeObserver.disconnect(); this.intersectionObserver.disconnect();
    document.removeEventListener("visibilitychange", this.visibilityChanged);
    this.controls.dispose();
    for (const mesh of this.painted) { mesh.geometry.dispose(); mesh.material.dispose(); }
    for (const lines of this.boundaries) { lines.geometry.dispose(); (lines.material as THREE.Material).dispose(); }
    this.renderer.dispose(); this.renderer.forceContextLoss();
    this.element.remove();
  }
}

export class AcousticFieldCard {
  readonly element = el("div", "card acoustic-card");
  private prepare = el("button", "primary", "Prepare animation");
  private cancel = el("button", "", "Cancel preparation");
  private status = el("p", "muted", "Complete a browser simulation to prepare its acoustic field.");
  private progress = el("progress");
  private analyzed = el("p", "muted acoustic-analyzed");
  private warning = el("p", "acoustic-warning");
  private stale = el("p", "acoustic-warning");
  private run: FieldRun | null = null;
  private controller: AbortController | null = null;
  private view: AcousticFieldView | null = null;
  constructor(private getDesign: () => Record<string, any>) {
    const heading = el("h3", "", "Acoustic field");
    heading.append(el("span", "sub", "browser BEM · harmonic pressure"));
    const controls = el("div", "run-row");
    this.prepare.disabled = true; this.cancel.hidden = true; this.progress.hidden = true;
    this.progress.max = 1;
    this.progress.setAttribute("aria-label", "Animation preparation progress");
    this.status.setAttribute("role", "status");
    controls.append(this.prepare, this.cancel);
    this.element.append(heading, controls, this.progress, this.status, this.analyzed, this.stale, this.warning);
    this.prepare.onclick = () => void this.start();
    this.cancel.onclick = () => this.stop();
  }
  setRun(run: FieldRun | null) {
    const changed = this.run && (!run || fieldKey(this.run) !== fieldKey(run));
    if (changed) this.stop();
    this.run = run ? structuredClone(run) : null;
    this.prepare.disabled = !run || !!this.controller;
    if (!run) this.status.textContent = "Acoustic field preparation requires a completed parametric waveguide simulation using the browser solver.";
    else if (!this.controller) this.status.textContent = this.view?.data.key === fieldKey(run) ? "Animation prepared for this run." : `Prepare all ${run.frequencies.length} solved frequencies and both air slices. Preparation repeats the BEM solve and may take several minutes.`;
    this.designChanged();
  }
  designChanged() {
    const data = this.view?.data;
    this.stale.textContent = data && JSON.stringify(data.run.design) !== JSON.stringify(this.getDesign()) ? "Current geometry has changed. Showing the analyzed design below." : "";
    if (data && this.run && data.key !== fieldKey(this.run)) this.stale.textContent += " A newer simulation is available; prepare it to replace this field.";
  }
  private stop() {
    if (!this.controller) return;
    this.controller.abort(); this.controller = null;
    this.cancel.hidden = true; this.progress.hidden = true;
    this.prepare.disabled = !this.run;
    this.status.textContent = "Animation preparation cancelled. Existing analysis is available.";
  }
  private async start() {
    if (!this.run || this.controller) return;
    const run = structuredClone(this.run);
    if (this.view?.data.key === fieldKey(run)) { this.status.textContent = "Animation already prepared for this run."; return; }
    const ctl = new AbortController(); this.controller = ctl;
    this.prepare.disabled = true; this.cancel.hidden = false; this.progress.hidden = false; this.progress.value = 0;
    try {
      const data = await prepareField(run, ctl.signal, (done, total, message) => {
        if (this.controller !== ctl || ctl.signal.aborted) return;
        this.progress.value = done / total; this.status.textContent = message;
      });
      if (this.controller !== ctl || ctl.signal.aborted) return;
      // Construct successfully before replacing the previous prepared run.
      const view = new AcousticFieldView(data);
      this.view?.dispose(); this.view = view; this.element.append(view.element);
      view.element.prepend(this.analyzed, this.stale, this.warning);
      this.analyzed.textContent = `Analyzed: ${run.design.name || "Waveguide"} · ${run.tier} mesh × ${run.meshScale} · ${data.body.mesh.triangles.length.toLocaleString()} triangles · symmetry ${data.body.mesh.symmetry} · ${run.frequencies.length} frequencies`;
      this.warning.textContent = data.warning ?? "";
      this.status.textContent = `Animation ready · preparation ${(data.preparationMs / 1000).toFixed(1)} s · frequency and phase playback use prepared results.`;
      this.designChanged();
    } catch (e: any) {
      if (this.controller === ctl && !ctl.signal.aborted) this.status.textContent = `Preparation failed: ${e?.message ?? e}. You can retry.`;
    } finally {
      if (this.controller === ctl) {
        this.controller = null; this.prepare.disabled = !this.run; this.cancel.hidden = true; this.progress.hidden = true;
      }
    }
  }
  dispose() { this.stop(); this.view?.dispose(); }
}
