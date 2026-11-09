// Search findings explorer (/findings). Three views:
//  - Searches (default): every published search with the constraints it was given and its limits.
//  - Library (?view=library): every design any search simulated, with a tiny 3D thumbnail, filters and sorting.
//  - Run (?run=…): one search's coverage-vs-score trade-off, shortlist with polars and casting checks, and a
//    one-click hand-off of any design to the waveguide modeller.
// Data is published by scripts/search/waveguide_search.py (stages `findings`, `meta`),
// scripts/search/enclosure_search.py (stage `findings`) and scripts/search/library.py (library rows and thumbnail
// sprites) into web/public/findings/. A run's `kind` (missing = waveguide) picks its run page: enclosure runs render
// in findings_enclosure.ts and open in /studio?mode=enclosure.

import "./findings.css";

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

import init, { cabinet_preview, print_mesh } from "./pkg/horn_wasm.js";
import { fmtHz, heatLegend, heatmap, lineChart, polarChart, type Series } from "./charts";
import { boxSummary, budgetText, type EncPoint, type EncRun, kindOf, renderEnclosureRun, studioUrl, targetText } from "./findings_enclosure";

type Design = Record<string, any>;

interface Coverage {
  error_oct: number;
  band_hz: [number, number];
  target_deg: [number, number];
  h: { rms_oct: number; geo_mean_deg: number; min_deg: number; max_deg: number; within_20pct: number };
  v: { rms_oct: number; geo_mean_deg: number; min_deg: number; max_deg: number; within_20pct: number };
  unmet: string[];
}

interface Curves {
  score: number;
  verdict?: string;
  subscores?: Record<string, number>;
  median_beamwidth?: [number, number];
  freqs: number[];
  beamwidth_h: number[];
  beamwidth_v: number[];
  coverage: Coverage;
  notes_good?: string[];
  notes_bad?: string[];
  angles?: number[];
  norm_h?: number[][];
  norm_v?: number[][];
  backend?: string;
  axis_offset_y?: number;
  mesh?: { triangles: number; symmetry: string };
}

interface Candidate {
  rank: number;
  id: string;
  family: string;
  pareto: boolean;
  utility: number;
  score: number;
  coverage_error_oct: number;
  unmet: string[];
  why: string;
  design: Design;
  quick: { score: number; coverage_error_oct: number };
  full: Curves;
  mesh: { triangles: number; symmetry: string; resolution_warning?: string | null; guideline_hz_by_tag?: Record<string, number> };
  checks: Record<string, any>;
  refinement?: { tier: string; scales: number[]; lines: any[] } | null;
  crosscheck: Record<string, Curves & { mesh_scale?: number }>;
  frontpair?: { front: string; alt_front: string; score: number; coverage_error_oct: number; alt: Curves; alt_design: Design; alt_rejected: string[]; alt_plate_mm?: [number, number] } | null;
}

interface Finalist {
  id: string;
  family: string;
  why: string;
  pareto?: boolean;
  utility?: number;
  quick: { score: number; coverage_error_oct: number };
  full: Curves;
}

interface Point {
  id: string;
  family: string;
  origin: string; // sample | local-coverage | local-quality
  score: number;
  cov: number;
  bw: [number, number];
  geo: [number, number];
  freqs: number[];
  beamwidth_h: number[];
  beamwidth_v: number[];
  subscores: Record<string, number>;
  design: Design;
}

interface Build {
  title: string;
  assumptions: string[];
  depth_cap: number;
  rule: string;
  candidates: Candidate[];
  finalists: Finalist[];
  points: string;
  n_points: number;
  localsearch: Record<string, { start: string; kind: string; best: string; start_objective: number; best_objective: number; solves: number; rejected: number }[]>;
  sampling: Record<string, { drawn: number; valid: number; rejections: Record<string, number> }>;
  mesh_repairs: number;
  front_stats?: Record<string, { n: number; median_score: number; median_cov: number; best_score: number; best_cov: number }>;
}

interface SearchMeta {
  spec: string;
  question: string;
  dates?: string[];
  constraints: [string, string][];
  limitations: string[];
  tags?: { mounts?: string[]; shapes?: string[]; fronts?: string[]; drivers?: string[]; box_types?: string[] };
  targets?: { h_deg: number; v_deg: number; band_hz: [number, number] };
  budget?: Record<string, any>;
  builds?: Record<string, { title: string; families: string[]; common_knobs: [string, number, number][]; family_knobs: Record<string, [string, number, number][]> }>;
}

interface Run {
  id: string;
  kind?: string;
  title: string;
  generated: string;
  targets: { h_deg: number; v_deg: number; band_hz: [number, number] };
  bounds?: { width: [number, number]; height: [number, number]; ratio: [number, number] } | null;
  families: Record<string, { name: string; blurb: string }>;
  spec?: string;
  search?: SearchMeta;
  provenance?: { waveopt_commit?: string; backend?: string; backend_detail?: string };
  builds: Record<string, Build>;
  reference?: { note: string; design: Design; runs: Record<string, Curves> };
  notes?: string[];
}

interface RunEntry {
  id: string;
  kind?: string;
  title: string;
  generated: string;
  builds: string[];
  waveopt_commit?: string;
  backend?: string;
  notes?: string[];
  spec?: string;
  question?: string;
  dates?: string[];
  tags?: SearchMeta["tags"];
  n_designs?: number;
  builds_detail?: Record<string, { title: string; n_points: number; best?: string }>;
  constraints?: [string, string][];
  limitations?: string[];
  targets?: { h_deg: number; v_deg: number; band_hz: [number, number] } & Record<string, any>;
  budget?: Record<string, any>;
}

// One row per design in <run>/library.json (columns named in the file).
interface Library {
  run: string;
  kind?: string; // missing = waveguide
  title: string;
  columns: string[];
  rows: unknown[][];
  families: Record<string, string>;
  builds: Record<string, string>;
  candidates: Record<string, string[]>;
  thumb: { size: number; cols: number; sheets: Record<string, string[]>; note: string };
  waveopt_commit: string;
}

interface LibRow {
  run: string;
  kind: "waveguide" | "enclosure";
  id: string;
  build: string;
  family: string;
  origin: string;
  score: number;
  cov: number;
  h: number;
  v: number;
  full_score: number | null;
  full_cov: number | null;
  shape: string;
  front: string;
  front_mm: number | null;
  mount: string;
  w: number;
  hgt: number;
  depth: number;
  organic: boolean;
  sheet: number;
  tile: number;
  candidate: number; // rank, 0 = not shortlisted
  // Enclosure rows (library.py ENCLOSURE_COLUMNS): highest tier reached, target error (dB) and the cabinet.
  tier?: string;
  score_pref?: number;
  err?: number;
  full_err?: number | null;
  box_type?: string;
  n_drivers?: number;
  port_count?: number;
  port_d?: number | null;
  braces?: number;
  fill?: string;
  vb?: number;
  fb?: number | null;
  f3?: number | null;
}

const H_COLOR = "#3987e5";
const V_COLOR = "#d95926";
const SAMPLE = "#5b5b58";
const LOCAL = "#898781";
const FINALIST = "#199e70";
const CANDIDATE = "#3987e5";

const $ = <T extends HTMLElement = HTMLElement>(sel: string, el: ParentNode = document) => el.querySelector(sel) as T;
const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const f0 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : Math.round(x).toString());
const f1 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : x.toFixed(1));
const f3 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : x.toFixed(3));

const app = $("#app");
let wasmReady: Promise<unknown> | null = null;

let runs: RunEntry[] = [];
let run: Run;
let state = { run: "", build: "", id: "", families: new Set<string>(), fronts: new Set<string>(), freq: 4000 };
const pointsCache = new Map<string, Point[]>();
const encPointsCache = new Map<string, EncPoint[]>();
// The enclosure run page, when one is shown: delegated clicks on [data-id] go to its select().
let enc: { select: (id: string) => void } | null = null;
const libCache = new Map<string, Library>();
const THUMB_CSS = 48; // px a library thumbnail is shown at (sprites are 2x)

// ------------------------------------------------------------------ data
async function getJson<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

async function points(): Promise<Point[]> {
  const key = `${state.run}/${state.build}`;
  if (!pointsCache.has(key)) pointsCache.set(key, await getJson<Point[]>(`/findings/${state.run}/${run.builds[state.build].points}`));
  return pointsCache.get(key)!;
}

function syncUrl() {
  const q = new URLSearchParams({ run: state.run, build: state.build });
  if (state.id) q.set("id", state.id);
  history.replaceState(null, "", `${location.pathname}?${q}`);
}

async function library(id: string): Promise<Library | null> {
  if (!libCache.has(id)) {
    try {
      libCache.set(id, await getJson<Library>(`/findings/${id}/library.json`));
    } catch {
      return null; // runs published before the library existed
    }
  }
  return libCache.get(id)!;
}

