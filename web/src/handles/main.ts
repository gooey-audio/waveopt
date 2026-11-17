// /handles: an experimental generator of organic handles in the shape of
// climbing holds. Sliders steer a distance-field model (src/handles/sdf.ts),
// a worker meshes it (draft while you drag, fine when you stop), and the
// bolt pattern is checked against the material under every bolt. Export is a
// watertight STL with the flat back on the bed.
//
// `?headless=1` exposes window.handles for scripts/tests (render a design,
// wait for the fine mesh).

import "./handles.css";
import { Stage } from "../design/stage";
import { toStl } from "./mesh";
import {
  ARCHETYPES,
  BOLTS,
  COLOURS,
  decodeParams,
  defaults,
  encodeParams,
  fieldLabel,
  fieldVisible,
  FIELDS,
  HOLES,
  mutate,
  normalize,
  PATTERNS,
  surprise,
  withArchetype,
  withLithology,
  WASHERS,
  type Field,
  type HandleParams,
} from "./params";
import { spacingFor } from "./sdf";
import { LITHO_HINT, LITHOLOGIES, type Lithology } from "./rock";
import { frame, handleObject, type View } from "./view";
import type { MeshError, MeshRequest, MeshResult, Quality } from "./worker";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const STORE = "waveopt.handles.last";

// ---------------------------------------------------------------- worker client

class Mesher {
  private w: Worker;
  private queue: { req: Omit<MeshRequest, "id">; resolve: (r: MeshResult | null) => void }[] = [];
  private inflight: ((r: MeshResult | null) => void) | null = null;
  private id = 0;
  constructor() {
    this.w = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
    this.w.onmessage = (e: MessageEvent<MeshResult | MeshError>) => {
      const done = this.inflight;
      this.inflight = null;
      if (!e.data.ok) console.error("handle mesher:", e.data.error);
      done?.(e.data.ok ? e.data : null);
      this.pump();
    };
  }
  run(params: HandleParams, quality: Quality): Promise<MeshResult | null> {
    return new Promise((resolve) => {
      this.queue.push({ req: { params, quality }, resolve });
      this.pump();
    });
  }
  /** Drop everything not yet started (they resolve to null). */
  clear() {
    for (const q of this.queue) q.resolve(null);
    this.queue = [];
  }
  get busy() {
    return !!this.inflight || this.queue.length > 0;
  }
  private pump() {
    if (this.inflight || !this.queue.length) return;
    const { req, resolve } = this.queue.shift()!;
    this.inflight = resolve;
    this.w.postMessage({ ...req, id: ++this.id });
  }
}

// ---------------------------------------------------------------- state

const params = new URLSearchParams(location.search);
const headless = params.has("headless");
let p: HandleParams = initial();
let undo: string[] = [];
let view: View = (params.get("view") as View) === "table" ? "table" : "wall";
let xray = false;
let showBolts = true;
let last: MeshResult | null = null;
let version = 0;
let shown = { version: -1, rank: -1 };
let fineTimer = 0;
let framed = false;
const RANK: Record<Quality, number> = { thumb: 0, draft: 1, fine: 2, export: 3 };
const locks = new Set<string>(["Size"]);

const preview = new Mesher();
const thumbs = new Mesher();

function initial(): HandleParams {
  const h = new URLSearchParams(location.hash.slice(1));
  try {
    if (h.get("h")) return decodeParams(h.get("h")!);
  } catch {
    /* fall through */
  }
  if (params.get("arch") && ARCHETYPES.includes(params.get("arch") as any)) return defaults(params.get("arch") as any, 1);
  try {
    const s = localStorage.getItem(STORE);
    if (s && !headless) return normalize(JSON.parse(s));
  } catch {
    /* ignore */
  }
  return defaults("jug", 1);
}

function toast(msg: string, ms = 2600) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout((toast as any).t);
  (toast as any).t = setTimeout(() => (t.hidden = true), ms);
}

