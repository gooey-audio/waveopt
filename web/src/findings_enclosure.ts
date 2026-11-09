// Enclosure runs in the findings explorer (/findings?run=…, docs/enclosure-search-plan.md#m09).
// Published by scripts/search/enclosure_search.py (stage `findings`); findings.ts dispatches here on run.kind.
//  - objective-vs-score scatter of every solved design (lumped screen, BEM tier, local search, rescored finalists)
//  - candidate cards and an inspector: SPL (lumped and BEM), group delay against the audibility threshold, excursion
//    against Xmax, port air velocity, polars and DI, subscore bars and a build sheet summary
// The pure formatting helpers at the top are exported for findings.ts and the vitest suite; nothing here imports the
// wasm package (findings.ts passes in the cabinet viewer).

import { fmtHz, heatLegend, heatmap, lineChart, polarChart, type Series } from "./charts";

export type Design = Record<string, any>;
export type Kind = "waveguide" | "enclosure";

export interface ScoreSet {
  score: number | null;
  verdict?: string;
  subscores: Record<string, number | null>;
  weights: Record<string, number>;
  label?: string;
}

export interface Sweep {
  freqs: number[];
  spl: (number | null)[];
  spl_bem?: (number | null)[] | null;
  gd_ms?: (number | null)[] | null;
  excursion_mm: (number | null)[][];
  xmax_mm: number[];
  port_velocity_ms?: (number | null)[] | null;
  drive_v: number;
  nl?: { freqs: number[]; excursion_mm: number[]; port_velocity_ms?: number[] | null; thd_pct: number[] } | null;
}

export interface EncCurves {
  freqs: number[];
  spl_axis: number[];
  target_db: number[];
  gd_ms: number[];
  gd_threshold_ms: number[];
  sweep?: Sweep;
  di?: { freqs: number[]; di: number[] } | null;
  polar?: { freqs: number[]; angles: number[]; h_db: number[][]; v_db: number[][] } | null;
}

export interface EncFull {
  tier: string;
  score: number;
  score_pref: number;
  target_error_db: number;
  verdict?: string;
  scores: { flat?: ScoreSet; preference?: ScoreSet };
  subscores: Record<string, number | null>;
  figures: Record<string, any>;
  derived: Record<string, number | null>;
  bem?: Record<string, number | null> | null;
  curves: EncCurves;
  notes_good?: string[];
  notes_bad?: string[];
  mesh?: { triangles: number; symmetry: string } | null;
}

export interface Nonlinear {
  drive_v?: number;
  thd_max_pct?: number | null;
  h2_max_pct?: number | null;
  h3_max_pct?: number | null;
  compression_max_db?: number | null;
  port_compression_max_db?: number | null;
  chuffing_risk?: boolean;
}

export interface BuildSheet {
  folder?: string | null;
  files?: string[];
  markdown?: string | null;
  cut_list: [string, number, number, number, number][];
  lowpass: { slot: number; fc: number; l_mh: number; c_uf: number }[];
}

export interface EncCandidate {
  rank: number;
  id: string;
  family: string;
  pareto: boolean;
  utility: number;
  obj: [number, number];
  score: number;
  score_pref: number;
  target_error_db: number;
  verdict?: string;
  why: string;
  design: Design;
  screen?: { score: number; target_error_db: number } | null;
  full: EncFull;
  structure?: { panel_rad_rel_db?: number | null; wall_rad_rel_db?: number | null; brace_mass_kg?: number | null } | null;
  nonlinear?: Nonlinear | null;
  export: BuildSheet;
}

export interface EncFinalist {
  id: string;
  family: string;
  why: string;
  pareto?: boolean;
  utility?: number;
  obj: [number, number];
  full: { score: number; score_pref: number; target_error_db: number; verdict?: string };
}

export interface EncPoint {
  id: string;
  family: string;
  origin: string; // sample | local-min | local-max
  tier: string; // lumped | <BEM tier> | dry-run(<tier>)
  obj: [number, number];
  score: number;
  score_pref: number;
  err: number;
  f3: number | null;
  f3_bem?: number | null;
  vb: number | null;
  fb: number | null;
  n_drivers: number;
  box_type: string;
  port_count: number;
  braces: number;
  freqs: number[];
  spl: (number | null)[];
  spl_bem: (number | null)[] | null;
  gd: (number | null)[];
  subscores: Record<string, number | null>;
  design: Design;
  screen?: { score: number; target_error_db: number } | null;
}

export interface EncBuild {
  title: string;
  assumptions: string[];
  rule: string;
  tiers: { screen: string; bem: string; rescore: string };
  candidates: EncCandidate[];
  finalists: EncFinalist[];
  points: string;
  n_points: number;
  localsearch: Record<string, { start: string; kind: string; best: string; start_objective: number; best_objective: number; solves: number; rejected: number }[]>;
  sampling: Record<string, { drawn: number; valid: number; rejections: Record<string, number> }>;
}

export interface EncRun {
  id: string;
  title: string;
  kind: "enclosure";
  generated: string;
  spec: string;
  scorer: string;
  target: Record<string, any>;
  objectives: [string, "min" | "max"][];
  drive_v?: number;
  nl_drive_v?: number;
  /** Nominal weights of each scorer (enclosure_score FLAT_WEIGHTS, PREF_WEIGHTS), for the subscores of a point. */
  weights?: Record<string, Record<string, number>>;
  families: Record<string, { name: string; blurb: string }>;
  search?: {
    spec: string;
    question?: string;
    constraints: [string, string][];
    limitations: string[];
    builds?: Record<string, { title: string; families: string[]; common_knobs: [string, number, number][]; family_knobs: Record<string, [string, number, number][]> }>;
  };
  provenance?: { waveopt_commit?: string; backend?: string; backend_detail?: string };
  builds: Record<string, EncBuild>;
  notes?: string[];
}

// ------------------------------------------------------------------ pure helpers

/** A design's or a run's kind; anything without `kind: "enclosure"` is a waveguide (every run before M9). */
export const kindOf = (x?: { kind?: unknown } | null): Kind => (x?.kind === "enclosure" ? "enclosure" : "waveguide");

