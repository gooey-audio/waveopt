// Interactive cabinet vibration view: the analysed cabinet in 3D, its walls
// coloured by RMS normal velocity at one frequency (or ⅓-octave band), with
// each side labelled by its velocity and share of the kinetic energy, drawn
// like a classic FEM result plot: blue→red contour bands over the element
// grid with a banded legend. Arrow
// keys step through the sweep; Expand opens it full screen; X-ray shows the
// braces, shelves and the far walls through the near ones.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { lineChart, type Series } from "./charts";
import { BANDS, colorAt, css, dbWindow } from "./colormap";
import { Field } from "./fem/field";
import { holeOutline, refinePanel } from "./fem/display_mesh";

/** Colour window below the top of the scale: nine 4 dB contour bands. */
const SPAN_DB = 36;
const CUTOUT = 0x55595e;

/** Contour lookup: u = position in the dB window. Nearest sampling gives crisp bands. */
function contourTexture(banded: boolean): THREE.DataTexture {
  const n = banded ? BANDS : 256;
  const data = new Uint8Array(n * 4);
  for (let i = 0; i < n; i++) {
    const c = banded ? colorAt((i + 0.5) / n, true) : colorAt(i / (n - 1));
    data.set([...c.map((v) => Math.round(v * 255)), 255], i * 4);
  }
  const tex = new THREE.DataTexture(data, n, 1);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.magFilter = tex.minFilter = banded ? THREE.NearestFilter : THREE.LinearFilter;
  tex.needsUpdate = true;
  return tex;
}