// ---------------------------------------------------------------- stage

const host = $("viewport");
const stage = new Stage(undefined, 0x2a2a28);
host.appendChild(stage.renderer.domElement);
let dirty = true;
stage.enableControls(() => (dirty = true));
const resize = () => {
  stage.setSize(host.clientWidth || 1, host.clientHeight || 1, Math.min(2, devicePixelRatio));
  dirty = true;
};
new ResizeObserver(resize).observe(host);
resize();
(function loop() {
  requestAnimationFrame(loop);
  const moved = stage.controls?.update();
  if (moved || dirty) {
    stage.render();
    dirty = false;
  }
})();

function showMesh(r: MeshResult) {
  const { group, box } = handleObject(r, p, { view, xray, bolts: showBolts, panel: true });
  stage.show(group, box);
  if (!framed) {
    frame(stage, box, view);
    framed = true;
  }
  dirty = true;
}

/** Rebuild the scene from the last mesh (view toggles, colour) without re-meshing. */
function redraw() {
  if (last) showMesh(last);
}

// ---------------------------------------------------------------- meshing

function remesh(immediateFine = false) {
  const v = ++version;
  preview.clear();
  clearTimeout(fineTimer);
  $("busy").hidden = false;
  const want = (q: Quality) =>
    preview.run(structuredClone(p), q).then((r) => {
      if (!r || v < shown.version || (v === shown.version && RANK[q] <= shown.rank)) return;
      shown = { version: v, rank: RANK[q] };
      last = r;
      showMesh(r);
      renderReport(r);
      if (q === "fine" || v !== version) $("busy").hidden = !preview.busy;
    });
  if (immediateFine) void want("fine");
  else {
    void want("draft");
    fineTimer = window.setTimeout(() => v === version && void want("fine"), 380);
  }
}

/** A parameter changed: remember it, mesh it. `structural` redraws the panel (labels and visibility move). */
function changed(structural = false, fine = false) {
  if (structural) buildPanel();
  writeHash();
  remesh(fine);
}

function commit(next: HandleParams, structural = true) {
  undo.push(JSON.stringify(p));
  if (undo.length > 200) undo.shift();
  p = next;
  $<HTMLInputElement>("name").value = p.name;
  changed(structural);
}

function writeHash() {
  if (headless) return;
  history.replaceState(null, "", `${location.pathname}${location.search}#h=${encodeParams(p)}`);
  try {
    localStorage.setItem(STORE, JSON.stringify(p));
  } catch {
    /* ignore */
  }
}

// ---------------------------------------------------------------- report

function renderReport(r: MeshResult) {
  const [sx, sy, sz] = r.size;
  const cm3 = r.volume / 1000;
  $("dims").textContent = `${sx.toFixed(0)} × ${sy.toFixed(0)} × ${sz.toFixed(0)} mm · ${cm3.toFixed(0)} cm³ · ≈${(cm3 * 1.15).toFixed(0)} g PU resin, ${(cm3 * 1.24).toFixed(0)} g solid PLA · ${(r.indices.length / 3 / 1000).toFixed(0)}k tris @ ${r.cell.toFixed(2)} mm (${r.quality}, ${r.ms.toFixed(0)} ms)`;
  const el = $("report");
  el.innerHTML = "";
  const card = document.createElement("div");
  card.className = "report-card";
  const b = BOLTS[p.bolt];
  const rows = r.bolts
    .map((s, i) => {
      const what = s.kind === "antispin" ? (s.style === "pin" ? "locating pin" : "anti-spin screw") : `${b.label} ${s.style}`;
      const seat = s.style === "counterbore" || s.style === "countersink" || s.style === "antispin" ? `${s.seat.toFixed(1)}` : "–";
      return `<tr><td>${i + 1}</td><td>${what}</td><td>${s.x.toFixed(1)}, ${s.y.toFixed(1)}</td><td>${s.column.toFixed(1)}</td><td>${seat}</td></tr>`;
    })
    .join("");
  const ok = !r.warnings.length;
  card.innerHTML =
    `<div class="${ok ? "ok" : "warn"}">${ok ? "✓ Every bolt lands on solid material" : "⚠ Mounting needs attention"}</div>` +
    r.notes.map((n) => `<div class="muted">${n}</div>`).join("") +
    r.warnings.map((w) => `<div class="warn">${w}</div>`).join("") +
    (rows ? `<table><tr><th>#</th><th>hole</th><th>x, y mm</th><th>column</th><th>seat</th></tr>${rows}</table>` : "");
  el.appendChild(card);
}