/** The studio link that opens a design in its own modeller. */
export function studioUrl(d: Design): string {
  const enc = btoa(unescape(encodeURIComponent(JSON.stringify(d))));
  return `/studio?mode=${kindOf(d)}#d=${enc}`;
}

export const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const ok = (x?: number | null): x is number => x != null && Number.isFinite(x);
export const fx = (x: number | null | undefined, nd = 1) => (ok(x) ? x.toFixed(nd) : "–");

/** Score terms in the scorer's order of weight (labels as python/waveopt_studio/enclosure_score.py LABELS). */
export const SUB_LABELS: Record<string, string> = {
  target_error: "Target error",
  extension: "Bass extension",
  ripple: "Ripple",
  time_domain: "Time domain",
  headroom: "Headroom",
  distortion: "Distortion",
  structure: "Panels",
  nbd_on: "NBD on axis",
  nbd_pir: "NBD in room",
  sm: "Smoothness (PIR)",
  lfx: "LF extension",
  tilt: "PIR tilt",
};

export const OBJECTIVE_LABEL: Record<string, string> = { target_error_db: "target error (dB RMS)", score: "score" };
export const objectiveLabel = (k: string) => OBJECTIVE_LABEL[k] ?? k.replace(/_/g, " ");

/** "lumped screen", "BEM lf-screen", or "dry run (lumped for lf-full)". */
export function tierLabel(t?: string | null): string {
  if (!t) return "–";
  const m = /^dry-run\((.+)\)$/.exec(t);
  if (m) return `dry run (lumped for ${m[1]})`;
  return t === "lumped" ? "lumped screen" : `BEM ${t}`;
}

export interface SubRow {
  key: string;
  label: string;
  weight: number;
  frac: number | null; // subscore 0..1
  points: number | null; // frac × weight
}

/** One row per weighted term of a score set, heaviest first; a term the scorer could not compute has frac null. */
export function subscoreRows(s?: ScoreSet | null): SubRow[] {
  if (!s) return [];
  return Object.entries(s.weights ?? {})
    .map(([key, weight]) => {
      const v = s.subscores?.[key];
      const frac = ok(v) ? v : null;
      return { key, label: SUB_LABELS[key] ?? key.replace(/_/g, " "), weight, frac, points: frac == null ? null : frac * weight };
    })
    .sort((a, b) => b.weight - a.weight || a.label.localeCompare(b.label));
}

/** "flat target over 30–1500 Hz · F3 38 Hz · 102 dB max SPL". */
export function targetText(t?: Record<string, any> | null): string {
  if (!t) return "–";
  const kind = t.kind === "tilt" ? `tilted target (${fx(t.tilt_db_oct, 1)} dB/oct)` : t.kind === "table" ? "tabulated target" : `${t.kind ?? "flat"} target`;
  const parts = [t.band_hz ? `${kind} over ${t.band_hz[0]}–${t.band_hz[1]} Hz` : kind];
  if (ok(t.f3_hz)) parts.push(`F3 ${t.f3_hz} Hz`);
  if (ok(t.max_spl_db)) parts.push(`${t.max_spl_db} dB max SPL`);
  return parts.join(" · ");
}

/** The budget line of an enclosure search card. */
export function budgetText(b?: Record<string, any> | null): string {
  if (!b || !b.samples_per_family) return "";
  const out = [`${b.samples_per_family} samples per family (${tierLabel(b.screen_tier ?? "lumped")})`];
  if (b.bem_per_family) out.push(`top ${b.bem_per_family} per family at ${b.bem_tier ?? "BEM"}`);
  if (b.local_solves_per_run) out.push(`${b.local_solves_per_run} local-search solves per run`);
  if (b.rescore_tier) out.push(`finalists at ${b.rescore_tier}`);
  out.push(`${b.candidates ?? "?"} candidates, ≤ ${b.max_per_family ?? 1} per family`);
  return out.join(" · ");
}

/** "vented · 2 × Ø70 mm rear ports · 2 braces" / "closed · no braces". */
export function boxSummary(d: Design): string {
  const b = d.box ?? {};
  const out = [String(b.type ?? "?")];
  if (b.type === "vented" && b.port) {
    const n = b.port.count ?? 1;
    const dia = b.port.shape?.diameter;
    out.push(`${n} × ${ok(dia) ? `Ø${Math.round(dia)} mm` : "slot"} ${b.port.position ?? ""} port${n > 1 ? "s" : ""}`.replace(/\s+/g, " "));
  }
  const nb = (d.structure?.braces ?? []).length;
  out.push(nb ? `${nb} brace${nb > 1 ? "s" : ""}` : "no braces");
  return out.join(" · ");
}

export interface XmaxUse {
  driver: number; // slot index
  peak_mm: number;
  xmax_mm: number;
  ratio: number;
  hz: number;
}

/** The worst excursion relative to Xmax over `band` (all frequencies when omitted), linear at the sweep's drive. */
export function xmaxUse(sw?: Sweep | null, band?: [number, number]): XmaxUse | null {
  if (!sw) return null;
  let best: XmaxUse | null = null;
  sw.excursion_mm.forEach((xs, k) => {
    const xmax = sw.xmax_mm[k];
    if (!ok(xmax) || xmax <= 0) return;
    xs.forEach((x, i) => {
      const f = sw.freqs[i];
      if (!ok(x) || (band && (f < band[0] || f > band[1]))) return;
      if (!best || x / xmax > best.ratio) best = { driver: k, peak_mm: x, xmax_mm: xmax, ratio: x / xmax, hz: f };
    });
  });
  return best;
}

/** Step for about `n` ticks over `span` (1, 2, 2.5 or 5 × 10^k). */
export function niceStep(span: number, n = 5): number {
  const s = span > 0 ? span : 1;
  const mag = 10 ** Math.floor(Math.log10(s / n));
  return [1, 2, 2.5, 5, 10].map((m) => m * mag).find((st) => s / st <= n + 0.5) ?? 10 * mag;
}

/** Scatter axes: x from 0 to 4 % past the largest value, y from the decade below the lowest score to 100. */
export function scatterDomain(xs: number[], ys: number[]): { x: [number, number]; y: [number, number] } {
  const fx_ = xs.filter(ok), fy = ys.filter(ok);
  const xmax = fx_.length ? Math.max(...fx_) * 1.04 : 1;
  const ymin = fy.length ? Math.min(100, Math.floor(Math.min(...fy) / 10) * 10) : 0;
  return { x: [0, xmax > 0 ? xmax : 1], y: [ymin < 100 ? ymin : 90, 100] };
}

