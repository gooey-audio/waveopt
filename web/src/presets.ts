// Preset scores (/presets): every built-in waveguide preset with its BEM score solved ahead of time, so you can see
// which ones land in the Good / Excellent range without running each in the studio. Filters by score, driver and
// mount; a row expands to its beamwidth curves and score notes; "Open" hands the preset to the waveguide modeller.
// Data is written by scripts/dev/preset_scores.py into web/public/presets/ (python/tests/test_preset_scores.py
// fails while it is stale).

import "./findings.css";
import "./presets.css";

import { lineChart, type Series } from "./charts";

type Design = Record<string, any>;

interface Solve {
  tier: string;
  error?: string;
  /** Not precomputed (lens presets unless the script ran with --lens). */
  skipped?: string;
  score: number;
  verdict: string;
  subscores: Record<string, number>;
  median_beamwidth: [number, number];
  freqs: number[];
  beamwidth_h: number[];
  beamwidth_v: number[];
  notes_good: string[];
  notes_bad: string[];
  triangles?: number;
  symmetry?: string;
}

export interface Row {
  index: number;
  name: string;
  driver: string;
  mount: string;
  shape: string;
  rim_mm: [number, number];
  depth_mm: number;
  throat: [number, number];
  lens: boolean;
  quick: Solve;
  full: Solve;
  thumb: string;
  design: Design;
}

interface Record_ {
  generated: string;
  waveopt_commit: string;
  backend: string;
  tiers: Record<string, string>;
  presets: Row[];
}

type Tier = "full" | "quick";

const SUB_LABEL: Record<string, string> = {
  pattern_control: "Pattern control",
  constant_directivity: "Constant beamwidth",
  lobing: "Clean polars",
  di_smoothness: "Smooth DI",
  impedance: "Smooth throat load",
};
const SUB_POINTS: Record<string, number> = { pattern_control: 25, constant_directivity: 25, lobing: 20, di_smoothness: 15, impedance: 15 };
const DRIVER_LABEL: Record<string, string> = { compression: "Compression driver", dome_tweeter: "Dome tweeter" };
const MOUNT_LABEL: Record<string, string> = { baffle: "In a baffle", free: "Free-standing" };
const SHAPE_LABEL: Record<string, string> = { rectangle: "Rounded rectangle", oval: "Oval", superellipse: "Superellipse" };
const H_COLOR = "#3987e5";
const V_COLOR = "#e8a33d";

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const f0 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : x.toFixed(0));
const f1 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : x.toFixed(1));

function studioUrl(d: Design): string {
  const enc = btoa(unescape(encodeURIComponent(JSON.stringify(d))));
  return `/?mode=waveguide#d=${enc}`;
}

function band(score: number): string {
  return score >= 80 ? "excellent" : score >= 65 ? "good" : score >= 50 ? "fair" : "poor";
}

// Filters live in the query string so a filtered view can be shared.
const params = new URLSearchParams(location.search);
const state = {
  tier: (params.get("tier") === "quick" ? "quick" : "full") as Tier,
  min: Number(params.get("min") ?? 0) || 0,
  driver: params.get("driver") ?? "all",
  mount: params.get("mount") ?? "all",
  sort: params.get("sort") ?? "score",
  open: new Set<number>(),
};

function syncUrl() {
  const q = new URLSearchParams();
  if (state.tier !== "full") q.set("tier", state.tier);
  if (state.min) q.set("min", String(state.min));
  if (state.driver !== "all") q.set("driver", state.driver);
  if (state.mount !== "all") q.set("mount", state.mount);
  if (state.sort !== "score") q.set("sort", state.sort);
  const s = q.toString();
  history.replaceState(null, "", `${location.pathname}${s ? `?${s}` : ""}`);
}

const solved = (s: Solve) => !s.error && !s.skipped;
const scoreOf = (r: Row) => (solved(r[state.tier]) ? r[state.tier].score : -1);

function visible(rec: Record_): Row[] {
  const rows = rec.presets.filter(
    (r) => (state.min === 0 || scoreOf(r) >= state.min) && (state.driver === "all" || r.driver === state.driver) && (state.mount === "all" || r.mount === state.mount),
  );
  const by: Record<string, (a: Row, b: Row) => number> = {
    score: (a, b) => scoreOf(b) - scoreOf(a),
    order: (a, b) => a.index - b.index,
    name: (a, b) => a.name.localeCompare(b.name),
  };
  return rows.sort(by[state.sort] ?? by.score);
}

function seg(name: string, value: string, options: [string, string][]): string {
  return `<div class="seg" data-seg="${name}">${options
    .map(([v, label]) => `<button type="button" data-v="${esc(v)}" aria-pressed="${v === value}">${esc(label)}</button>`)
    .join("")}</div>`;
}

