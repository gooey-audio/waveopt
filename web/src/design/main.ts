// /design: generative speaker styling. A contact sheet of distinct designs
// (seeded, diverse), breeding from the tiles you pick, a gene editor for
// one design, and the hand-off to and from the Enclosure modeller.
//
// The same page renders headless contact sheets (`?headless=1`, driven by
// scripts/design/sheet.mjs): see runHeadless.

import "./design.css";
import * as THREE from "three";
import { STLExporter } from "three/examples/jsm/exporters/STLExporter.js";
import { build, type BuildOpts } from "./build";
import { fromEnclosure, isEnclosure, toEnclosure } from "./bridge";
import { active, CATALOG, GROUPS, STUDIO_WAVEGUIDES, type Gene } from "./catalog";
import { decode, encode, getPath, hashSeed, isLocked, seedId, setPath, type StyleGenome } from "./genome";
import { caption, diverseSheet, repair, sizeLabel, tileId } from "./sample";
import { composeSheet, renderTiles } from "./sheet";
import { Stage, type Scale } from "./stage";
import { enclosurePresets, enclosureTools, loadStudioWaveguides, studioWaveguide } from "./wasm";
import { FLAGS, hasFlag, probeServer } from "../server";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

// ---------------------------------------------------------------- state

interface Gen {
  label: string;
  seed: number;
  wildness: number;
  n: number;
  parents?: StyleGenome[];
  base?: StyleGenome;
  sheet: StyleGenome[];
}

const params = new URLSearchParams(location.search);
const headless = params.has("headless");
let scale: Scale = (params.get("scale") as Scale) ?? "fit";
let history: Gen[] = [];
let current = -1;
const selected = new Set<number>();
/** Gene groups held fixed when breeding or making variations from the sheet. */
const sheetLocks = new Set<string>();
let editing: StyleGenome | null = null;
let undo: string[] = [];
let renderToken = 0;
const tileCanvases: HTMLCanvasElement[] = [];

const FAVS = "waveopt.design.favs";
const favs = (): StyleGenome[] => {
  try {
    return JSON.parse(localStorage.getItem(FAVS) ?? "[]");
  } catch {
    return [];
  }
};
const saveFavs = (f: StyleGenome[]) => localStorage.setItem(FAVS, JSON.stringify(f.slice(0, 60)));

function toast(msg: string, ms = 2600) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout((toast as any).t);
  (toast as any).t = setTimeout(() => (t.hidden = true), ms);
}

const buildOpts = (): BuildOpts => ({ textures: true, studioWaveguide });

/** Make sure every studio waveguide a list of designs uses is meshed before building. */
async function prepare(gs: StyleGenome[]) {
  const names = [...new Set(gs.map((g) => g.waveguide.shape).filter((s) => s.startsWith("studio:")).map((s) => s.slice(7)))];
  if (names.length) await loadStudioWaveguides(names).catch(() => undefined);
}

// ---------------------------------------------------------------- sheet

function withLocks(g: StyleGenome): StyleGenome {
  const locks = new Set(g.locks ?? []);
  for (const grp of sheetLocks) locks.add(`${grp}.*`);
  return { ...structuredClone(g), locks: [...locks] };
}

function newGen(gen: Omit<Gen, "sheet">): Gen {
  const sheet = diverseSheet({ n: gen.n, seed: gen.seed, wildness: gen.wildness, parents: gen.parents, base: gen.base });
  return { ...gen, sheet };
}

function pushGen(g: Gen) {
  history = history.slice(0, current + 1);
  history.push(g);
  current = history.length - 1;
  selected.clear();
  showSheet();
}

function writeHash() {
  if (headless) return;
  const g = history[current];
  let h = "";
  if (editing && !$("edit-view").hidden) h = `#g=${encode(editing)}`;
  else if (g && !g.parents && !g.base) h = `#s=${g.seed}&n=${g.n}&w=${g.wildness}`;
  else if (g) h = `#b=${encode({ seed: g.seed, n: g.n, w: g.wildness, parents: g.parents, base: g.base })}`;
  history.length && window.history.replaceState(null, "", `${location.pathname}${location.search}${h}`);
}