function libRows(lib: Library): LibRow[] {
  const ci = Object.fromEntries(lib.columns.map((c, i) => [c, i]));
  const rank = new Map<string, number>();
  for (const [b, ids] of Object.entries(lib.candidates ?? {})) ids.forEach((id, i) => rank.set(`${b}/${id}`, i + 1));
  return lib.rows.map((r) => {
    const o: any = { run: lib.run, kind: kindOf(lib) };
    for (const c of lib.columns) o[c] = r[ci[c]];
    o.candidate = rank.get(`${o.build}/${o.id}`) ?? 0;
    return o as LibRow;
  });
}

// Tiny 3D preview: one tile of the run's sprite sheet (printable body, front-right view).
function thumbHtml(lib: Library | null | undefined, row: { build: string; sheet: number; tile: number } | undefined, px = THUMB_CSS): string {
  if (!lib || !row || row.sheet < 0) return `<span class="thumb empty" style="width:${px}px;height:${px}px"></span>`;
  const sheet = lib.thumb.sheets[row.build]?.[row.sheet];
  if (!sheet) return `<span class="thumb empty" style="width:${px}px;height:${px}px"></span>`;
  const cols = lib.thumb.cols;
  const x = (row.tile % cols) * px, y = Math.floor(row.tile / cols) * px;
  return `<span class="thumb" style="width:${px}px;height:${px}px;background-image:url(/findings/${esc(lib.run)}/${esc(sheet)});background-size:${cols * px}px auto;background-position:-${x}px -${y}px"></span>`;
}

const FRONT_LABEL: Record<string, string> = { flange: "flat flange", lip: "rolled lip", roundover: "rolled lip" };
const MOUNT_LABEL: Record<string, string> = { free: "free-standing", baffle: "in baffle" };
const SHAPE_LABEL: Record<string, string> = { rectangle: "rounded rectangle", superellipse: "superellipse", oval: "ellipse" };

function navHtml(active: "searches" | "library" | "run"): string {
  const r = runs.find((x) => x.id === state.run);
  return `<nav class="fx-views" aria-label="Findings views">
    <a href="?view=searches" data-nav="searches" aria-current="${active === "searches"}">Searches <span>${runs.length}</span></a>
    <a href="?view=library" data-nav="library" aria-current="${active === "library"}">Library <span>${runs.reduce((n, x) => n + (x.n_designs ?? 0), 0)}</span></a>
    ${active === "run" && r ? `<a href="?run=${esc(r.id)}" aria-current="true">${esc(r.title)}</a>` : ""}
  </nav>`;
}

// ------------------------------------------------------------------ boot
async function boot() {
  // Candidate cards and local-search links carry data-id; one delegated listener for the page.
  app.addEventListener("click", (e) => {
    const me = e as MouseEvent;
    const link = (e.target as HTMLElement).closest<HTMLAnchorElement>("a[data-nav], a[data-go]");
    if (link) {
      if (me.metaKey || me.ctrlKey || me.shiftKey || me.button) return; // let the browser open a new tab
      e.preventDefault();
      go(link.getAttribute("href")!);
      return;
    }
    const t = (e.target as HTMLElement).closest<HTMLElement>("[data-id]");
    if (!t) return;
    e.preventDefault();
    select(t.dataset.id!);
  });
  try {
    runs = (await getJson<{ runs: RunEntry[] }>("/findings/index.json")).runs;
  } catch (e) {
    app.innerHTML = `<p class="fx-status">No findings published yet (${esc(e)}).</p>`;
    return;
  }
  if (!runs.length) {
    app.innerHTML = `<p class="fx-status">No findings published yet.</p>`;
    return;
  }
  await route();
  addEventListener("popstate", route);
}

async function route() {
  const q = new URLSearchParams(location.search);
  const entry = runs.find((r) => r.id === q.get("run"));
  if (q.get("view") === "library") await renderLibrary();
  else if (entry) await loadRun(entry.id, q.get("build"), q.get("id"));
  else await renderSearches();
}

function go(url: string) {
  history.pushState(null, "", url);
  route();
}

async function loadRun(id: string, build?: string | null, sel?: string | null) {
  app.innerHTML = `<p class="fx-status">Loading ${esc(id)}…</p>`;
  run = await getJson<Run>(`/findings/${id}/run.json`);
  state.run = id;
  enc = null;
  if (kindOf(run) === "enclosure") {
    await loadEnclosureRun(run as unknown as EncRun, build, sel);
    return;
  }
  const builds = Object.keys(run.builds);
  state.build = build && builds.includes(build) ? build : builds[0];
  state.families = new Set(Object.keys(run.builds[state.build].sampling));
  state.fronts = new Set(Object.keys(run.builds[state.build].front_stats ?? { flange: 1 }));
  state.id = sel ?? run.builds[state.build].candidates[0]?.id ?? "";
  await render();
}

// An enclosure run: findings_enclosure.ts draws the page; this file supplies the nav, data, thumbnails and viewer.
async function loadEnclosureRun(r: EncRun, build?: string | null, sel?: string | null) {
  const lb = await library(r.id);
  const lrows = new Map((lb ? libRows(lb) : []).map((x) => [`${x.build}/${x.id}`, x]));
  enc = await renderEnclosureRun(r, {
    app,
    nav: navHtml("run"),
    runPicker: runs.length > 1 ? `<select id="run">${runs.map((x) => `<option value="${esc(x.id)}" ${x.id === r.id ? "selected" : ""}>${esc(x.title)}</option>`).join("")}</select>` : "",
    thumb: (b, id, px) => thumbHtml(lb, lrows.get(`${b}/${id}`), px),
    points: async (b) => {
      const key = `${r.id}/${b}`;
      if (!encPointsCache.has(key)) encPointsCache.set(key, await getJson<EncPoint[]>(`/findings/${r.id}/${r.builds[b].points}`));
      return encPointsCache.get(key)!;
    },
    view3d: (d) => view3d(d),
    syncUrl: (b, id) => {
      state.build = b;
      state.id = id;
      syncUrl();
    },
    onRunChange: (id) => loadRun(id),
  }, build, sel);
}

function frontOf(d: Design): string {
  return d.faceplate?.style === "roundover" ? "roundover" : "flange";
}

function ledeHtml(): string {
  const t = run.targets;
  const target = `Target ${t.h_deg}° H × ${t.v_deg}° V (−6 dB) over ${t.band_hz[0] / 1000}–${t.band_hz[1] / 1000} kHz`;
  if (run.bounds) {
    return `${target} · casting ${run.bounds.width.join("–")} × ${run.bounds.height.join("–")} mm, W/H ${run.bounds.ratio.join("–")} · two identical halves split through the throat.`;
  }
  return `${target}${run.search?.question ? ` · ${esc(run.search.question)}` : ""}`;
}

function searchCardHtml(): string {
  const m = run.search;
  if (!m) return "";
  const B = m.builds?.[state.build];
  const knobRow = ([k, lo, hi]: [string, number, number]) => `<tr><td><code>${esc(k)}</code></td><td>${lo} – ${hi}</td></tr>`;
  return `<div class="card">
    <h2>Search constraints <span class="dim">· ${esc(m.spec)}</span></h2>
    <table class="data kv">${m.constraints.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>
    <h3>Limits of this search</h3>
    <ul class="notes">${m.limitations.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${B ? `<details><summary>Knob ranges (unit-cube sampling)</summary>
      <p class="hint">Shared by every family:</p><table class="data">${B.common_knobs.map(knobRow).join("")}</table>
      ${Object.entries(B.family_knobs).filter(([, ks]) => ks.length).map(([f, ks]) => `<p class="hint">${esc(f)} ${esc(run.families[f]?.name)}:</p><table class="data">${ks.map(knobRow).join("")}</table>`).join("")}
    </details>` : ""}
  </div>`;
}

function frontStatsHtml(B: Build): string {
  const fs = B.front_stats;
  if (!fs || Object.keys(fs).length < 2) return "";
  return `<table class="data"><tr><th>front</th><th>designs</th><th>median score</th><th>best score</th><th>median cov.</th><th>best cov.</th></tr>
    ${Object.entries(fs).map(([k, v]) => `<tr><td>${esc(FRONT_LABEL[k] ?? k)}</td><td>${v.n}</td><td>${f1(v.median_score)}</td><td>${f1(v.best_score)}</td><td>${f3(v.median_cov)}</td><td>${f3(v.best_cov)}</td></tr>`).join("")}</table>
    <p class="hint">All solved designs of this build (mostly Quick tier). The A/B rows under each candidate compare the same horn with the other front at the Full tier.</p>`;
}


// ------------------------------------------------------------------ searches
function chipsHtml(tags?: SearchMeta["tags"]): string {
  if (!tags) return "";
  const out: string[] = [];
  for (const m of tags.mounts ?? []) out.push(`<em class="t-mount">${esc(MOUNT_LABEL[m] ?? m)}</em>`);
  for (const sh of tags.shapes ?? []) out.push(`<em>${esc(SHAPE_LABEL[sh] ?? sh)}</em>`);
  for (const f of tags.fronts ?? []) out.push(`<em>${esc(FRONT_LABEL[f] ?? f)}</em>`);
  for (const d of tags.drivers ?? []) out.push(`<em class="t-driver">${esc(d)}</em>`);
  for (const b of tags.box_types ?? []) out.push(`<em>${esc(b)}</em>`);
  return `<p class="tags">${out.join("")}</p>`;
}