// ---------------------------------------------------------------- panel

const GROUPS: Field["group"][] = ["Size", "Grip", "Rock", "Fractal", "Erosion", "Layers & waves", "Organic", "Surface", "Mounting"];
const ROCK_GROUPS = new Set<string>(["Rock", "Fractal", "Erosion", "Layers & waves"]);
/** Collapsed panel groups (kept across rebuilds). */
const closed = new Set<string>(["Organic"]);

function fmt(f: Field, v: number): string {
  if (f.auto && v === 0) return "auto";
  return f.step >= 1 ? String(Math.round(v)) : v.toFixed(f.step >= 0.1 ? 1 : 2);
}

function sliderRow(f: Field): HTMLElement {
  const [label, hint] = fieldLabel(f, p.archetype);
  const row = document.createElement("div");
  row.className = "row";
  row.title = hint + (f.unit ? ` (${f.unit})` : "");
  const l = document.createElement("label");
  l.textContent = label;
  const r = document.createElement("input");
  r.type = "range";
  r.min = String(f.min);
  r.max = String(f.max);
  r.step = String(f.step);
  r.value = String(p[f.key]);
  const val = document.createElement("input");
  val.className = "val";
  const autoNow = () => {
    if (f.auto && (p[f.key] as number) === 0) {
      const [sx, sy] = spacingFor(p);
      val.value = `${f.key === "spacingY" ? sy : f.key === "spacing" ? sx : "auto"}`;
      val.classList.add("auto");
      val.title = "automatic";
    } else {
      val.value = fmt(f, p[f.key] as number);
      val.classList.remove("auto");
      val.title = "";
    }
  };
  autoNow();
  let before = "";
  r.addEventListener("pointerdown", () => (before = JSON.stringify(p)));
  r.addEventListener("input", () => {
    if (!before) before = JSON.stringify(p);
    (p as any)[f.key] = Number(r.value);
    // Hand-tuned rock is no longer the preset it started from.
    if (ROCK_GROUPS.has(f.group) && p.rock !== "custom") {
      p.rock = "custom";
      const sel = document.getElementById("litho") as HTMLSelectElement | null;
      if (sel) sel.value = "custom";
    }
    autoNow();
    changed(false);
  });
  r.addEventListener("change", () => {
    if (before && before !== JSON.stringify(p)) undo.push(before);
    before = "";
    remesh(true);
  });
  val.addEventListener("change", () => {
    const n = val.value.trim() === "auto" ? 0 : Number(val.value);
    if (!Number.isFinite(n)) return autoNow();
    commit({ ...p, [f.key]: Math.min(f.max, Math.max(f.min, n)) } as HandleParams, false);
    r.value = String(p[f.key]);
    autoNow();
  });
  val.addEventListener("keydown", (e) => e.key === "Enter" && val.blur());
  row.append(l, r, val);
  return row;
}

function wideRow(label: string, hint: string, ctl: HTMLElement): HTMLElement {
  const row = document.createElement("div");
  row.className = "row wide";
  row.title = hint;
  const l = document.createElement("label");
  l.textContent = label;
  row.append(l, ctl);
  return row;
}

function segment<T extends string>(opts: readonly T[], cur: T, on: (v: T) => void, label = (v: T) => v): HTMLElement {
  const s = document.createElement("div");
  s.className = "seg";
  for (const o of opts) {
    const b = document.createElement("button");
    b.textContent = label(o);
    b.className = o === cur ? "on" : "";
    b.onclick = () => on(o);
    s.appendChild(b);
  }
  return s;
}