async function showSheet() {
  const gen = history[current];
  $("seed").setAttribute("value", String(gen.seed));
  ($("seed") as HTMLInputElement).value = String(gen.seed);
  ($("count") as HTMLSelectElement).value = String(gen.n);
  ($("wildness") as HTMLInputElement).value = String(gen.wildness);
  $("wildness-v").textContent = gen.wildness.toFixed(2);
  renderHistory();
  renderLocks();
  renderFavs();
  updateSelection();
  writeHash();

  const grid = $("grid");
  grid.innerHTML = "";
  tileCanvases.length = 0;
  const parents = new Set((gen.parents ?? (gen.base ? [gen.base] : [])).map((p) => p.seed));
  gen.sheet.forEach((g, i) => {
    const fig = document.createElement("figure");
    fig.className = "tile" + (parents.has(g.seed) ? " parent" : "");
    fig.dataset.i = String(i);
    const ph = document.createElement("div");
    ph.className = "ph";
    fig.appendChild(ph);
    const cap = document.createElement("figcaption");
    cap.innerHTML = `<div class="t1"><span class="nm"></span><span class="muted mono">#${tileId(g)}</span></div><div class="cap"></div><div class="cap muted">${sizeLabel(g)}</div>`;
    cap.querySelector(".nm")!.textContent = g.name;
    cap.querySelector(".cap")!.textContent = caption(g);
    fig.appendChild(cap);
    const acts = document.createElement("div");
    acts.className = "acts";
    acts.innerHTML = `<button data-act="fav" title="Favourite">♡</button><button data-act="edit" title="Edit this design">Edit</button>`;
    fig.appendChild(acts);
    fig.addEventListener("click", (e) => {
      const act = (e.target as HTMLElement).closest("button")?.dataset.act;
      if (act === "edit") return openEditor(g);
      if (act === "fav") return addFav(g);
      selected.has(i) ? selected.delete(i) : selected.add(i);
      fig.classList.toggle("sel", selected.has(i));
      updateSelection();
    });
    fig.addEventListener("dblclick", () => openEditor(g));
    grid.appendChild(fig);
  });
  const token = ++renderToken;
  $("sheet-status").textContent = `rendering ${gen.sheet.length} designs…`;
  await prepare(gen.sheet);
  const size = Math.round(Math.min(420, Math.max(260, (grid.clientWidth / Math.max(1, Math.floor(grid.clientWidth / 240))) * Math.min(2, devicePixelRatio))));
  await renderTiles(
    gen.sheet,
    size,
    scale,
    (i, c) => {
      if (token !== renderToken) return;
      const fig = grid.children[i] as HTMLElement | undefined;
      fig?.querySelector(".ph")?.replaceWith(c);
      tileCanvases[i] = c;
    },
    buildOpts(),
    () => token !== renderToken,
  );
  if (token === renderToken) $("sheet-status").textContent = `${gen.label} · ${gen.sheet.length} designs · click to select, double-click to edit`;
}

function renderHistory() {
  const h = $("history");
  h.innerHTML = "";
  history.forEach((g, i) => {
    const b = document.createElement("button");
    b.textContent = g.label;
    b.className = i === current ? "on" : "";
    b.title = g.parents ? `bred from ${g.parents.map((p) => "#" + tileId(p)).join(" ")}` : g.base ? `variations of ${g.base.name}` : `seed ${g.seed}`;
    b.onclick = () => {
      current = i;
      selected.clear();
      showSheet();
    };
    h.appendChild(b);
  });
}

function renderLocks() {
  const el = $("sheet-locks");
  el.innerHTML = "<span>Hold:</span>";
  for (const grp of GROUPS) {
    const l = document.createElement("label");
    const c = document.createElement("input");
    c.type = "checkbox";
    c.className = "lock";
    c.checked = sheetLocks.has(grp.id);
    c.onchange = () => (c.checked ? sheetLocks.add(grp.id) : sheetLocks.delete(grp.id));
    l.append(c, grp.label);
    el.appendChild(l);
  }
}

function updateSelection() {
  const n = selected.size;
  ($("breed") as HTMLButtonElement).disabled = n === 0;
  ($("breed") as HTMLButtonElement).textContent = n ? `Breed ${n}` : "Breed";
  ($("clear-sel") as HTMLButtonElement).disabled = n === 0;
}

function breed() {
  const gen = history[current];
  const parents = [...selected].sort((a, b) => a - b).map((i) => withLocks(gen.sheet[i]));
  if (!parents.length) return;
  const seed = hashSeed(gen.seed, history.length * 7919 + parents.reduce((s, p) => s ^ p.seed, 0));
  pushGen(newGen({ label: `Gen ${history.length + 1}`, seed, wildness: gen.wildness, n: gen.n, parents }));
}

