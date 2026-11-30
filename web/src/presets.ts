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
  /** Phase plug comparisons only: on-axis SPL (dB) and normalised Re(Z) per frequency. */
  on_axis?: number[];
  impedance_re?: number[];
}

interface Row {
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
  /** Phase plug presets: the same design solved with the plug switched off. */
  plug_off?: { quick: Solve; full: Solve };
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
const OFF_DASH = "5 4";

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const f0 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : x.toFixed(0));
const f1 = (x?: number | null) => (x == null || !Number.isFinite(x) ? "–" : x.toFixed(1));

/** The design with its phase plug switched off. */
function plugOff(d: Design): Design {
  const o = structuredClone(d);
  o.phase_plug.enabled = false;
  return o;
}

/** Score change from switching the plug on, at the current tier (null when either solve is missing). */
function plugDelta(r: Row): number | null {
  const on = r[state.tier];
  const off = r.plug_off?.[state.tier];
  return off && solved(on) && solved(off) ? on.score - off.score : null;
}

const signed = (x: number, d = 1) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(d)}`;

function studioUrl(d: Design): string {
  const enc = btoa(unescape(encodeURIComponent(JSON.stringify(d))));
  return `/studio?mode=waveguide#d=${enc}`;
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
    r.plug_off ? plugTag(r) : "",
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

function plugTag(r: Row): string {
  const dlt = plugDelta(r);
  const p = r.design.phase_plug;
  const title = `Ø${f1(p.diameter)} mm phase plug, tip ${f1(p.length)} mm in front of the throat. Score with the plug switched off: ${dlt == null ? "–" : f1(r[state.tier].score - dlt)}`;
  return `<em class="${dlt != null && dlt > 0 ? "good" : "warn"}" title="${esc(title)}">phase plug${dlt == null ? "" : ` · ${signed(dlt)} vs off`}</em>`;
}

/** With / without the phase plug: sub-scores side by side and the curves a plug is meant to improve. */
function plugHtml(r: Row, s: Solve): string {
  const off = r.plug_off?.[state.tier];
  if (!off || !solved(off)) return "";
  const p = r.design.phase_plug;
  const rows = Object.keys(SUB_LABEL)
    .map((k) => {
      const a = (off.subscores[k] ?? 0) * SUB_POINTS[k];
      const b = (s.subscores[k] ?? 0) * SUB_POINTS[k];
      const d = b - a;
      return `<tr><td>${esc(SUB_LABEL[k])}</td><td>${f1(a)}</td><td>${f1(b)}</td><td class="${d > 0.05 ? "good" : d < -0.05 ? "bad" : ""}">${signed(d)}</td></tr>`;
    })
    .join("");
  const d = s.score - off.score;
  return `<div class="ps-plug">
    <h3>Phase plug on vs off</h3>
    <p class="hint">The same design solved twice: with its Ø${f1(p.diameter)} mm ${esc(p.nose)}-nosed plug (tip ${f1(p.length)} mm
      in front of the throat) and with the plug switched off. Dashed curves are without the plug.
      <a href="${esc(studioUrl(plugOff(r.design)))}">Open without the plug</a></p>
    <div class="ps-plug-grid">
      <table class="data ps-plug-table">
        <thead><tr><th>Sub-score</th><th>Off</th><th>On</th><th>Change</th></tr></thead>
        <tbody>${rows}<tr class="ps-plug-total"><td>Score</td><td>${f1(off.score)}</td><td>${f1(s.score)}</td><td class="${d > 0 ? "good" : "bad"}">${signed(d)}</td></tr></tbody>
      </table>
      <div class="ps-chart" data-plug-chart="onaxis:${r.index}"></div>
      <div class="ps-chart" data-plug-chart="z:${r.index}"></div>
    </div>
  </div>`;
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
    ${plugHtml(r, s)}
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
    const off = r.plug_off?.[state.tier];
    if (off && solved(off)) {
      series.push(
        { name: "H, plug off", color: H_COLOR, dash: OFF_DASH, points: off.freqs.map((f, i) => [f, off.beamwidth_h[i]]) },
        { name: "V, plug off", color: V_COLOR, dash: OFF_DASH, points: off.freqs.map((f, i) => [f, off.beamwidth_v[i]]) },
      );
    }
    lineChart(host, series, { height: 200, yLabel: "−6 dB beamwidth (°)", yUnit: "°", yDigits: 0, yDomain: [0, 200] });
  });
  document.querySelectorAll<HTMLElement>("[data-plug-chart]").forEach((host) => {
    const [kind, idx] = host.dataset.plugChart!.split(":");
    const r = rec.presets.find((x) => x.index === Number(idx));
    const on = r?.[state.tier];
    const off = r?.plug_off?.[state.tier];
    if (!on || !off || !on.on_axis || !off.on_axis || !on.impedance_re || !off.impedance_re) return;
    const sorted = (s: Solve, ys: number[]) => s.freqs.map((f, i): [number, number] => [f, ys[i]]).sort((a, b) => a[0] - b[0]);
    if (kind === "onaxis") {
      // Relative to each one's level near 1 kHz: the shape, not the absolute level (the plug shrinks the driven area).
      const rel = (s: Solve) => {
        const pts = sorted(s, s.on_axis!);
        const ref = pts.reduce((a, p) => (Math.abs(Math.log(p[0] / 1000)) < Math.abs(Math.log(a[0] / 1000)) ? p : a))[1];
        return pts.map(([f, y]): [number, number] => [f, y - ref]);
      };
      lineChart(host, [
        { name: "On axis, plug on", color: H_COLOR, points: rel(on) },
        { name: "plug off", color: H_COLOR, dash: OFF_DASH, points: rel(off) },
      ], { height: 180, yLabel: "On-axis SPL re 1 kHz (dB)", yUnit: " dB", yDigits: 1 });
    } else {
      lineChart(host, [
        { name: "Re(Z) throat load, plug on", color: V_COLOR, points: sorted(on, on.impedance_re) },
        { name: "plug off", color: V_COLOR, dash: OFF_DASH, points: sorted(off, off.impedance_re) },
      ], { height: 180, yLabel: "Normalised Re(Z)", yDigits: 2 });
    }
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