/** Cut-list rows as display strings: part, qty, L × W × T mm. */
export function cutListRows(e?: BuildSheet | null): [string, string, string][] {
  return (e?.cut_list ?? []).map(([part, n, l, w, t]) => [part, String(n), `${Math.round(l)} × ${Math.round(w)} × ${Math.round(t)}`]);
}

/** Polyline points for a chart, with gaps (NaN) where a curve has no value. */
export const curve = (x: number[], y?: (number | null)[] | null): [number, number][] => (y ? x.map((f, i) => [f, y[i] ?? NaN]) : []);

// ------------------------------------------------------------------ page

export interface EncHost {
  app: HTMLElement;
  /** Nav bar html (findings.ts navHtml). */
  nav: string;
  /** Run picker html (a <select id="run">) or "". */
  runPicker: string;
  /** Library thumbnail of a design of the current build. */
  thumb: (build: string, id: string, px: number) => string;
  points: (build: string) => Promise<EncPoint[]>;
  /** Draws the cabinet preview of `design` into `#view` (and its size into `#view-info`). */
  view3d: (design: Design) => void;
  syncUrl: (build: string, id: string) => void;
  onRunChange: (id: string) => void;
}

const SAMPLE = "#5b5b58";
const BEMC = "#c3c2b7";
const LOCAL = "#898781";
const FINALIST = "#199e70";
const CANDIDATE = "#3987e5";
const C = { s1: "#3987e5", s2: "#d95926", s3: "#199e70", s4: "#c98500", ref: "#898781" };
const H_COLOR = "#3987e5";
const V_COLOR = "#d95926";

const $ = <T extends HTMLElement = HTMLElement>(sel: string, el: ParentNode = document) => el.querySelector(sel) as T;

interface State {
  run: EncRun;
  host: EncHost;
  build: string;
  id: string;
  families: Set<string>;
  tiers: Set<"screen" | "bem">;
  pts: EncPoint[];
  freq: number;
}

let S: State;

/** Render an enclosure run into host.app; returns the selection handle findings.ts routes clicks to. */
export async function renderEnclosureRun(run: EncRun, host: EncHost, build?: string | null, id?: string | null): Promise<{ select: (id: string) => void }> {
  const builds = Object.keys(run.builds);
  const b = build && builds.includes(build) ? build : builds[0];
  S = { run, host, build: b, id: "", families: new Set(), tiers: new Set(["screen", "bem"]), pts: [], freq: S?.freq ?? 100 };
  await renderBuild(b, id);
  return { select };
}

async function renderBuild(build: string, id?: string | null) {
  const { run, host } = S;
  const B = run.builds[build];
  S.build = build;
  S.families = new Set(Object.keys(B.sampling));
  S.pts = await host.points(build);
  S.id = id && (S.pts.some((p) => p.id === id) || B.candidates.some((c) => c.id === id)) ? id : B.candidates[0]?.id ?? S.pts[0]?.id ?? "";
  const prov = run.provenance ?? {};
  const [kMin, kMax] = objKeys(run);
  host.app.innerHTML = `${host.nav}
  <section class="fx-head">
    <div class="fx-title">
      <p class="eyebrow">Enclosure search${host.runPicker ? ` · ${host.runPicker}` : ""}</p>
      <h1>${esc(run.title)}</h1>
      <p class="lede">${esc(targetText(run.target))} · ${esc(run.scorer)} scorer headline${run.search?.question ? ` · ${esc(run.search.question)}` : ""}</p>
      <p class="meta">Solved with WaveOpt <code>${esc((prov.waveopt_commit ?? "?").slice(0, 7))}</code> · ${esc(prov.backend_detail ?? prov.backend ?? "")} · published ${esc(run.generated)}</p>
    </div>
    <div class="fx-tabs" role="tablist">${Object.entries(run.builds).map(([k, x]) => `<button role="tab" data-build="${esc(k)}" aria-selected="${k === build}">${esc(x.title)}</button>`).join("")}</div>
  </section>
  ${(run.notes ?? []).length ? `<section class="fx-note">${run.notes!.map((n) => `<p>${esc(n)}</p>`).join("")}</section>` : ""}
  <section class="fx-grid">
    <div class="fx-col">
      <div class="card">
        <h2>Trade-off <span class="dim">· ${B.n_points} designs solved</span></h2>
        <div class="chips" id="tiers"><button class="chip" data-tier="screen" aria-pressed="true">Lumped screen</button><button class="chip" data-tier="bem" aria-pressed="true">BEM <span>${esc(B.tiers.bem)}</span></button></div>
        <div class="chips" id="fams">${Object.keys(B.sampling).map((k) => `<button class="chip" data-fam="${esc(k)}" aria-pressed="true" title="${esc(run.families[k]?.blurb)}">${esc(k)} <span>${esc(run.families[k]?.name)}</span></button>`).join("")}</div>
        <div id="scatter" class="chart"></div>
        <div class="legend">
          <span><i class="dot" style="background:${SAMPLE}"></i>screened sample (lumped)</span>
          <span><i class="dot" style="background:${BEMC}"></i>sample at ${esc(B.tiers.bem)}</span>
          <span><i class="dot ring" style="border-color:${LOCAL}"></i>local-search step (${esc(B.tiers.bem)})</span>
          <span><i class="dot" style="background:${FINALIST}"></i>finalist (${esc(B.tiers.rescore)})</span>
          <span><i class="dot" style="background:${CANDIDATE}"></i>candidate, by rank</span>
        </div>
        <p class="hint">Up is a better ${esc(objectiveLabel(kMax))}; left is less ${esc(objectiveLabel(kMin))}. Each design sits at its highest tier. The lumped screen scores the half-space response; the BEM tiers score the free-standing cabinet, so its baffle step counts against a flat target. Click a point to inspect it.</p>
      </div>
      <div class="card">
        <h2>Shortlist</h2>
        <p class="hint">${esc(B.rule)}</p>
        <div class="cands">${B.candidates.map(candCard).join("")}</div>
      </div>
      ${searchCard()}
      <div class="card">
        <h2>Assumptions</h2>
        <ul class="notes">${B.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
        <details><summary>Sampling and local search</summary>
          <table class="data"><tr><th>family</th><th>drawn</th><th>valid</th><th>rejections</th></tr>
          ${Object.entries(B.sampling).map(([k, s]) => `<tr><td>${esc(k)} ${esc(run.families[k]?.name)}</td><td>${s.drawn}</td><td>${s.valid}</td><td>${esc(Object.entries(s.rejections).map(([r, n]) => `${r} ${n}`).join(", ") || "none")}</td></tr>`).join("")}</table>
          <table class="data"><tr><th>local run</th><th>start → best</th><th>objective</th><th>solves</th></tr>
          ${Object.entries(B.localsearch).flatMap(([k, rs]) => rs.map((r) => `<tr><td>${esc(k)} · ${esc(r.kind)}</td><td><a href="#" data-id="${esc(r.start)}">${esc(r.start)}</a> → ${r.best === r.start ? "unchanged" : `<a href="#" data-id="${esc(r.best)}">${esc(r.best)}</a>`}</td><td>${fx(r.start_objective, 3)} → ${fx(r.best_objective, 3)}</td><td>${r.solves}</td></tr>`)).join("")}</table>
          <p class="hint">Tiers: screen ${esc(tierLabel(B.tiers.screen))}, then ${esc(tierLabel(B.tiers.bem))}, finalists ${esc(tierLabel(B.tiers.rescore))}.</p>
        </details>
      </div>
    </div>
    <div class="fx-col" id="inspector"></div>
  </section>`;
  const app = host.app;
  $("#run", app)?.addEventListener("change", (e) => host.onRunChange((e.target as HTMLSelectElement).value));
  app.querySelectorAll<HTMLButtonElement>("[data-build]").forEach((x) => (x.onclick = () => renderBuild(x.dataset.build!)));
  app.querySelectorAll<HTMLButtonElement>("[data-fam]").forEach((x) => (x.onclick = () => {
    const k = x.dataset.fam!;
    const all = Object.keys(B.sampling);
    if (S.families.has(k) && S.families.size === all.length) S.families = new Set([k]);
    else if (S.families.has(k)) S.families.delete(k);
    else S.families.add(k);
    if (!S.families.size) S.families = new Set(all);
    app.querySelectorAll<HTMLButtonElement>("[data-fam]").forEach((c) => c.setAttribute("aria-pressed", String(S.families.has(c.dataset.fam!))));
    scatter();
  }));
  app.querySelectorAll<HTMLButtonElement>("[data-tier]").forEach((x) => (x.onclick = () => {
    const k = x.dataset.tier as "screen" | "bem";
    if (S.tiers.has(k) && S.tiers.size > 1) S.tiers.delete(k);
    else S.tiers.add(k);
    app.querySelectorAll<HTMLButtonElement>("[data-tier]").forEach((c) => c.setAttribute("aria-pressed", String(S.tiers.has(c.dataset.tier as "screen" | "bem"))));
    scatter();
  }));
  scatter();
  inspect();
}