function addFav(g: StyleGenome) {
  const f = favs().filter((x) => x.seed !== g.seed);
  saveFavs([structuredClone(g), ...f]);
  renderFavs();
  toast(`${g.name} added to favourites`);
}

async function renderFavs() {
  const el = $("favs");
  const f = favs();
  el.hidden = !f.length;
  el.innerHTML = "";
  if (!f.length) return;
  const label = document.createElement("div");
  label.className = "muted";
  label.style.alignSelf = "center";
  label.textContent = "Favourites";
  el.appendChild(label);
  const holders = f.map((g) => {
    const d = document.createElement("div");
    d.className = "fav";
    d.title = `${g.name} — ${caption(g)}\nclick: edit · shift-click: select as parent · alt-click: remove`;
    d.innerHTML = `<div class="ph"></div><span></span>`;
    d.querySelector("span")!.textContent = g.name;
    d.onclick = (e) => {
      if (e.altKey) {
        saveFavs(favs().filter((x) => x.seed !== g.seed));
        renderFavs();
      } else if (e.shiftKey) {
        const gen = history[current];
        pushGen(newGen({ label: `Gen ${history.length + 1}`, seed: hashSeed(gen.seed, g.seed), wildness: gen.wildness, n: gen.n, parents: [withLocks(g)] }));
      } else openEditor(g);
    };
    el.appendChild(d);
    return d;
  });
  await prepare(f);
  await renderTiles(f, 192, "fit", (i, c) => holders[i].querySelector(".ph")?.replaceWith(c), buildOpts());
}

// ---------------------------------------------------------------- editor

let stage: Stage | null = null;
let framed = false;

function ensureStage() {
  if (stage) return stage;
  const host = $("edit-viewport");
  stage = new Stage();
  host.appendChild(stage.renderer.domElement);
  let dirty = true;
  stage.enableControls(() => (dirty = true));
  const resize = () => {
    stage!.setSize(host.clientWidth || 1, host.clientHeight || 1, Math.min(2, devicePixelRatio));
    dirty = true;
  };
  new ResizeObserver(resize).observe(host);
  resize();
  const loop = () => {
    requestAnimationFrame(loop);
    const moved = stage!.controls?.update();
    if (moved || dirty) {
      stage!.render();
      dirty = false;
    }
  };
  loop();
  (stage as any).markDirty = () => (dirty = true);
  return stage;
}