async function renderSearches() {
  state.run = "";
  enc = null;
  history.replaceState(null, "", `${location.pathname}?view=searches`);
  const last = (r: RunEntry) => r.dates?.[r.dates.length - 1] ?? r.generated;
  const list = [...runs].sort((a, b) => last(b).localeCompare(last(a)) || runs.indexOf(b) - runs.indexOf(a));
  app.innerHTML = `${navHtml("searches")}
  <section class="fx-head"><div class="fx-title">
    <p class="eyebrow">${runs.some((r) => kindOf(r) === "enclosure") ? "Waveguide and enclosure searches" : "Waveguide searches"}</p>
    <h1>Past searches</h1>
    <p class="lede">Each search records the problem it was given (constraints), what it was allowed to vary, its budget and what limited it. Newest first.</p>
  </div></section>
  <section class="runs">${list.map(searchCard).join("")}</section>`;
  // Shortlist thumbnails need each run's library; fill them in as they arrive.
  for (const r of list) {
    const lib = await library(r.id);
    const host = app.querySelector<HTMLElement>(`[data-strip="${CSS.escape(r.id)}"]`);
    if (!lib || !host) continue;
    const rows = libRows(lib).filter((x) => x.candidate).sort((a, b) => a.build.localeCompare(b.build) || a.candidate - b.candidate);
    host.innerHTML = rows.map((x) => `<a href="?run=${esc(r.id)}&build=${esc(x.build)}&id=${esc(x.id)}" data-go title="${esc(`${lib.builds[x.build]} · #${x.candidate} ${lib.families[x.family] ?? x.family} (${x.id})`)}">${thumbHtml(lib, x, 56)}</a>`).join("");
  }
}

function searchCard(r: RunEntry): string {
  const t = r.targets;
  const dates = r.dates?.length ? r.dates.join(" – ") : r.generated;
  const budget = r.budget ?? {};
  const isEnc = kindOf(r) === "enclosure";
  const targetRow = isEnc ? `<tr><td>Target</td><td>${esc(targetText(t))}</td></tr>` : t ? `<tr><td>Target</td><td>${t.h_deg}° H × ${t.v_deg}° V over ${t.band_hz[0] / 1000}–${t.band_hz[1] / 1000} kHz</td></tr>` : "";
  const budgetRow = isEnc ? (budgetText(budget) ? `<tr><td>Budget</td><td>${esc(budgetText(budget))}</td></tr>` : "") : budget.samples_per_family ? `<tr><td>Budget</td><td>${budget.samples_per_family} samples per family (Quick) · ${budget.local_solves_per_run} local-search solves per run · ${budget.candidates ?? "?"} candidates, ≤ ${budget.max_per_family ?? 1} per family${budget.fine_mesh_scale ? ` · finalists re-solved at ${budget.fine_mesh_scale}× mesh` : ""}</td></tr>` : "";
  return `<article class="card run-card">
    <div class="run-head">
      <div>
        <p class="eyebrow">${isEnc ? "Enclosure search · " : ""}${esc(r.spec ?? r.id)} · ${esc(dates)} · ${r.n_designs ?? "?"} designs solved</p>
        <h2><a href="?run=${esc(r.id)}" data-go>${esc(r.title)}</a></h2>
        ${r.question ? `<p class="lede">${esc(r.question)}</p>` : ""}
        ${chipsHtml(r.tags)}
      </div>
      <div class="actions">
        <a class="btn primary" href="?run=${esc(r.id)}" data-go>Open search</a>
        <a class="btn" href="?view=library&run=${esc(r.id)}" data-nav>Browse in library</a>
      </div>
    </div>
    <div class="strip" data-strip="${esc(r.id)}"></div>
    <div class="two">
      <div>
        <h3>Constraints</h3>
        ${r.constraints?.length ? `<table class="data kv">${r.constraints.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>` : `<p class="hint">Not recorded.</p>`}
      </div>
      <div>
        <h3>Search limits</h3>
        ${r.limitations?.length ? `<ul class="notes">${r.limitations.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="hint">Not recorded.</p>`}
        <table class="data kv">
          ${targetRow}
          ${budgetRow}
          <tr><td>Solver</td><td>${esc(r.backend ?? "?")} · WaveOpt <code>${esc((r.waveopt_commit ?? "?").slice(0, 7))}</code></td></tr>
          ${Object.entries(r.builds_detail ?? {}).map(([k, b]) => `<tr><td>${esc(k)}</td><td><a href="?run=${esc(r.id)}&build=${esc(k)}" data-go>${esc(b.title)}</a> · ${b.n_points} designs</td></tr>`).join("")}
        </table>
      </div>
    </div>
  </article>`;
}

// ------------------------------------------------------------------ library
const lib = {
  q: "",
  run: "",
  kind: "",
  mount: "",
  shape: "",
  front: "",
  box: "",
  tier: "",
  sort: "score",
  limit: 240,
};
const KIND_LABEL: Record<string, string> = { waveguide: "Waveguides", enclosure: "Enclosures" };
// Score and error of a library row at its best tier (waveguides: coverage error in octaves; enclosures: target
// error in dB, so a mixed "least error" sort keeps the kinds apart).
const libScore = (x: LibRow) => x.full_score ?? x.score;
const libErr = (x: LibRow) => (x.kind === "enclosure" ? x.full_err ?? x.err ?? NaN : x.full_cov ?? x.cov);

async function renderLibrary() {
  state.run = "";
  enc = null;
  const q = new URLSearchParams(location.search);
  for (const k of ["q", "run", "kind", "mount", "shape", "front", "box", "tier", "sort"] as const) lib[k] = q.get(k) ?? (k === "sort" ? "score" : "");
  lib.limit = 240;
  app.innerHTML = `${navHtml("library")}<p class="fx-status">Loading the library…</p>`;
  const libs = (await Promise.all(runs.map((r) => library(r.id)))).filter((x): x is Library => !!x);
  const all = libs.flatMap(libRows);
  const byRun = new Map(libs.map((l) => [l.run, l]));
  const opts = (vals: string[], cur: string, label: (v: string) => string) => vals.map((v) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(label(v))}</option>`).join("");
  const kinds = [...new Set(all.map((x) => x.kind))].sort().reverse(); // waveguide first
  const mixed = kinds.length > 1, hasEnc = kinds.includes("enclosure");
  const uniq = (k: keyof LibRow, kind: LibRow["kind"] = "waveguide") => [...new Set(all.filter((x) => x.kind === kind).map((x) => String(x[k])))].sort();
  const wgFilters = kinds.includes("waveguide") ? `
    <select id="lmount"><option value="">Any mount</option>${opts(uniq("mount"), lib.mount, (v) => MOUNT_LABEL[v] ?? v)}</select>
    <select id="lshape"><option value="">Any mouth shape</option>${opts(uniq("shape"), lib.shape, (v) => SHAPE_LABEL[v] ?? v)}</select>
    <select id="lfront"><option value="">Any front</option>${opts(uniq("front"), lib.front, (v) => FRONT_LABEL[v] ?? v)}</select>` : "";
  app.innerHTML = `${navHtml("library")}
  <section class="fx-head"><div class="fx-title">
    <p class="eyebrow">Design library</p>
    <h1>${!hasEnc ? "Every searched waveguide" : mixed ? "Every searched design" : "Every searched enclosure"}</h1>
    <p class="lede">${all.length} designs from ${libs.length} searches. ${!hasEnc ? "Scores are Quick tier unless a Full-tier result exists. Thumbnails are the printable body from the WaveOpt geometry at publish time." : "Waveguide scores are Quick tier unless a Full-tier result exists; enclosure scores are at the highest tier each design reached (lumped screen, BEM, rescore). Thumbnails are the printable body or the cabinet preview from the WaveOpt geometry at publish time."}</p>
  </div></section>
  <section class="card lib-filters">
    <input type="search" id="lq" placeholder="Filter by id, family or build…" value="${esc(lib.q)}">
    <select id="lrun"><option value="">All searches</option>${opts(libs.map((l) => l.run), lib.run, (v) => byRun.get(v)?.title ?? v)}</select>
    ${mixed ? `<select id="lkind"><option value="">Any kind</option>${opts(kinds, lib.kind, (v) => KIND_LABEL[v] ?? v)}</select>` : ""}${wgFilters}
    ${hasEnc ? `<select id="lbox"><option value="">Any box</option>${opts(uniq("box_type", "enclosure"), lib.box, (v) => v)}</select>` : ""}
    <select id="ltier"><option value="">All designs</option><option value="full" ${lib.tier === "full" ? "selected" : ""}>Full-tier finalists</option><option value="cand" ${lib.tier === "cand" ? "selected" : ""}>Shortlisted candidates</option></select>
    <select id="lsort">${opts(["score", "cov", "newest", "size"], lib.sort, (v) => ({ score: "Best score", cov: !hasEnc ? "Least coverage error" : mixed ? "Least coverage or target error" : "Least target error", newest: "Newest search", size: !hasEnc ? "Largest mouth" : mixed ? "Largest front" : "Largest baffle" })[v]!)}</select>
    <span class="dim" id="lcount"></span>
  </section>
  <section class="lib" id="lib"></section>`;
  const bind = (id: string, key: keyof typeof lib) => {
    const el = $<HTMLInputElement>(id);
    if (!el) return; // a filter of a kind no published run has
    el.addEventListener(el.tagName === "INPUT" ? "input" : "change", () => {
      (lib as any)[key] = el.value;
      lib.limit = 240;
      paint();
    });
  };
  bind("#lq", "q"); bind("#lrun", "run"); bind("#lkind", "kind"); bind("#lmount", "mount"); bind("#lshape", "shape"); bind("#lfront", "front"); bind("#lbox", "box"); bind("#ltier", "tier"); bind("#lsort", "sort");
  const order = new Map(runs.map((r, i) => [r.id, i]));
  const paint = () => {
    const q = new URLSearchParams({ view: "library" });
    for (const k of ["q", "run", "kind", "mount", "shape", "front", "box", "tier"] as const) if (lib[k]) q.set(k, lib[k]);
    if (lib.sort !== "score") q.set("sort", lib.sort);
    history.replaceState(null, "", `${location.pathname}?${q}`);
    const needle = lib.q.trim().toLowerCase();
    const rows = all.filter((x) => (!lib.run || x.run === lib.run) && (!lib.kind || x.kind === lib.kind) && (!lib.mount || x.mount === lib.mount) && (!lib.shape || x.shape === lib.shape)
      && (!lib.front || x.front === lib.front) && (!lib.box || x.box_type === lib.box) && (!lib.tier || (lib.tier === "full" ? x.full_score != null : x.candidate > 0))
      && (!needle || `${x.id} ${x.family} ${byRun.get(x.run)?.families[x.family] ?? ""} ${byRun.get(x.run)?.builds[x.build] ?? ""}`.toLowerCase().includes(needle)));
    const sc = libScore;
    const cmp: Record<string, (a: LibRow, b: LibRow) => number> = {
      score: (a, b) => sc(b) - sc(a),
      cov: (a, b) => (a.kind === b.kind ? libErr(a) - libErr(b) : a.kind === "waveguide" ? -1 : 1),
      newest: (a, b) => (order.get(b.run)! - order.get(a.run)!) || sc(b) - sc(a),
      size: (a, b) => b.w * b.hgt - a.w * a.hgt,
    };
    rows.sort(cmp[lib.sort] ?? cmp.score);
    $("#lcount").textContent = `${rows.length} of ${all.length}`;
    const shown = rows.slice(0, lib.limit);
    $("#lib").innerHTML = shown.map((x) => libItem(x, byRun.get(x.run)!)).join("")
      + (rows.length > shown.length ? `<button class="btn more" id="lmore">Show ${Math.min(240, rows.length - shown.length)} more</button>` : "")
      + (rows.length ? "" : `<p class="fx-status">No designs match.</p>`);
    $("#lmore")?.addEventListener("click", () => {
      lib.limit += 240;
      paint();
    });
  };
  paint();
}

function libItem(x: LibRow, l: Library): string {
  if (x.kind === "enclosure") return encLibItem(x, l);
  const full = x.full_score != null;
  const frontTxt = x.front === "lip" ? `rolled lip R${f0(x.front_mm)}` : `flange ${f0(x.front_mm)} mm`;
  return `<a class="lib-item" href="?run=${esc(x.run)}&build=${esc(x.build)}&id=${esc(x.id)}" data-go>
    ${thumbHtml(l, x)}
    <span class="li-main">
      <span class="li-name">${esc(l.families[x.family] ?? x.family)}${x.candidate ? ` <em class="accent">#${x.candidate}</em>` : ""}</span>
      <span class="li-sub">${esc(x.id)} · ${esc(l.run)} · ${esc(l.builds[x.build] ?? x.build)}</span>
      <span class="li-tags"><em>${esc(SHAPE_LABEL[x.shape] ?? x.shape)}</em><em>${esc(frontTxt)}</em><em class="t-mount">${esc(MOUNT_LABEL[x.mount] ?? x.mount)}</em>${x.organic ? "<em>organic</em>" : ""}</span>
    </span>
    <span class="li-num"><b>${f1(full ? x.full_score : x.score)}</b><small>${full ? "Full" : "Quick"} score</small></span>
    <span class="li-num"><b>${f3(full ? x.full_cov : x.cov)}</b><small>cov. error, oct</small></span>
    <span class="li-num"><b>${f0(x.h)}° × ${f0(x.v)}°</b><small>mean H × V</small></span>
    <span class="li-num"><b>${f0(x.w)} × ${f0(x.hgt)} × ${f0(x.depth)}</b><small>mouth W × H, depth mm</small></span>
  </a>`;
}

function encLibItem(x: LibRow, l: Library): string {
  const full = x.full_score != null;
  const box = boxSummary({ box: { type: x.box_type, port: x.box_type === "vented" ? { count: x.port_count, shape: { diameter: x.port_d } } : null }, structure: { braces: Array(x.braces ?? 0).fill(0) } });
  return `<a class="lib-item" href="?run=${esc(x.run)}&build=${esc(x.build)}&id=${esc(x.id)}" data-go>
    ${thumbHtml(l, x)}
    <span class="li-main">
      <span class="li-name">${esc(l.families[x.family] ?? x.family)}${x.candidate ? ` <em class="accent">#${x.candidate}</em>` : ""}</span>
      <span class="li-sub">${esc(x.id)} · ${esc(l.run)} · ${esc(l.builds[x.build] ?? x.build)}</span>
      <span class="li-tags"><em class="t-mount">enclosure</em><em>${esc(box)}</em><em>${x.n_drivers ?? "?"} drivers</em>${x.fill && x.fill !== "none" ? `<em>${esc(x.fill)} fill</em>` : ""}</span>
    </span>
    <span class="li-num"><b>${f1(full ? x.full_score : x.score)}</b><small>score, ${esc(full ? "rescore" : x.tier === "lumped" ? "lumped screen" : x.tier ?? "")}</small></span>
    <span class="li-num"><b>${(full ? x.full_err : x.err)?.toFixed(2) ?? "–"}</b><small>target error, dB</small></span>
    <span class="li-num"><b>F3 ${f0(x.f3)} · Vb ${f1(x.vb)}</b><small>Hz (lumped) · L</small></span>
    <span class="li-num"><b>${f0(x.w)} × ${f0(x.hgt)} × ${f0(x.depth)}</b><small>cabinet W × H × D mm</small></span>
  </a>`;
}

// ------------------------------------------------------------------ page
async function render() {
  const B = run.builds[state.build];
  const pts = await points();
  const prov = run.provenance ?? {};
  const entry = runs.find((r) => r.id === state.run);
  const lb = await library(state.run);
  const lrows = new Map((lb ? libRows(lb) : []).filter((x) => x.build === state.build).map((x) => [x.id, x]));
  candThumb = (id) => thumbHtml(lb, lrows.get(id), 40);
  app.innerHTML = `${navHtml("run")}
  <section class="fx-head">
    <div class="fx-title">
      <p class="eyebrow">Waveguide search${runs.length > 1 ? ` · <select id="run">${runs.map((r) => `<option value="${esc(r.id)}" ${r.id === state.run ? "selected" : ""}>${esc(r.title)}</option>`).join("")}</select>` : ""}</p>
      <h1>${esc(run.title)}</h1>
      <p class="lede">${ledeHtml()}</p>
      <p class="meta">Solved with WaveOpt <code>${esc((prov.waveopt_commit ?? "?").slice(0, 7))}</code> · ${esc(prov.backend_detail ?? prov.backend ?? "")} · published ${esc(run.generated)}</p>
    </div>
    <div class="fx-tabs" role="tablist">${Object.entries(run.builds).map(([k, b]) => `<button role="tab" data-build="${k}" aria-selected="${k === state.build}">${esc(b.title)}</button>`).join("")}</div>
  </section>
  ${(run.notes ?? entry?.notes ?? []).length ? `<section class="fx-note">${(run.notes ?? entry?.notes ?? []).map((n) => `<p>${esc(n)}</p>`).join("")}</section>` : ""}
  <section class="fx-grid">
    <div class="fx-col">
      <div class="card">
        <h2>Trade-off <span class="dim">· ${B.n_points} designs solved</span></h2>
        ${B.front_stats && Object.keys(B.front_stats).length > 1 ? `<div class="chips" id="fronts">${Object.keys(B.front_stats).map((k) => `<button class="chip" data-front="${k}" aria-pressed="${state.fronts.has(k)}">${esc(FRONT_LABEL[k] ?? k)}</button>`).join("")}</div>` : ""}
        <div class="chips" id="fams">${Object.keys(B.sampling).map((k) => `<button class="chip" data-fam="${k}" aria-pressed="${state.families.has(k)}" title="${esc(run.families[k]?.blurb)}">${esc(k)} <span>${esc(run.families[k]?.name)}</span></button>`).join("")}</div>
        <div id="scatter" class="chart"></div>
        <div class="legend">
          <span><i class="dot" style="background:${SAMPLE}"></i>screened sample (Quick)</span>
          <span><i class="dot ring" style="border-color:${LOCAL}"></i>local-search step (Quick)</span>
          <span><i class="dot" style="background:${FINALIST}"></i>finalist (Full)</span>
          <span><i class="dot" style="background:${CANDIDATE}"></i>candidate (Full), by rank</span>
        </div>
        <p class="hint">Up is a better WaveOpt score; left is closer to the coverage target. Click any point to inspect it and open it in the modeller.</p>
        ${frontStatsHtml(B)}
      </div>
      <div class="card">
        <h2>Shortlist</h2>
        <p class="hint">${esc(B.rule)}</p>
        <div class="cands">${B.candidates.map(candCard).join("")}</div>
      </div>
      ${searchCardHtml()}
      <div class="card">
        <h2>Assumptions</h2>
        <ul class="notes">${B.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
        <details><summary>Sampling, local search and BEAT mesh repairs</summary>
          <table class="data"><tr><th>family</th><th>drawn</th><th>valid</th><th>rejections</th></tr>
          ${Object.entries(B.sampling).map(([k, s]) => `<tr><td>${esc(k)} ${esc(run.families[k]?.name)}</td><td>${s.drawn}</td><td>${s.valid}</td><td>${esc(Object.entries(s.rejections).map(([r, n]) => `${r} ${n}`).join(", ") || "none")}</td></tr>`).join("")}</table>
          <table class="data"><tr><th>local run</th><th>start → best</th><th>objective</th><th>solves</th></tr>
          ${Object.entries(B.localsearch).flatMap(([k, rs]) => rs.map((r) => `<tr><td>${esc(k)} · ${esc(r.kind)}</td><td><a href="#" data-id="${esc(r.start)}">${esc(r.start)}</a> → ${r.best === r.start ? "unchanged" : `<a href="#" data-id="${esc(r.best)}">${esc(r.best)}</a>`}</td><td>${f3(r.start_objective)} → ${f3(r.best_objective)}</td><td>${r.solves}</td></tr>`)).join("")}</table>
          <p class="hint">${B.mesh_repairs} BEAT solves needed the duplicate-vertex mesh repair (fixed upstream since).</p>
        </details>
      </div>
      ${run.reference ? referenceCard() : ""}
    </div>
    <div class="fx-col" id="inspector"></div>
  </section>`;

  $("#run")?.addEventListener("change", (e) => loadRun((e.target as HTMLSelectElement).value));
  app.querySelectorAll<HTMLButtonElement>("[data-front]").forEach((b) => (b.onclick = () => {
    const k = b.dataset.front!;
    if (state.fronts.has(k) && state.fronts.size > 1) state.fronts.delete(k);
    else state.fronts.add(k);
    app.querySelectorAll<HTMLButtonElement>("[data-front]").forEach((c) => c.setAttribute("aria-pressed", String(state.fronts.has(c.dataset.front!))));
    scatter(B, pts);
  }));
  app.querySelectorAll<HTMLButtonElement>("[data-build]").forEach((b) => (b.onclick = async () => {
    state.build = b.dataset.build!;
    state.families = new Set(Object.keys(run.builds[state.build].sampling));
    state.fronts = new Set(Object.keys(run.builds[state.build].front_stats ?? { flange: 1 }));
    state.id = run.builds[state.build].candidates[0]?.id ?? "";
    await render();
  }));
  app.querySelectorAll<HTMLButtonElement>("[data-fam]").forEach((b) => (b.onclick = () => {
    const k = b.dataset.fam!;
    if (state.families.has(k) && state.families.size === Object.keys(B.sampling).length) state.families = new Set([k]);
    else if (state.families.has(k)) state.families.delete(k);
    else state.families.add(k);
    if (!state.families.size) state.families = new Set(Object.keys(B.sampling));
    app.querySelectorAll<HTMLButtonElement>("[data-fam]").forEach((c) => c.setAttribute("aria-pressed", String(state.families.has(c.dataset.fam!))));
    scatter(B, pts);
  }));
  scatter(B, pts);
  inspect();
}

let candThumb: (id: string) => string = () => "";

function candCard(c: Candidate): string {
  const cov = c.full.coverage;
  return `<button class="cand" data-id="${esc(c.id)}" aria-pressed="${c.id === state.id}">
    <span class="cand-top"><span class="rank">#${c.rank}</span>${candThumb(c.id)}</span>
    <span class="name">${esc(run.families[c.family]?.name ?? c.family)}</span>
    <span class="kv"><b>${f1(c.score)}</b> score · <b>${f3(c.coverage_error_oct)}</b> oct · ${f0(cov.h.geo_mean_deg)}°×${f0(cov.v.geo_mean_deg)}°</span>
    <span class="tags">${c.pareto ? `<em>Pareto</em>` : ""}${c.unmet.length ? `<em class="warn">${c.unmet.length} target unmet</em>` : ""}${c.design.organic?.enabled ? `<em>organic</em>` : ""}${c.design.faceplate?.style === "roundover" ? `<em>rolled lip</em>` : ""}</span>
  </button>`;
}

function select(id: string) {
  if (enc) {
    enc.select(id);
    return;
  }
  state.id = id;
  app.querySelectorAll<HTMLElement>(".cand").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.id === id)));
  scatter(run.builds[state.build], pointsCache.get(`${state.run}/${state.build}`)!);
  inspect();
  if (innerWidth < 1100) $("#inspector").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ------------------------------------------------------------------ scatter
function scatter(B: Build, pts: Point[]) {
  const host = $("#scatter");
  host.replaceChildren();
  const NS = "http://www.w3.org/2000/svg";
  const W = host.clientWidth || 560, H = 320, m = { l: 40, r: 12, t: 12, b: 30 };
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("height", String(H));
  host.appendChild(svg);
  const el = (tag: string, a: Record<string, string | number>, parent: Element = svg) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(a)) e.setAttribute(k, String(v));
    parent.appendChild(e);
    return e;
  };
  const txt = (x: number, y: number, s: string, a: Record<string, string | number> = {}) => {
    const t = el("text", { x, y, fill: "#898781", "font-size": 11, ...a });
    t.textContent = s;
  };
  const byId = new Map(pts.map((p) => [p.id, p]));
  const frontOk = (id: string, d?: Design) => {
    const des = d ?? byId.get(id)?.design;
    return !des || state.fronts.size === 0 || state.fronts.has(frontOf(des));
  };
  const vis = (fam: string, id = "", d?: Design) => state.families.has(fam) && frontOk(id, d);
  const fin = B.finalists;
  const all = [...pts.map((p) => [p.cov, p.score]), ...fin.map((f) => [f.full.coverage.error_oct, f.full.score])];
  const xmax = Math.max(...all.map((p) => p[0])) * 1.04;
  const ymin = Math.floor(Math.min(...all.map((p) => p[1])) / 10) * 10;
  const x = (v: number) => m.l + (v / xmax) * (W - m.l - m.r);
  const y = (v: number) => m.t + (1 - (v - ymin) / (100 - ymin)) * (H - m.t - m.b);
  for (let v = ymin; v <= 100; v += 10) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "#2c2c2a" });
    txt(m.l - 6, y(v) + 3.5, String(v), { "text-anchor": "end" });
  }
  const step = xmax > 0.6 ? 0.1 : 0.05;
  for (let v = 0; v <= xmax + 1e-9; v += step) {
    el("line", { x1: x(v), x2: x(v), y1: m.t, y2: H - m.b, stroke: "#2c2c2a" });
    txt(x(v), H - m.b + 14, v.toFixed(2), { "text-anchor": "middle" });
  }
  txt(W - m.r, H - 3, "coverage error (octaves RMS) →", { "text-anchor": "end" });
  txt(m.l + 4, m.t + 10, "score ↑");
  const tt = document.createElement("div");
  tt.className = "tooltip";
  tt.hidden = true;
  host.appendChild(tt);
  const dot = (cx: number, cy: number, r: number, fill: string, stroke: string, id: string, label: string) => {
    el("circle", { cx, cy, r, fill, stroke, "stroke-width": stroke === "none" ? 0 : 1.5 });
    const hit = el("circle", { cx, cy, r: Math.max(r + 3, 7), fill: "transparent", style: "cursor:pointer" });
    hit.addEventListener("pointermove", (e: Event) => {
      const ev = e as PointerEvent, rect = host.getBoundingClientRect();
      tt.textContent = label;
      tt.hidden = false;
      tt.style.left = `${Math.min(rect.width - 220, ev.clientX - rect.left + 12)}px`;
      tt.style.top = `${ev.clientY - rect.top + 12}px`;
    });
    hit.addEventListener("pointerleave", () => (tt.hidden = true));
    hit.addEventListener("click", () => select(id));
  };
  const finIds = new Set(fin.map((f) => f.id));
  const candIds = new Set(B.candidates.map((c) => c.id));
  for (const p of pts) {
    if (!vis(p.family, p.id, p.design) || finIds.has(p.id)) continue;
    const local = p.origin !== "sample";
    dot(x(p.cov), y(p.score), 2.6, local ? "none" : SAMPLE, local ? LOCAL : "none", p.id,
      `${p.id}${local ? " · local search" : ""}\n${run.families[p.family]?.name}\nQuick ${f1(p.score)} · ${f3(p.cov)} oct`);
  }
  for (const f of fin) {
    if (!vis(f.family, f.id) || candIds.has(f.id)) continue;
    dot(x(f.full.coverage.error_oct), y(f.full.score), 4.5, FINALIST, "#0d0d0d", f.id,
      `${f.id} · finalist${f.pareto ? " · Pareto" : ""}\n${run.families[f.family]?.name}\nFull ${f1(f.full.score)} · ${f3(f.full.coverage.error_oct)} oct`);
  }
  const labels: { x: number; y: number; s: string }[] = [];
  for (const c of B.candidates) {
    if (!vis(c.family, c.id, c.design)) continue;
    const cx = x(c.coverage_error_oct), cy = y(c.score);
    dot(cx, cy, 5.5, CANDIDATE, "#0d0d0d", c.id, `#${c.rank} ${c.id}\n${run.families[c.family]?.name}\nFull ${f1(c.score)} · ${f3(c.coverage_error_oct)} oct`);
    labels.push({ x: cx + 8, y: cy + 4, s: `#${c.rank}` });
  }
  labels.sort((a, b) => a.y - b.y).forEach((l, i, ls) => {
    if (i && l.y - ls[i - 1].y < 11 && Math.abs(l.x - ls[i - 1].x) < 26) l.y = ls[i - 1].y + 11;
    txt(l.x, l.y, l.s, { fill: "#ffffff" });
  });
  // Selected design: a white ring wherever it sits.
  const sel = selected();
  if (sel) {
    const [cv, sc] = sel.full ? [sel.full.coverage.error_oct, sel.full.score] : [sel.point!.cov, sel.point!.score];
    el("circle", { cx: x(cv), cy: y(sc), r: 9, fill: "none", stroke: "#ffffff", "stroke-width": 1.5, "pointer-events": "none" });
  }
}

// ------------------------------------------------------------------ inspector
interface Selected {
  id: string;
  family: string;
  design: Design;
  cand?: Candidate;
  fin?: Finalist;
  point?: Point;
  full?: Curves;
}

function selected(): Selected | null {
  const B = run.builds[state.build];
  const pts = pointsCache.get(`${state.run}/${state.build}`) ?? [];
  const cand = B.candidates.find((c) => c.id === state.id);
  const fin = B.finalists.find((f) => f.id === state.id);
  const point = pts.find((p) => p.id === state.id);
  const design = cand?.design ?? point?.design;
  if (!design) return null;
  return { id: state.id, family: cand?.family ?? fin?.family ?? point!.family, design, cand, fin, point, full: cand?.full ?? fin?.full };
}

function inspect() {
  syncUrl();
  const host = $("#inspector");
  const s = selected();
  if (!s) {
    host.innerHTML = `<div class="card"><p class="hint">Pick a point or a candidate.</p></div>`;
    return;
  }
  const c = s.cand;
  const cov = s.full?.coverage;
  const quick = s.point;
  const badges = [
    c ? `<em class="accent">Candidate #${c.rank}</em>` : "",
    s.fin || c ? `<em>Full-tier finalist</em>` : "",
    (c?.pareto ?? s.fin?.pareto) ? `<em>Pareto front</em>` : "",
    quick && quick.origin !== "sample" ? `<em>${esc(quick.origin.replace("-", " search, "))}-leaning</em>` : "",
    s.design.organic?.enabled ? `<em>organic</em>` : "",
  ].join("");
  host.innerHTML = `
  <div class="card insp">
    <div class="insp-head">
      <div><p class="eyebrow">${esc(run.families[s.family]?.name ?? s.family)}</p><h2>${esc(s.id)}</h2><p class="badges">${badges}</p></div>
      <div class="actions">
        <a class="btn primary" href="${studioUrl(s.design)}" target="_blank" rel="noopener">Open in waveguide modeller ↗</a>
        <button class="btn" id="copy">Copy design JSON</button>
        <button class="btn" id="dl">Download</button>
      </div>
    </div>
    <div class="viewer-wrap"><div id="view"></div>
      <div class="seg" id="views"><button data-v="whole" aria-pressed="true">Whole</button><button data-v="halves">Halves</button><button data-v="section">Section</button></div>
      <p class="view-note">Printable body from the current WaveOpt geometry. <span id="view-info"></span></p>
    </div>
    <dl class="stats">
      ${s.full ? `<div><dt>Score (Full)</dt><dd>${f1(s.full.score)} <small>${esc(s.full.verdict ?? "")}</small></dd></div>` : ""}
      ${quick ? `<div><dt>Score (Quick)</dt><dd>${f1(quick.score)}</dd></div>` : c ? `<div><dt>Score (Quick)</dt><dd>${f1(c.quick.score)}</dd></div>` : ""}
      <div><dt>Coverage error</dt><dd>${f3(cov?.error_oct ?? quick?.cov)} <small>oct${cov ? " Full" : " Quick"}</small></dd></div>
      <div><dt>Mean H × V</dt><dd>${f0(cov?.h.geo_mean_deg ?? quick?.geo[0])}° × ${f0(cov?.v.geo_mean_deg ?? quick?.geo[1])}°</dd></div>
      ${c ? `<div><dt>Casting W×H×D</dt><dd>${c.checks.size_mm.map(f0).join(" × ")} <small>mm</small></dd></div>` : `<div><dt>Mouth W×H, depth</dt><dd>${f0(s.design.rim.width)} × ${f0(s.design.rim.height)}, ${f0(s.design.depth)} <small>mm</small></dd></div>`}
    </dl>
    <h3>−6 dB beamwidth <span class="dim">${s.full ? "Full tier" : "Quick tier"}</span></h3>
    <div id="bw" class="chart"></div>
    ${c?.full.norm_h ? `
      <h3>Polars <span class="dim">normalised to on-axis</span></h3>
      <div class="freq"><input type="range" id="fsel" min="0" max="${c.full.freqs.length - 1}" value="${nearest(c.full.freqs, state.freq)}"><output id="fout"></output></div>
      <div class="polars"><div id="polar" class="chart"></div><div><div id="isoH" class="chart"></div><div id="isoV" class="chart"></div><div id="isoLeg"></div></div></div>` : ""}
    ${c ? candidateDetails(c) : ""}
    ${s.full ? notes(s.full) : ""}
    <details class="params" ${c ? "" : "open"}><summary>Design parameters</summary>${paramTable(s.design)}</details>
  </div>`;
  $("#copy", host).onclick = async () => {
    await navigator.clipboard.writeText(JSON.stringify(s.design, null, 2));
    ($("#copy", host) as HTMLButtonElement).textContent = "Copied";
  };
  $("#dl", host).onclick = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(s.design, null, 2)], { type: "application/json" }));
    a.download = `${s.id}.json`;
    a.click();
  };
  beamwidth(s);
  if (c?.full.norm_h) {
    const fsel = $<HTMLInputElement>("#fsel");
    const upd = () => {
      const i = +fsel.value;
      state.freq = c.full.freqs[i];
      $("#fout").textContent = `${fmtHz(c.full.freqs[i])} Hz · ${f0(c.full.beamwidth_h[i])}° H / ${f0(c.full.beamwidth_v[i])}° V`;
      const pick = (rows: number[][]) => c.full.angles!.map((a, j) => [a, rows[i][j]] as [number, number]);
      polarChart($("#polar"), c.full.angles!, [
        { name: "Horizontal", color: H_COLOR, points: pick(c.full.norm_h!) },
        { name: "Vertical", color: V_COLOR, points: pick(c.full.norm_v!) },
      ]);
    };
    fsel.oninput = upd;
    upd();
    heatmap($("#isoH"), c.full.freqs, c.full.angles!, c.full.norm_h!, { height: 130, angleLimit: 90 });
    heatmap($("#isoV"), c.full.freqs, c.full.angles!, c.full.norm_v!, { height: 130, angleLimit: 90 });
    heatLegend($("#isoLeg"));
  }
  view3d(s.design);
}