function select(opts: [string, string][], cur: string, on: (v: string) => void): HTMLSelectElement {
  const s = document.createElement("select");
  for (const [v, t] of opts) {
    const o = document.createElement("option");
    o.value = v;
    o.textContent = t;
    o.selected = v === cur;
    s.appendChild(o);
  }
  s.onchange = () => on(s.value);
  return s;
}

const HOLE_LABEL: Record<string, string> = {
  counterbore: "Counterbore · socket cap (on a washer) from the front",
  countersink: "Countersink · flat head from the front",
  insert: "Insert · hidden, bolted from behind",
  through: "Through · plain clearance hole",
};

function buildPanel() {
  const panel = $("panel");
  const scroll = panel.scrollTop;
  panel.innerHTML = "";
  for (const grp of GROUPS) {
    const g = document.createElement("details");
    g.className = "group";
    g.open = !closed.has(grp);
    g.ontoggle = () => (g.open ? closed.delete(grp) : closed.add(grp));
    const h = document.createElement("summary");
    h.textContent = grp;
    g.appendChild(h);
    if (grp === "Rock") {
      const sel = select(
        LITHOLOGIES.map((l) => [l, l === "custom" ? "custom mix" : l]),
        p.rock,
        (v) => commit(v === "custom" ? { ...p, rock: "custom" } : withLithology(p, v as Lithology)),
      );
      sel.id = "litho";
      sel.title = LITHO_HINT[p.rock];
      g.appendChild(wideRow("Rock type", "Sets joints, weathering, relief and erosion the way that rock behaves outdoors; every slider below stays yours to change", sel));
      const hint = document.createElement("div");
      hint.className = "hint";
      hint.textContent = LITHO_HINT[p.rock];
      g.appendChild(hint);
    }
    if (grp === "Mounting") {
      g.appendChild(wideRow("Pattern", "Bolt pattern: one bolt down the middle (the climbing standard), two inline (cabinet-handle style), a triangle or a rectangle", segment(PATTERNS, p.pattern, (v) => commit({ ...p, pattern: v, spacing: 0, spacingY: 0 }))));
      g.appendChild(wideRow("Bolt", "Bolt size (M10 and 3/8\" are climbing-hold standards)", select(Object.entries(BOLTS).map(([k, b]) => [k, b.label]), p.bolt, (v) => commit({ ...p, bolt: v }))));
      g.appendChild(wideRow("Hole", "How the bolt meets the hold", select(HOLES.map((k) => [k, HOLE_LABEL[k]]), p.hole, (v) => commit({ ...p, hole: v as HandleParams["hole"] }))));
      if (p.hole === "counterbore") {
        const b = BOLTS[p.bolt];
        const wl: Record<string, string> = { none: "none", standard: `DIN 125 · ${b.washers.standard[0]} mm`, large: `DIN 9021 · ${b.washers.large[0]} mm (load spreading)` };
        g.appendChild(wideRow("Washer", "Washer under the socket head; a large one spreads the load on cast or printed stone (the counterbore grows to fit it)", select(WASHERS.map((w) => [w, wl[w]]), p.washer, (v) => commit({ ...p, washer: v as HandleParams["washer"] }))));
      }
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = p.antiSpin;
      cb.onchange = () => commit({ ...p, antiSpin: cb.checked });
      const wrap = document.createElement("label");
      wrap.style.color = "var(--text-secondary)";
      wrap.append(cb, p.hole === "insert" ? " locating pin hole" : " small screw beside the bolt");
      g.appendChild(wideRow("Anti-spin", "Climbing holds add a small screw so a single bolt cannot let the hold spin; with inserts it becomes a locating pin hole", wrap));
    }
    for (const f of FIELDS) if (f.group === grp && fieldVisible(f, p)) g.appendChild(sliderRow(f));
    if (grp === "Surface") {
      const sw = document.createElement("div");
      sw.className = "swatches";
      for (const [k, c] of Object.entries(COLOURS)) {
        const b = document.createElement("button");
        b.style.background = c;
        b.title = k;
        b.className = k === p.colour ? "on" : "";
        b.onclick = () => {
          undo.push(JSON.stringify(p));
          p = { ...p, colour: k };
          buildPanel();
          writeHash();
          redraw();
        };
        sw.appendChild(b);
      }
      g.appendChild(wideRow("Colour", "Preview colour", sw));
    }
    panel.appendChild(g);
  }
  panel.scrollTop = scroll;
  // Archetype buttons in the top bar.
  const arch = $("arch");
  arch.innerHTML = "";
  for (const a of ARCHETYPES) {
    const b = document.createElement("button");
    b.textContent = a;
    b.className = a === p.archetype ? "on" : "";
    b.title = ARCH_HINT[a];
    b.onclick = () => a !== p.archetype && commit(withArchetype(p, a));
    arch.appendChild(b);
  }
}

