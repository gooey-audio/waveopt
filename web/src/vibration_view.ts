// Interactive cabinet vibration view: the analysed cabinet in 3D, its walls
// coloured by RMS normal velocity at one frequency (or ⅓-octave band), with
// each side labelled by its velocity and share of the kinetic energy. Arrow
// keys step through the sweep; Expand opens it full screen; X-ray shows the
// braces, shelves and the far walls through the near ones.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { lineChart, type Series } from "./charts";
import { colorAt, cssGradient, dbWindow } from "./colormap";
import { Field } from "./fem/field";

const SPAN_DB = 40;
const CUTOUT = new THREE.Color(0x20201e);
const PANEL_COLORS: Record<string, string> = {
  front: "#3987e5", rear: "#d95926", left: "#199e70", right: "#c98500", bottom: "#9b6bd6", top: "#e0577c",
};

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

const fmtHz = (f: number) => (f >= 1000 ? `${(f / 1000).toFixed(f >= 10000 ? 0 : 2)} kHz` : `${f.toFixed(f < 100 ? 1 : 0)} Hz`);
const fmtV = (v: number) => (v >= 10 ? v.toFixed(0) : v >= 1 ? v.toFixed(1) : v >= 0.01 ? v.toFixed(2) : v.toExponential(1));

interface Face {
  name: string;
  centre: THREE.Vector3;
  normal: THREE.Vector3;
  label: HTMLDivElement;
}