function nearest(arr: number[], x: number): number {
  let b = 0;
  arr.forEach((v, i) => { if (Math.abs(Math.log(v / x)) < Math.abs(Math.log(arr[b] / x))) b = i; });
  return b;
}

function beamwidth(s: Selected) {
  const src = s.full ?? (s.point as unknown as Curves);
  const series: Series[] = [
    { name: "H", color: H_COLOR, points: src.freqs.map((f, i) => [f, src.beamwidth_h[i]]) },
    { name: "V", color: V_COLOR, points: src.freqs.map((f, i) => [f, src.beamwidth_v[i]]) },
  ];
  const xc = s.cand?.crosscheck ?? {};
  const real = xc.real_position_full;
  if (real) {
    series.push({ name: "H at real tweeter height", color: H_COLOR, dash: "5 4", emphasis: "ref", points: real.freqs.map((f, i) => [f, real.beamwidth_h[i]]) });
    series.push({ name: "V at real tweeter height", color: V_COLOR, dash: "5 4", emphasis: "ref", points: real.freqs.map((f, i) => [f, real.beamwidth_v[i]]) });
  } else if (xc.rust_full || xc.fine_full) {
    const r = (xc.rust_full ?? xc.fine_full)!;
    const label = xc.rust_full ? "horn-bem" : `finer mesh ×${r.mesh_scale ?? ""}`;
    series.push({ name: `H ${label}`, color: H_COLOR, dash: "2 3", emphasis: "ref", points: r.freqs.map((f, i) => [f, r.beamwidth_h[i]]) });
    series.push({ name: `V ${label}`, color: V_COLOR, dash: "2 3", emphasis: "ref", points: r.freqs.map((f, i) => [f, r.beamwidth_v[i]]) });
  }
  lineChart($("#bw"), series, {
    height: 220, yDomain: [0, 200], yUnit: "°", yDigits: 0, xDomain: [250, 20000],
    hlines: [{ y: run.targets.h_deg, label: `H target ${run.targets.h_deg}°`, color: H_COLOR }, { y: run.targets.v_deg, label: `V target ${run.targets.v_deg}°`, color: V_COLOR }],
  });
}