function objKeys(run: EncRun): [string, string] {
  const o = run.objectives ?? [["target_error_db", "min"], ["score", "max"]];
  return [o.find((x) => x[1] === "min")?.[0] ?? "target_error_db", o.find((x) => x[1] === "max")?.[0] ?? "score"];
}

function select(id: string) {
  S.id = id;
  S.host.app.querySelectorAll<HTMLElement>(".cand").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.id === id)));
  scatter();
  inspect();
  if (innerWidth < 1100) $("#inspector").scrollIntoView({ behavior: "smooth", block: "start" });
}

function famName(k: string) {
  return S.run.families[k]?.name ?? k;
}

function candCard(c: EncCandidate): string {
  const d = c.full.derived ?? {};
  return `<button class="cand" data-id="${esc(c.id)}" aria-pressed="${c.id === S.id}">
    <span class="cand-top"><span class="rank">#${c.rank}</span>${S.host.thumb(S.build, c.id, 40)}</span>
    <span class="name">${esc(famName(c.family))}</span>
    <span class="kv"><b>${fx(c.score)}</b> score · <b>${fx(c.target_error_db, 2)}</b> dB err · pref <b>${fx(c.score_pref)}</b></span>
    <span class="kv">F3 <b>${fx(c.full.bem?.f3_bem ?? d.f3, 0)}</b> Hz · Vb <b>${fx(c.design.box?.vb)}</b> L${c.design.box?.type === "vented" ? ` · Fb <b>${fx(d.fb)}</b> Hz` : ""}</span>
    <span class="tags">${c.pareto ? `<em>Pareto</em>` : ""}<em>${esc(boxSummary(c.design))}</em></span>
  </button>`;
}

function searchCard(): string {
  const m = S.run.search;
  if (!m) return "";
  const B = m.builds?.[S.build];
  const knobRow = ([k, lo, hi]: [string, number, number]) => `<tr><td><code>${esc(k)}</code></td><td>${lo} – ${hi}</td></tr>`;
  return `<div class="card">
    <h2>Search constraints <span class="dim">· ${esc(m.spec)}</span></h2>
    <table class="data kv">${(m.constraints ?? []).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>
    <h3>Limits of this search</h3>
    <ul class="notes">${(m.limitations ?? []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${B ? `<details><summary>Knob ranges (unit-cube sampling)</summary>
      <p class="hint">Shared by every family:</p><table class="data">${B.common_knobs.map(knobRow).join("")}</table>
      ${Object.entries(B.family_knobs).filter(([, ks]) => ks.length).map(([f, ks]) => `<p class="hint">${esc(f)} ${esc(famName(f))}:</p><table class="data">${ks.map(knobRow).join("")}</table>`).join("")}
    </details>` : ""}
  </div>`;
}