export class VibrationView {
  readonly element = el("div", "vib3d");
  private stage = el("div", "vib3d-stage");
  private labels = el("div", "vib3d-labels");
  private freqLabel = el("strong", "vib3d-freq");
  private slider = el("input");
  private variantSel = el("select");
  private modeSel = el("select");
  private scaleSel = el("select");
  private xray = el("input");
  private expandBtn = el("button", "", "Expand");
  private legendLo = el("span");
  private legendHi = el("span");
  private side = el("div", "vib3d-side");
  private bars = el("div", "vib3d-bars");
  private chartHost = el("div");
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(32, 1, 1, 100000);
  private controls: OrbitControls;
  private group = new THREE.Group();
  private walls: THREE.Mesh | null = null;
  private wallCorners: Int32Array = new Int32Array();
  private wallSolid: Uint8Array = new Uint8Array();
  private shelves: { mesh: THREE.Mesh; nodes: Int32Array }[] = [];
  private interior = new THREE.Group();
  private hot = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffffff }));
  private faces: Face[] = [];
  private result: any = null;
  private fields: Record<string, Field> = {};
  private index = 0;
  private resizer: ResizeObserver;
  private frameQueued = false;
  private chartQueued = false;
  private docKeys: (e: KeyboardEvent) => void;

  constructor() {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    this.stage.append(this.renderer.domElement, this.labels);
    this.stage.tabIndex = 0;
    this.stage.setAttribute("aria-label", "Cabinet vibration view: arrow keys change frequency, drag to orbit");
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = false;
    this.controls.addEventListener("change", () => this.requestRender());
    this.scene.add(this.group);
    this.group.add(this.interior, this.hot);

    // Toolbar: variant, frequency/band, scale, X-ray, expand.
    const bar = el("div", "vib3d-toolbar");
    this.variantSel.setAttribute("aria-label", "Vibration view variant");
    this.modeSel.setAttribute("aria-label", "Frequency steps");
    for (const [v, t] of [["freq", "Each frequency"], ["band", "⅓-octave bands"]]) {
      const o = el("option", "", t);
      o.value = v;
      this.modeSel.append(o);
    }
    this.scaleSel.setAttribute("aria-label", "Colour scale");
    for (const [v, t] of [["frame", "Scale: this frequency"], ["fixed", "Scale: whole sweep"]]) {
      const o = el("option", "", t);
      o.value = v;
      this.scaleSel.append(o);
    }
    const xr = el("label", "vib3d-check");
    this.xray.type = "checkbox";
    this.xray.setAttribute("aria-label", "X-ray");
    xr.append(this.xray, document.createTextNode("X-ray"));
    bar.append(this.variantSel, this.modeSel, this.scaleSel, xr, this.expandBtn);

    const freqRow = el("div", "vib3d-freqrow");
    this.slider.type = "range";
    this.slider.min = "0";
    this.slider.step = "1";
    this.slider.setAttribute("aria-label", "Frequency");
    const prev = el("button", "", "◀");
    const next = el("button", "", "▶");
    prev.title = "Lower frequency (←)";
    next.title = "Higher frequency (→)";
    prev.onclick = () => this.step(-1);
    next.onclick = () => this.step(1);
    freqRow.append(prev, this.slider, next, this.freqLabel);

    const legend = el("div", "vib3d-legend");
    const ramp = el("div", "vib3d-ramp");
    ramp.style.background = cssGradient();
    legend.append(this.legendLo, ramp, this.legendHi, el("span", "muted", "dB re 1 µm/s"));
    this.stage.append(legend);

    const hint = el("p", "muted vib3d-hint", "← → (or ↑ ↓) step the frequency, Shift steps ×5, Home/End jump. Drag to orbit, scroll to zoom. Labels: RMS velocity and share of the panels' kinetic energy.");
    this.side.append(el("h4", "", "Energy by panel"), this.bars, this.chartHost);
    const body = el("div", "vib3d-body");
    body.append(this.stage, this.side);
    this.element.append(bar, freqRow, body, hint);

    this.slider.oninput = () => this.setIndex(+this.slider.value);
    this.variantSel.onchange = () => this.build();
    this.modeSel.onchange = () => {
      this.index = 0;
      this.update();
    };
    this.scaleSel.onchange = () => this.update();
    this.xray.onchange = () => this.applyXray();
    this.expandBtn.onclick = () => this.setExpanded(!this.element.classList.contains("expanded"));
    // Arrow keys work anywhere in the view (except in selects / the slider,
    // which handle them natively), and anywhere on the page when expanded.
    this.element.addEventListener("keydown", (e) => this.onKey(e));
    this.docKeys = (e: KeyboardEvent) => {
      if (!this.element.contains(e.target as Node)) this.onKey(e);
    };
    this.stage.addEventListener("pointerdown", () => this.stage.focus({ preventScroll: true }));
    this.resizer = new ResizeObserver(() => this.resize());
    this.resizer.observe(this.stage);
  }

  /** Show a new analysis (keeps the frequency when the sweep is the same). */
  setResult(result: any) {
    const sameSweep = this.result && JSON.stringify(this.result.variants.braced?.frequencies_hz) === JSON.stringify(result.variants.braced?.frequencies_hz);
    this.result = result;
    this.fields = {};
    for (const [name, v] of Object.entries<any>(result.variants)) if (v.field) this.fields[name] = new Field(v.field);
    const cur = this.variantSel.value;
    this.variantSel.replaceChildren();
    for (const name of Object.keys(result.variants)) {
      const o = el("option", "", name === "braced" ? "Current cabinet" : "Without braces");
      o.value = name;
      this.variantSel.append(o);
    }
    if (cur && result.variants[cur]) this.variantSel.value = cur;
    if (!sameSweep) this.index = this.loudestIndex();
    this.element.hidden = !Object.keys(this.fields).length;
    if (!this.element.hidden) this.build();
  }

  /** Current frequency index and value (for tests and linking). */
  get selection(): { index: number; hz: number; bands: boolean } {
    const bands = this.modeSel.value === "band";
    return { index: this.index, hz: this.hzAt(this.index), bands };
  }

  dispose() {
    document.removeEventListener("keydown", this.docKeys);
    this.resizer.disconnect();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }

  // -------------------------------------------------------------- geometry
  private variant(): any {
    return this.result.variants[this.variantSel.value];
  }

  private field(): Field {
    return this.fields[this.variantSel.value];
  }

  private build() {
    const v = this.variant();
    for (const o of [...this.group.children]) if (o !== this.interior && o !== this.hot) this.group.remove(o);
    this.interior.clear();
    this.labels.replaceChildren();
    this.faces = [];
    this.shelves = [];
    const mesh = v.mesh;
    const nTri = mesh.triangles.length;
    const pos = new Float32Array(nTri * 9);
    this.wallCorners = new Int32Array(nTri * 3);
    this.wallSolid = new Uint8Array(nTri);
    mesh.triangles.forEach((tri: number[], t: number) => {
      for (let c = 0; c < 3; c++) {
        const p = mesh.vertices_mm[tri[c]];
        pos.set(p, (t * 3 + c) * 3);
        this.wallCorners[t * 3 + c] = mesh.nodes[t][c];
      }
      this.wallSolid[t] = mesh.tags[t] === 3 ? 1 : 0;
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(nTri * 9), 3));
    this.walls = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide }));
    this.group.add(this.walls);

    // Cabinet outline and per-side labels.
    const box = new THREE.Box3().setFromBufferAttribute(geo.getAttribute("position") as THREE.BufferAttribute);
    const size = box.getSize(new THREE.Vector3());
    const centre = box.getCenter(new THREE.Vector3());
    const outline = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(size.x, size.y, size.z)), new THREE.LineBasicMaterial({ color: 0x111111 }));
    outline.position.copy(centre);
    this.group.add(outline);
    for (const p of v.panels) {
      const n = new THREE.Vector3(...(p.normal as [number, number, number]));
      const c = centre.clone().add(n.clone().multiply(size).multiplyScalar(0.5));
      const label = el("div", "vib3d-label");
      label.style.borderColor = PANEL_COLORS[p.name] ?? "#888";
      this.labels.append(label);
      this.faces.push({ name: p.name, centre: c, normal: n, label });
    }

    // Interior: tie braces and shelves (visible in X-ray).
    const panel = (name: string) => v.panels.find((p: any) => p.name === name);
    const at = (p: any, fu: number, fv: number) =>
      new THREE.Vector3(...(p.origin_mm as [number, number, number]))
        .addScaledVector(new THREE.Vector3(...(p.u as [number, number, number])), fu * p.width_mm)
        .addScaledVector(new THREE.Vector3(...(p.v as [number, number, number])), fv * p.height_mm);
    if (this.variantSel.value === "braced") {
      for (const b of this.result.settings.braces ?? []) {
        const [a, c] = b.axis === "x" ? ["left", "right"] : b.axis === "y" ? ["bottom", "top"] : ["front", "rear"];
        const p0 = at(panel(a), b.u, b.v), p1 = at(panel(c), b.u, b.v);
        const len = p0.distanceTo(p1);
        const bar = new THREE.Mesh(new THREE.BoxGeometry(b.width_mm, len, b.depth_mm), new THREE.MeshBasicMaterial({ color: 0xc89a64 }));
        bar.position.copy(p0).add(p1).multiplyScalar(0.5);
        bar.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), p1.clone().sub(p0).normalize());
        this.interior.add(bar);
      }
    }
    for (const s of v.shelves ?? []) {
      const n = s.divisions;
      const g = new THREE.BufferGeometry();
      const sp = new Float32Array(n * n * 18);
      const nodes = new Int32Array(n * n * 6);
      let k = 0;
      for (let j = 0; j < n; j++)
        for (let i = 0; i < n; i++) {
          if (s.tags[j * n + i] !== 3) continue;
          const q = [j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i];
          for (const c of [0, 1, 2, 0, 2, 3]) {
            const node = q[c];
            const p = at(s, (node % (n + 1)) / n, Math.floor(node / (n + 1)) / n);
            sp.set([p.x, p.y, p.z], k * 3);
            nodes[k++] = s.node_offset + node;
          }
        }
      g.setAttribute("position", new THREE.BufferAttribute(sp.slice(0, k * 3), 3));
      g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(k * 3), 3));
      const mesh3 = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide }));
      this.interior.add(mesh3);
      this.shelves.push({ mesh: mesh3, nodes: nodes.slice(0, k) });
    }
    const r = Math.max(size.x, size.y, size.z) * 0.018;
    this.hot.scale.setScalar(r);

    // Three-quarter view from front-right-top; orbit about the box centre.
    this.controls.target.copy(centre);
    const d = size.length() * 1.55;
    this.camera.position.copy(centre).add(new THREE.Vector3(0.75, 0.5, 1).normalize().multiplyScalar(d));
    this.camera.near = d / 50;
    this.camera.far = d * 20;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.applyXray();
    this.update();
  }

  private applyXray() {
    const on = this.xray.checked;
    if (this.walls) {
      const m = this.walls.material as THREE.MeshBasicMaterial;
      m.transparent = on;
      m.opacity = on ? 0.28 : 1;
      m.depthWrite = !on;
      m.needsUpdate = true;
    }
    this.interior.visible = on;
    this.requestRender();
  }

  // ------------------------------------------------------------- frequency
  private count(): number {
    const f = this.field();
    return this.modeSel.value === "band" ? f.nBands : f.nFreqs;
  }

  private hzAt(i: number): number {
    const v = this.variant();
    return this.modeSel.value === "band" ? v.field.bands.centres_hz[i] : v.frequencies_hz[i];
  }

  private loudestIndex(): number {
    const v = this.result.variants.braced ?? Object.values<any>(this.result.variants)[0];
    const rms: number[] = v.panel_velocity_rms_mm_s;
    return rms.indexOf(Math.max(...rms));
  }

  private step(delta: number) {
    this.setIndex(this.index + delta);
  }

  private setIndex(i: number) {
    const n = this.count();
    const next = Math.min(n - 1, Math.max(0, i));
    if (next === this.index && +this.slider.value === next) return;
    this.index = next;
    this.update();
  }

  private onKey(e: KeyboardEvent) {
    if (e.key === "Escape" && this.element.classList.contains("expanded")) {
      this.setExpanded(false);
      return;
    }
    const t = e.target as HTMLElement;
    if (t instanceof HTMLSelectElement || (t instanceof HTMLInputElement && t.type === "range") || e.altKey || e.metaKey || e.ctrlKey) return;
    const big = e.shiftKey ? 5 : 1;
    const moves: Record<string, number> = { ArrowLeft: -big, ArrowDown: -big, ArrowRight: big, ArrowUp: big };
    if (e.key in moves) this.step(moves[e.key]);
    else if (e.key === "Home") this.setIndex(0);
    else if (e.key === "End") this.setIndex(this.count() - 1);
    else return;
    e.preventDefault();
    e.stopPropagation();
  }

  private setExpanded(on: boolean) {
    this.element.classList.toggle("expanded", on);
    this.expandBtn.textContent = on ? "Close" : "Expand";
    document.body.classList.toggle("vib3d-open", on);
    if (on) {
      document.addEventListener("keydown", this.docKeys);
      this.stage.focus({ preventScroll: true });
    } else document.removeEventListener("keydown", this.docKeys);
    requestAnimationFrame(() => {
      this.resize();
      this.queueChart();
    });
  }

  // ---------------------------------------------------------------- update
  private update() {
    const v = this.variant();
    const field = this.field();
    const bands = this.modeSel.value === "band";
    const n = this.count();
    this.index = Math.min(this.index, n - 1);
    this.slider.max = String(n - 1);
    this.slider.value = String(this.index);
    const hz = this.hzAt(this.index);
    this.freqLabel.textContent = bands ? `${fmtHz(hz)} band` : fmtHz(hz);
    const frame = field.frame(this.index, bands);
    const floor = field.floor;
    const peak = Field.peak(frame, floor);
    // Both scales span the two variants, so braced vs unbraced colours compare:
    // this frequency (shows the pattern everywhere) or the whole sweep (levels).
    const top =
      this.scaleSel.value === "frame"
        ? Math.max(...Object.values(this.fields).map((f) => Field.peak(f.frame(Math.min(this.index, (bands ? f.nBands : f.nFreqs) - 1), bands), f.floor).db))
        : Math.max(...Object.values(this.fields).map((f) => f.maxDb));
    this.legendHi.textContent = `${top.toFixed(0)}`;
    this.legendLo.textContent = `${(top - SPAN_DB).toFixed(0)}`;
    const color = new THREE.Color();
    if (this.walls) {
      const attr = this.walls.geometry.getAttribute("color") as THREE.BufferAttribute;
      for (let t = 0; t < this.wallSolid.length; t++)
        for (let c = 0; c < 3; c++) {
          const k = t * 3 + c;
          if (this.wallSolid[t]) color.setRGB(...colorAt(dbWindow(frame[this.wallCorners[k]], top, SPAN_DB)));
          else color.copy(CUTOUT);
          attr.setXYZ(k, color.r, color.g, color.b);
        }
      attr.needsUpdate = true;
    }
    for (const s of this.shelves) {
      const attr = s.mesh.geometry.getAttribute("color") as THREE.BufferAttribute;
      s.nodes.forEach((node, k) => {
        color.setRGB(...colorAt(dbWindow(frame[node], top, SPAN_DB)));
        attr.setXYZ(k, color.r, color.g, color.b);
      });
      attr.needsUpdate = true;
    }
    this.placeHotSpot(peak.node);

    // Per-panel numbers at this frequency (band: energy-weighted fractions).
    const all = [...v.panels, ...(v.shelves ?? [])];
    const fi = bands ? this.bandFreqs(v, this.index) : [this.index];
    const vel = (p: any) => Math.sqrt(fi.reduce((s, i) => s + p.velocity_rms_mm_s[i] ** 2, 0) / fi.length);
    const share = (p: any) => (bands ? p.band_energy_fraction[this.index] : p.energy_fraction[this.index]);
    for (const f of this.faces) {
      const p = v.panels.find((q: any) => q.name === f.name);
      f.label.replaceChildren(el("b", "", f.name), el("span", "", `${fmtV(vel(p))} mm/s`), el("span", "", `${(100 * share(p)).toFixed(0)}% energy`));
    }
    this.bars.replaceChildren();
    const maxShare = Math.max(...all.map(share), 1e-9);
    for (const p of all) {
      const row = el("div", "vib3d-bar");
      const fill = el("i");
      fill.style.width = `${(100 * share(p)) / maxShare}%`;
      fill.style.background = PANEL_COLORS[p.name] ?? "#898781";
      const track = el("span");
      track.append(fill);
      row.append(el("b", "", p.name), track, el("em", "", `${(100 * share(p)).toFixed(0)}% · ${fmtV(vel(p))} mm/s`));
      this.bars.append(row);
    }
    this.queueChart();
    this.requestRender();
  }

  private bandFreqs(v: any, b: number): number[] {
    const [lo, hi] = v.field.bands.edges_hz[b];
    const out: number[] = [];
    v.frequencies_hz.forEach((f: number, i: number) => {
      if (f >= lo && f < hi) out.push(i);
    });
    return out.length ? out : [0];
  }

  private placeHotSpot(node: number) {
    this.hot.visible = false;
    if (node < 0 || !this.walls) return;
    // The loudest node on the walls: the first triangle corner that uses it.
    const k = this.wallCorners.indexOf(node);
    if (k < 0) return;
    const pos = this.walls.geometry.getAttribute("position") as THREE.BufferAttribute;
    this.hot.position.set(pos.getX(k), pos.getY(k), pos.getZ(k));
    this.hot.visible = true;
  }

  private queueChart() {
    if (this.chartQueued) return;
    this.chartQueued = true;
    requestAnimationFrame(() => {
      this.chartQueued = false;
      this.drawChart();
    });
  }

  private drawChart() {
    if (!this.result) return;
    const v = this.variant();
    const series: Series[] = [...v.panels, ...(v.shelves ?? [])].map((p: any) => ({
      name: p.name,
      color: PANEL_COLORS[p.name] ?? "#898781",
      points: v.frequencies_hz.map((f: number, i: number) => [f, p.velocity_rms_mm_s[i]] as [number, number]),
    }));
    const hz = this.hzAt(this.index);
    const half = this.modeSel.value === "band" ? 2 ** (1 / 6) : 1.015;
    lineChart(this.chartHost, series, { yLabel: "panel RMS velocity, mm/s", yUnit: " mm/s", yDigits: 3, height: 150, bands: [{ from: hz / half, to: hz * half, label: "" }] });
  }

  // ---------------------------------------------------------------- render
  private resize() {
    const w = this.stage.clientWidth, h = this.stage.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.requestRender();
  }

  private requestRender() {
    if (this.frameQueued) return;
    this.frameQueued = true;
    requestAnimationFrame(() => {
      this.frameQueued = false;
      this.render();
    });
  }

  private render() {
    this.renderer.render(this.scene, this.camera);
    const w = this.stage.clientWidth, h = this.stage.clientHeight;
    const eye = this.camera.position;
    const p = new THREE.Vector3();
    for (const f of this.faces) {
      const facing = f.normal.dot(eye.clone().sub(f.centre)) > 0;
      p.copy(f.centre).project(this.camera);
      const visible = (facing || this.xray.checked) && p.z < 1;
      f.label.hidden = !visible;
      f.label.classList.toggle("behind", !facing);
      f.label.style.transform = `translate(${((p.x + 1) / 2) * w}px, ${((1 - p.y) / 2) * h}px) translate(-50%, -50%)`;
    }
  }
}