function notes(c: Curves): string {
  if (!c.notes_good?.length && !c.notes_bad?.length) return "";
  return `<ul class="notes">${(c.notes_good ?? []).map((n) => `<li class="good">${esc(n)}</li>`).join("")}${(c.notes_bad ?? []).map((n) => `<li class="bad">${esc(n)}</li>`).join("")}</ul>`;
}

function candidateDetails(c: Candidate): string {
  const k = c.checks;
  const cov = c.full.coverage;
  const sub = c.full.subscores ?? {};
  const W: Record<string, number> = { pattern_control: 25, constant_directivity: 25, lobing: 20, di_smoothness: 15, impedance: 15 };
  const xc = c.crosscheck ?? {};
  const ref = c.refinement;
  const refRows = (ref?.lines ?? []).filter((l) => l.type === "refinement");
  const refSum = (ref?.lines ?? []).find((l) => l.type === "summary");
  const mould = k.mould;
  const checks: [string, boolean][] = [
    ...(k.bounds_ok !== undefined ? [["casting bounds", !!k.bounds_ok] as [string, boolean]] : []),
    ...(mould ? [[`quadrant mould fits ${mould.envelope?.bed_mm?.slice(0, 2).join(" × ") ?? "the"} bed${mould.built ? "" : " (envelope; lip not exportable yet)"}`, !!mould.fits] as [string, boolean]] : []),
    ...(mould?.release ? [["mould releases (no locked part)", !Object.values(mould.release as Record<string, { locked: boolean }>).some((r) => r.locked)] as [string, boolean]] : []),
    ["watertight", Object.values(k.watertight ?? {}).every(Boolean)],
    ["one body per half", k.components?.upper === 1 && k.components?.lower === 1],
    [`halves identical by 180° (${(k.c2_halves_mismatch_rel ?? 0).toExponential(1)})`, (k.c2_halves_mismatch_rel ?? 1) < 0.01],
  ];
  return `
  <div class="two">
    <div>
      <h3>Scores</h3>
      <table class="data">${Object.keys(W).map((s) => `<tr><td>${s.replace(/_/g, " ")}</td><td>${f1((sub[s] ?? 0) * W[s])} / ${W[s]}</td></tr>`).join("")}
      <tr><td>H / V within ±20%</td><td>${f0(100 * cov.h.within_20pct)}% / ${f0(100 * cov.v.within_20pct)}%</td></tr>
      <tr><td>H / V range in band</td><td>${f0(cov.h.min_deg)}–${f0(cov.h.max_deg)}° / ${f0(cov.v.min_deg)}–${f0(cov.v.max_deg)}°</td></tr></table>
      ${Object.keys(xc).length ? `<h3>Cross-checks <span class="dim">Full tier</span></h3><table class="data">
        <tr><th></th><th>score</th><th>cov.</th></tr>
        <tr><td>search (${esc(run.provenance?.backend ?? "")})</td><td>${f1(c.full.score)}</td><td>${f3(cov.error_oct)}</td></tr>
        ${xc.rust_full ? `<tr><td>horn-bem (local)</td><td>${f1(xc.rust_full.score)}</td><td>${f3(xc.rust_full.coverage.error_oct)}</td></tr>` : ""}
        ${xc.fine_full ? `<tr><td>finer mesh (×${xc.fine_full.mesh_scale})</td><td>${f1(xc.fine_full.score)}</td><td>${f3(xc.fine_full.coverage.error_oct)}</td></tr>` : ""}
        ${xc.real_position_full ? `<tr><td>real tweeter height</td><td>${f1(xc.real_position_full.score)}</td><td>${f3(xc.real_position_full.coverage.error_oct)}</td></tr>` : ""}
      </table>` : ""}
    </div>
    <div>
      <h3>Casting</h3>
      <table class="data">
        <tr><td>Mouth W × H</td><td>${f1(c.design.rim.width)} × ${f1(c.design.rim.height)} mm</td></tr>
        <tr><td>Depth + rear</td><td>${f1(c.design.depth)} + ${f1(k.size_mm[2] - c.design.depth)} mm${k.depth_cap_mm ? ` (cap ${f0(k.depth_cap_mm)})` : ""}</td></tr>
        <tr><td>Casting W × H × D</td><td>${(k.size_mm ?? []).map(f0).join(" × ")} mm</td></tr>
        ${mould ? `<tr><td>Mould quadrant</td><td>${mould.envelope.quad_mm.map(f0).join(" × ")} mm · core quarter ${f0(mould.envelope.core_mm[2])} mm tall · ${f1(mould.envelope.spare_mm)} mm spare</td></tr>` : `<tr><td>Half W × H × D</td><td>${(k.half_size_mm?.upper ?? []).map(f0).join(" × ")} mm</td></tr>`}
        ${mould?.tpu_g ? `<tr><td>TPU (est.)</td><td>${(mould.tpu_g / 1000).toFixed(1)} kg for the 8 mould parts</td></tr>` : ""}
        <tr><td>Concrete</td><td>${f1(k.volume_cm3?.full)} cm³ · ${k.est_concrete_kg} kg</td></tr>
        ${k.cabinet ? `<tr><td>Baffle pocket</td><td>${k.cabinet.pocket_mm.map(f1).join(" × ")} mm</td></tr><tr><td>Screw ledge W / H</td><td class="${k.cabinet.screw_ledge_ok ? "" : "warn"}">${k.cabinet.screw_ledge_mm.map(f1).join(" / ")} mm</td></tr>` : ""}
      </table>
      <p class="checks">${checks.map(([s, ok]) => `<span class="${ok ? "good" : "bad"}">${ok ? "✓" : "✗"} ${esc(s)}</span>`).join("")}</p>
      ${ref ? `<h3>Mesh refinement <span class="dim">horn-bem f64, ${esc(ref.tier)} × ${ref.scales.join(" → ")}</span></h3>
        <p class="hint">${refSum ? (refSum.within_tolerances ? `<span class="good">All steps within 2% / 2% / 2°.</span>` : `<span class="bad">Some steps exceed 2% pressure / 2% impedance / 2° beamwidth.</span>`) : "Incomplete."}</p>
        <table class="data"><tr><th>step · f</th><th>Δp</th><th>ΔZ</th><th>Δbw</th></tr>${refRows.map((x) => `<tr class="${x.within_tolerances ? "" : "warn"}"><td>${x.from_scale}→${x.to_scale} · ${fmtHz(x.frequency_hz)}</td><td>${f1(100 * x.complex_pressure_relative_l2)}%</td><td>${f1(100 * x.complex_impedance_relative_error)}%</td><td>${f1(Math.max(x.beamwidth_change_deg.h, x.beamwidth_change_deg.v))}°</td></tr>`).join("")}</table>` : ""}
    </div>
  </div>
  ${frontPairHtml(c)}
  ${mould?.note ? `<p class="hint">${esc(mould.note)}</p>` : ""}
  ${c.unmet.length ? `<ul class="notes">${c.unmet.map((u) => `<li class="bad">${esc(u)}</li>`).join("")}</ul>` : ""}
  <p class="hint">Why a finalist: ${esc(c.why)}.</p>`;
}