function setView(v: "sheet" | "edit") {
  $("sheet-view").hidden = v !== "sheet";
  $("edit-view").hidden = v !== "edit";
  document.querySelectorAll<HTMLButtonElement>("#view-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === v));
  document.querySelectorAll<HTMLElement>(".sheet-only").forEach((e) => (e.hidden = v !== "sheet"));
  document.querySelectorAll<HTMLElement>(".edit-only").forEach((e) => (e.hidden = v !== "edit"));
  if (v === "edit" && !editing) openEditor(history[current]?.sheet[0]);
  writeHash();
}

function openEditor(g: StyleGenome | undefined) {
  if (!g) return;
  editing = structuredClone(g);
  undo = [];
  framed = false;
  setView("edit");
  buildGenePanel();
  void refreshEditor();
}

function commitEdit(prev: string) {
  undo.push(prev);
  if (undo.length > 100) undo.shift();
  buildGenePanel();
  void refreshEditor();
  writeHash();
}

async function refreshEditor() {
  if (!editing) return;
  const g = editing;
  await prepare([g]);
  const st = ensureStage();
  const b = build(g, buildOpts());
  st.show(b.group, b.box);
  if (!framed) {
    st.frame(b.box);
    framed = true;
  }
  (st as any).markDirty();
  ($("edit-name") as HTMLInputElement).value = g.name;
  $("edit-id").textContent = `#${tileId(g)} · ${sizeLabel(g)}`;
  const notes: string[] = [];
  if (!b.layout.fits) notes.push(`<span class="warn">${b.layout.problems.join("; ")}</span>`);
  if (g.origin) notes.push(`From the enclosure <b>${escapeHtml(g.origin.design?.name ?? "")}</b>: size, woofers and port are locked so the acoustics carry over.`);
  const tris = countTris(b.group);
  notes.push(`<span class="muted">${caption(g)} · ${tris.toLocaleString()} triangles</span>`);
  $("edit-notes").innerHTML = notes.join("<br>");
}

function countTris(o: THREE.Object3D) {
  let n = 0;
  o.traverse((m: any) => m.isMesh && (n += (m.geometry.index?.count ?? m.geometry.getAttribute("position").count) / 3));
  return Math.round(n);
}

const escapeHtml = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

function buildGenePanel() {
  const g = editing!;
  const host = $("genes");
  const open = new Set([...host.querySelectorAll("details")].filter((d) => d.open).map((d) => d.dataset.group));
  host.innerHTML = "";
  for (const grp of GROUPS) {
    const det = document.createElement("details");
    det.dataset.group = grp.id;
    det.open = open.size ? open.has(grp.id) : ["form", "layout", "materials"].includes(grp.id);
    const sum = document.createElement("summary");
    const glock = lockBox(isLocked(g, `${grp.id}.*`), (on) => toggleLock(`${grp.id}.*`, on));
    glock.title = `Hold every ${grp.label.toLowerCase()} gene in variations and breeding`;
    glock.addEventListener("click", (e) => e.stopPropagation());
    sum.innerHTML = `<span class="grow">${grp.label}</span>`;
    sum.appendChild(glock);
    det.appendChild(sum);
    for (const gene of CATALOG.filter((x) => x.group === grp.id)) det.appendChild(geneRow(gene, g));
    host.appendChild(det);
  }
}

function lockBox(on: boolean, change: (on: boolean) => void): HTMLInputElement {
  const c = document.createElement("input");
  c.type = "checkbox";
  c.className = "lock";
  c.checked = on;
  c.onchange = () => change(c.checked);
  return c;
}

function toggleLock(path: string, on: boolean) {
  const g = editing!;
  const locks = new Set(g.locks ?? []);
  on ? locks.add(path) : locks.delete(path);
  g.locks = [...locks];
  buildGenePanel();
  writeHash();
}

function geneRow(gene: Gene, g: StyleGenome): HTMLElement {
  const row = document.createElement("div");
  row.className = "gene";
  row.hidden = !active(gene, g);
  const label = document.createElement("label");
  label.textContent = gene.label;
  label.title = gene.path;
  const ctl = document.createElement("div");
  ctl.className = "ctl";
  const v = getPath(g, gene.path);
  const set = (val: any) => {
    const prev = JSON.stringify(editing);
    setPath(editing!, gene.path, val);
    // The edited gene wins over the repair rules.
    const locks = editing!.locks;
    editing!.locks = [...(locks ?? []), gene.path];
    repair(editing!);
    editing!.locks = locks;
    commitEdit(prev);
  };
  if (gene.kind === "enum") {
    const sel = document.createElement("select");
    gene.options.forEach((o, i) => {
      const op = document.createElement("option");
      op.value = String(i);
      op.textContent = o.label;
      if (o.v === v) op.selected = true;
      sel.appendChild(op);
    });
    sel.onchange = () => set(gene.options[+sel.value].v);
    ctl.appendChild(sel);
  } else if (gene.kind === "color") {
    const sw = document.createElement("div");
    sw.className = "swatches";
    for (const c of gene.palette) {
      const b = document.createElement("button");
      b.style.background = c;
      b.className = c === v ? "on" : "";
      b.title = c;
      b.onclick = () => set(c);
      sw.appendChild(b);
    }
    ctl.appendChild(sw);
  } else {
    const r = document.createElement("input");
    r.type = "range";
    r.min = String(gene.min);
    r.max = String(gene.max);
    r.step = String(gene.step);
    r.value = String(v);
    const n = document.createElement("input");
    n.type = "number";
    n.min = r.min;
    n.max = r.max;
    n.step = r.step;
    n.value = String(+(+v).toFixed(3));
    let prev: string | null = null;
    r.oninput = () => {
      prev ??= JSON.stringify(editing);
      setPath(editing!, gene.path, +r.value);
      n.value = r.value;
      void refreshEditor();
    };
    r.onchange = () => {
      // Drop the live-preview state so the undo step starts from before the drag.
      if (prev) editing = JSON.parse(prev);
      prev = null;
      set(+r.value);
    };
    n.onchange = () => set(Math.min(gene.max, Math.max(gene.min, +n.value)));
    ctl.append(r, n);
  }
  row.append(label, ctl, lockBox(isLocked(g, gene.path), (on) => toggleLock(gene.path, on)));
  return row;
}

async function toStudio() {
  if (!editing) return;
  try {
    const [p, { sync, validate }] = await Promise.all([enclosurePresets(), enclosureTools()]);
    const { design, notes } = toEnclosure(editing, p, sync, validate);
    if (notes.length) sessionStorage.setItem("waveopt.design.notes", JSON.stringify(notes));
    location.href = `/studio?mode=enclosure#d=${encode(design)}`;
  } catch (e: any) {
    toast(`Could not build the enclosure: ${e?.message ?? e}`, 6000);
  }
}

function exportStl() {
  if (!editing) return;
  const b = build(editing, { ...buildOpts(), textures: false });
  const data = new STLExporter().parse(b.group, { binary: true }) as DataView;
  download(new Blob([data.buffer as ArrayBuffer], { type: "model/stl" }), `${slug(editing.name)}.stl`);
}

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "design";

function download(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// ---------------------------------------------------------------- wiring

function wire() {
  document.querySelectorAll<HTMLButtonElement>("#view-tabs button").forEach((b) => (b.onclick = () => setView(b.dataset.view as any)));
  document.querySelectorAll<HTMLButtonElement>("#scale button").forEach(
    (b) =>
      (b.onclick = () => {
        scale = b.dataset.scale as Scale;
        document.querySelectorAll<HTMLButtonElement>("#scale button").forEach((x) => x.classList.toggle("on", x === b));
        if (!$("sheet-view").hidden) showSheet();
      }),
  );
  const fresh = (seed: number) => {
    const n = +($("count") as HTMLSelectElement).value;
    const w = +($("wildness") as HTMLInputElement).value;
    pushGen(newGen({ label: `Seed ${seed}`, seed, wildness: w, n }));
  };
  $("shuffle").onclick = () => fresh(Math.floor(Math.random() * 1e6));
  $("seed").onchange = () => fresh(Math.max(0, Math.round(+($("seed") as HTMLInputElement).value)));
  $("count").onchange = () => {
    const g = history[current];
    pushGen(newGen({ ...g, n: +($("count") as HTMLSelectElement).value }));
  };
  $("wildness").oninput = () => ($("wildness-v").textContent = (+($("wildness") as HTMLInputElement).value).toFixed(2));
  $("wildness").onchange = () => {
    const g = history[current];
    pushGen(newGen({ ...g, wildness: +($("wildness") as HTMLInputElement).value }));
  };
  $("breed").onclick = breed;
  $("clear-sel").onclick = () => {
    selected.clear();
    document.querySelectorAll(".tile.sel").forEach((t) => t.classList.remove("sel"));
    updateSelection();
  };
  $("export-png").onclick = () => {
    const gen = history[current];
    const tiles = tileCanvases.filter(Boolean);
    if (tiles.length < gen.sheet.length) return toast("Still rendering…");
    const c = composeSheet(tiles, gen.sheet, { title: `WaveOpt design · ${gen.label}`, subtitle: `seed ${gen.seed} · wildness ${gen.wildness} · ${scale === "true" ? "true scale" : "fit"}` });
    c.toBlob((b) => b && download(b, `design-${slug(gen.label)}-${gen.seed}.png`));
  };
  $("export-json").onclick = () => {
    const gen = history[current];
    download(new Blob([JSON.stringify({ seed: gen.seed, wildness: gen.wildness, designs: gen.sheet }, null, 1)], { type: "application/json" }), `design-${slug(gen.label)}-${gen.seed}.json`);
  };
  $("variations").onclick = () => {
    if (!editing) return;
    const gen = history[current];
    const base = withLocks(editing);
    pushGen(newGen({ label: `${editing.name} ±`, seed: hashSeed(editing.seed, Date.now() & 0xffff), wildness: gen?.wildness ?? 0.4, n: gen?.n ?? 48, base }));
    setView("sheet");
  };
  $("to-studio").onclick = toStudio;
  $("copy-link").onclick = async () => {
    try {
      await navigator.clipboard.writeText(`${location.origin}${location.pathname}#g=${encode(editing)}`);
      toast("Link copied: it encodes the whole design");
    } catch {
      toast("Copy failed; the address bar has the link");
    }
  };
  $("export-stl").onclick = exportStl;
  $("fav").onclick = () => editing && addFav(editing);
  $("undo").onclick = () => {
    const p = undo.pop();
    if (!p) return;
    editing = JSON.parse(p);
    buildGenePanel();
    void refreshEditor();
  };
  $("reset-view").onclick = () => {
    framed = false;
    void refreshEditor();
  };
  ($("edit-name") as HTMLInputElement).onchange = () => {
    if (!editing) return;
    editing.name = ($("edit-name") as HTMLInputElement).value;
    writeHash();
  };
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "z" && !$("edit-view").hidden) {
      e.preventDefault();
      $("undo").click();
    }
  });
}