function subBars(s: Solve): string {
  return Object.keys(SUB_LABEL)
    .map((k) => {
      const v = s.subscores?.[k] ?? 0;
      return `<span class="ps-sub" title="${esc(SUB_LABEL[k])}: ${f1(v * SUB_POINTS[k])} of ${SUB_POINTS[k]} points"><i style="width:${Math.round(v * 100)}%"></i></span>`;
    })
    .join("");
}

function rowHtml(r: Row): string {
  const s = r[state.tier];
  const other = r[state.tier === "full" ? "quick" : "full"];
  const open = state.open.has(r.index);
  const scoreCell = s.skipped
    ? `<span class="ps-score"><b class="none">–</b><small>not precomputed</small></span>`
    : s.error
      ? `<span class="ps-score"><b class="poor">–</b><small>solve failed</small></span>`
      : `<span class="ps-score"><b class="${band(s.score)}">${f1(s.score)}</b><small>${esc(s.verdict)} · ${state.tier === "full" ? "Quick" : "Full"} ${solved(other) ? f1(other.score) : "–"}</small></span>`;
  const tags = [
    `<em class="t-driver-${esc(r.driver)}">${esc(DRIVER_LABEL[r.driver] ?? r.driver)}</em>`,
    `<em class="t-mount">${esc(MOUNT_LABEL[r.mount] ?? r.mount)}</em>`,
    `<em>${esc(SHAPE_LABEL[r.shape] ?? r.shape)}</em>`,
    !r.lens ? "" : solved(s) ? `<em class="warn" title="Lens presets are solved on the lens tiers, so the score covers a lower band">lens · to ${state.tier === "full" ? "8" : "5"} kHz</em>` : "<em>lens</em>",
  ].join("");
  return `<article class="ps-row${open ? " open" : ""}" data-i="${r.index}">
    <button type="button" class="ps-main" aria-expanded="${open}" title="Show beamwidth and notes">
      <img class="ps-thumb" src="/presets/${esc(r.thumb)}" alt="" loading="lazy" width="80" height="80" />
      <span class="ps-name"><span>${esc(r.name)}</span><span class="li-tags">${tags}</span></span>
      ${scoreCell}
      <span class="ps-subs" aria-label="Sub-scores">${solved(s) ? subBars(s) : ""}</span>
      <span class="li-num"><b>${!solved(s) ? "–" : `${f0(s.median_beamwidth[0])}° × ${f0(s.median_beamwidth[1])}°`}</b><small>median H × V</small></span>
      <span class="li-num"><b>${f0(r.rim_mm[0])} × ${f0(r.rim_mm[1])} × ${f0(r.depth_mm)}</b><small>mouth W × H, depth mm</small></span>
    </button>
    <a class="btn ps-open" href="${esc(studioUrl(r.design))}">Open</a>
    ${open ? detailHtml(r, s) : ""}
  </article>`;
}

function detailHtml(r: Row, s: Solve): string {
  if (s.skipped) return `<div class="ps-detail"><p class="hint">Not precomputed: ${esc(s.skipped)}.</p></div>`;
  if (s.error) return `<div class="ps-detail"><p class="bad">The ${esc(s.tier)} solve failed: ${esc(s.error)}</p></div>`;
  const subs = Object.keys(SUB_LABEL)
    .map((k) => `<div><dt>${esc(SUB_LABEL[k])}</dt><dd>${f1((s.subscores[k] ?? 0) * SUB_POINTS[k])}<small> / ${SUB_POINTS[k]}</small></dd></div>`)
    .join("");
  const notes = [...s.notes_good.map((n) => `<li class="good">${esc(n)}</li>`), ...s.notes_bad.map((n) => `<li class="bad">${esc(n)}</li>`)].join("");
  return `<div class="ps-detail">
    <div class="ps-chart" data-chart="${r.index}"></div>
    <div>
      <dl class="stats ps-stats">${subs}</dl>
      <ul class="ps-notes">${notes}</ul>
      <p class="hint">Throat ${f1(r.throat[0])} mm at ${f1(r.throat[1])}° · ${esc(s.tier)} tier${s.triangles ? ` · ${s.triangles.toLocaleString()} triangles (${esc(s.symmetry ?? "")} model)` : ""}</p>
    </div>
  </div>`;
}

