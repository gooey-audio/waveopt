// Search findings explorer (/findings): every design a waveguide search simulated, its
// coverage-vs-score trade-off, the shortlisted candidates with polars and casting checks,
// and a one-click hand-off of any design to the waveguide modeller. Data is published by
// scripts/search/waveguide_search.py (stage `findings`) into web/public/findings/.

import "./findings.css";

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

import init, { print_mesh } from "./pkg/horn_wasm.js";
import { fmtHz, heatLegend, heatmap, lineChart, polarChart, type Series } from "./charts";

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
  crosscheck: Record<string, Curves>;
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
}

interface Run {
  id: string;
  title: string;
  generated: string;
  targets: { h_deg: number; v_deg: number; band_hz: [number, number] };
  bounds: { width: [number, number]; height: [number, number]; ratio: [number, number] };
  families: Record<string, { name: string; blurb: string }>;
  provenance?: { waveopt_commit?: string; backend?: string; backend_detail?: string };
  builds: Record<string, Build>;
  reference?: { note: string; design: Design; runs: Record<string, Curves> };
  notes?: string[];
}

interface RunEntry {
  id: string;
  title: string;
  generated: string;
  builds: string[];
  waveopt_commit?: string;
  backend?: string;
  notes?: string[];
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
let state = { run: "", build: "", id: "", families: new Set<string>(), freq: 4000 };
const pointsCache = new Map<string, Point[]>();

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

function studioUrl(d: Design): string {
  const enc = btoa(unescape(encodeURIComponent(JSON.stringify(d))));
  return `/studio?mode=waveguide#d=${enc}`;
}

function syncUrl() {
  const q = new URLSearchParams({ run: state.run, build: state.build });
  if (state.id) q.set("id", state.id);
  history.replaceState(null, "", `${location.pathname}?${q}`);
}

// ------------------------------------------------------------------ boot
async function boot() {
  // Candidate cards and local-search links carry data-id; one delegated listener for the page.
  app.addEventListener("click", (e) => {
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
  const q = new URLSearchParams(location.search);
  const entry = runs.find((r) => r.id === q.get("run")) ?? runs[runs.length - 1];
  await loadRun(entry.id, q.get("build"), q.get("id"));
}

async function loadRun(id: string, build?: string | null, sel?: string | null) {
  app.innerHTML = `<p class="fx-status">Loading ${esc(id)}…</p>`;
  run = await getJson<Run>(`/findings/${id}/run.json`);
  state.run = id;
  const builds = Object.keys(run.builds);
  state.build = build && builds.includes(build) ? build : builds[0];
  state.families = new Set(Object.keys(run.builds[state.build].sampling));
  state.id = sel ?? run.builds[state.build].candidates[0]?.id ?? "";
  await render();
}

// ------------------------------------------------------------------ page
async function render() {
  const B = run.builds[state.build];
  const pts = await points();
  const prov = run.provenance ?? {};
  const entry = runs.find((r) => r.id === state.run);
  app.innerHTML = `
  <section class="fx-head">
    <div class="fx-title">
      <p class="eyebrow">Waveguide search${runs.length > 1 ? ` · <select id="run">${runs.map((r) => `<option value="${esc(r.id)}" ${r.id === state.run ? "selected" : ""}>${esc(r.title)}</option>`).join("")}</select>` : ""}</p>
      <h1>${esc(run.title)}</h1>
      <p class="lede">Target ${run.targets.h_deg}° H × ${run.targets.v_deg}° V (−6 dB) over ${run.targets.band_hz[0] / 1000}–${run.targets.band_hz[1] / 1000} kHz ·
        casting ${run.bounds.width.join("–")} × ${run.bounds.height.join("–")} mm, W/H ${run.bounds.ratio.join("–")} · two identical halves split through the throat.</p>
      <p class="meta">Solved with WaveOpt <code>${esc((prov.waveopt_commit ?? "?").slice(0, 7))}</code> · ${esc(prov.backend_detail ?? prov.backend ?? "")} · published ${esc(run.generated)}</p>
    </div>
    <div class="fx-tabs" role="tablist">${Object.entries(run.builds).map(([k, b]) => `<button role="tab" data-build="${k}" aria-selected="${k === state.build}">${esc(b.title)}</button>`).join("")}</div>
  </section>
  ${(run.notes ?? entry?.notes ?? []).length ? `<section class="fx-note">${(run.notes ?? entry?.notes ?? []).map((n) => `<p>${esc(n)}</p>`).join("")}</section>` : ""}
  <section class="fx-grid">
    <div class="fx-col">
      <div class="card">
        <h2>Trade-off <span class="dim">· ${B.n_points} designs solved</span></h2>
        <div class="chips" id="fams">${Object.keys(B.sampling).map((k) => `<button class="chip" data-fam="${k}" aria-pressed="${state.families.has(k)}" title="${esc(run.families[k]?.blurb)}">${esc(k)} <span>${esc(run.families[k]?.name)}</span></button>`).join("")}</div>
        <div id="scatter" class="chart"></div>
        <div class="legend">
          <span><i class="dot" style="background:${SAMPLE}"></i>screened sample (Quick)</span>
          <span><i class="dot ring" style="border-color:${LOCAL}"></i>local-search step (Quick)</span>
          <span><i class="dot" style="background:${FINALIST}"></i>finalist (Full)</span>
          <span><i class="dot" style="background:${CANDIDATE}"></i>candidate (Full), by rank</span>
        </div>
        <p class="hint">Up is a better WaveOpt score; left is closer to the coverage target. Click any point to inspect it and open it in the modeller.</p>
      </div>
      <div class="card">
        <h2>Shortlist</h2>
        <p class="hint">${esc(B.rule)}</p>
        <div class="cands">${B.candidates.map(candCard).join("")}</div>
      </div>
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
  app.querySelectorAll<HTMLButtonElement>("[data-build]").forEach((b) => (b.onclick = async () => {
    state.build = b.dataset.build!;
    state.families = new Set(Object.keys(run.builds[state.build].sampling));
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

function candCard(c: Candidate): string {
  const cov = c.full.coverage;
  return `<button class="cand" data-id="${esc(c.id)}" aria-pressed="${c.id === state.id}">
    <span class="rank">#${c.rank}</span>
    <span class="name">${esc(run.families[c.family]?.name ?? c.family)}</span>
    <span class="kv"><b>${f1(c.score)}</b> score · <b>${f3(c.coverage_error_oct)}</b> oct · ${f0(cov.h.geo_mean_deg)}°×${f0(cov.v.geo_mean_deg)}°</span>
    <span class="tags">${c.pareto ? `<em>Pareto</em>` : ""}${c.unmet.length ? `<em class="warn">${c.unmet.length} target unmet</em>` : ""}${c.design.organic?.enabled ? `<em>organic</em>` : ""}</span>
  </button>`;
}

function select(id: string) {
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
  const vis = (fam: string) => state.families.has(fam);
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
    if (!vis(p.family) || finIds.has(p.id)) continue;
    const local = p.origin !== "sample";
    dot(x(p.cov), y(p.score), 2.6, local ? "none" : SAMPLE, local ? LOCAL : "none", p.id,
      `${p.id}${local ? " · local search" : ""}\n${run.families[p.family]?.name}\nQuick ${f1(p.score)} · ${f3(p.cov)} oct`);
  }
  for (const f of fin) {
    if (!vis(f.family) || candIds.has(f.id)) continue;
    dot(x(f.full.coverage.error_oct), y(f.full.score), 4.5, FINALIST, "#0d0d0d", f.id,
      `${f.id} · finalist${f.pareto ? " · Pareto" : ""}\n${run.families[f.family]?.name}\nFull ${f1(f.full.score)} · ${f3(f.full.coverage.error_oct)} oct`);
  }
  const labels: { x: number; y: number; s: string }[] = [];
  for (const c of B.candidates) {
    if (!vis(c.family)) continue;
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
      ${c ? `<div><dt>Casting W×H×D</dt><dd>${c.checks.size_mm.map(f0).join(" × ")} <small>mm</small></dd></div>` : ""}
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
  } else if (xc.rust_full) {
    const r = xc.rust_full;
    series.push({ name: "H horn-bem", color: H_COLOR, dash: "2 3", emphasis: "ref", points: r.freqs.map((f, i) => [f, r.beamwidth_h[i]]) });
    series.push({ name: "V horn-bem", color: V_COLOR, dash: "2 3", emphasis: "ref", points: r.freqs.map((f, i) => [f, r.beamwidth_v[i]]) });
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
  const checks: [string, boolean][] = [
    ["casting bounds", !!k.bounds_ok],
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
        ${xc.real_position_full ? `<tr><td>real tweeter height</td><td>${f1(xc.real_position_full.score)}</td><td>${f3(xc.real_position_full.coverage.error_oct)}</td></tr>` : ""}
      </table>` : ""}
    </div>
    <div>
      <h3>Casting</h3>
      <table class="data">
        <tr><td>Mouth W × H</td><td>${f1(c.design.rim.width)} × ${f1(c.design.rim.height)} mm</td></tr>
        <tr><td>Depth + rear</td><td>${f1(c.design.depth)} + ${f1(k.size_mm[2] - c.design.depth)} mm (cap ${f0(k.depth_cap_mm)})</td></tr>
        <tr><td>Half W × H × D</td><td>${(k.half_size_mm?.upper ?? []).map(f0).join(" × ")} mm</td></tr>
        <tr><td>Concrete</td><td>${f1(k.volume_cm3?.full)} cm³ · ${k.est_concrete_kg} kg</td></tr>
        ${k.cabinet ? `<tr><td>Baffle pocket</td><td>${k.cabinet.pocket_mm.map(f1).join(" × ")} mm</td></tr><tr><td>Screw ledge W / H</td><td class="${k.cabinet.screw_ledge_ok ? "" : "warn"}">${k.cabinet.screw_ledge_mm.map(f1).join(" / ")} mm</td></tr>` : ""}
      </table>
      <p class="checks">${checks.map(([s, ok]) => `<span class="${ok ? "good" : "bad"}">${ok ? "✓" : "✗"} ${esc(s)}</span>`).join("")}</p>
      ${ref ? `<h3>Mesh refinement <span class="dim">horn-bem f64, ${esc(ref.tier)} × ${ref.scales.join(" → ")}</span></h3>
        <p class="hint">${refSum ? (refSum.within_tolerances ? `<span class="good">All steps within 2% / 2% / 2°.</span>` : `<span class="bad">Some steps exceed 2% pressure / 2% impedance / 2° beamwidth.</span>`) : "Incomplete."}</p>
        <table class="data"><tr><th>step · f</th><th>Δp</th><th>ΔZ</th><th>Δbw</th></tr>${refRows.map((x) => `<tr class="${x.within_tolerances ? "" : "warn"}"><td>${x.from_scale}→${x.to_scale} · ${fmtHz(x.frequency_hz)}</td><td>${f1(100 * x.complex_pressure_relative_l2)}%</td><td>${f1(100 * x.complex_impedance_relative_error)}%</td><td>${f1(Math.max(x.beamwidth_change_deg.h, x.beamwidth_change_deg.v))}°</td></tr>`).join("")}</table>` : ""}
    </div>
  </div>
  ${c.unmet.length ? `<ul class="notes">${c.unmet.map((u) => `<li class="bad">${esc(u)}</li>`).join("")}</ul>` : ""}
  <p class="hint">Why a finalist: ${esc(c.why)}.</p>`;
}

function paramTable(d: Design): string {
  const p = d.profile ?? {};
  const rows: [string, string][] = [
    ["Rim", `${d.rim.shape} ${f1(d.rim.width)} × ${f1(d.rim.height)} mm · ${d.rim.shape === "rectangle" ? `corner ${f1(d.rim.corner_radius)}` : `n ${f1(d.rim.exponent)}`}`],
    ["Depth", `${f1(d.depth)} mm`],
    ["Throat", `${f1(d.throat.diameter)} mm · ${f1(d.throat.angle_deg)}°`],
    ["Profile", `guide ${(p.guide_fraction ?? 0).toFixed(3)} · k ${f3(p.os_k)} · s ${f3(p.term_s)} (+${f3(p.term_s_hv)} H) · n ${f1(p.term_n)}`],
    ["Morph rate", f1(d.morph?.rate)],
  ];
  for (const [i, c] of (d.creases ?? []).entries()) rows.push([`Crease ${i + 1}`, `${c.kind} ×${c.harmonic} · ${f1(c.amplitude_deg)}° · sharp ${f1(c.sharpness)}${d.crease_twist_deg ? ` · twist ${f1(d.crease_twist_deg)}°` : ""}`]);
  if (d.flutes?.count && d.flutes.depth) rows.push(["Flutes", `${d.flutes.count} × ${f1(d.flutes.depth)} mm · sharp ${f1(d.flutes.sharpness)} · to ${d.flutes.end}`]);
  const o = d.organic;
  if (o?.enabled) {
    rows.push(["Organic flow", `${o.symmetry} ${f3(o.flow)} ${o.curve} · progression ${f1(o.progression)} · swell ${f3(o.swell_position)} / ${f3(o.swell_width)} · taper ${f3(o.width_taper)}`]);
    if (o.petal_depth) rows.push(["Petals", `${o.petal_count} × ${f1(o.petal_depth)} mm · roundness ${f3(o.petal_roundness)}`]);
  }
  rows.push(["Flange", `margin ${f1(d.faceplate.margin)} · ${f1(d.faceplate.thickness)} mm thick`]);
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

async function view3d(design: Design) {
  three?.dispose();
  three = null;
  const host = $("#view");
  if (!host) return;
  wasmReady ??= init();
  await wasmReady;
  let m;
  try {
    m = print_mesh(JSON.stringify(design), 1);
  } catch (e) {
    host.innerHTML = `<p class="fx-status">${esc(e)}</p>`;
    return;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(m.positions), 3));
  geo.setIndex(new THREE.BufferAttribute(new Uint32Array(m.indices), 1));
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

  // Concrete-ish matte grey; halves are the same casting, told apart by a slight shade.
  const mk = (color: number, planes: THREE.Plane[]) => new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color, roughness: 0.92, metalness: 0, side: THREE.DoubleSide, clippingPlanes: planes }));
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
  $("#views").onclick = (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("button");
    if (!b) return;
    $("#views").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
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
