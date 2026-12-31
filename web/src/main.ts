import "./styles.css";

import init, {
  bem_mesh,
  driver_mesh,
  cabinet_preview,
  check_json,
  driver_presets_json,
  enclosure_presets_json,
  enclosure_sync_json,
  lem_solve,
  lem_solve_with_load,
  lem_validate_json,
  lens_defaults_json,
  lens_json,
  normalize_json,
  port_length_for_fb,
  presets_json,
  print_mesh,
  profile_json,
  validate_json,
  vented_fb,
} from "./pkg/horn_wasm.js";

import { api } from "./api";
import { FLAGS, featureNote, hasFeature, hasFlag, isHosted, isServerAvailable, needsSignIn, probeServer } from "./server";
import { mountAccount, signIn } from "./account";
import { boxGroups, slot0Driver, slotKey, type DriverPreset, type RadiatorPreset, type Tuning } from "./box_params";
import { BoxResultsPanel } from "./box_results";
import { BoxSketch } from "./box_sketch";
import { CabinetUpload } from "./cabinet_upload";
import { setupMeshImport } from "./mesh_import";
import type { LemResponse } from "./lem";
import { CREASE_FIELDS, GROUPS, getField, lensWasm, setField, setPath, type Design, type Field, type Group } from "./params";
import { FINISHES, PLA_COLORS, finishColor, saveFinish } from "./finish";
import { ProfileEditor, type ProfileData } from "./profile";
import { PressureView } from "./pressure";
import { ResultsPanel } from "./results";
import { dispDigits, dispRange, fmtArea, fmtLen, fmtQty, fmtSize, fromDisp, getUnits, onUnitsChange, setUnits, toDisp, unitLabel, type Units } from "./units";
import { Viewer, tagColor, type MeshData, type Symmetry, type ViewMode } from "./viewer";
import { referenceBody, forgetReference } from "./bem/reference";
import { ARC_DISTANCE_M, TIERS, tagName } from "./bem/pipeline";
import { bemSetup, driverSettings, type BemMeshInfo, type SetupRow } from "./bem/setup";
import { MATRIX_BUDGET, WORKER_MATRIX_LIMIT } from "./bem/pool";

type Kind = "waveguide" | "enclosure";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

let presets: Design[] = [];
let boxPresets: Design[] = [];
let drivers: DriverPreset[] = [];
let radiators: RadiatorPreset[] = [];
// Only the editable design participates in save, undo and parameter bindings.
let design: Design;
let analyzing = new URLSearchParams(location.search).get("workspace") === "analysis";
let reference: Design | null = null;
const analysisInput = () => reference ?? design;
let lem: LemResponse | null = null;
let builtKind: Kind | null = null;
const lastByKind: Partial<Record<Kind, Design>> = {};
const kindOf = (d: Design | undefined): Kind => (d?.kind === "enclosure" ? "enclosure" : "waveguide");
const kind = () => kindOf(design);
/** Enclosure modelling is unfinished: behind a per-account flag on the hosted build. */
const enclosureOn = () => hasFlag(FLAGS.enclosure);
const ENCLOSURE_OFF = "Enclosure modelling isn't available yet; opened the waveguide modeller instead.";
const undoStack: string[] = [];
const redoStack: string[] = [];
let lastCommitted = "";
let viewMode: ViewMode = "print";
const SPLIT_KEY = "waveopt.exportSplit";
const TIER_KEY = "waveopt.exportTier";
const EXPORT_LABEL = "Export…";
const EXPORT_TITLE = "Download printable STLs: whole body, halves, quarters or a TPU casting mould";
let fineTimer = 0;
let frameQueued = false;
let dragging = false;

function kindFromUrl(): Kind | null {
  const m = new URLSearchParams(location.search).get("mode");
  if (m === "enclosure") return enclosureOn() ? m : null;
  return m === "waveguide" ? m : null;
}

/**
 * A message at the bottom of the window. `busy` stays up with a spinner until
 * the next toast replaces it; `error` stays up until clicked away.
 */
function toast(msg: string, ms = 3500, kind: "info" | "busy" | "error" = "info") {
  const t = $("toast");
  t.textContent = msg;
  t.className = `toast ${kind}`;
  t.title = kind === "error" ? "Click to dismiss" : "";
  t.hidden = false;
  clearTimeout((t as any)._timer);
  if (kind === "info") (t as any)._timer = setTimeout(() => (t.hidden = true), ms);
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
  updateDeleteBtn();
  scheduleHash();
}

function restore(s: string) {
  design = JSON.parse(s);
  lastCommitted = s;
  ensureKindUi();
  syncInputs();
  update(true);
  updateUndoButtons();
  updateDeleteBtn();
  scheduleHash();
}

function updateUndoButtons() {
  ($("undo") as HTMLButtonElement).disabled = undoStack.length === 0;
  ($("redo") as HTMLButtonElement).disabled = redoStack.length === 0;
}

let hashTimer = 0;
/** This page with the current design in the hash. */
function designPath(): string {
  const enc = btoa(unescape(encodeURIComponent(JSON.stringify(design))));
  const workspace = analyzing ? "&workspace=analysis" : "";
  const source = reference ? `&ref=${encodeURIComponent(reference.reference)}` : "";
  return `${location.pathname}?mode=${kind()}${workspace}#d=${enc}${source}`;
}