// ------------------------------------------------------------------ scatter
function scatter() {
  const B = S.run.builds[S.build];
  const host = $("#scatter");
  if (!host) return;
  host.replaceChildren();
  const NS = "http://www.w3.org/2000/svg";
  const W = host.clientWidth || 560, H = 320, m = { l: 40, r: 12, t: 12, b: 30 };
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("height", String(H));
  host.appendChild(svg);
  const el = (tag: string, a: Record<string, string | number>) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(a)) e.setAttribute(k, String(v));
    svg.appendChild(e);
    return e;
  };
  const txt = (x: number, y: number, s: string, a: Record<string, string | number> = {}) => {
    el("text", { x, y, fill: "#898781", "font-size": 11, ...a }).textContent = s;
  };
  const [kMin, kMax] = objKeys(S.run);
  const tierOk = (t: string) => S.tiers.has(t === "lumped" ? "screen" : "bem");
  const pts = S.pts.filter((p) => S.families.has(p.family));
  const fin = B.finalists.filter((f) => S.families.has(f.family));
  const dom = scatterDomain([...S.pts.map((p) => p.obj[0]), ...B.finalists.map((f) => f.obj[0])], [...S.pts.map((p) => p.obj[1]), ...B.finalists.map((f) => f.obj[1])]);
  const x = (v: number) => m.l + (v / dom.x[1]) * (W - m.l - m.r);
  const y = (v: number) => m.t + (1 - (v - dom.y[0]) / (dom.y[1] - dom.y[0])) * (H - m.t - m.b);
  for (let v = dom.y[0]; v <= dom.y[1]; v += 10) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "#2c2c2a" });
    txt(m.l - 6, y(v) + 3.5, String(v), { "text-anchor": "end" });
  }
  const step = niceStep(dom.x[1], 6);
  const nd = step >= 1 ? 0 : step >= 0.1 ? 1 : 2;
  for (let v = 0; v <= dom.x[1] + 1e-9; v += step) {
    el("line", { x1: x(v), x2: x(v), y1: m.t, y2: H - m.b, stroke: "#2c2c2a" });
    txt(x(v), H - m.b + 14, v.toFixed(nd), { "text-anchor": "middle" });
  }
  txt(W - m.r, H - 3, `${objectiveLabel(kMin)} →`, { "text-anchor": "end" });
  txt(m.l + 4, m.t + 10, `${objectiveLabel(kMax)} ↑`);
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
  const finIds = new Set(B.finalists.map((f) => f.id));
  const candIds = new Set(B.candidates.map((c) => c.id));
  const label = (p: { obj: [number, number] }) => `${fx(p.obj[1])} · ${fx(p.obj[0], 2)}`;
  // Lumped screen points first, so the BEM tier draws on top.
  for (const p of [...pts].sort((a, b) => Number(a.tier !== "lumped") - Number(b.tier !== "lumped"))) {
    if (!tierOk(p.tier) || finIds.has(p.id)) continue;
    const local = p.origin !== "sample";
    const fill = local ? "none" : p.tier === "lumped" ? SAMPLE : BEMC;
    dot(x(p.obj[0]), y(p.obj[1]), 2.6, fill, local ? LOCAL : "none", p.id,
      `${p.id}${local ? ` · ${p.origin.replace("-", " search, ")}-leaning` : ""}\n${famName(p.family)}\n${tierLabel(p.tier)} ${label(p)}`);
  }
  if (S.tiers.has("bem")) {
    for (const f of fin) {
      if (candIds.has(f.id)) continue;
      dot(x(f.obj[0]), y(f.obj[1]), 4.5, FINALIST, "#0d0d0d", f.id, `${f.id} · finalist${f.pareto ? " · Pareto" : ""}\n${famName(f.family)}\n${tierLabel(B.tiers.rescore)} ${label(f)}`);
    }
  }
  const labels: { x: number; y: number; s: string }[] = [];
  for (const c of B.candidates) {
    if (!S.families.has(c.family)) continue;
    const cx = x(c.obj[0]), cy = y(c.obj[1]);
    dot(cx, cy, 5.5, CANDIDATE, "#0d0d0d", c.id, `#${c.rank} ${c.id}\n${famName(c.family)}\n${tierLabel(B.tiers.rescore)} ${label(c)}`);
    labels.push({ x: cx + 8, y: cy + 4, s: `#${c.rank}` });
  }
  labels.sort((a, b) => a.y - b.y).forEach((l, i, ls) => {
    if (i && l.y - ls[i - 1].y < 11 && Math.abs(l.x - ls[i - 1].x) < 26) l.y = ls[i - 1].y + 11;
    txt(l.x, l.y, l.s, { fill: "#ffffff" });
  });
  const sel = selected();
  if (sel) {
    const o = sel.cand?.obj ?? sel.fin?.obj ?? sel.point?.obj;
    if (o) el("circle", { cx: x(o[0]), cy: y(o[1]), r: 9, fill: "none", stroke: "#ffffff", "stroke-width": 1.5, "pointer-events": "none" });
  }
}

// ------------------------------------------------------------------ inspector
interface Selected {
  id: string;
  family: string;
  design: Design;
  cand?: EncCandidate;
  fin?: EncFinalist;
  point?: EncPoint;
}

function selected(): Selected | null {
  const B = S.run.builds[S.build];
  const cand = B.candidates.find((c) => c.id === S.id);
  const fin = B.finalists.find((f) => f.id === S.id);
  const point = S.pts.find((p) => p.id === S.id);
  const design = cand?.design ?? point?.design;
  if (!design) return null;
  return { id: S.id, family: cand?.family ?? fin?.family ?? point!.family, design, cand, fin, point };
}

