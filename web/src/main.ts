import "./styles.css";

import init, { bem_mesh, check_json, normalize_json, presets_json, print_mesh, profile_json, validate_json } from "./pkg/horn_wasm.js";

import { api } from "./api";
import { CREASE_FIELDS, GROUPS, getPath, setPath, type Design, type Field } from "./params";
import { FINISHES, PLA_COLORS, finishColor, saveFinish } from "./finish";
import { ProfileEditor, type ProfileData } from "./profile";
import { ResultsPanel } from "./results";
import { Viewer, type ViewMode } from "./viewer";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

let presets: Design[] = [];
let design: Design;
const undoStack: string[] = [];
const redoStack: string[] = [];
let lastCommitted = "";
let viewMode: ViewMode = "print";
let fineTimer = 0;
let frameQueued = false;
let dragging = false;

function toast(msg: string, ms = 3500) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout((t as any)._timer);
  (t as any)._timer = setTimeout(() => (t.hidden = true), ms);
}

// ------------------------------------------------------------ design state
function commit() {
  const s = JSON.stringify(design);
  if (s === lastCommitted) return;
  if (lastCommitted) undoStack.push(lastCommitted);
  if (undoStack.length > 200) undoStack.shift();
  redoStack.length = 0;
  lastCommitted = s;
  updateUndoButtons();
  scheduleHash();
}

function restore(s: string) {
  design = JSON.parse(s);
  lastCommitted = s;
  syncInputs();
  update(true);
  updateUndoButtons();
  scheduleHash();
}

function updateUndoButtons() {
  ($("undo") as HTMLButtonElement).disabled = undoStack.length === 0;
  ($("redo") as HTMLButtonElement).disabled = redoStack.length === 0;
}

let hashTimer = 0;
function scheduleHash() {
  clearTimeout(hashTimer);
  hashTimer = window.setTimeout(() => {
    const enc = btoa(unescape(encodeURIComponent(JSON.stringify(design))));
    history.replaceState(null, "", `#d=${enc}`);
  }, 400);
}