function scheduleHash() {
  clearTimeout(hashTimer);
  hashTimer = window.setTimeout(() => history.replaceState(null, "", designPath()), 400);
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

/** Fill fields added since a design was saved with their defaults; for
 * enclosures also derive the net volume, port length and positions. */
function normalized(d: Design): Design {
  if (typeof d.reference === "string") return d;
  if (kindOf(d) === "enclosure") return synced(d);
  try {
    return JSON.parse(normalize_json(JSON.stringify(d)));
  } catch {
    return d;
  }
}

/** Enclosure with its dependent values brought in line with the cabinet. */
function synced(d: Design): Design {
  try {
    // Preserve structural settings, which are not part of the geometry schema.
    return { ...d, ...JSON.parse(enclosure_sync_json(JSON.stringify(d))) };
  } catch {
    return d;
  }
}

const tuning: Tuning = {
  fb: (d) => {
    try {
      const f = vented_fb(JSON.stringify(d));
      return Number.isFinite(f) ? f : null;
    } catch {
      return null;
    }
  },
  lengthFor: (d, fb) => {
    try {
      return port_length_for_fb(JSON.stringify(d), fb);
    } catch (e: any) {
      toast(String(e?.message ?? e));
      return null;
    }
  },
};

// ------------------------------------------------------------- param panel
interface Bound {
  field: Field;
  path: string;
  row: HTMLElement;
  inputs: HTMLInputElement[];
  select?: HTMLSelectElement;
  output?: HTMLOutputElement;
}
const bound: Bound[] = [];

/** The unit a field converts through (none for datasheet values kept metric). */
const convUnit = (f: { unit?: string; fixedUnit?: boolean }) => (f.fixedUnit ? "" : (f.unit ?? ""));
const shownUnit = (f: { unit?: string; fixedUnit?: boolean }) => (f.unit ? (f.fixedUnit ? f.unit : unitLabel(f.unit)) : "");

function fieldRow(field: Field, path: string, onSet: (v: any, final: boolean) => void): Bound {
  const row = document.createElement("div");
  row.className = `param ${field.kind}`;
  const lab = document.createElement("label");
  lab.textContent = field.label;
  lab.title = field.hint;
  const unit = field.kind === "range" ? shownUnit(field) : "";
  if (unit) {
    const us = document.createElement("span");
    us.className = "unit";
    us.textContent = unit;
    lab.appendChild(us);
  }
  row.appendChild(lab);
  const b: Bound = { field, path, row, inputs: [] };
  if (field.kind === "range") {
    // Bounds and steps in the display units; values are stored metric.
    const cu = convUnit(field);
    const r = dispRange({ ...field, unit: cu });
    const log = !!field.log && r.min > 0;
    const num = document.createElement("input");
    num.type = "number";
    num.min = String(r.min);
    num.max = String(r.max);
    num.step = String(r.step);
    num.title = field.hint + (unit ? ` (${unit})` : "");
    const rng = document.createElement("input");
    rng.type = "range";
    rng.min = log ? "0" : String(r.min);
    rng.max = log ? String(LOG_STEPS) : String(r.max);
    rng.step = log ? "1" : String(r.step);
    rng.title = field.hint;
    const parse = (s: string) => (field.int ? Math.round(+s) : +s);
    const toSlider = (s: string) => {
      if (!log) return parse(s);
      const v = r.min * (r.max / r.min) ** (+s / LOG_STEPS);
      return +(Math.round(v / r.step) * r.step).toFixed(6);
    };
    const fromSlider = (s: string) => fromDisp(toSlider(s), cu);
    rng.addEventListener("input", () => {
      num.value = String(toSlider(rng.value));
      onSet(fromSlider(rng.value), false);
    });
    rng.addEventListener("change", () => onSet(fromSlider(rng.value), true));
    num.addEventListener("change", () => {
      const v = parse(num.value);
      if (Number.isFinite(v)) onSet(fromDisp(v, cu), true);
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
  } else if (field.kind === "readout") {
    const out = document.createElement("output");
    out.title = field.hint;
    row.appendChild(out);
    b.output = out;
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

const LOG_STEPS = 1000;

function onParam(field: Field, path: string, v: any, final: boolean) {
  setField(design, field, v, path);
  if (kind() === "enclosure") {
    // Editing a datasheet value turns the driver into a custom one.
    if (path.startsWith("drivers.0.driver.") && path !== "drivers.0.driver.preset" && path !== "drivers.0.driver.use_lumped") design.drivers[0].driver.preset = null;
    // Net volume, Fb and clamped positions follow every edit.
    design = synced(design);
    syncInputs();
  } else if (path.startsWith("organic.") || path.startsWith("lens.") || path === "rim.shape" || path === "profile.coverage_mode" || path === "flutes.count" || path === "mount.mode" || path === "faceplate.style" || path.startsWith("print.driver.") || path === "print.seam.key" || path === "print.base.kind") syncInputs();
  dragging = !final;
  update(final);
  if (final) commit();
}

let creaseHost: HTMLElement | null = null;
let cabinetHost: HTMLElement | null = null;
/** "Fit baffle to plate" (baffle mounting only) and the note shown instead when free. */
let fitRow: HTMLElement | null = null;
let freeNote: HTMLElement | null = null;
const groupEls: { group: Group; el: HTMLElement }[] = [];

function schema(): Group[] {
  return kind() === "enclosure" ? boxGroups(drivers, radiators, () => lem, tuning) : GROUPS;
}

function buildParams() {
  const host = $("params");
  host.replaceChildren();
  $("scenario").replaceChildren();
  bound.length = 0;
  groupEls.length = 0;
  creaseHost = null;
  cabinetHost = null;
  fitRow = freeNote = null;
  builtKind = kind();
  for (const g of schema()) {
    const det = document.createElement("details");
    det.className = "group";
    det.open = !!g.open;
    groupEls.push({ group: g, el: det });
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
      const b = fieldRow(f, f.path, (v, fin) => onParam(f, f.path, v, fin));
      body.appendChild(b.row);
      bound.push(b);
      // Upload controls sit right under the cabinet source selector.
      if (g.custom === "cabinet" && f.path === "cabinet.source") {
        cabinetHost = document.createElement("div");
        body.appendChild(cabinetHost);
      }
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
      freeNote = document.createElement("p");
      freeNote.className = "muted mount-note";
      freeNote.textContent = "The part radiates in open space. See BEM setup for the source and observation points.";
      fitRow = btns;
      body.append(btns, freeNote);
    }
    const scenario = g.id === "mount" || g.id === "sim";
    if (scenario) det.open = true;
    (scenario ? $("scenario") : host).appendChild(det);
  }
  buildCreases();
  if (cabinetHost) upload.mount(cabinetHost);
  syncInputs();
}

/** Rebuild the panel and mode switch when the design family changed. */
function ensureKindUi() {
  const k = kind();
  document.querySelectorAll<HTMLButtonElement>("#kind-mode button").forEach((b) => b.classList.toggle("on", b.dataset.kind === k));
  document.body.dataset.kind = k;
  document.title = k === "enclosure" ? "WaveOpt Studio — Enclosure" : "WaveOpt Studio — Waveguide";
  const url = new URL(location.href);
  if (url.searchParams.get("mode") !== k) {
    url.searchParams.set("mode", k);
    history.replaceState(null, "", url);
  }
  if (builtKind !== k) {
    lem = null;
    buildParams();
    viewer.resetFrame();
  }
  syncWorkspace();
  ($("overhang").parentElement as HTMLElement).hidden = k === "enclosure";
  if (k !== "enclosure") viewer.onPick(null);
  ($("box-results") as HTMLElement).hidden = k !== "enclosure";
  ($("style-design") as HTMLElement).hidden = k !== "enclosure" || !hasFlag(FLAGS.design);
  updateServerUi();
}

/** Whole-body STL works on the hosted build (api/export/stl.ts); splits do not. */
function canExportStl(): boolean {
  return isServerAvailable() || hasFeature("export");
}

/** Without the local studio server: say what runs here and what still needs it. */
function updateServerUi() {
  const note = $("server-note");
  note.hidden = isServerAvailable();
  note.textContent = isHosted() ? "Hosted" : "Preview only";
  note.title = [
    "Geometry, checks and the waveguide BEM solver (Simulate, Suggest tweaks) run in this browser.",
    needsSignIn()
      ? "Copy link gives you a link that encodes the whole design."
      : !hasFeature("designs")
        ? `Saved designs: ${featureNote("designs")}.`
        : isHosted()
          ? "Saved designs are stored in your account."
          : "Saved designs are stored in the shared Blob store.",
    canExportStl() ? "STL export (whole body, halves, quarters and the TPU casting mould) runs on this deployment." : `STL export: ${featureNote("export")}.`,
    "Cabinet BEM, uploaded cabinets, reference horns, mesh imports and the RunPod GPU need the local studio server: scripts/studio.sh",
  ].join("\n");
  const imp = $("import-mesh") as HTMLButtonElement;
  // Imports are stored by the local studio server: hidden where it is absent.
  imp.title = hasFeature("imports") ? "Import a waveguide mesh (STL, 3MF, OBJ, PLY) from other CAD and simulate it" : `Importing meshes ${featureNote("imports")}`;
  const btn = $("export") as HTMLButtonElement;
  btn.disabled = !canExportStl();
  if (!canExportStl()) {
    btn.title = "STL export needs the local studio server (scripts/studio.sh)";
  } else {
    btn.title = kind() === "enclosure" ? "Export is for waveguides; enclosures are simulated only" : EXPORT_TITLE;
  }
}

function switchKind(k: Kind) {
  if (k === kind() || (k === "enclosure" && !enclosureOn())) return;
  reference = null;
  lastByKind[kind()] = design;
  design = lastByKind[k] ?? structuredClone(k === "enclosure" ? boxPresets[0] : presets[0]);
  ensureKindUi();
  buildCreases();
  syncInputs();
  update(true);
  commit();
}

function buildCreases() {
  if (!creaseHost) {
    for (let i = bound.length - 1; i >= 0; i--) if (bound[i].path.startsWith("creases.")) bound.splice(i, 1);
    return;
  }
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
      const b = fieldRow(f, path, (v, fin) => onParam(f, path, v, fin));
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

/** Append closed solids to the preview mesh with one tag: the solids cut at export (the
 * channel between the legs) in dark, the cradle stand in wood, steel brackets in grey. */
function chunk3<T extends number>(a: ArrayLike<T>): number[][] {
  const out: number[][] = [];
  for (let i = 0; i + 2 < a.length; i += 3) out.push([a[i], a[i + 1], a[i + 2]]);
  return out;
}

function withExtras(mesh: MeshData, legs: { vertices: number[][]; triangles: number[][] }[], tag: number): MeshData {
  if (!legs.length) return mesh;
  const nv = legs.reduce((n, l) => n + l.vertices.length, 0);
  const nt = legs.reduce((n, l) => n + l.triangles.length, 0);
  const positions = new Float32Array(mesh.positions.length + 3 * nv);
  const indices = new Uint32Array(mesh.indices.length + 3 * nt);
  const tags = new Uint8Array(mesh.tags.length + nt);
  positions.set(mesh.positions);
  indices.set(mesh.indices);
  tags.set(mesh.tags);
  let v = mesh.positions.length / 3, at = mesh.indices.length, t = mesh.tags.length;
  for (const l of legs) {
    positions.set(l.vertices.flat(), 3 * v);
    for (const tri of l.triangles) {
      indices.set([tri[0] + v, tri[1] + v, tri[2] + v], at);
      at += 3;
      tags[t++] = tag;
    }
    v += l.vertices.length;
  }
  return { positions, indices, tags };
}

function syncInputs() {
  for (const { group, el } of groupEls) el.hidden = group.when ? !group.when(design) : false;
  for (const b of bound) {
    const f = b.field;
    const v = getField(design, f, b.path);
    b.row.hidden = f.when ? !f.when(design) : false;
    if (f.kind === "range") {
      const cu = convUnit(f);
      const r = dispRange({ ...f, unit: cu });
      const dv = v == null ? null : toDisp(+v, cu);
      const s = dv == null ? "" : String(+dv.toFixed(dispDigits(cu, f.digits ?? 4)));
      const log = !!f.log && r.min > 0;
      for (const inp of b.inputs) {
        if (inp.type === "range" && log) inp.value = dv == null ? "0" : String(Math.round((LOG_STEPS * Math.log(Math.max(r.min, Math.min(r.max, dv)) / r.min)) / Math.log(r.max / r.min)));
        else if (document.activeElement !== inp || inp.type === "range") inp.value = s;
      }
    } else if (f.kind === "select" && b.select) {
      b.select.value = String(v ?? "");
    } else if (f.kind === "toggle") {
      b.inputs[0].checked = !!v;
    } else if (f.kind === "readout" && b.output) {
      const cu = convUnit(f);
      b.output.textContent = v == null || !Number.isFinite(+v) ? "–" : `${toDisp(+v, cu).toFixed(dispDigits(cu, f.digits ?? 1))}${f.unit ? ` ${shownUnit(f)}` : ""}`;
    }
  }
  ($("design-name") as HTMLInputElement).value = design.name ?? "";
  const baffle = design.mount?.mode === "baffle";
  if (fitRow) fitRow.hidden = !baffle;
  if (freeNote) freeNote.hidden = baffle;
}

// ------------------------------------------------------------------ update
let viewer: Viewer;
let pressure: PressureView;
let profile: ProfileEditor;
let results: ResultsPanel;
let boxResults: BoxResultsPanel;
let sketch: BoxSketch;
let upload: CabinetUpload;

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

// Show the full body initially. Keep the user's choice while adjusting
// the same symmetry class, and never mirror an unsupported axis.
let meshSymmetry: Symmetry = "off";
function showBemMesh(mesh: MeshData, symmetry: Symmetry) {
  const select = $<HTMLSelectElement>("symmetry");
  $("symmetry-control").hidden = symmetry === "off";
  select.querySelector<HTMLOptionElement>('option[value="xy"]')!.disabled = symmetry !== "xy";
  if (meshSymmetry !== symmetry) {
    meshSymmetry = symmetry;
    select.value = viewer.displaySymmetry = symmetry;
  }
  viewer.show(mesh, [], symmetry);
}

let referenceSeq = 0;

async function renderReference(input: Design) {
  const seq = referenceSeq;
  const tier = results.tier;
  const errBox = $("view-error");
  $("mesh-info").textContent = "Loading mesh…";
  $("bem-setup").hidden = true;
  $("viewport").style.visibility = "hidden";
  errBox.hidden = true;
  try {
    if (viewMode === "print") {
      const mesh = await api<{ positions: number[]; indices: number[]; tags: number[] }>(`/api/references/${encodeURIComponent(input.reference)}/mesh`);
      if (seq !== referenceSeq) return;
      viewer.show({ positions: new Float32Array(mesh.positions), indices: new Uint32Array(mesh.indices), tags: new Uint8Array(mesh.tags) });
      let depth = -Infinity;
      for (let i = 2; i < mesh.positions.length; i += 3) depth = Math.max(depth, mesh.positions[i]);
      pressure.setModel(input, depth);
      $("mesh-info").textContent = `Original body · ${(mesh.indices.length / 3).toLocaleString()} tris`;
      $("viewport").style.visibility = "";
      return;
    }
    const body = await referenceBody(input.reference, TIERS[tier].mesh);
    if (seq !== referenceSeq) return;
    const { mesh, summary, depth } = body;
    viewer.setBemScene({ depth: results.polarOrigin === "throat" ? 0 : depth, distance: 1000 * ARC_DISTANCE_M });
    showBemMesh({ positions: new Float32Array(mesh.vertices.flat()), indices: new Uint32Array(mesh.triangles.flat()), tags: new Uint8Array(mesh.tags) }, mesh.symmetry);
    pressure.setModel(input, depth);
    const model = { xy: "quarter", x: "half", off: "full" }[mesh.symmetry];
    $("mesh-info").textContent = `${tier} BEM: ${summary.triangles.toLocaleString()} tris (${model} model) · source in orange`;
    renderBemSetup(body, tier);
    $("bem-setup").hidden = false;
    $("viewport").style.visibility = "";
  } catch (e: any) {
    if (seq !== referenceSeq) return;
    pressure.setModel(null);
    $("mesh-info").textContent = "";
    errBox.hidden = false;
    errBox.textContent = `Mesh unavailable: ${e?.message ?? e}`;
  }
}

/** Enclosure "Sim mesh" view: the cabinet BEM body comes from the server. */
const boxMeshCache = new Map<string, any>();
let boxMeshSeq = 0;
async function renderBoxBem(json: string) {
  const seq = ++boxMeshSeq;
  const errBox = $("view-error");
  const key = JSON.stringify([design.cabinet, slotKey(design), design.box.type, design.box.port, design.box.pr]);
  if (!hasFeature("cabinet-bem")) {
    errBox.hidden = false;
    errBox.textContent = `Cabinet BEM mesh: ${featureNote("cabinet-bem")}. The Cabinet view and the lumped model work here.`;
    return;
  }
  try {
    let mesh = boxMeshCache.get(key);
    if (!mesh) {
      $("mesh-info").textContent = "meshing cabinet on the server…";
      const b = await api<any>("/api/bem-mesh", { json: { design: JSON.parse(json), tier: "lf-quick" } });
      mesh = { positions: b.mesh.vertices.flat(), indices: b.mesh.triangles.flat(), tags: b.mesh.tags, symmetry: b.mesh.symmetry, n: b.summary.triangles, radiators: b.radiators };
      boxMeshCache.set(key, mesh);
    }
    if (seq !== boxMeshSeq || viewMode !== "bem" || kind() !== "enclosure") return;
    viewer.setOverlays([]);
    showBemMesh({ positions: new Float32Array(mesh.positions), indices: new Uint32Array(mesh.indices), tags: new Uint8Array(mesh.tags) }, mesh.symmetry ?? "off");
    $("mesh-info").textContent = `cabinet BEM: ${mesh.n} tris (${mesh.symmetry === "x" ? "half" : mesh.symmetry === "xy" ? "quarter" : "full"} model) · ${mesh.radiators.map((r: any) => r.name).join(" + ")}`;
    errBox.hidden = true;
  } catch (e: any) {
    if (seq !== boxMeshSeq || viewMode !== "bem" || kind() !== "enclosure") return;
    errBox.hidden = false;
    errBox.textContent = `Cabinet BEM mesh unavailable: ${e?.message ?? e}`;
  }
}

function renderBox(fine: boolean) {
  ($("export") as HTMLButtonElement).disabled = true;
  const json = JSON.stringify(design);
  const errs: string[] = JSON.parse(lem_validate_json(json));
  const errBox = $("view-error");
  if (errs.length) {
    errBox.hidden = false;
    errBox.textContent = errs.join(" · ");
    boxResults.render(null, errs.join(" · "));
    // Still draw the sketch so ports that do not fit show where they land.
    if (design.cabinet?.source !== "upload") sketch.render($("profile"), design, null);
    return;
  }
  errBox.hidden = true;
  const isUpload = design.cabinet?.source === "upload";
  try {
    if (viewMode === "bem") renderBoxBem(json);
    else if (isUpload) upload.showMesh(viewer);
    else {
      const t0 = performance.now();
      const m = cabinet_preview(json, fine && !dragging ? 1 : 2);
      viewer.setOverlays([]);
      viewer.show({ positions: m.positions, indices: m.indices, tags: m.tags }, []);
      $("mesh-info").textContent = `cabinet · ${(m.indices.length / 3).toLocaleString()} tris · ${(performance.now() - t0).toFixed(0)} ms · cone blue, port orange`;
      m.free();
    }
  } catch (e: any) {
    errBox.hidden = false;
    errBox.textContent = String(e?.message ?? e);
  }
  try {
    boxResults.render(JSON.parse(lem_solve(json)));
    lem = boxResults.response;
    if (lem) renderDriverSettings([
      ["Driver", slot0Driver(design)?.preset || "Custom"],
      ["Count", String(lem.derived.n_drivers)],
      ["Total cone area", fmtArea(lem.derived.sd_total_cm2, 2)],
      ["Drive voltage", `${design.sim.voltage} V RMS`],
      ["Series resistance", `${design.sim.rg} Ω`],
    ]);
  } catch (e: any) {
    lem = null;
    errBox.hidden = false;
    errBox.textContent = String(e?.message ?? e);
    boxResults.render(null, String(e?.message ?? e));
  }
  const host = $("profile");
  host.dataset.view = "sketch";
  if (isUpload) upload.renderSketch(host);
  else sketch.render(host, design, lem);
}

function setupList(rows: SetupRow[]) {
  const list = document.createElement("dl");
  for (const [key, value, hint] of rows) {
    const label = document.createElement("dt");
    label.textContent = key;
    if (hint) label.title = hint;
    const reading = document.createElement("dd");
    reading.textContent = value;
    list.append(label, reading);
  }
  return list;
}

function renderDriverSettings(rows: SetupRow[]) {
  $("driver-values").replaceChildren(setupList(rows));
}

/** The Sim mesh view's "BEM setup" panel: boundary, mesh, source, mics, solver, tag legend. */
function renderBemSetup(info: BemMeshInfo, tier: string, scale = 1) {
  renderDriverSettings(driverSettings(analysisInput(), info));
  const body = $("bem-setup-body");
  body.replaceChildren();
  for (const sec of bemSetup(analysisInput(), info, tier, scale, results.polarOrigin)) {
    const h = document.createElement("h4");
    h.textContent = sec.title;
    body.append(h, setupList(sec.rows));
  }
  const h = document.createElement("h4");
  h.textContent = "Surfaces";
  const legend = document.createElement("div");
  legend.className = "legend";
  for (const tag of Object.keys(info.summary.max_edge_mm_by_tag).map(Number)) {
    const item = document.createElement("span");
    const sw = document.createElement("span");
    sw.className = "swatch";
    sw.style.background = `#${tagColor(tag).toString(16).padStart(6, "0")}`;
    item.append(sw, document.createTextNode(tag === 2 ? "source (driven)" : tagName(tag)));
    legend.appendChild(item);
  }
  body.append(h, legend);
}

/** Mics toggle and BEM setup belong to the waveguide Sim mesh view. */
function updateBemUi() {
  const on = viewMode === "bem" && kind() === "waveguide";
  document.querySelectorAll(".bem-only").forEach((x) => x.classList.toggle("off", !on));
  if (!on) {
    ($("bem-setup") as HTMLElement).hidden = true;
    viewer?.setBemScene(null);
  }
}

function render(fine: boolean, redraw = false) {
  ++referenceSeq;
  if (!$("multi-source").hidden) return;
  $("symmetry-control").hidden = true;
  $("driver-values").textContent = reference && viewMode === "print"
    ? "Select Sim mesh to see the driven surface." : "Waiting for a valid mesh.";
  $("viewport").style.visibility = "";
  updateBemUi();
  if (kind() === "enclosure") {
    pressure.setModel(null);
    renderBox(fine);
    return;
  }
  results.syncInput();
  if (reference) {
    void renderReference(reference);
    return;
  }
  if ($("profile").dataset.view !== "profile" && !profile.isDragging()) {
    profile.remount($("profile"));
    $("profile").dataset.view = "profile";
  }
  const json = JSON.stringify(design);
  const errs: string[] = JSON.parse(validate_json(json));
  const errBox = $("view-error");
  if (errs.length) {
    $("bem-setup").hidden = true;
    pressure.setModel(null);
    errBox.hidden = false;
    errBox.textContent = errs.join(" · ");
    return;
  }
  errBox.hidden = true;
  pressure.setModel(design, design.depth);
  ($("bem-setup") as HTMLElement).hidden = viewMode !== "bem";
  const t0 = performance.now();
  try {
    if (viewMode === "print") {
      const detail = fine && !dragging ? 1 : 2.4;
      const m = print_mesh(json, detail);
      const info = JSON.parse(m.info);
      let mesh: MeshData = withExtras({ positions: m.positions, indices: m.indices, tags: m.tags }, info.cuts ?? [], 8);
      for (const part of info.parts ?? []) mesh = withExtras(mesh, part.solids, 9);
      if (info.brackets) mesh = withExtras(mesh, info.brackets.preview, 30);
      mesh = withExtras(mesh, info.lens ?? [], 31);
      // Stand screw holes are vertical solids: draw them like the other cuts.
      for (const part of info.parts ?? []) mesh = withExtras(mesh, part.cuts, 8);
      if (($("driver") as HTMLInputElement).checked) {
        // Grey stand-in for the compression driver body; view only, never exported.
        const dm = driver_mesh(json);
        mesh = withExtras(mesh, [{ vertices: chunk3(dm.positions), triangles: chunk3(dm.indices) }], 3);
        dm.free();
      }
      viewer.show(mesh, info.holes);
      results.renderPrint(info.report, info.brackets?.svg);
      $("mesh-info").textContent = `${(m.indices.length / 3).toLocaleString()} tris · ${(performance.now() - t0).toFixed(0)} ms`;
      m.free();
      clearTimeout(fineTimer);
      if (detail > 1) fineTimer = window.setTimeout(() => update(true), 220);
    } else {
      // The mesh that Simulate will solve (quick, unscaled while dragging).
      const tier = dragging ? "quick" : results.tier;
      const scale = dragging ? 1 : results.meshScale;
      const m = bem_mesh(json, TIERS[tier]?.mesh ?? tier, scale);
      const info: BemMeshInfo = JSON.parse(m.info);
      viewer.setBemScene({ depth: results.polarOrigin === "throat" ? 0 : info.depth, distance: 1000 * ARC_DISTANCE_M });
      showBemMesh({ positions: m.positions, indices: m.indices, tags: m.tags }, info.summary.symmetry);
      const n = info.summary.triangles;
      const model = info.summary.symmetry === "xy" ? "quarter" : info.summary.symmetry === "x" ? "half" : "full";
      // Dense f32 complex matrix per frequency; unknowns ~1/scale², time ~1/scale⁶.
      const bytes = 8 * n * n;
      const size = bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
      const fit = bytes > WORKER_MATRIX_LIMIT
        ? " ✕ too large for the browser solver (server backends only)"
        : bytes * 1.25 > MATRIX_BUDGET ? " ⚠ over the browser memory budget (one worker)" : "";
      const cost = scale < 1 ? ` · ~${Math.round(scale ** -2)}× tris · ~${Math.round(scale ** -6).toLocaleString()}× solve time · ${size} matrix${fit}` : "";
      $("mesh-info").textContent = `${tier} BEM${scale < 1 ? ` × ${scale}` : ""}: ${n.toLocaleString()} tris (${model} model) · source in orange${cost}`;
      m.free();
      renderBemSetup(info, tier, scale);
    }
  } catch (e: any) {
    $("bem-setup").hidden = true;
    pressure.setModel(null);
    errBox.hidden = false;
    errBox.textContent = String(e?.message ?? e);
    return;
  }
  if (!analyzing && !profile.isDragging()) {
    const p: ProfileData = JSON.parse(profile_json(json, 160));
    profile.render(design, p);
  }
  try {
    results.renderChecks(JSON.parse(check_json(json)));
  } catch (e: any) {
    results.renderChecks(null, String(e));
  }
  if (fine && !redraw) results.designChanged();
}

// -------------------------------------------------------------------- boot
type RefInfo = { id: string; name: string; available: boolean; description: string; author?: string; license?: string; imported?: boolean; independent?: boolean; labelled?: boolean };
let references: RefInfo[] = [];

async function loadReferences() {
  if (!isServerAvailable()) return;
  try {
    references = (await api<RefInfo[]>("/api/references")).filter((r) => r.available);
  } catch {
    /* server optional */
  }
}

function syncWorkspace() {
  const box = kind() === "enclosure";
  const ref = references.find((r) => r.id === reference?.reference);
  const multi = analyzing && ref?.independent && hasFeature("multi-source");
  $("multi-source").hidden = !multi;
  document.body.classList.toggle("multi", !!multi);
  if (multi) void import("./multi").then((m) => {
    if (analyzing && ref.id === reference?.reference) m.show(ref.id, !!ref.labelled);
  });
  document.body.dataset.workspace = analyzing ? "analysis" : "design";
  document.body.classList.toggle("fixed-source", !!reference);
  for (const button of document.querySelectorAll<HTMLButtonElement>("#workspace button")) {
    const selected = button.dataset.workspace === document.body.dataset.workspace;
    button.classList.toggle("on", selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  $("analysis").hidden = !analyzing;
  $("designer").hidden = analyzing;
  $("design-report").hidden = box || analyzing || !!reference;
  $("fixed-model").hidden = !reference;
  $("params").hidden = !!reference;
  $("return-design").textContent = `Return to ${design.name || "editable design"}`;
  $("results").hidden = box || !analyzing;
  $("wave-run").hidden = box;
  $("box-run").hidden = !box;
  $("scenario").hidden = !!reference;
  $("import-mesh").hidden = box || !hasFeature("imports");
  $("delete-import").hidden = !reference?.reference.startsWith("import-");
  $("source-note").textContent = reference
    ? "Fixed mesh · mounting and source are defined by the mesh."
    : !box && !hasFeature("imports") ? "Mesh import requires the local studio server." : "";
  fillModels();
  const part = document.querySelector<HTMLButtonElement>('#view-mode button[data-mode="print"]')!;
  part.textContent = box ? "Cabinet" : "Original body";
  part.title = box ? "Cabinet preview" : "View the full body before BEM remeshing";
  $("view-mode").hidden = box && !hasFeature("cabinet-bem");
  const mode = analyzing && (!box || hasFeature("cabinet-bem")) ? "bem" : "print";
  setView(mode);
}

function setView(mode: ViewMode) {
  viewMode = viewer.mode = mode;
  document.querySelectorAll<HTMLButtonElement>("#view-mode button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  document.querySelector(".finish")!.classList.toggle("off", mode !== "print");
  viewer.resetFrame();
}

function setWorkspace(analysis: boolean, input: Design | null = reference) {
  if (input && kind() === "enclosure") switchKind("waveguide");
  ++referenceSeq;
  reference = input;
  analyzing = analysis;
  pressure.setModel(null);
  syncWorkspace();
  history.replaceState(null, "", designPath());
  update(true);
}

async function deleteImport(id: string) {
  if (!confirm(`Delete the imported mesh "${reference?.name ?? id}" from this server?`)) return;
  try {
    await api(`/api/imports/${encodeURIComponent(id)}`, { method: "DELETE" });
  } catch (e: any) {
    toast(`Delete failed: ${e.message}`);
    return;
  }
  forgetReference(id);
  await loadReferences();
  if (reference?.reference === id) setWorkspace(analyzing, null);
  else fillModels();
  toast("Import deleted");
}

// The editable draft remains selectable while a fixed mesh is active.
let savedDesigns = new Map<string, Design>();

function fillModels() {
  const source = $<HTMLSelectElement>("preset");
  source.replaceChildren(new Option(`Current · ${design.name || "Untitled"}`, ""));
  const saved = document.createElement("optgroup");
  saved.label = "Saved designs";
  for (const name of savedDesigns.keys()) saved.append(new Option(name, `saved:${name}`));
  if (saved.children.length) source.append(saved);

  const group = document.createElement("optgroup");
  group.label = kind() === "enclosure" ? "Enclosure presets" : "Waveguide presets";
  const list = kind() === "enclosure" ? boxPresets : presets;
  list.forEach((p, i) => group.append(new Option(p.name, `preset:${i}`)));
  source.append(group);
  if (kind() === "enclosure") return;
  for (const [label, refs] of [
    ["References (compare)", references.filter((r) => !r.imported)],
    ["Imported meshes", references.filter((r) => r.imported)],
  ] as const) {
    if (!refs.length) continue;
    const g = document.createElement("optgroup");
    g.label = label;
    for (const r of refs) {
      const o = document.createElement("option");
      o.value = `ref:${r.id}`;
      o.textContent = r.name;
      o.title = [r.description, r.author && `by ${r.author}`, r.license && `license: ${r.license}`].filter(Boolean).join("\n");
      g.appendChild(o);
    }
    source.appendChild(g);
  }
  if (reference) {
    const id = reference.reference;
    if (!references.some((r) => r.id === id)) source.add(new Option(reference.name ?? id, `ref:${id}`));
    source.value = `ref:${id}`;
  }
}

async function loadSavedList() {
  const out = needsSignIn();
  for (const id of ["save", "delete-design"]) $(id).hidden = out;
  if (hasFeature("designs") && !out) {
    try {
      const list = await api<{ name: string; design: Design }[]>("/api/designs");
      savedDesigns = new Map(list.filter(it => enclosureOn() || kindOf(it.design) !== "enclosure").map(it => [it.name, it.design]));
    } catch (e: any) {
      toast(`Could not list saved designs: ${e.message}`, 6000);
    }
  }
  fillModels();
  updateDeleteBtn();
}

/** Explain that saving needs an account and offer Google sign-in. */
function askToSignIn(why: string) {
  $("signin-dialog-why").textContent = why;
  ($("signin-dialog") as HTMLDialogElement).showModal();
}

/** Saved-design name for the current design (the server's naming rule). */
const savedName = () => (design.name || "untitled").replace(/[^A-Za-z0-9 _.-]+/g, "").trim();

function updateDeleteBtn() {
  const btn = $("delete-design") as HTMLButtonElement;
  const name = savedName();
  btn.disabled = !hasFeature("designs") || needsSignIn() || !savedDesigns.has(name);
  btn.title = btn.disabled ? "Delete the saved design with this name (none saved)" : `Delete the saved design “${name}”`;
}

async function main() {
  await init();
  lensWasm.defaults = (d) => JSON.parse(lens_defaults_json(JSON.stringify(d)));
  lensWasm.info = (d) => JSON.parse(lens_json(JSON.stringify(d)));
  presets = JSON.parse(presets_json());
  boxPresets = JSON.parse(enclosure_presets_json());
  ({ drivers, radiators } = JSON.parse(driver_presets_json()));
  await probeServer();
  mountAccount($("account"));
  let fromHash = designFromHash();
  const wantKind = kindFromUrl();
  if (kindOf(fromHash ?? undefined) === "enclosure" && !enclosureOn()) {
    fromHash = null;
    toast(ENCLOSURE_OFF, 6000);
  } else if (new URLSearchParams(location.search).get("mode") === "enclosure" && !enclosureOn()) {
    toast(ENCLOSURE_OFF, 6000);
  }
  ($("kind-mode") as HTMLElement).hidden = !enclosureOn();
  design = fromHash
    ? normalized(fromHash)
    : structuredClone(wantKind === "enclosure" ? boxPresets[0] : presets[0]);
  if (typeof design.reference === "string") {
    reference = design;
    analyzing = new URLSearchParams(location.search).get("workspace") !== "design";
    design = structuredClone(presets[0]);
  }
  lastCommitted = JSON.stringify(design);
  const designNotes = sessionStorage.getItem("waveopt.design.notes");
  if (designNotes) {
    sessionStorage.removeItem("waveopt.design.notes");
    setTimeout(() => toast(`From the Design page: ${JSON.parse(designNotes).join("; ")}`, 9000), 800);
  }
  viewer = new Viewer($("viewport"));
  pressure = new PressureView(viewer);
  setupLightbox();
  $<HTMLSelectElement>("symmetry").onchange = () => {
    viewer.displaySymmetry = $<HTMLSelectElement>("symmetry").value as Symmetry;
    viewer.refresh();
  };
  // The status text is clipped in narrow viewports; keep it in the tooltip.
  const info = $("mesh-info");
  new MutationObserver(() => (info.title = info.textContent ?? "")).observe(info, { childList: true, characterData: true, subtree: true });
  boxResults = new BoxResultsPanel($("box-results"), () => design, (load) => {
    try {
      return JSON.parse(lem_solve_with_load(JSON.stringify(design), JSON.stringify(load)));
    } catch {
      return null;
    }
  }, () => { commit(); update(true); });
  sketch = new BoxSketch((path, v, fin) => {
    setPath(design, path, v);
    design = synced(design);
    syncInputs();
    dragging = !fin;
    update(fin);
    if (fin) commit();
    return design;
  });
  upload = new CabinetUpload({
    design: () => design,
    changed: (final: boolean) => {
      design = synced(design);
      syncInputs();
      update(final);
      if (final) commit();
    },
    viewer: () => viewer,
    toast,
    driverDiameter: () => (lem ? 2000 * lem.driver_si.a : 2 * Math.sqrt((slot0Driver(design)!.sd * 100) / Math.PI)),
  });
  profile = new ProfileEditor($("profile"), (path, v, fin) => {
    setPath(design, path, v);
    syncInputs();
    update(fin);
    if (fin) commit();
  });
  results = new ResultsPanel($("results"), analysisInput, (d) => {
    design = normalized(d);
    fillModels();
    buildCreases();
    syncInputs();
    update(true);
    commit();
  }, pressure);
  results.onTierChange = () => {
    results.syncInput();
    if (viewMode === "bem") update(true);
  };
  ensureKindUi();

  const presetSel = $("preset") as HTMLSelectElement;
  await loadReferences();
  const refId = new URLSearchParams(location.hash.slice(1)).get("ref");
  if (refId && kind() === "waveguide") {
    reference = { reference: refId, name: references.find((r) => r.id === refId)?.name ?? refId };
  }
  syncWorkspace();
  for (const b of document.querySelectorAll<HTMLButtonElement>("#workspace button")) {
    b.onclick = () => {
      if (!b.classList.contains("on")) setWorkspace(b.dataset.workspace === "analysis");
    };
  }
  $("return-design").onclick = () => setWorkspace(false, null);
  $("delete-import").onclick = () => { if (reference) void deleteImport(reference.reference); };
  for (const b of Array.from(document.querySelectorAll<HTMLButtonElement>("#kind-mode button"))) {
    b.addEventListener("click", () => switchKind(b.dataset.kind as Kind));
  }
  const unitButtons = Array.from(document.querySelectorAll<HTMLButtonElement>("#units button"));
  const syncUnitButtons = () => unitButtons.forEach((b) => b.classList.toggle("on", b.dataset.units === getUnits()));
  syncUnitButtons();
  for (const b of unitButtons) b.addEventListener("click", () => setUnits(b.dataset.units as Units));
  onUnitsChange(() => {
    syncUnitButtons();
    buildParams();
    // Redraw only: a unit change is not a design change, so no auto-simulate.
    render(true, true);
  });
  presetSel.addEventListener("change", () => {
    const value = presetSel.value;
    if (!value) return setWorkspace(analyzing, null);
    if (value.startsWith("ref:")) {
      return setWorkspace(analyzing, { reference: value.slice(4), name: presetSel.selectedOptions[0].text });
    }
    if (value.startsWith("saved:")) {
      const saved = savedDesigns.get(value.slice(6));
      if (!saved) return fillModels();
      if (typeof saved.reference === "string") return setWorkspace(analyzing, structuredClone(saved));
      try {
        design = normalized(structuredClone(saved));
      } catch (err: any) {
        toast(`Could not load “${value.slice(6)}”: ${err?.message ?? err}`, 6000);
        return fillModels();
      }
    } else {
      design = structuredClone((kind() === "enclosure" ? boxPresets : presets)[Number(value.slice(7))]);
    }
    if (reference) scheduleHash();
    reference = null;
    ensureKindUi();
    buildCreases();
    syncInputs();
    viewer.resetFrame();
    update(true);
    commit();
  });
  ($("design-name") as HTMLInputElement).addEventListener("change", (e) => {
    design.name = (e.target as HTMLInputElement).value;
    fillModels();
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
    if (!reference && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !(e.target instanceof HTMLInputElement && e.target.type === "number")) {
      e.preventDefault();
      $(e.shiftKey ? "redo" : "undo").click();
    }
  });
  const signinDialog = $("signin-dialog") as HTMLDialogElement;
  signinDialog.addEventListener("close", () => {
    if (signinDialog.returnValue === "signin") signIn(designPath());
  });
  $("save").addEventListener("click", async () => {
    if (!hasFeature("designs")) {
      toast(`Saving designs is unavailable: ${featureNote("designs")}. Use Copy link instead.`, 6000);
      return;
    }
    try {
      const r = await api<{ name: string }>(`/api/designs/${encodeURIComponent(design.name || "untitled")}`, { method: "PUT", json: design });
      toast(`Saved “${r.name}”`);
      loadSavedList();
    } catch (e: any) {
      if (/sign in/i.test(e.message)) askToSignIn(`“${design.name || "untitled"}” has not been saved: your session has ended.`);
      else toast(`Save failed: ${e.message}`, 6000, "error");
    }
  });
  $("delete-design").addEventListener("click", async () => {
    const name = savedName();
    if (!savedDesigns.has(name) || !confirm(`Delete the saved design “${name}”? This cannot be undone.`)) return;
    try {
      await api(`/api/designs/${encodeURIComponent(name)}`, { method: "DELETE" });
      toast(`Deleted “${name}”`);
      loadSavedList();
    } catch (e: any) {
      toast(`Delete failed: ${e.message}`, 6000);
    }
  });
  $("share").addEventListener("click", async () => {
    const url = reference
      ? `${location.origin}${location.pathname}?workspace=${analyzing ? "analysis" : "design"}#d=${btoa(unescape(encodeURIComponent(JSON.stringify(reference))))}`
      : `${location.origin}${designPath()}`;
    try {
      await navigator.clipboard.writeText(url);
      toast(reference ? "Link copied · requires the same mesh on the local server" : "Link copied: it encodes the full design");
    } catch {
      toast("Copy failed; the URL in the address bar encodes the design");
    }
  });
  // The Design page takes the cabinet (and any `style` it already carries) and locks its acoustics.
  $("style-design").addEventListener("click", () => {
    location.href = `/design#from=${btoa(unescape(encodeURIComponent(JSON.stringify(design))))}`;
  });
  $("open-labelled").hidden = !hasFeature("multi-source");
  const pair = $<HTMLInputElement>("import-pair");
  pair.onchange = async () => {
    const files = Array.from(pair.files ?? []);
    pair.value = "";
    const error = $("import-error");
    error.hidden = true;
    try {
      const model = files.find((f) => f.name.endsWith(".waveopt"));
      const mesh = files.find((f) => f.name.endsWith(".msh"));
      if (files.length !== 2 || !model || !mesh) throw new Error("Select a .waveopt file and its .msh together.");
      const body = new FormData();
      body.set("model", model);
      body.set("mesh", mesh);
      const entry = await api<RefInfo>("/api/multi/open", { method: "POST", body });
      await loadReferences();
      $<HTMLDialogElement>("import-dialog").close();
      setWorkspace(true, { reference: entry.id, name: entry.name });
    } catch (e) {
      error.textContent = String(e);
      error.hidden = false;
    }
  };
  const meshImport = setupMeshImport({
    design: () => design,
    imported: async (entry) => {
      await loadReferences();
      setWorkspace(!!entry.source?.independent || analyzing, { reference: entry.id, name: entry.name });
      const sym = { xy: "quarter model", x: "half model", off: "full model" }[entry.symmetry];
      const notes = entry.notes.length ? ` · ${entry.notes.join("; ")}` : "";
      toast(`Imported ${entry.name}: ${fmtSize(entry.size_mm, 0, "×")} · ${entry.source ? `marked source ${fmtArea(entry.source.area_mm2 / 100, 1)}` : `throat Ø${fmtLen(2 * entry.throat_radius, 1)}`} · ${sym}${notes}`, 7000);
    },
  });
  $("import-mesh").addEventListener("click", () => {
    if (!hasFeature("imports")) {
      toast(`Importing meshes ${featureNote("imports")}`, 7000);
      return;
    }
    meshImport.open();
  });
  // Export opens a dialog to pick the type; the last choice is remembered.
  const exportDialog = $("export-dialog") as HTMLDialogElement;
  const optionText = (value: string, sel: string) => exportDialog.querySelector(`input[value="${value}"]`)!.closest("label")!.querySelector(sel)!.textContent ?? "";
  // [split, [title, box title], [note, box note]]: a box gets the open-top mould.
  const MOULD_LABELS: [string, [string, string], [string, string]][] = [
    [
      "mould",
      [optionText("mould", "b"), "TPU mould – open box"],
      [
        optionText("mould", "small"),
        "Four bolted wall quadrants and a core on a flat board you supply, with a bridge across the top (it carries a dome tweeter's pocket). Pour concrete or clear resin to the line on the walls. Zip of 6 STLs and a README.",
      ],
    ],
    [
      "mould4",
      [optionText("mould4", "b"), "TPU mould – open box, core in quarters"],
      [
        optionText("mould4", "small"),
        "The same open-top mould with the core cut into four keyed quarters, for beds too small for it whole. Zip of 9 STLs and a README.",
      ],
    ],
  ];
  const kinds = () => Array.from(exportDialog.querySelectorAll<HTMLInputElement>('input[name="export-kind"]'));
  const tiers = () => Array.from(exportDialog.querySelectorAll<HTMLInputElement>('input[name="export-tier"]'));
  $("export").addEventListener("click", () => {
    if (!canExportStl()) {
      toast("STL export needs the local studio server: run scripts/studio.sh and open http://127.0.0.1:8765", 7000);
      return;
    }
    let last = "1";
    let tier = "print";
    try {
      last = localStorage.getItem(SPLIT_KEY) ?? "1";
      tier = localStorage.getItem(TIER_KEY) ?? "print";
    } catch {
      /* storage disabled */
    }
    // A box is a prism: its mould is the open-top kit, with the core whole or in quarters.
    const box = design.print?.base?.kind === "box";
    for (const [value, title, note] of MOULD_LABELS) {
      const label = kinds().find((r) => r.value === value)!.closest("label")!;
      label.querySelector("b")!.textContent = box ? title[1] : title[0];
      label.querySelector("small")!.textContent = box ? note[1] : note[0];
    }
    const pick = kinds().find((r) => r.value === last) ?? kinds()[0];
    pick.checked = true;
    (tiers().find((r) => r.value === tier) ?? tiers()[0]).checked = true;
    exportDialog.showModal();
    pick.focus();
  });
  $("toast").addEventListener("click", () => {
    if ($("toast").classList.contains("error")) $("toast").hidden = true;
  });
  exportDialog.addEventListener("close", () => {
    if (exportDialog.returnValue !== "export") return;
    const split = kinds().find((r) => r.checked)?.value ?? "1";
    const tier = tiers().find((r) => r.checked)?.value ?? "print";
    try {
      localStorage.setItem(SPLIT_KEY, split);
      localStorage.setItem(TIER_KEY, tier);
    } catch {
      /* storage disabled */
    }
    void exportStl(split, tier);
  });
  // Double-clicking an option downloads it straight away (at the selected surface).
  for (const r of kinds()) r.closest("label")!.addEventListener("dblclick", () => exportDialog.close("export"));
  const EXPORT_NAMES: Record<string, string> = { "1": "whole body", "2": "halves", "4": "quarters", mould: "TPU mould – halves", mould4: "TPU mould – quadrants" };
  async function exportStl(split: string, tier: string) {
    const names = design.print?.base?.kind === "box" ? { ...EXPORT_NAMES, mould: "TPU mould – open box", mould4: "TPU mould – open box, core in quarters" } : EXPORT_NAMES;
    const btn = $("export") as HTMLButtonElement;
    btn.disabled = true;
    btn.textContent = "Exporting…";
    const surface = tier === "print" ? "smoothest" : "standard";
    const what = `${names[split] ?? "STL"} (${surface})`;
    const started = performance.now();
    const busy = () => toast(`Exporting ${what}… ${Math.round((performance.now() - started) / 1000)} s`, 0, "busy");
    busy();
    const ticker = setInterval(busy, 1000);
    try {
      const r = await fetch(`/api/export/stl?split=${split}&tier=${tier}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(design) });
      if (!r.ok) {
        const body = await r.text();
        let detail = "";
        try {
          detail = JSON.parse(body).detail ?? "";
        } catch {
          detail = body.slice(0, 200);
        }
        throw new Error(detail || `${r.status} ${r.statusText}`.trim());
      }
      const rep = JSON.parse(r.headers.get("X-Print-Report") ?? "{}");
      const blob = await r.blob();
      const stem = (design.name || "waveguide").replace(/[^A-Za-z0-9_-]+/g, "-");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      // A stand or brackets turn a single STL into a kit zip: trust the server's file name.
      const named = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") ?? "")?.[1];
      a.download = named ?? (split === "1" ? `${stem}.stl` : `${stem}-${{ "2": "halves", "4": "quarters", mould: "tpu-mould", mould4: "tpu-mould-quadrants" }[split]}.zip`);
      a.click();
      URL.revokeObjectURL(a.href);
      const size = (s?: number[]) => fmtSize(s, 0, "×");
      const extras = [
        rep.extras?.stand ? ` · + stand ${size(rep.extras.stand.size_mm)}` : "",
        rep.extras?.brackets ? ` · + ${rep.extras.brackets.patterns.length} steel bracket drawings (SVG, DXF)` : "",
      ].join("");
      clearInterval(ticker);
      if (split === "1") {
        const fit = rep.fits_bed === false ? " · too big for the bed: try Halves or Quarters" : "";
        const tris = rep.triangles ? `, ${Math.round(rep.triangles / 1000)}k triangles` : "";
        toast(`${extras ? "Kit (zip)" : "STL"} ready (${surface}${tris}): ${size(rep.size_mm)} · ${rep.holes} holes · ~${rep.est_grams?.toFixed(0)} g${fit}${extras}`, extras ? 8000 : 6000);
      } else if (rep.split === "box") {
        const stuck = Object.entries(rep.release ?? {}).filter(([, r]: [string, any]) => r.locked).map(([n]) => n);
        const fits = Object.values(rep.parts ?? {}).every((p: any) => p.fits_bed !== false);
        const quartered = rep.box?.core_split === 4;
        const coreFits = quartered || rep.parts?.core?.fits_bed !== false;
        const fit = fits ? "" : coreFits ? " · some parts are too big for the bed" : " · the core is too big for the bed: try the core in quarters";
        toast(
          `Open box mould ready (zip, ${surface}): 4 wall quadrants + ${quartered ? `4 keyed core quarters (${rep.keys?.core ?? 0} keys)` : "core"} + bridge · ${rep.bolts?.seam?.count ?? 0}× M5 bolts + 1 rod · ~${rep.resin?.kg?.toFixed(2)} kg resin or ~${rep.concrete?.kg?.toFixed(2)} kg concrete · ~${(rep.tpu?.est_grams / 1000).toFixed(1)} kg TPU${stuck.length ? ` · undercut: ${stuck.join(", ")}` : " · all parts come straight off"}${fit}`,
          9000,
        );
      } else if (split === "mould" || split === "mould4") {
        const quads = split === "mould4";
        const bolts = (rep.bolts?.seam?.count ?? 0) + (rep.bolts?.base?.count ?? 0);
        const stuck = Object.entries(rep.release ?? {})
          .filter(([, r]: [string, any]) => r.locked)
          .map(([n, r]: [string, any]) => `${n} ${fmtQty(r.undercut_cm3_per_mm, "cm³/mm", 1)}`);
        const fits = Object.values(rep.parts ?? {}).every((p: any) => p.fits_bed !== false);
        const fit = fits ? "" : ` · some parts are too big for the bed${quads ? "" : ": try TPU mould – quadrants"}`;
        const warn = stuck.length ? ` · undercut (must flex): ${stuck.join(", ")}` : " · all parts slide straight off";
        const cup = rep.extras?.stand;
        const stand = cup
          ? ` · + stand cup (~${cup.concrete.kg.toFixed(2)} kg concrete)${cup.thin ? `: thinnest concrete ${cup.thinnest_mm.toFixed(0)} mm, see README` : ""}`
          : "";
        toast(
          `TPU mould ready (zip, ${surface}): ${quads ? "4 core quarters + 4 quadrants" : "core + 2 halves"} · ${bolts}× M5 bolts · ~${rep.concrete?.kg?.toFixed(2)} kg concrete · ~${(rep.tpu?.est_grams / 1000).toFixed(1)} kg TPU${warn}${stand}${fit}`,
          9000,
        );
      } else {
        const parts = Object.values(rep.parts ?? {}) as { size_mm: number[]; fits_bed?: boolean }[];
        const largest = parts.reduce((a, p) => (p.size_mm[0] * p.size_mm[1] > a.size_mm[0] * a.size_mm[1] ? p : a));
        const fit = parts.every((p) => p.fits_bed !== false) ? "all fit the bed" : "some parts are too big for the bed";
        const same = rep.c4 ? " · identical quarters" : "";
        const n = rep.pins?.count ?? 0;
        const keys = rep.pins?.key === "rail" ? `${rep.rails ?? 0} rails${n ? ` + ${n} pegs` : ""}` : `${n} ${rep.pins?.key === "dowels" ? "dowel sockets" : "pegs"}`;
        toast(`${parts.length} parts ready (zip, ${surface}): largest ${size(largest.size_mm)} · ${keys} · ${fit}${same}${extras}`, 7000);
      }
    } catch (e: any) {
      clearInterval(ticker);
      toast(`Export (${what}) failed: ${e.message}`, 0, "error");
    } finally {
      clearInterval(ticker);
      btn.disabled = false;
      btn.textContent = EXPORT_LABEL;
    }
  }
  for (const b of Array.from(document.querySelectorAll<HTMLButtonElement>("#view-mode button"))) {
    b.addEventListener("click", () => {
      setView(b.dataset.mode as ViewMode);
      update(true);
    });
  }
  for (const id of ["clip", "overhang", "wire", "banana", "mics"] as const) {
    $(id).addEventListener("change", (e) => {
      (viewer.opts as any)[id] = (e.target as HTMLInputElement).checked;
      viewer.refresh();
    });
  }
  $("driver").addEventListener("change", () => update(true));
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
  (window as any).__studio = { get design() { return design; }, get analysisInput() { return analysisInput(); }, get lem() { return kind() === "enclosure" ? boxResults.response ?? lem : null; }, viewer, results, boxResults, switchKind };
}

/** Expand: lift the 3D view into a near-full-screen lightbox. F toggles; Esc or a click outside closes. */
function setupLightbox() {
  const wrap = document.querySelector<HTMLElement>(".viewport-wrap")!;
  const backdrop = $("viewport-backdrop");
  const btn = $("expand-view");
  const isOpen = () => wrap.classList.contains("expanded");
  const set = (on: boolean) => {
    wrap.classList.toggle("expanded", on);
    document.body.classList.toggle("viewport-open", on);
    backdrop.hidden = !on;
    btn.textContent = on ? "✕ Close" : "⤢ Expand";
    btn.setAttribute("aria-pressed", String(on));
    // The Viewer's ResizeObserver picks up the new size.
  };
  btn.addEventListener("click", () => set(!isOpen()));
  backdrop.addEventListener("click", () => set(false));
  window.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey) return;
    if (document.querySelector("dialog[open]")) return;
    if (e.key === "Escape" && isOpen()) {
      e.preventDefault();
      set(false);
      return;
    }
    const t = e.target as HTMLElement | null;
    if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement || t?.isContentEditable) return;
    if (e.key === "f" || e.key === "F") {
      e.preventDefault();
      set(!isOpen());
    }
  });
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