function inspect() {
  S.host.syncUrl(S.build, S.id);
  const host = $("#inspector");
  const s = selected();
  if (!s) {
    host.innerHTML = `<div class="card"><p class="hint">Pick a point or a candidate.</p></div>`;
    return;
  }
  const B = S.run.builds[S.build];
  const c = s.cand, p = s.point, full = c?.full;
  const d = s.design;
  const der = full?.derived ?? {};
  const top = full
    ? { tier: full.tier, score: full.score, pref: full.score_pref, err: full.target_error_db, verdict: full.verdict }
    : s.fin
      ? { tier: B.tiers.rescore, score: s.fin.full.score, pref: s.fin.full.score_pref, err: s.fin.full.target_error_db, verdict: s.fin.full.verdict }
      : { tier: p!.tier, score: p!.score, pref: p!.score_pref, err: p!.err, verdict: undefined };
  const screen = c?.screen ?? p?.screen ?? (p?.tier === "lumped" ? { score: p.score, target_error_db: p.err } : null);
  const badges = [
    c ? `<em class="accent">Candidate #${c.rank}</em>` : "",
    s.fin || c ? `<em>finalist (${esc(B.tiers.rescore)})</em>` : "",
    (c?.pareto ?? s.fin?.pareto) ? `<em>Pareto front</em>` : "",
    p && p.origin !== "sample" ? `<em>${esc(p.origin.replace("-", " search, "))}-leaning</em>` : "",
    `<em>${esc(boxSummary(d))}</em>`,
  ].join("");
  const vented = d.box?.type === "vented";
  const sw = full?.curves.sweep;
  const pol = full?.curves.polar;
  host.innerHTML = `
  <div class="card insp">
    <div class="insp-head">
      <div><p class="eyebrow">${esc(famName(s.family))}</p><h2>${esc(s.id)}</h2><p class="badges">${badges}</p></div>
      <div class="actions">
        <a class="btn primary" href="${studioUrl(d)}" target="_blank" rel="noopener">Open in enclosure modeller ↗</a>
        <button class="btn" id="copy">Copy design JSON</button>
        <button class="btn" id="dl">Download</button>
        ${c?.export.markdown ? `<button class="btn" id="sheet">Build sheet</button>` : ""}
      </div>
    </div>
    <div class="viewer-wrap"><div id="view"></div>
      <p class="view-note">Cabinet preview from the current WaveOpt geometry (cones blue, ports orange). <span id="view-info"></span></p>
    </div>
    <dl class="stats">
      <div><dt>Score (${esc(tierLabel(top.tier))})</dt><dd>${fx(top.score)} <small>${esc(top.verdict ?? "")}</small></dd></div>
      <div><dt>Preference proxy</dt><dd>${fx(top.pref)}</dd></div>
      <div><dt>Target error</dt><dd>${fx(top.err, 2)} <small>dB</small></dd></div>
      ${screen && top.tier !== "lumped" ? `<div><dt>Lumped screen</dt><dd>${fx(screen.score)} <small>${fx(screen.target_error_db, 2)} dB</small></dd></div>` : ""}
      <div><dt>F3</dt><dd>${fx(der.f3 ?? p?.f3, 0)}${ok(full?.bem?.f3_bem ?? p?.f3_bem) ? ` <small>lumped · ${fx(full?.bem?.f3_bem ?? p?.f3_bem, 0)} BEM</small>` : ` <small>Hz lumped</small>`}</dd></div>
      <div><dt>Vb${vented ? " · Fb" : ""}</dt><dd>${fx(d.box?.vb)} <small>L</small>${vented ? ` · ${fx(der.fb ?? p?.fb)} <small>Hz</small>` : ""}</dd></div>
      <div><dt>Cabinet W×H×D</dt><dd>${fx(d.cabinet?.width, 0)} × ${fx(d.cabinet?.height, 0)} × ${fx(d.cabinet?.depth, 0)} <small>mm</small></dd></div>
    </dl>
    <h3>SPL <span class="dim">${esc(sw ? `${S.run.drive_v ?? 2.83} V / 1 m` : "lumped half space and BEM free field")}</span></h3>
    <div id="spl" class="chart"></div>
    <h3>Group delay <span class="dim">${full ? `scored response, ${esc(tierLabel(full.tier))}` : "lumped"}</span></h3>
    <div id="gd" class="chart"></div>
    ${sw ? `<h3>Excursion <span class="dim">linear at ${fx(sw.drive_v)} V; dots: nonlinearity proxy</span></h3><div id="xc" class="chart"></div>${xmaxHtml(sw)}` : ""}
    ${sw && vented && sw.port_velocity_ms ? `<h3>Port air velocity <span class="dim">linear at ${fx(sw.drive_v)} V; dots: nonlinearity proxy</span></h3><div id="pv" class="chart"></div>` : ""}
    ${pol ? `<h3>Polars <span class="dim">normalised to on axis, ${esc(tierLabel(full!.tier))}</span></h3>
      <div class="freq"><input type="range" id="fsel" min="0" max="${pol.freqs.length - 1}" value="${nearest(pol.freqs, S.freq)}"><output id="fout"></output></div>
      <div class="polars"><div id="polar" class="chart"></div><div><div id="isoH" class="chart"></div><div id="isoV" class="chart"></div><div id="isoLeg"></div></div></div>` : ""}
    ${full?.curves.di ? `<h3>Directivity index <span class="dim">H/V orbits</span></h3><div id="di" class="chart"></div>` : ""}
    ${full ? scoresHtml(full) : p ? `<h3>Subscores <span class="dim">${esc(S.run.scorer)}, ${esc(tierLabel(p.tier))}</span></h3>${barsHtml(subscoreRowsFrom(p.subscores))}` : ""}
    ${c ? candidateDetails(c) : ""}
    ${full ? notes(full) : ""}
    <details class="params" ${c ? "" : "open"}><summary>Design parameters</summary>${paramTable(d)}</details>
  </div>`;
  $("#copy", host).onclick = async () => {
    await navigator.clipboard.writeText(JSON.stringify(d, null, 2));
    ($("#copy", host) as HTMLButtonElement).textContent = "Copied";
  };
  const download = (name: string, text: string, type: string) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name;
    a.click();
  };
  $("#dl", host).onclick = () => download(`${s.id}.json`, JSON.stringify(d, null, 2), "application/json");
  const sheet = $("#sheet", host);
  if (sheet && c?.export.markdown) sheet.onclick = () => download(`${s.id}-build-sheet.md`, c.export.markdown!, "text/markdown");
  charts(s);
  S.host.view3d(d);
}

function nearest(arr: number[], x: number): number {
  let b = 0;
  arr.forEach((v, i) => { if (Math.abs(Math.log(v / x)) < Math.abs(Math.log(arr[b] / x))) b = i; });
  return b;
}