function designFromHash(): Design | null {
  const m = location.hash.match(/#d=([^&]+)/);
  if (!m) return null;
  try {
    return JSON.parse(decodeURIComponent(escape(atob(m[1]))));
  } catch {
    return null;
  }
}

/** Fill fields added since a design was saved with their defaults. */
function normalized(d: Design): Design {
  if (typeof d.reference === "string") return d;
  try {
    return JSON.parse(normalize_json(JSON.stringify(d)));
  } catch {
    return d;
  }
}

// ------------------------------------------------------------- param panel
interface Bound {
  field: Field;
  path: string;
  row: HTMLElement;
  inputs: HTMLInputElement[];
  select?: HTMLSelectElement;
}
const bound: Bound[] = [];

function fieldRow(field: Field, path: string, onSet: (v: any, final: boolean) => void): Bound {
  const row = document.createElement("div");
  row.className = `param ${field.kind}`;
  const lab = document.createElement("label");
  lab.textContent = field.label;
  lab.title = field.hint;
  row.appendChild(lab);
  const b: Bound = { field, path, row, inputs: [] };
  if (field.kind === "range") {
    const num = document.createElement("input");
    num.type = "number";
    num.min = String(field.min);
    num.max = String(field.max);
    num.step = String(field.step);
    num.title = field.hint + (field.unit ? ` (${field.unit})` : "");
    const rng = document.createElement("input");
    rng.type = "range";
    rng.min = String(field.min);
    rng.max = String(field.max);
    rng.step = String(field.step);
    rng.title = field.hint;
    const parse = (s: string) => (field.int ? Math.round(+s) : +s);
    rng.addEventListener("input", () => {
      num.value = rng.value;
      onSet(parse(rng.value), false);
    });
    rng.addEventListener("change", () => onSet(parse(rng.value), true));
    num.addEventListener("change", () => {
      const v = parse(num.value);
      if (Number.isFinite(v)) onSet(v, true);
    });
    row.append(num, rng);
    b.inputs = [num, rng];
  } else if (field.kind === "select") {
    const sel = document.createElement("select");
    sel.title = field.hint;
    for (const [v, l] of field.options) {
      const o = document.createElement("option");
      o.value = v;
      o.textContent = l;
      sel.appendChild(o);
    }
    sel.addEventListener("change", () => onSet(field.numeric ? +sel.value : sel.value, true));
    row.appendChild(sel);
    b.select = sel;
  } else {
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.title = field.hint;
    cb.addEventListener("change", () => onSet(cb.checked, true));
    row.appendChild(cb);
    b.inputs = [cb];
  }
  return b;
}

function onParam(path: string, v: any, final: boolean) {
  setPath(design, path, v);
  if (path === "rim.shape" || path === "profile.coverage_mode" || path === "flutes.count" || path === "mount.mode" || path === "print.driver.kind") syncInputs();
  dragging = !final;
  update(final);
  if (final) commit();
}

let creaseHost: HTMLElement | null = null;

function buildParams() {
  const host = $("params");
  host.replaceChildren();
  bound.length = 0;
  for (const g of GROUPS) {
    const det = document.createElement("details");
    det.className = "group";
    det.open = !!g.open;
    const sum = document.createElement("summary");
    sum.textContent = g.title;
    if (g.hint) {
      const hspan = document.createElement("span");
      hspan.className = "hint";
      hspan.textContent = g.hint;
      sum.appendChild(hspan);
    }
    const body = document.createElement("div");
    body.className = "group-body";
    det.append(sum, body);
    if (g.custom === "creases") {
      creaseHost = document.createElement("div");
      body.appendChild(creaseHost);
    }
    for (const f of g.fields) {
      const b = fieldRow(f, f.path, (v, fin) => onParam(f.path, v, fin));
      body.appendChild(b.row);
      bound.push(b);
    }
    if (g.id === "mount") {
      const btns = document.createElement("div");
      btns.className = "row-btns";
      const fit = document.createElement("button");
      fit.className = "small-btn";
      fit.textContent = "Fit baffle to plate";
      fit.title = "Size the simulated baffle 30 mm wider and 60 mm taller than the faceplate";
      fit.addEventListener("click", () => {
        const info = JSON.parse(check_json(JSON.stringify(design)));
        design.mount.baffle_width = Math.round(info.plate_size_mm[0] + 60);
        design.mount.baffle_height = Math.round(info.plate_size_mm[1] + 120 + 2 * Math.abs(design.mount.axis_offset_y));
        design.mount.box_depth = Math.max(design.mount.box_depth, Math.round(design.depth + 2 * design.mount.edge_radius + 60));
        syncInputs();
        update(true);
        commit();
      });
      btns.appendChild(fit);
      body.appendChild(btns);
    }
    host.appendChild(det);
  }
  buildCreases();
  syncInputs();
}

function buildCreases() {
  if (!creaseHost) return;
  creaseHost.replaceChildren();
  // Remove old crease bindings.
  for (let i = bound.length - 1; i >= 0; i--) if (bound[i].path.startsWith("creases.")) bound.splice(i, 1);
  const layers: any[] = design.creases ?? [];
  layers.forEach((_, i) => {
    const box = document.createElement("div");
    box.className = "layer";
    const head = document.createElement("div");
    head.className = "layer-head";
    head.textContent = `Layer ${i + 1}`;
    const rm = document.createElement("button");
    rm.textContent = "Remove";
    rm.title = "Remove this crease layer";
    rm.addEventListener("click", () => {
      design.creases.splice(i, 1);
      buildCreases();
      update(true);
      commit();
    });
    head.appendChild(rm);
    box.appendChild(head);
    for (const f of CREASE_FIELDS) {
      const path = `creases.${i}.${f.path}`;
      const b = fieldRow(f, path, (v, fin) => onParam(path, v, fin));
      box.appendChild(b.row);
      bound.push(b);
    }
    creaseHost!.appendChild(box);
  });
  const btns = document.createElement("div");
  btns.className = "row-btns";
  const add = (label: string, layer: any, title: string) => {
    const b = document.createElement("button");
    b.className = "small-btn";
    b.textContent = label;
    b.title = title;
    b.disabled = layers.length >= 4;
    b.addEventListener("click", () => {
      design.creases = [...(design.creases ?? []), layer];
      buildCreases();
      update(true);
      commit();
    });
    btns.appendChild(b);
  };
  add("+ Diagonal creases", { kind: "peaks", harmonic: 2, amplitude_deg: 6, sharpness: 8, phase_deg: 45 }, "Four sharp creases towards the corners");
  add("+ Ridges", { kind: "signed", harmonic: 4, amplitude_deg: -4, sharpness: 1.5, phase_deg: 0 }, "Soft alternating ridges and valleys");
  add("+ Petals", { kind: "signed", harmonic: 6, amplitude_deg: -5, sharpness: 1.5, phase_deg: 0 }, "Six-petal flower");
  creaseHost.appendChild(btns);
  syncInputs();
}

function syncInputs() {
  for (const b of bound) {
    const v = getPath(design, b.path);
    const f = b.field;
    b.row.hidden = f.when ? !f.when(design) : false;
    if (f.kind === "range") {
      const s = v === undefined ? "" : String(+(+v).toFixed(4));
      for (const inp of b.inputs) if (document.activeElement !== inp || inp.type === "range") inp.value = s;
    } else if (f.kind === "select" && b.select) {
      b.select.value = String(v);
    } else if (f.kind === "toggle") {
      b.inputs[0].checked = !!v;
    }
  }
  ($("design-name") as HTMLInputElement).value = design.name ?? "";
}

// ------------------------------------------------------------------ update
let viewer: Viewer;
let profile: ProfileEditor;
let results: ResultsPanel;

function update(fine: boolean) {
  if (frameQueued) {
    pendingFine = pendingFine || fine;
    return;
  }
  pendingFine = fine;
  frameQueued = true;
  requestAnimationFrame(() => {
    frameQueued = false;
    render(pendingFine);
  });
}
let pendingFine = false;

const isReference = () => design && typeof design.reference === "string";
const refMeshCache = new Map<string, any>();

function setLocked(locked: boolean, note = "") {
  $("params").classList.toggle("locked", locked);
  ($("export") as HTMLButtonElement).disabled = locked;
  let banner = document.getElementById("ref-banner");
  if (locked) {
    if (!banner) {
      banner = document.createElement("div");
      banner.id = "ref-banner";
      banner.className = "ref-banner";
      $("params").before(banner);
    }
    banner.textContent = note;
  } else banner?.remove();
}

/** Reference horns (real geometry from STL) come from the server. */
async function renderReference() {
  const id = design.reference as string;
  setLocked(true, `${design.name ?? id}: fixed reference geometry from STL. Simulate it, then "Pin as reference" and switch to your own design to compare.`);
  const errBox = $("view-error");
  try {
    const key = `${id}:${viewMode}`;
    let mesh = refMeshCache.get(key);
    if (!mesh) {
      if (viewMode === "print") mesh = await api(`/api/references/${id}/mesh`);
      else {
        const b = await api<any>("/api/bem-mesh", { json: { design, tier: "quick" } });
        mesh = { positions: b.mesh.vertices.flat(), indices: b.mesh.triangles.flat(), tags: b.mesh.tags, symmetry: b.mesh.symmetry, n: b.summary.triangles };
      }
      refMeshCache.set(key, mesh);
    }
    viewer.show({ positions: new Float32Array(mesh.positions), indices: new Uint32Array(mesh.indices), tags: new Uint8Array(mesh.tags) }, [], mesh.symmetry ?? "off");
    $("mesh-info").textContent = viewMode === "print" ? `reference body · ${(mesh.indices.length / 3).toLocaleString()} tris · driver plug in grey, source in orange` : `quick BEM: ${mesh.n} tris (quarter model)`;
    errBox.hidden = true;
  } catch (e: any) {
    errBox.hidden = false;
    errBox.textContent = `Reference unavailable: ${e?.message ?? e}`;
  }
  $("profile").replaceChildren(Object.assign(document.createElement("div"), { className: "empty", textContent: "Profile editing is not available for reference horns." }));
  results.renderChecks(null, "Reference horn: no parametric checks.");
  results.renderPrint(null);
}

function render(fine: boolean) {
  if (isReference()) {
    renderReference();
    return;
  }
  setLocked(false);
  if (!$("profile").querySelector("svg") && !profile.isDragging()) profile.remount($("profile"));
  const json = JSON.stringify(design);
  const errs: string[] = JSON.parse(validate_json(json));
  const errBox = $("view-error");
  if (errs.length) {
    errBox.hidden = false;
    errBox.textContent = errs.join(" · ");
    return;
  }
  errBox.hidden = true;
  const t0 = performance.now();
  try {
    if (viewMode === "print") {
      const detail = fine && !dragging ? 1 : 2.4;
      const m = print_mesh(json, detail);
      const info = JSON.parse(m.info);
      viewer.show({ positions: m.positions, indices: m.indices, tags: m.tags }, info.holes);
      results.renderPrint(info.report);
      $("mesh-info").textContent = `${(m.indices.length / 3).toLocaleString()} tris · ${(performance.now() - t0).toFixed(0)} ms`;
      m.free();
      clearTimeout(fineTimer);
      if (detail > 1) fineTimer = window.setTimeout(() => update(true), 220);
    } else {
      const m = bem_mesh(json, "quick");
      const info = JSON.parse(m.info);
      viewer.show({ positions: m.positions, indices: m.indices, tags: m.tags }, [], info.summary.symmetry);
      $("mesh-info").textContent = `quick BEM: ${info.summary.triangles} tris (${info.summary.symmetry === "xy" ? "quarter" : info.summary.symmetry === "x" ? "half" : "full"} model) · source in orange`;
      m.free();
    }
  } catch (e: any) {
    errBox.hidden = false;
    errBox.textContent = String(e?.message ?? e);
    return;
  }
  if (!profile.isDragging()) {
    const p: ProfileData = JSON.parse(profile_json(json, 160));
    profile.render(design, p);
  }
  try {
    results.renderChecks(JSON.parse(check_json(json)));
  } catch (e: any) {
    results.renderChecks(null, String(e));
  }
  if (fine) results.designChanged();
}

// -------------------------------------------------------------------- boot
async function loadSavedList() {
  const sel = $("load") as HTMLSelectElement;
  try {
    const list = await api<{ name: string; design: Design }[]>("/api/designs");
    sel.replaceChildren();
    const o0 = document.createElement("option");
    o0.value = "";
    o0.textContent = list.length ? "Load…" : "No saved designs";
    sel.appendChild(o0);
    for (const it of list) {
      const o = document.createElement("option");
      o.value = it.name;
      o.textContent = it.name;
      (o as any)._design = it.design;
      sel.appendChild(o);
    }
  } catch {
    /* server optional */
  }
}

async function main() {
  await init();
  presets = JSON.parse(presets_json());
  const fromHash = designFromHash();
  design = fromHash ? normalized(fromHash) : structuredClone(presets[0]);
  lastCommitted = JSON.stringify(design);
  viewer = new Viewer($("viewport"));
  profile = new ProfileEditor($("profile"), (path, v, fin) => {
    setPath(design, path, v);
    syncInputs();
    update(fin);
    if (fin) commit();
  });
  results = new ResultsPanel($("results"), () => design, (d) => {
    design = normalized(d);
    buildCreases();
    syncInputs();
    update(true);
    commit();
  });
  buildParams();

  const presetSel = $("preset") as HTMLSelectElement;
  const o0 = document.createElement("option");
  o0.textContent = "Presets…";
  o0.value = "";
  presetSel.appendChild(o0);
  presets.forEach((p, i) => {
    const o = document.createElement("option");
    o.value = String(i);
    o.textContent = p.name;
    presetSel.appendChild(o);
  });
  try {
    const refs = await api<{ id: string; name: string; available: boolean; description: string; author?: string; license?: string }[]>("/api/references");
    const avail = refs.filter((r) => r.available);
    if (avail.length) {
      const g = document.createElement("optgroup");
      g.label = "References (compare)";
      for (const r of avail) {
        const o = document.createElement("option");
        o.value = `ref:${r.id}`;
        o.textContent = r.name;
        o.title = [r.description, r.author && `by ${r.author}`, r.license && `license: ${r.license}`].filter(Boolean).join("\n");
        g.appendChild(o);
      }
      presetSel.appendChild(g);
    }
  } catch {
    /* server optional */
  }
  presetSel.addEventListener("change", () => {
    if (presetSel.value === "") return;
    if (presetSel.value.startsWith("ref:")) {
      const id = presetSel.value.slice(4);
      design = { reference: id, name: presetSel.selectedOptions[0].textContent };
    } else design = structuredClone(presets[+presetSel.value]);
    presetSel.value = "";
    buildCreases();
    syncInputs();
    viewer.resetFrame();
    update(true);
    commit();
  });
  ($("design-name") as HTMLInputElement).addEventListener("change", (e) => {
    design.name = (e.target as HTMLInputElement).value;
    commit();
  });
  $("undo").addEventListener("click", () => {
    const s = undoStack.pop();
    if (!s) return;
    redoStack.push(lastCommitted);
    restore(s);
    buildCreases();
  });
  $("redo").addEventListener("click", () => {
    const s = redoStack.pop();
    if (!s) return;
    undoStack.push(lastCommitted);
    restore(s);
    buildCreases();
  });
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !(e.target instanceof HTMLInputElement && e.target.type === "number")) {
      e.preventDefault();
      $(e.shiftKey ? "redo" : "undo").click();
    }
  });
  $("save").addEventListener("click", async () => {
    try {
      await api(`/api/designs/${encodeURIComponent(design.name || "untitled")}`, { method: "PUT", json: design });
      toast(`Saved “${design.name}”`);
      loadSavedList();
    } catch (e: any) {
      toast(`Save failed: ${e.message}`);
    }
  });
  ($("load") as HTMLSelectElement).addEventListener("change", (e) => {
    const sel = e.target as HTMLSelectElement;
    const opt = sel.selectedOptions[0] as any;
    if (opt?._design) {
      design = normalized(structuredClone(opt._design));
      buildCreases();
      syncInputs();
      viewer.resetFrame();
      update(true);
      commit();
    }
    sel.value = "";
  });
  $("share").addEventListener("click", async () => {
    const enc = btoa(unescape(encodeURIComponent(JSON.stringify(design))));
    const url = `${location.origin}${location.pathname}#d=${enc}`;
    try {
      await navigator.clipboard.writeText(url);
      toast("Link copied: it encodes the full design");
    } catch {
      toast("Copy failed; the URL in the address bar encodes the design");
    }
  });
  $("export").addEventListener("click", async () => {
    const btn = $("export") as HTMLButtonElement;
    btn.disabled = true;
    btn.textContent = "Exporting…";
    try {
      const r = await fetch("/api/export/stl", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(design) });
      if (!r.ok) throw new Error((await r.json()).detail ?? r.statusText);
      const rep = JSON.parse(r.headers.get("X-Print-Report") ?? "{}");
      const blob = await r.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${(design.name || "waveguide").replace(/[^A-Za-z0-9_-]+/g, "-")}.stl`;
      a.click();
      URL.revokeObjectURL(a.href);
      toast(`STL ready: ${rep.size_mm?.map((v: number) => v.toFixed(0)).join("×")} mm · ${rep.holes} holes · ~${rep.est_grams?.toFixed(0)} g`, 6000);
    } catch (e: any) {
      toast(`Export failed: ${e.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Export STL";
    }
  });
  for (const b of Array.from(document.querySelectorAll<HTMLButtonElement>("#view-mode button"))) {
    b.addEventListener("click", () => {
      viewMode = b.dataset.mode as ViewMode;
      viewer.mode = viewMode;
      document.querySelectorAll("#view-mode button").forEach((x) => x.classList.toggle("on", x === b));
      document.querySelector(".finish")!.classList.toggle("off", viewMode !== "print");
      viewer.resetFrame();
      update(true);
    });
  }
  for (const id of ["clip", "overhang", "wire"] as const) {
    $(id).addEventListener("change", (e) => {
      (viewer.opts as any)[id] = (e.target as HTMLInputElement).checked;
      viewer.refresh();
    });
  }
  setupFinish();
  window.addEventListener("pointerup", () => {
    if (dragging) {
      dragging = false;
      update(true);
    }
  });
  updateUndoButtons();
  update(true);
  loadSavedList();
  (window as any).__studio = { get design() { return design; }, viewer, results };
}

function setupFinish() {
  const sel = $("finish") as HTMLSelectElement;
  const pick = $("finish-color") as HTMLInputElement;
  for (const f of FINISHES) sel.append(Object.assign(document.createElement("option"), { value: f.id, textContent: f.label }));
  for (const c of PLA_COLORS) $("finish-swatches").append(Object.assign(document.createElement("option"), { value: c }));
  const st = viewer.opts.finish;
  const sync = () => {
    sel.value = st.id;
    const c = finishColor(st);
    pick.hidden = c === null;
    if (c) pick.value = c;
  };
  sel.addEventListener("change", () => {
    st.id = sel.value;
    sync();
    saveFinish(st);
    viewer.refresh();
  });
  pick.addEventListener("input", () => {
    st.colors[st.id] = pick.value;
    saveFinish(st);
    viewer.refresh();
  });
  sync();
}

main().catch((e) => {
  document.body.innerHTML = `<pre style="color:#e66767;padding:20px">Failed to start: ${String(e?.stack ?? e)}</pre>`;
});