// ---------------------------------------------------------------- boot

function fromHash(): { gen?: Gen; edit?: StyleGenome } {
  const h = new URLSearchParams(location.hash.slice(1));
  try {
    if (h.has("from")) {
      const d = decode(h.get("from")!);
      if (isEnclosure(d)) {
        const g = fromEnclosure(d);
        return { gen: newGen({ label: `${g.name} ±`, seed: hashSeed(g.seed, 1), wildness: 0.45, n: 48, base: g }), edit: g };
      }
    }
    if (h.has("g")) {
      const g = decode<StyleGenome>(h.get("g")!);
      return { gen: newGen({ label: `${g.name} ±`, seed: hashSeed(g.seed, 2), wildness: 0.4, n: 48, base: g }), edit: g };
    }
    if (h.has("b")) {
      const b = decode(h.get("b")!);
      return { gen: newGen({ label: "Gen 1", seed: b.seed, n: b.n, wildness: b.w, parents: b.parents, base: b.base }) };
    }
    if (h.has("s")) {
      const seed = +h.get("s")!;
      return { gen: newGen({ label: `Seed ${seed}`, seed, n: +(h.get("n") ?? 48), wildness: +(h.get("w") ?? 0.4) }) };
    }
  } catch (e) {
    console.warn("design: bad link", e);
  }
  return {};
}