function frontPairHtml(c: Candidate): string {
  const fp = c.frontpair;
  if (!fp) return "";
  const a = fp.alt, ac = a.coverage, cc = c.full.coverage;
  const desc = (d: Design) => d.faceplate.style === "roundover" ? `rolled lip R${f0(d.faceplate.lip_radius)}` : `flange ${f0(d.faceplate.margin)} mm`;
  return `<h3>Front A/B <span class="dim">same horn, other front, Full tier</span></h3>
  <table class="data"><tr><th>front</th><th>score</th><th>cov.</th><th>mean H × V</th><th></th></tr>
    <tr><td>${esc(desc(c.design))} (this design)</td><td>${f1(c.full.score)}</td><td>${f3(cc.error_oct)}</td><td>${f0(cc.h.geo_mean_deg)}° × ${f0(cc.v.geo_mean_deg)}°</td><td></td></tr>
    <tr><td>${esc(desc(fp.alt_design))}</td><td>${f1(a.score)} <small class="${a.score >= c.full.score ? "good" : "bad"}">${a.score >= c.full.score ? "+" : ""}${f1(a.score - c.full.score)}</small></td><td>${f3(ac.error_oct)}</td><td>${f0(ac.h.geo_mean_deg)}° × ${f0(ac.v.geo_mean_deg)}°</td><td><a href="${studioUrl(fp.alt_design)}" target="_blank" rel="noopener">open ↗</a></td></tr>
  </table>${fp.alt_rejected?.length ? `<p class="hint warn">The alternative breaks a search rule: ${esc(fp.alt_rejected.join("; "))}</p>` : ""}`;
}