const ARCH_HINT: Record<string, string> = {
  jug: "Jug: a deep scoop behind a rolled lip; the whole hand goes in",
  crimp: "Crimp: a small flat edge for the fingertips",
  sloper: "Sloper: a rounded friction dome with no edge",
  pinch: "Pinch: a fin gripped between thumb and fingers",
  pocket: "Pocket: one to three finger holes",
  rail: "Rail: a long edge, usually two bolts",
  loop: "Loop: a D handle on two posts (the carry handle)",
  horn: "Horn: a column with a knob on the end",
};

// ---------------------------------------------------------------- variations

let thumbStage: Stage | null = null;
let thumbToken = 0;

async function variations() {
  const token = ++thumbToken;
  thumbs.clear();
  const grid = $("vgrid");
  grid.innerHTML = "";
  const amount = Number($<HTMLInputElement>("amount").value);
  const base = structuredClone(p);
  const kids = Array.from({ length: 8 }, (_, i) => mutate(base, (base.seed * 977 + token * 131 + i * 7919) >>> 0, amount, locks));
  const figs = kids.map((k) => {
    const f = document.createElement("figure");
    f.title = `${k.name}: click to use`;
    f.innerHTML = `<figcaption></figcaption>`;
    f.querySelector("figcaption")!.textContent = k.name;
    f.onclick = () => {
      commit(k);
      toast(`${k.name}`);
    };
    grid.appendChild(f);
    return f;
  });
  $("vstatus").textContent = "rendering…";
  thumbStage ??= new Stage(document.createElement("canvas"), 0x262624);
  thumbStage.setSize(232, 232);
  for (let i = 0; i < kids.length; i++) {
    const r = await thumbs.run(kids[i], "thumb");
    if (token !== thumbToken) return;
    if (!r) continue;
    const { group, box } = handleObject(r, kids[i], { view: "table", xray: false, bolts: false, panel: false });
    thumbStage.show(group, box);
    frame(thumbStage, box, "table", 0.92);
    thumbStage.render();
    const c = document.createElement("canvas");
    c.width = c.height = 232;
    c.getContext("2d")!.drawImage(thumbStage.renderer.domElement, 0, 0);
    figs[i].prepend(c);
  }
  $("vstatus").textContent = "click one to carry on from it";
}

function buildLocks() {
  const el = $("locks");
  el.innerHTML = "";
  for (const g of ["Size", "Grip", "Rock", "Fractal", "Erosion", "Layers & waves", "Organic", "Surface"]) {
    const l = document.createElement("label");
    const c = document.createElement("input");
    c.type = "checkbox";
    c.checked = locks.has(g);
    c.onchange = () => (c.checked ? locks.add(g) : locks.delete(g));
    l.append(c, ` ${g}`);
    el.appendChild(l);
  }
}