/** Headless contact sheet: render, compose and publish `window.__sheet` for scripts/design/sheet.mjs. */
async function runHeadless() {
  const n = +(params.get("n") ?? 48);
  const seed = +(params.get("seed") ?? 1);
  const wildness = +(params.get("w") ?? 0.4);
  const size = +(params.get("tile") ?? 320);
  const input = (window as any).__designInput;
  let gs: StyleGenome[];
  let title = `WaveOpt design · seed ${seed}`;
  if (Array.isArray(input?.designs)) {
    gs = input.designs;
    title = `WaveOpt design · ${gs.length} designs`;
  } else if (input && isEnclosure(input)) {
    const base = fromEnclosure(input);
    gs = diverseSheet({ n, seed, wildness, base });
    title = `WaveOpt design · variations of ${input.name ?? "enclosure"}`;
  } else if (input && input.v === 1) {
    gs = diverseSheet({ n, seed, wildness, base: input });
    title = `WaveOpt design · variations of ${input.name}`;
  } else gs = diverseSheet({ n, seed, wildness });
  await prepare(gs);
  const { tiles } = await renderTiles(gs, size, scale, undefined, buildOpts());
  const sheet = composeSheet(tiles, gs, { title, subtitle: `seed ${seed} · wildness ${wildness} · ${scale === "true" ? "true scale" : "fit"} · ${gs.length} designs`, cols: params.has("cols") ? +params.get("cols")! : undefined });
  (window as any).__sheet = {
    png: sheet.toDataURL("image/png"),
    tiles: params.has("tiles") ? tiles.map((t) => t.toDataURL("image/png")) : [],
    designs: gs.map((g) => ({ id: tileId(g), name: g.name, caption: caption(g), size: sizeLabel(g), genome: g })),
  };
}

async function boot() {
  if (headless) {
    try {
      await runHeadless();
    } catch (e: any) {
      (window as any).__sheet = { error: String(e?.stack ?? e) };
    }
    return;
  }
  // Not public yet: on the hosted site only accounts with the `design` flag see this page
  // (middleware.ts answers 404 to everyone else; this covers a cached copy).
  await probeServer();
  if (!hasFlag(FLAGS.design)) {
    location.replace("/");
    return;
  }
  wire();
  void enclosurePresets().catch(() => undefined);
  void loadStudioWaveguides(STUDIO_WAVEGUIDES).catch(() => undefined);
  const { gen, edit } = fromHash();
  const g0 = gen ?? newGen({ label: `Seed ${(Date.now() % 100000) | 0}`, seed: (Date.now() % 100000) | 0, wildness: 0.4, n: 48 });
  history = [g0];
  current = 0;
  if (edit) {
    void showSheet();
    openEditor(edit);
  } else {
    setView("sheet");
    void showSheet();
  }
  (window as any).__design = { get editing() { return editing; }, get sheet() { return history[current]?.sheet; }, seedId };
}

void boot();