function charts(s: Selected) {
  const full = s.cand?.full;
  const p = s.point;
  const band = (S.run.target?.band_hz ?? null) as [number, number] | null;
  const bands = band ? [{ from: band[0], to: band[1], label: "scored band" }] : undefined;
  const sw = full?.curves.sweep;
  // SPL: lumped (half space) and BEM (free field), with the target where the scorer drew one.
  const spl: Series[] = [];
  if (full) {
    const cv = full.curves;
    if (sw) spl.push({ name: "Lumped (half space)", color: C.ref, emphasis: "ref", points: curve(sw.freqs, sw.spl) });
    spl.push({ name: full.tier === "lumped" || /^dry-run/.test(full.tier) ? "Scored (lumped)" : "Scored (BEM)", color: C.s1, points: curve(cv.freqs, cv.spl_axis) });
    spl.push({ name: "Target", color: C.s3, dash: "5 4", points: curve(cv.freqs, cv.target_db) });
  } else if (p) {
    spl.push({ name: "Lumped (half space)", color: p.spl_bem ? C.ref : C.s1, emphasis: p.spl_bem ? "ref" : undefined, points: curve(p.freqs, p.spl) });
    if (p.spl_bem) spl.push({ name: "BEM (free field)", color: C.s1, points: curve(p.freqs, p.spl_bem) });
  }
  const top = Math.max(...spl.flatMap((x) => x.points.map((q) => q[1])).filter(Number.isFinite), 0);
  lineChart($("#spl"), spl, { height: 200, yDomain: [top - 40, top + 5], yUnit: " dB", yDigits: 1, bands });
  // Group delay: the scored response with the audibility threshold; the lumped curve for screened points.
  if (full) {
    const cv = full.curves;
    lineChart($("#gd"), [
      { name: "Group delay", color: C.s1, points: curve(cv.freqs, cv.gd_ms) },
      { name: "Audibility threshold", color: C.s2, dash: "5 4", points: curve(cv.freqs, cv.gd_threshold_ms) },
    ], { height: 160, yUnit: " ms", yDigits: 2, yDomain: [0, Math.max(5, ...cv.gd_ms.filter(Number.isFinite)) * 1.1] });
  } else if (p) {
    lineChart($("#gd"), [{ name: "Group delay", color: C.s1, points: curve(p.freqs, p.gd) }], { height: 160, yUnit: " ms", yDigits: 2 });
  }
  if (sw) {
    const xs: Series[] = sw.excursion_mm.map((ex, k) => ({ name: `Woofer ${k + 1}`, color: [C.s1, C.s2, C.s3, C.s4][k % 4], points: curve(sw.freqs, ex) }));
    if (sw.nl) xs.push({ name: `Proxy at ${fx(sw.drive_v)} V`, color: C.s4, dash: "1 5", points: curve(sw.nl.freqs, sw.nl.excursion_mm) });
    const xmax = Math.max(...sw.xmax_mm.filter(ok), 0);
    // Up to the in-band peak (below the band the linear excursion of a vented box runs off the chart).
    const peak = xmaxUse(sw, band ?? undefined)?.peak_mm ?? 0;
    const ymax = Math.max(xmax * 1.6, 1.1 * peak, ...(sw.nl?.excursion_mm ?? [0]).filter(ok));
    lineChart($("#xc"), xs, { height: 170, yUnit: " mm", yDigits: 1, yDomain: [0, ymax || 1], hlines: xmax ? [{ y: xmax, label: `Xmax ${fx(xmax)} mm`, color: "#ec835a" }] : [] });
    const pvHost = $("#pv");
    if (pvHost && sw.port_velocity_ms) {
      const pv: Series[] = [{ name: "Port (linear)", color: C.s2, points: curve(sw.freqs, sw.port_velocity_ms) }];
      if (sw.nl?.port_velocity_ms) pv.push({ name: "Proxy", color: C.s4, dash: "1 5", points: curve(sw.nl.freqs, sw.nl.port_velocity_ms) });
      lineChart(pvHost, pv, { height: 160, yUnit: " m/s", yDigits: 1, yDomain: [0, 40], hlines: [{ y: 17, label: "17 m/s chuffing", color: "#ec835a" }] });
    }
  }
  const pol = full?.curves.polar;
  if (pol) {
    const fsel = $<HTMLInputElement>("#fsel");
    const upd = () => {
      const i = +fsel.value;
      S.freq = pol.freqs[i];
      $("#fout").textContent = `${fmtHz(pol.freqs[i])} Hz`;
      const pick = (rows: number[][]) => pol.angles.map((a, j) => [a, rows[i][j]] as [number, number]);
      polarChart($("#polar"), pol.angles, [
        { name: "Horizontal", color: H_COLOR, points: pick(pol.h_db) },
        { name: "Vertical", color: V_COLOR, points: pick(pol.v_db) },
      ]);
    };
    fsel.oninput = upd;
    upd();
    heatmap($("#isoH"), pol.freqs, pol.angles, pol.h_db, { height: 130, angleLimit: 180 });
    heatmap($("#isoV"), pol.freqs, pol.angles, pol.v_db, { height: 130, angleLimit: 180 });
    heatLegend($("#isoLeg"));
  }
  const di = full?.curves.di;
  if (di) lineChart($("#di"), [{ name: "DI", color: C.s1, points: curve(di.freqs, di.di) }], { height: 140, yUnit: " dB", yDigits: 1 });
}

function xmaxHtml(sw: Sweep): string {
  const band = S.run.target?.band_hz as [number, number] | undefined;
  const u = xmaxUse(sw, band);
  if (!u) return "";
  const cls = u.ratio > 1 ? "bad" : "good";
  return `<p class="hint"><span class="${cls}">Peak ${fx(u.peak_mm)} mm = ${fx(100 * u.ratio, 0)} % of Xmax ${fx(u.xmax_mm)} mm</span> (woofer ${u.driver + 1}, ${fmtHz(u.hz)} Hz${band ? `, in the scored band` : ""}).</p>`;
}

const subscoreRowsFrom = (sub: Record<string, number | null>): SubRow[] => {
  const w = S.run.weights?.[S.run.scorer];
  return w ? subscoreRows({ score: null, subscores: sub ?? {}, weights: w }) : [];
};

function barsHtml(rows: SubRow[]): string {
  if (!rows.length) return `<p class="hint">No subscores.</p>`;
  return `<table class="data bars">${rows.map((r) => `<tr><td>${esc(r.label)}</td><td class="bar"><span style="width:${r.frac == null ? 0 : Math.round(100 * r.frac)}%"></span></td><td>${r.points == null ? "n/a" : fx(r.points)} / ${fx(r.weight, 0)}</td></tr>`).join("")}</table>`;
}