function paramTable(d: Design): string {
  const p = d.profile ?? {};
  const rows: [string, string][] = [
    ["Rim", `${SHAPE_LABEL[d.rim.shape] ?? d.rim.shape} ${f1(d.rim.width)} × ${f1(d.rim.height)} mm${d.rim.shape === "rectangle" ? ` · corner ${f1(d.rim.corner_radius)}` : d.rim.shape === "superellipse" ? ` · n ${f1(d.rim.exponent)}` : ""}`],
    ["Depth", `${f1(d.depth)} mm`],
    ["Throat", `${f1(d.throat.diameter)} mm · ${f1(d.throat.angle_deg)}°`],
    ["Profile", `guide ${(p.guide_fraction ?? 0).toFixed(3)} · k ${f3(p.os_k)} · s ${f3(p.term_s)} (+${f3(p.term_s_hv)} H) · n ${f1(p.term_n)}`],
    ["Morph rate", f1(d.morph?.rate)],
  ];
  const keele = [
    p.coverage_mode === "manual" && p.v_skew_deg ? `V skew ${f1(p.v_skew_deg)}°` : "",
    p.coverage_mode === "manual" && p.h_taper_deg ? `H taper ${f1(p.h_taper_deg)}°` : "",
    d.rim.offset_y ? `mouth offset ${f1(d.rim.offset_y)} mm` : "",
  ].filter(Boolean);
  if (keele.length) rows.push(["Defined coverage", keele.join(" · ")]);
  for (const [i, c] of (d.creases ?? []).entries()) rows.push([`Crease ${i + 1}`, `${c.kind} ×${c.harmonic} · ${f1(c.amplitude_deg)}° · sharp ${f1(c.sharpness)}${d.crease_twist_deg ? ` · twist ${f1(d.crease_twist_deg)}°` : ""}`]);
  if (d.flutes?.count && d.flutes.depth) rows.push(["Flutes", `${d.flutes.count} × ${f1(d.flutes.depth)} mm · sharp ${f1(d.flutes.sharpness)} · to ${d.flutes.end}`]);
  const o = d.organic;
  if (o?.enabled) {
    rows.push(["Organic flow", `${o.symmetry} ${f3(o.flow)} ${o.curve} · progression ${f1(o.progression)} · swell ${f3(o.swell_position)} / ${f3(o.swell_width)} · taper ${f3(o.width_taper)}`]);
    if (o.petal_depth) rows.push(["Petals", `${o.petal_count} × ${f1(o.petal_depth)} mm · roundness ${f3(o.petal_roundness)}`]);
  }
  rows.push(d.faceplate.style === "roundover" ? ["Front", `rolled lip, radius ${f1(d.faceplate.lip_radius)} mm`] : ["Front", `flat flange, margin ${f1(d.faceplate.margin)} · ${f1(d.faceplate.thickness)} mm thick`]);
  rows.push(["Mount", d.mount.mode === "baffle" ? `baffle ${f1(d.mount.baffle_width)} × ${f1(d.mount.baffle_height)} × ${f1(d.mount.box_depth)} mm, axis +${f1(d.mount.axis_offset_y)}` : "free-standing"]);
  rows.push(["Driver", d.print?.driver?.kind === "dome_tweeter" ? `dome ${f1(d.print.tweeter.dome_diameter)} mm in a ${f1(d.print.tweeter.faceplate_diameter)} mm pocket` : "compression driver"]);
  return `<table class="data">${rows.map(([a, b]) => `<tr><td>${esc(a)}</td><td>${esc(b)}</td></tr>`).join("")}</table>`;
}