/** dB re 1 µm/s → mm/s. */
const dbToMmS = (db: number) => 1e-3 * 10 ** (db / 20);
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
  private contourSel = el("select");
  private legend = el("div", "vib3d-legend");
  private maxTag = el("div", "vib3d-max", "Max");
  private side = el("div", "vib3d-side");
  private bars = el("div", "vib3d-bars");
  private chartHost = el("div");
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(32, 1, 1, 100000);
  private controls: OrbitControls;
  private group = new THREE.Group();
  /** Contour surfaces (walls and shelves): per vertex 4 field nodes and weights. */
  private painted: { mesh: THREE.Mesh; nodes: Int32Array; weights: Float32Array }[] = [];
  /** Field node → display position, per panel. */
  private nodeAt: { offset: number; n: number; a: number; b: number; world: (x: number, y: number) => THREE.Vector3 }[] = [];
  private surfaces: THREE.MeshBasicMaterial[] = [];
  private grid: THREE.LineSegments | null = null;
  private textures = { banded: contourTexture(true), smooth: contourTexture(false) };
  private interior = new THREE.Group();
  private hot = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false }));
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
    this.labels.append(this.maxTag);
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
    this.contourSel.setAttribute("aria-label", "Contours");
    for (const [v, t] of [["banded", "Contour bands"], ["smooth", "Smooth contours"]]) {
      const o = el("option", "", t);
      o.value = v;
      this.contourSel.append(o);
    }
    const xr = el("label", "vib3d-check");
    this.xray.type = "checkbox";
    this.xray.setAttribute("aria-label", "X-ray");
    xr.append(this.xray, document.createTextNode("X-ray"));
    const tail = el("span", "vib3d-tail");
    tail.append(xr, this.expandBtn);
    bar.append(this.variantSel, this.modeSel, this.scaleSel, this.contourSel, tail);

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

    this.stage.append(this.legend);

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
    this.contourSel.onchange = () => {
      for (const m of this.surfaces) m.map = this.textures[this.contourSel.value as "banded" | "smooth"];
      this.update();
    };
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
    this.textures.banded.dispose();
    this.textures.smooth.dispose();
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
    this.labels.replaceChildren(this.maxTag);
    this.faces = [];
    this.painted = [];
    this.nodeAt = [];
    this.surfaces = [];
    // Panels are given on the inner box; the walls are drawn on the outer one.
    const mesh = v.mesh;
    const outer = new THREE.Box3().setFromArray(mesh.vertices_mm.flat());
    const raw = (p: any, x: number, y: number) =>
      new THREE.Vector3(...(p.origin_mm as [number, number, number]))
        .addScaledVector(new THREE.Vector3(...(p.u as [number, number, number])), x)
        .addScaledVector(new THREE.Vector3(...(p.v as [number, number, number])), y);
    const inner = new THREE.Box3();
    for (const p of v.panels) inner.expandByPoint(raw(p, 0, 0)).expandByPoint(raw(p, p.width_mm, p.height_mm));
    const scale = outer.getSize(new THREE.Vector3()).divide(inner.getSize(new THREE.Vector3()));
    const onWall = (p: any) => (x: number, y: number) => raw(p, x, y).sub(inner.min).multiply(scale).add(outer.min);
    const grid: number[] = [];
    for (const p of v.panels) {
      const world = onWall(p);
      this.addSurface(p, world, this.group).userData.wall = true;
      const n = p.divisions, a = p.width_mm, b = p.height_mm;
      for (let k = 0; k <= n; k++) {
        grid.push(...world((k * a) / n, 0).toArray(), ...world((k * a) / n, b).toArray());
        grid.push(...world(0, (k * b) / n).toArray(), ...world(a, (k * b) / n).toArray());
      }
      // Driver / port openings: their exact outline, just proud of the wall.
      const lift = new THREE.Vector3(...(p.normal as [number, number, number]));
      for (const h of p.holes ?? []) {
        const ring = holeOutline(h).map(([x, y]) => world(x, y));
        const centre = world(h.cx_mm, h.cy_mm);
        const fan: number[] = [];
        ring.forEach((q, i) => fan.push(...centre.clone().addScaledVector(lift, 0.3).toArray(), ...q.clone().addScaledVector(lift, 0.3).toArray(), ...ring[(i + 1) % ring.length].clone().addScaledVector(lift, 0.3).toArray()));
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.Float32BufferAttribute(fan, 3));
        const disc = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: CUTOUT, side: THREE.DoubleSide }));
        disc.userData.wall = true;
        const edge = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(ring.map((q) => q.addScaledVector(lift, 0.6))), new THREE.LineBasicMaterial({ color: 0x111111 }));
        this.group.add(disc, edge);
      }
    }
    const gridGeo = new THREE.BufferGeometry();
    gridGeo.setAttribute("position", new THREE.Float32BufferAttribute(grid, 3));
    this.grid = new THREE.LineSegments(gridGeo, new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.4 }));
    this.group.add(this.grid);

    // Cabinet outline and per-side labels.
    const size = outer.getSize(new THREE.Vector3());
    const centre = outer.getCenter(new THREE.Vector3());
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
    for (const sh of v.shelves ?? []) this.addSurface(sh, (x, y) => raw(sh, x, y), this.interior);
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
    for (const o of this.group.children) {
      if (!o.userData.wall) continue;
      const m = (o as THREE.Mesh).material as THREE.MeshBasicMaterial;
      m.transparent = on;
      m.opacity = on ? 0.3 : 1;
      m.depthWrite = !on;
      m.needsUpdate = true;
    }
    if (this.grid) (this.grid.material as THREE.LineBasicMaterial).opacity = on ? 0.12 : 0.4;
    this.interior.visible = on;
    this.requestRender();
  }

  /** A contour-mapped surface (its uv.x is the position in the dB window). */
  private surface(): THREE.MeshBasicMaterial {
    const m = new THREE.MeshBasicMaterial({
      map: this.textures[this.contourSel.value as "banded" | "smooth"],
      side: THREE.DoubleSide,
      // Keep the element grid lines in front of their faces.
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
    this.surfaces.push(m);
    return m;
  }

  /** A panel's refined contour surface (see fem/display_mesh.ts). */
  private addSurface(p: any, world: (x: number, y: number) => THREE.Vector3, parent: THREE.Object3D): THREE.Mesh {
    const d = refinePanel(p);
    const count = d.xy.length / 2;
    const pos = new Float32Array(count * 3);
    for (let k = 0; k < count; k++) pos.set(world(d.xy[2 * k], d.xy[2 * k + 1]).toArray(), 3 * k);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(count * 2), 2));
    g.setIndex(new THREE.BufferAttribute(d.index, 1));
    const mesh = new THREE.Mesh(g, this.surface());
    parent.add(mesh);
    this.painted.push({ mesh, nodes: d.nodes, weights: d.weights });
    this.nodeAt.push({ offset: p.node_offset, n: p.divisions, a: p.width_mm, b: p.height_mm, world });
    return mesh;
  }

  /** Banded legend, top value first: mm/s at each band edge (log spaced, 4 dB per band). */
  private drawLegend(top: number) {
    const banded = this.contourSel.value === "banded";
    const rows: HTMLElement[] = [el("b", "", "RMS velocity"), el("span", "vib3d-legend-unit", "mm/s, normal to the wall")];
    const swatches = el("div", "vib3d-legend-scale");
    for (let i = 0; i < BANDS; i++) {
      const hi = 1 - i / BANDS, lo = 1 - (i + 1) / BANDS;
      const row = el("div");
      const sw = el("i");
      sw.style.background = banded ? css(colorAt((hi + lo) / 2, true)) : `linear-gradient(${css(colorAt(hi))}, ${css(colorAt(lo))})`;
      row.append(sw, el("span", "", `${fmtV(dbToMmS(top - SPAN_DB * (1 - hi)))}${i === 0 ? " Max" : ""}`));
      swatches.append(row);
    }
    const last = el("div", "vib3d-legend-last");
    last.append(el("i"), el("span", "", `${fmtV(dbToMmS(top - SPAN_DB))}`));
    swatches.append(last);
    this.legend.replaceChildren(...rows, swatches);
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
    const legendWidth = this.legend.offsetWidth;
    this.drawLegend(top);
    if (this.legend.offsetWidth !== legendWidth) this.resize();
    // uv.x: position in the window, kept inside the texture so the ends stay blue / red.
    // Interpolate dB (the colour scale is logarithmic) from each vertex's nodes.
    for (const { mesh, nodes, weights } of this.painted) {
      const attr = mesh.geometry.getAttribute("uv") as THREE.BufferAttribute;
      for (let k = 0; k < attr.count; k++) {
        let db = 0;
        for (let c = 4 * k; c < 4 * k + 4; c++) db += weights[c] * frame[nodes[c]];
        attr.setXY(k, Math.min(0.9999, Math.max(0.0001, dbWindow(db, top, SPAN_DB))), 0.5);
      }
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
      f.label.replaceChildren(el("b", "", f.name), el("span", "", `avg ${fmtV(vel(p))} mm/s`), el("span", "", `${(100 * share(p)).toFixed(0)}% energy`));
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
    this.maxTag.hidden = true;
    const p = this.nodeAt.find((q) => node >= q.offset && node < q.offset + (q.n + 1) ** 2);
    if (!p) return;
    const k = node - p.offset;
    this.hot.position.copy(p.world(((k % (p.n + 1)) * p.a) / p.n, (Math.floor(k / (p.n + 1)) * p.b) / p.n));
    this.hot.visible = true;
    this.maxTag.hidden = false;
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
    // Centre the cabinet in the space right of the legend.
    const lw = this.legend.offsetWidth + 10;
    if (lw < w / 2) this.camera.setViewOffset(w, h, -lw / 2, 0, w, h);
    else this.camera.clearViewOffset();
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
    if (this.hot.visible) {
      p.copy(this.hot.position).project(this.camera);
      this.maxTag.style.transform = `translate(${((p.x + 1) / 2) * w + 8}px, ${((1 - p.y) / 2) * h - 8}px) translate(0, -100%)`;
    }
  }
}