function scoresHtml(full: EncFull): string {
  const sets = Object.entries(full.scores ?? {}) as [string, ScoreSet][];
  return `<div class="two">${sets.map(([k, set]) => `<div><h3>${esc(set.label ?? `${k} scorer`)} <span class="dim">${fx(set.score)}${k === S.run.scorer ? " · headline" : ""}</span></h3>${barsHtml(subscoreRows(set))}</div>`).join("")}</div>`;
}

function notes(full: EncFull): string {
  if (!full.notes_good?.length && !full.notes_bad?.length) return "";
  return `<ul class="notes">${(full.notes_good ?? []).map((n) => `<li class="good">${esc(n)}</li>`).join("")}${(full.notes_bad ?? []).map((n) => `<li class="bad">${esc(n)}</li>`).join("")}</ul>`;
}

function candidateDetails(c: EncCandidate): string {
  const nl = c.nonlinear ?? {};
  const st = c.structure ?? {};
  const d = c.design, der = c.full.derived ?? {}, bem = c.full.bem ?? {};
  const port = d.box?.type === "vented" ? d.box.port : null;
  return `
  <div class="two">
    <div>
      <h3>Nonlinearity proxy <span class="dim">${fx(nl.drive_v ?? S.run.nl_drive_v)} V</span></h3>
      <table class="data">
        <tr><td>THD max</td><td>${fx(nl.thd_max_pct, 2)} %</td></tr>
        <tr><td>H2 / H3 max</td><td>${fx(nl.h2_max_pct, 2)} / ${fx(nl.h3_max_pct, 2)} %</td></tr>
        <tr><td>Compression max</td><td>${fx(nl.compression_max_db, 2)} dB</td></tr>
        ${port ? `<tr><td>Port compression max</td><td>${fx(nl.port_compression_max_db, 2)} dB</td></tr><tr><td>Chuffing risk</td><td class="${nl.chuffing_risk ? "bad" : "good"}">${nl.chuffing_risk ? "yes" : "no"}</td></tr>` : ""}
      </table>
      <h3>Cabinet</h3>
      <table class="data">
        <tr><td>Panel radiation re direct</td><td>${fx(st.panel_rad_rel_db)} dB</td></tr>
        <tr><td>Brace mass</td><td>${fx(st.brace_mass_kg, 2)} kg</td></tr>
        <tr><td>Baffle step</td><td>${fx(bem.baffle_step_db)} dB${ok(bem.baffle_step_hz) ? ` at ${fx(bem.baffle_step_hz, 0)} Hz` : ""}</td></tr>
        <tr><td>Sensitivity (2.83 V)</td><td>${fx(der.sensitivity_2v83_db)} dB</td></tr>
        <tr><td>Max SPL (passband)</td><td>${fx(der.max_spl_passband_db)} dB</td></tr>
        <tr><td>|Z| min</td><td>${fx(der.z_min)} Ω</td></tr>
      </table>
    </div>
    <div>
      <h3>Build sheet <span class="dim">${esc(c.export.folder ?? "")}</span></h3>
      <table class="data"><tr><th>part</th><th>qty</th><th>L × W × T mm</th></tr>${cutListRows(c.export).map(([a, n, s]) => `<tr><td>${esc(a)}</td><td>${n}</td><td>${s}</td></tr>`).join("")}</table>
      ${port ? `<p class="hint">Port: ${port.count} × Ø${fx(port.shape?.diameter, 0)} mm, ${fx(port.length, 0)} mm long, ${esc(port.position)} panel; Fb ${fx(der.fb)} Hz.</p>` : ""}
      ${c.export.lowpass.map((l) => `<p class="hint">Woofer ${l.slot} low-pass at ${fx(l.fc, 0)} Hz (2nd-order Butterworth into Re): L = ${fx(l.l_mh, 2)} mH, C = ${fx(l.c_uf, 0)} µF.</p>`).join("")}
    </div>
  </div>
  <p class="hint">Why a finalist: ${esc(c.why)}.</p>`;
}

function paramTable(d: Design): string {
  const b = d.box ?? {}, c = d.cabinet ?? {};
  const rows: [string, string][] = [
    ["Cabinet", `${fx(c.width, 0)} × ${fx(c.height, 0)} × ${fx(c.depth, 0)} mm · ${fx(c.wall, 0)} mm walls · edge radius ${fx(c.edge_radius, 0)} mm`],
    ["Box", `${b.type} · Vb ${fx(b.vb)} L (displacement ${fx(b.displacement, 2)} L) · fill ${b.fill} · Ql ${fx(b.ql, 0)}`],
  ];
  if (b.type === "vented" && b.port) rows.push(["Port", `${b.port.count} × Ø${fx(b.port.shape?.diameter, 0)} mm · ${fx(b.port.length, 0)} mm · ${b.port.position} · ${String(b.port.ends ?? "").replace(/_/g, " ")} · row y ${fx(c.port_y, 0)} mm`]);
  for (const [k, s] of (d.drivers ?? []).entries()) {
    const f = s.filter ?? {};
    const filt = f.kind === "lowpass" ? `low-pass order ${f.order} at ${fx(f.fc, 0)} Hz` : f.kind === "none" || !f.kind ? "no filter" : String(f.kind);
    rows.push([`Driver ${k + 1}`, `${s.driver?.preset ?? "custom"} · x ${fx(s.x, 0)}, y ${fx(s.y, 0)} mm · ${s.polarity ?? "normal"} · ${filt}`]);
  }
  rows.push(["Wiring", String(d.wiring ?? "parallel")]);
  const br = d.structure?.braces ?? [];
  rows.push(["Bracing", br.length ? br.map((x: any) => `${fx(x.width_mm, 0)}×${fx(x.depth_mm, 0)} mm ${x.axis} at u ${fx(x.u, 2)}`).join(" · ") : "none"]);
  return `<table class="data">${rows.map(([a, v]) => `<tr><td>${esc(a)}</td><td>${esc(v)}</td></tr>`).join("")}</table>`;
}