function referenceCard(): string {
  const R = run.reference!;
  return `<div class="card"><h2>Reference <span class="dim">earlier C4 Cross Ribs</span></h2>
    <p class="hint">${esc(R.note)}</p>
    <table class="data"><tr><th>run</th><th>score</th><th>cov.</th><th>mean H×V</th></tr>
    ${Object.entries(R.runs).map(([k, r]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td>${f1(r.score)}</td><td>${f3(r.coverage.error_oct)}</td><td>${f0(r.coverage.h.geo_mean_deg)}×${f0(r.coverage.v.geo_mean_deg)}</td></tr>`).join("")}</table>
    <p class="actions"><a class="btn" href="${studioUrl(R.design)}" target="_blank" rel="noopener">Open in waveguide modeller ↗</a></p></div>`;
}

// ------------------------------------------------------------------ 3D
let three: { dispose: () => void } | null = null;

// Cabinet preview colours: MDF body, the studio's cone blue and port orange (horn-mesh tags 6 and 7).
const CAB_RGB: Record<number, number> = { 6: 0x3987e5, 7: 0xd95926 };
const CAB_BODY = 0xb2a084;

async function view3d(design: Design) {
  three?.dispose();
  three = null;
  const host = $("#view");
  if (!host) return;
  wasmReady ??= init();
  await wasmReady;
  const cabinet = kindOf(design) === "enclosure";
  let m;
  try {
    m = cabinet ? cabinet_preview(JSON.stringify(design), 1.5) : print_mesh(JSON.stringify(design), 1);
  } catch (e) {
    host.innerHTML = `<p class="fx-status">${esc(e)}</p>`;
    return;
  }
  const geo = new THREE.BufferGeometry();
  if (cabinet) {
    // Flat per-triangle colours by tag: one vertex triple per triangle.
    const pos = m.positions, idx = m.indices, tags = m.tags;
    const p = new Float32Array(idx.length * 3), c = new Float32Array(idx.length * 3), col = new THREE.Color();
    for (let i = 0; i < idx.length; i++) {
      p.set(pos.subarray(3 * idx[i], 3 * idx[i] + 3), 3 * i);
      col.setHex(CAB_RGB[tags[Math.floor(i / 3)]] ?? CAB_BODY);
      c.set([col.r, col.g, col.b], 3 * i);
    }
    geo.setAttribute("position", new THREE.BufferAttribute(p, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(c, 3));
  } else {
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(m.positions), 3));
    geo.setIndex(new THREE.BufferAttribute(new Uint32Array(m.indices), 1));
  }
  geo.computeVertexNormals();
  geo.computeBoundingBox();
  m.free();
  const bb = geo.boundingBox!;
  const size = bb.getSize(new THREE.Vector3());
  const center = bb.getCenter(new THREE.Vector3());
  $("#view-info").textContent = `${f0(size.x)} × ${f0(size.y)} × ${f0(size.z)} mm.`;

  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.localClippingEnabled = true;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  host.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x121211);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  const key = new THREE.DirectionalLight(0xffffff, 1.1);
  key.position.set(300, 500, 700);
  scene.add(key, new THREE.HemisphereLight(0xffffff, 0x222222, 0.35));
  const camera = new THREE.PerspectiveCamera(35, 1, 1, 20000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  const r = size.length();
  camera.position.set(center.x + 0.75 * r, center.y + 0.45 * r, center.z + 1.25 * r);
  controls.target.copy(center);

  // Concrete-ish matte grey; halves are the same casting, told apart by a slight shade. Cabinets use their
  // per-triangle colours.
  const mk = (color: number, planes: THREE.Plane[]) => new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: cabinet ? 0xffffff : color, vertexColors: cabinet, roughness: 0.92, metalness: 0, side: THREE.DoubleSide, clippingPlanes: planes }));
  const whole = mk(0xa9a6a0, []);
  const upPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  const loPlane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 0);
  const upper = mk(0xb5b1aa, [upPlane]);
  const lower = mk(0x8f8b85, [loPlane]);
  const secPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
  const section = mk(0xa9a6a0, [secPlane]);
  scene.add(whole, upper, lower, section);
  const setView = (v: string) => {
    const gap = v === "halves" ? Math.max(20, 0.18 * size.y) : 0;
    whole.visible = v === "whole";
    section.visible = v === "section";
    upper.visible = lower.visible = v === "halves";
    upper.position.y = gap / 2;
    lower.position.y = -gap / 2;
    upPlane.constant = -gap / 2; // keep y >= gap/2 after lifting the upper half
    loPlane.constant = -gap / 2;
  };
  setView("whole");
  const views = $("#views");
  if (views) views.onclick = (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("button");
    if (!b) return;
    views.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    setView(b.dataset.v!);
  };
  const resize = () => {
    const w = host.clientWidth || 1, h = host.clientHeight || 1;
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = `${w}px`;
    renderer.domElement.style.height = `${h}px`;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(host);
  resize();
  let raf = 0;
  const loop = () => {
    raf = requestAnimationFrame(loop);
    controls.update();
    renderer.render(scene, camera);
  };
  loop();
  three = {
    dispose() {
      cancelAnimationFrame(raf);
      ro.disconnect();
      geo.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}

boot();