function drawCharts(rec: Record_) {
  document.querySelectorAll<HTMLElement>("[data-chart]").forEach((host) => {
    const r = rec.presets.find((x) => x.index === Number(host.dataset.chart));
    if (!r) return;
    const s = r[state.tier];
    if (!solved(s)) return;
    const series: Series[] = [
      { name: "Horizontal", color: H_COLOR, points: s.freqs.map((f, i) => [f, s.beamwidth_h[i]]) },
      { name: "Vertical", color: V_COLOR, points: s.freqs.map((f, i) => [f, s.beamwidth_v[i]]) },
    ];
    lineChart(host, series, { height: 200, yLabel: "−6 dB beamwidth (°)", yUnit: "°", yDigits: 0, yDomain: [0, 200] });
  });
}

function render(rec: Record_) {
  const app = document.getElementById("app")!;
  const rows = visible(rec);
  const all = rec.presets;
  const count = (min: number) => all.filter((r) => scoreOf(r) >= min).length;
  app.innerHTML = `
    <div class="fx-head">
      <div>
        <p class="eyebrow">Waveguide presets</p>
        <h1>Preset scores</h1>
        <p class="lede">Every built-in waveguide preset, solved ahead of time with the studio's BEM and score, so you can see
          which land in the Good (65+) or Excellent (80+) range before opening one. Click a row for its beamwidth and score
          notes; <b>Open</b> loads it in the waveguide modeller.</p>
      </div>
      <dl class="stats ps-counts">
        <div><dt>Presets</dt><dd>${all.length}</dd></div>
        <div><dt>70+</dt><dd>${count(70)}</dd></div>
        <div><dt>80+</dt><dd>${count(80)}</dd></div>
      </dl>
    </div>
    <div class="fx-note"><p>Dome tweeters: switching a compression-driver preset to <i>Dome tweeter</i> keeps its 25.4 mm throat,
      narrower than the 30 mm dome, and typically costs about 20 points. Filter to <b>Dome tweeter</b> for presets designed around one.</p></div>
    <div class="lib-filters ps-filters">
      ${seg("tier", state.tier, [["full", "Full"], ["quick", "Quick"]])}
      ${seg("min", String(state.min), [["0", "Any score"], ["65", "65+"], ["70", "70+"], ["80", "80+"]])}
      ${seg("driver", state.driver, [["all", "Any driver"], ["compression", "Compression"], ["dome_tweeter", "Dome tweeter"]])}
      ${seg("mount", state.mount, [["all", "Any mount"], ["baffle", "Baffle"], ["free", "Free-standing"]])}
      <label class="ps-sort">Sort <select data-sort>
        <option value="score"${state.sort === "score" ? " selected" : ""}>Score</option>
        <option value="order"${state.sort === "order" ? " selected" : ""}>Studio order</option>
        <option value="name"${state.sort === "name" ? " selected" : ""}>Name</option>
      </select></label>
      <span class="ps-shown">${rows.length} shown</span>
    </div>
    <div class="ps-list">${rows.length ? rows.map(rowHtml).join("") : `<p class="fx-status">No preset matches these filters.</p>`}</div>
    <p class="hint ps-foot">${esc(rec.tiers[state.tier])}; ${esc(rec.backend)}. Generated ${esc(rec.generated)} at WaveOpt
      <code>${esc(rec.waveopt_commit)}</code> by <code>scripts/dev/preset_scores.py</code>. The studio's browser solver uses the
      same solver and score, so a fresh run should match to within a point. Scores are screening heuristics: read them with the plots.</p>`;
  drawCharts(rec);
}

async function main() {
  const app = document.getElementById("app")!;
  let rec: Record_;
  try {
    const r = await fetch("/presets/scores.json");
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    rec = await r.json();
  } catch (e) {
    app.innerHTML = `<p class="fx-status">Could not load preset scores (${esc((e as Error).message)}).</p>`;
    return;
  }
  render(rec);
  app.addEventListener("click", (ev) => {
    const t = ev.target as HTMLElement;
    const b = t.closest<HTMLButtonElement>("[data-seg] button");
    if (b) {
      const name = b.parentElement!.dataset.seg!;
      const v = b.dataset.v!;
      if (name === "tier") state.tier = v as Tier;
      else if (name === "min") state.min = Number(v);
      else if (name === "driver") state.driver = v;
      else if (name === "mount") state.mount = v;
      syncUrl();
      render(rec);
      return;
    }
    const main = t.closest<HTMLButtonElement>(".ps-main");
    if (main) {
      const i = Number(main.closest<HTMLElement>(".ps-row")!.dataset.i);
      if (state.open.has(i)) state.open.delete(i);
      else state.open.add(i);
      render(rec);
    }
  });
  app.addEventListener("change", (ev) => {
    const sel = (ev.target as HTMLElement).closest<HTMLSelectElement>("[data-sort]");
    if (!sel) return;
    state.sort = sel.value;
    syncUrl();
    render(rec);
  });
}

void main();