// ---------------------------------------------------------------- export

async function exportStl() {
  const btn = $<HTMLButtonElement>("export-stl");
  btn.disabled = true;
  btn.textContent = "Meshing…";
  try {
    const exporter = new Mesher();
    const r = await exporter.run(structuredClone(p), "export");
    if (!r) throw new Error("meshing failed");
    const stl = toStl(r, `waveopt handle ${p.archetype} ${p.name}`);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([stl], { type: "model/stl" }));
    a.download = `${p.name.replace(/[^\w-]+/g, "-").toLowerCase()}-${p.archetype}.stl`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast(`STL: ${(r.indices.length / 3 / 1000).toFixed(0)}k triangles at ${r.cell.toFixed(2)} mm${r.warnings.length ? ` · ${r.warnings.length} mounting warning(s)` : ""}`, 4000);
  } catch (e) {
    toast(`Export failed: ${(e as Error).message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "STL";
  }
}

// ---------------------------------------------------------------- wiring

$("surprise").onclick = (e) => commit(surprise((Math.random() * 2 ** 31) >>> 0, (e as MouseEvent).shiftKey ? undefined : p));
$("surprise").title = "A random rock type and organic settings for this archetype (shift-click: any archetype)";
$("undo").onclick = doUndo;
$("vary").onclick = () => void variations();
$("export-stl").onclick = () => void exportStl();
$("copy-link").onclick = async () => {
  writeHash();
  try {
    await navigator.clipboard.writeText(location.href);
    toast("Link copied");
  } catch {
    toast("Copy the address bar to share this handle");
  }
};
$("reset-view").onclick = () => {
  framed = false;
  redraw();
};
$<HTMLInputElement>("xray").onchange = (e) => {
  xray = (e.target as HTMLInputElement).checked;
  redraw();
};
$<HTMLInputElement>("show-bolts").onchange = (e) => {
  showBolts = (e.target as HTMLInputElement).checked;
  redraw();
};
document.querySelectorAll<HTMLButtonElement>("#view button").forEach((b) => {
  b.classList.toggle("on", b.dataset.view === view);
  b.onclick = () => {
    view = b.dataset.view as View;
    document.querySelectorAll<HTMLButtonElement>("#view button").forEach((x) => x.classList.toggle("on", x === b));
    framed = false;
    redraw();
  };
});
const nameEl = $<HTMLInputElement>("name");
nameEl.value = p.name;
nameEl.onchange = () => {
  undo.push(JSON.stringify(p));
  p = { ...p, name: nameEl.value.trim() || p.name };
  writeHash();
};

function doUndo() {
  const prev = undo.pop();
  if (!prev) return toast("Nothing to undo");
  p = normalize(JSON.parse(prev));
  nameEl.value = p.name;
  changed(true);
}

window.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "z" && !(e.target instanceof HTMLInputElement && e.target.classList.contains("name"))) {
    e.preventDefault();
    doUndo();
  }
});

buildPanel();
buildLocks();
remesh();
writeHash();

// Headless hook for screenshots and smoke tests.
(window as any).handles = {
  get params() {
    return structuredClone(p);
  },
  async set(next: Partial<HandleParams>, opts: { view?: View; xray?: boolean } = {}) {
    p = normalize({ ...p, ...next });
    view = opts.view ?? "wall";
    xray = opts.xray ?? false;
    $<HTMLInputElement>("xray").checked = xray;
    document.querySelectorAll<HTMLButtonElement>("#view button").forEach((x) => x.classList.toggle("on", x.dataset.view === view));
    framed = false;
    nameEl.value = p.name;
    buildPanel();
    const v = version + 1;
    remesh(true);
    while (shown.version < v || shown.rank < RANK.fine) await new Promise((r) => setTimeout(r, 50));
    stage.render();
    return last && { warnings: last.warnings, notes: last.notes, bolts: last.bolts, ms: last.ms, tris: last.indices.length / 3 };
  },
  variations,
};
