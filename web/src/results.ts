// Results panel: run controls, instant checks, score card, plots, print report.

import { api, followJob, type JobEvent } from "./api";
import { isImportedHere } from "./import/store";
import { FLAGS, hasFlag, isServerAvailable } from "./server";
import { BROWSER_BACKEND, runLocalJob } from "./bem/local_job";
import { ARC_DISTANCE_M, MIN_MESH_SCALE, TIERS, tiersFor, type PolarOrigin } from "./bem/pipeline";
import { bem_mesh } from "./pkg/horn_wasm";
import { LocalExploration } from "./bem/explore";
import { fmtDuration, sweepMessage, type SweepState } from "./bem/progress";
import { beamwidth, meshDelta, normalize, type FreqRow } from "./bem/convergence";
import { fmtHz, heatLegend, heatmap, lineChart, polarChart, type Series } from "./charts";
import type { Design } from "./params";
import { POLAR_REF_DEG, canExportPolars, polarFiles, polarZip } from "./polar_export";
import { fmtArea, fmtDist, fmtLen, fmtSize, onUnitsChange } from "./units";
import type { AcousticFieldCard } from "./acoustic_field";
import type { PressureView } from "./pressure";

const C = { s1: "#3987e5", s2: "#d95926", s3: "#199e70", s4: "#c98500", ref: "#898781" };

/** Auto-run stays a quick check: big lens meshes wait for an explicit Run. */
const AUTO_MAX_UNKNOWNS = 6000;

function autoRunTooBig(design: Design): boolean {
  try {
    const m = bem_mesh(JSON.stringify(design), "lens-quick", 1);
    const n = m.indices.length / 3;
    m.free();
    return n > AUTO_MAX_UNKNOWNS;
  } catch {
    return false;
  }
}

interface RunState {
  rows: FreqRow[];
  analysis: any | null;
  angles: number[];
  design: Design | null;
  meshSummary: any | null;
  tier: string;
  meshScale: number;
  origin: PolarOrigin;
  browser?: boolean;
}

const emptyRun = (design: Design | null = null, tier = "quick", meshScale = 1, origin: PolarOrigin = "mouth"): RunState => ({ rows: [], analysis: null, angles: [], design, meshSummary: null, tier, meshScale, origin });

/** "full × 0.5 (5,210 tris)" */
function meshLabel(r: RunState): string {
  const tris = r.meshSummary ? ` (${r.meshSummary.triangles.toLocaleString()} tris)` : "";
  return `${r.tier} × ${r.meshScale}${tris}${r.origin === "throat" ? " · throat origin" : ""}`;
}

function h<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, txt?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt !== undefined) e.textContent = txt;
  return e;
}

function card(title: string, sub?: string): [HTMLDivElement, HTMLDivElement] {
  const c = h("div", "card");
  const t = h("h3");
  t.append(document.createTextNode(title));
  const s = h("span", "sub", sub ?? "");
  t.appendChild(s);
  const body = h("div");
  c.append(t, body);
  return [c, body];
}

export class ResultsPanel {
  private el: HTMLElement;
  private getDesign: () => Design;
  private run: RunState = emptyRun();
  private acousticField: AcousticFieldCard | null = null;
  private ref: { rows: FreqRow[]; analysis: any; name: string; mesh: string } | null = null;
  /** The latest finished run and the one before it, for the mesh-convergence card. */
  private lastDone: RunState | null = null;
  private prevRun: RunState | null = null;
  private stop: (() => void) | null = null;
  private jobId: string | null = null;
  private autoTimer = 0;
  private lastDesign = "";
  private backends: any[] = [];
  private polarFreqIdx = -1;
  private dirTab: "h" | "v" = "h";
  // DOM
  private tierSel = h("select");
  private scaleIn = h("input");
  private originSel = h("select");
  private backendSel = h("select");
  private runBtn = h("button", "primary", "Simulate");
  private cancelBtn = h("button", "", "Cancel");
  private autoChk = h("input");
  private status = h("div", "backend-state");
  private bar = h("div", "progress");
  private msg = h("div", "muted");
  private checksBody!: HTMLDivElement;
  private scoreBody!: HTMLDivElement;
  private dirBody!: HTMLDivElement;
  private bwBody!: HTMLDivElement;
  private spinBody!: HTMLDivElement;
  private diBody!: HTMLDivElement;
  private zBody!: HTMLDivElement;
  private convCard!: HTMLDivElement;
  private convBody!: HTMLDivElement;
  private polarBody!: HTMLDivElement;
  private printBody!: HTMLDivElement;
  private exploreBody!: HTMLDivElement;
  private runLabel = h("div", "run-label");
  private meshNote!: HTMLSpanElement;
  private meshResolution = h("div", "mesh-resolution");
  private listenNote = h("p", "muted listen-note");
  private polarSub!: HTMLSpanElement;
  private exploreId: string | null = null;
  private localExplore: LocalExploration | null = null;
  private varyThroat = h("input");
  private exploreTimer = 0;
  private applyDesign: (d: Design) => void;
  /** Called when the solve tier or mesh scale changes (the Sim mesh view follows it). */
  onTierChange: (() => void) | null = null;

  constructor(el: HTMLElement, getDesign: () => Design, applyDesign: (d: Design) => void, private pressure: PressureView) {
    this.el = el;
    this.getDesign = getDesign;
    this.applyDesign = applyDesign;
    this.build();
    if (hasFlag(FLAGS.acousticField)) {
      void import("./acoustic_field").then(({ AcousticFieldCard }) => {
        if (!hasFlag(FLAGS.acousticField)) return;
        this.acousticField = new AcousticFieldCard(getDesign);
        this.scoreBody.parentElement?.after(this.acousticField.element);
        this.syncAcousticRun();
      }).catch(() => {}); // unavailable preview assets never interrupt ordinary analysis
    }
    onUnitsChange(() => {
      this.renderMeshResolution();
      this.renderListenNotes();
    });
    this.refreshBackends();
    setInterval(() => this.refreshBackends(), 3000);
  }

  /** The selected solve tier (a `TIERS` key). */
  get tier(): string {
    return this.tierSel.value || "quick";
  }

  /** Where the observation arcs are centred. */
  get polarOrigin(): PolarOrigin {
    return this.originSel.value === "throat" ? "throat" : "mouth";
  }

  /** Element sizes × this for manual runs (1 = the tier's mesh, smaller is finer). */
  get meshScale(): number {
    if (this.getDesign().reference) return 1;
    const v = this.scaleIn.valueAsNumber;
    return Number.isFinite(v) ? Math.min(1, Math.max(MIN_MESH_SCALE, v)) : 1;
  }

  private build() {
    const [runCard, runBody] = card("Simulation");
    this.meshNote = runCard.querySelector(".sub") as HTMLSpanElement;
    const row = h("div", "run-row");
    this.syncTiers(this.getDesign());
    this.tierSel.title =
      "Quick: coarser mesh, 16 frequencies to 16 kHz. Full: finer mesh, 32 frequencies to 20 kHz. " +
      "Boundary Lab: the Full mesh at Boundary Lab's 41 default frequencies, 200 Hz to 20 kHz. " +
      "Lens tiers (lens designs only) stop at 5 or 8 kHz: thin plates add unknowns over their whole area. " +
      "These are requested ranges, not validated accuracy limits; check mesh resolution.";
    this.tierSel.addEventListener("change", () => this.onTierChange?.());
    Object.assign(this.scaleIn, { type: "number", min: String(MIN_MESH_SCALE), max: "1", step: "0.05", value: "1", className: "mesh-scale" });
    this.scaleIn.title =
      "Mesh scale: element sizes × this. Smaller is finer and more accurate at high frequencies but slower: " +
      "scale s gives ~1/s² the unknowns, ~1/s⁴ the memory and ~1/s⁶ the solve time (0.7 ≈ 2× unknowns, 8× time; 0.5 ≈ 4×, 64×; 0.25 ≈ 16×, 4096×). " +
      "Meshes too big for memory are refused; the Sim mesh view shows the size first. " +
      "Auto-run and Suggest tweaks always use 1.";
    this.scaleIn.addEventListener("change", () => {
      this.scaleIn.value = String(this.meshScale);
      this.onTierChange?.();
    });
    const scale = h("label", "mesh-scale-label");
    scale.append("Mesh scale", this.scaleIn);
    for (const [value, label] of [["mouth", "Polars from mouth"], ["throat", "Polars from throat"]]) {
      const o = h("option", "", label);
      o.value = value;
      this.originSel.appendChild(o);
    }
    this.originSel.title =
      "Centre of the 2 m observation arcs. Mouth: the mouth-plane centre. Throat: the design's z = 0, " +
      "which is where Boundary Lab measures from when a mesh is imported without a Z translation. " +
      "At 2 m the choice moves off-axis levels slightly, so compare runs with the same origin.";
    this.originSel.addEventListener("change", () => {
      this.renderListenNotes();
      this.onTierChange?.();
    });
    this.backendSel.title = "Where the BEM solve runs";
    this.runBtn.addEventListener("click", () => this.submit());
    this.cancelBtn.addEventListener("click", () => this.cancel());
    this.cancelBtn.disabled = true;
    this.tierSel.setAttribute("aria-label", "Frequency sweep");
    this.backendSel.setAttribute("aria-label", "Solver");
    this.originSel.setAttribute("aria-label", "Polar origin");
    row.append(this.tierSel, scale, this.originSel, this.backendSel, this.runBtn, this.cancelBtn);
    const auto = h("label", "chk");
    this.autoChk.type = "checkbox";
    auto.title = "Re-run a Quick simulation 1.5 s after you stop editing (cancels the previous run)";
    auto.append(this.autoChk, document.createTextNode(" Auto-run quick check after edits"));
    this.bar.appendChild(h("div"));
    runBody.append(row, this.status, auto, this.bar, this.msg, this.listenNote, this.meshResolution);
    this.backendSel.addEventListener("change", () => this.renderStatus());

    const [scoreCard, sb] = card("Verdict", "heuristic score");
    scoreCard.querySelector("h3")!.append(this.pressure.shortcut);
    this.scoreBody = sb;
    const [checksCard, cb] = card("Instant checks", "no solver");
    this.checksBody = cb;
    const [dirCard, db] = card("Directivity", "normalized to on-axis");
    this.dirBody = db;
    const [bwCard, bb] = card("Beamwidth", "−6 dB");
    this.bwBody = bb;
    const [convCard, cvb] = card("Mesh convergence", "vs the previous run at another mesh");
    this.convCard = convCard;
    this.convBody = cvb;
    convCard.hidden = true;
    const [spinCard, spb] = card("Response curves", "CTA-2034 style, from H/V orbits");
    this.spinBody = spb;
    const [diCard, dib] = card("Directivity index");
    this.diBody = dib;
    const [zCard, zb] = card("Throat impedance", "normalized to ρc/S");
    this.zBody = zb;
    const [polarCard, pb] = card("Polar");
    this.polarSub = polarCard.querySelector(".sub") as HTMLSpanElement;
    this.polarBody = pb;
    const [printCard, prb] = card("Print report", "mouth-up, rear plate on the bed");
    this.printBody = prb;
    const [exCard, exb] = card("Suggest tweaks", "keeps rim & creases, nudges the profile");
    this.exploreBody = exb;
    this.renderExplore(null);
    document.getElementById("wave-run")!.append(runCard);
    document.getElementById("design-report")!.append(checksCard, printCard);
    exCard.classList.add("tweaks");
    auto.classList.add("auto-run");
    this.el.prepend(this.runLabel);
    this.el.append(scoreCard, dirCard, bwCard, convCard, spinCard, diCard, zCard, polarCard, exCard);
    this.renderListenNotes();
    this.renderAll();
  }

  /** Where the solve listens, in the display units. */
  private renderListenNotes() {
    const d = fmtDist(ARC_DISTANCE_M);
    this.listenNote.textContent = `Listens on horizontal and vertical arcs ${d} from the ${this.polarOrigin}-plane centre, every ${TIERS.quick.step}°. Select Mics to see the arcs.`;
    this.polarSub.textContent = `normalized · H/V arcs at ${d}`;
  }

  // ------------------------------------------------------------- backends
  async refreshBackends() {
    try {
      this.backends = isServerAvailable() ? await api<any[]>("/api/backends") : [];
    } catch {
      this.backends = [];
    }
    // The in-browser solver is always there; first choice when no studio server runs.
    this.backends = isServerAvailable() ? [...this.backends, BROWSER_BACKEND] : [BROWSER_BACKEND];
    const cur = this.backendSel.value;
    this.backendSel.replaceChildren();
    for (const b of this.backends) {
      const o = h("option", "", b.label ?? b.name);
      o.value = b.name;
      this.backendSel.appendChild(o);
    }
    if (cur && this.backends.some((b) => b.name === cur)) this.backendSel.value = cur;
    else {
      const ready = this.backends.find((b) => b.state === "ready");
      if (ready) this.backendSel.value = ready.name;
    }
    this.renderStatus();
  }

  private renderStatus() {
    const b = this.backends.find((x) => x.name === this.backendSel.value);
    this.status.replaceChildren();
    if (!b) {
      this.status.append(h("span", "dot error"), document.createTextNode("Server not reachable"));
      return;
    }
    const cls = b.state === "ready" ? "ready" : ["starting", "warming", "booting", "provisioning", "installing"].includes(b.state) ? "busy" : b.state === "error" ? "error" : "";
    const txt = h("span", "", `${b.label}: ${b.state}${b.message ? " · " + b.message : ""}`);
    this.status.append(h("span", `dot ${cls}`), txt);
    if (b.kind === "cloud") {
      const btn = h("button", "small-btn", b.state === "stopped" || b.state === "cold" || b.state === "error" ? "Start GPU" : "Stop GPU");
      btn.title = b.state === "ready" ? "Terminate the RunPod GPU pod (stops billing)" : "Launch a RunPod GPU pod (billed per second; auto-stops when idle)";
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        const start = btn.textContent === "Start GPU";
        try {
          await api(`/api/backends/${b.name}/${start ? "start" : "stop"}`, { method: "POST" });
        } catch (e: any) {
          this.toast(e.message);
        }
        this.refreshBackends();
      });
      this.status.appendChild(btn);
      if (b.cost_per_hr) this.status.appendChild(h("span", "muted", `$${b.cost_per_hr.toFixed(2)}/h · spent ≈ $${(b.spent ?? 0).toFixed(2)}`));
    } else if (b.state === "cold" || b.state === "error") {
      const btn = h("button", "small-btn", "Start");
      btn.addEventListener("click", async () => {
        await api(`/api/backends/${b.name}/start`, { method: "POST" });
        this.refreshBackends();
      });
      this.status.appendChild(btn);
    }
  }

  private toast(s: string) {
    const t = document.getElementById("toast")!;
    t.textContent = s;
    t.hidden = false;
    setTimeout(() => (t.hidden = true), 4000);
  }

  /** Offer the lens tiers for lens designs, and switch to the cheap one when a lens appears or goes. */
  private syncTiers(design: Design) {
    const want = tiersFor(design);
    const have = [...this.tierSel.options].map((o) => o.value);
    if (want.join() === have.join()) return;
    const labels: Record<string, string> = { quick: "Quick · 16 freqs", full: "Full · 32 freqs", blab: "Boundary Lab · 41 freqs", "lens-quick": "Lens quick · to 5 kHz", "lens-full": "Lens full · to 8 kHz" };
    this.tierSel.replaceChildren(
      ...want.map((v) => {
        const o = h("option", "", labels[v] ?? TIERS[v]?.label ?? v);
        o.value = v;
        return o;
      }),
    );
    this.tierSel.value = want[0];
    this.onTierChange?.();
  }

  // ------------------------------------------------------------------ run
  // Keep previous results available for pinning, with their actual input
  // clearly identified even when a running solve finishes after a switch.
  syncInput() {
    const input = this.getDesign();
    if (input.reference) this.acousticField?.designChanged();
    this.syncTiers(input);
    this.scaleIn.disabled = !!input.reference;
    const { design, tier, meshScale } = this.run;
    this.runLabel.hidden = !design;
    if (!design) return;
    const changed = JSON.stringify(input) !== JSON.stringify(design) || tier !== this.tier || meshScale !== this.meshScale || this.run.origin !== this.polarOrigin;
    this.runLabel.classList.toggle("stale", changed);
    this.runLabel.textContent = `${design.name || "Untitled"} · ${meshLabel(this.run)}${changed ? " — Settings or geometry changed. Simulate again to update results." : ""}`;
  }

  designChanged() {
    this.acousticField?.designChanged();
    const design = this.getDesign();
    // Switching workspaces, changing tier and redrawing the viewport are
    // not edits and must not supersede a manual run.
    const key = JSON.stringify(design);
    if (key === this.lastDesign) return;
    this.lastDesign = key;
    clearTimeout(this.autoTimer);
    if (!this.autoChk.checked || design.reference) return;
    this.autoTimer = window.setTimeout(() => {
      if (!this.autoChk.checked || this.getDesign() !== design) return;
      const tier = design.lens?.enabled ? "lens-quick" : "quick";
      if (tier === "lens-quick" && autoRunTooBig(design)) {
        this.toast(`Auto-run skipped: this lens needs more than ${AUTO_MAX_UNKNOWNS} unknowns. Press Run when ready.`);
        return;
      }
      this.submit(tier);
    }, 1500);
  }

  private isBrowser() {
    // A server has no copy of a mesh imported in this browser.
    return this.backendSel.value === BROWSER_BACKEND.name || isImportedHere(this.getDesign().reference);
  }

  async submit(tier?: string) {
    clearTimeout(this.autoTimer);
    (document.getElementById("bem-setup") as HTMLDetailsElement).open = false;
    this.meshNote.textContent = "";
    this.el.scrollTop = 0;
    const design = structuredClone(this.getDesign());
    // Explicit tiers come from auto-run, which stays a quick screening check.
    const scale = tier ? 1 : this.meshScale;
    this.stop?.();
    this.stop = null;
    this.pressure.setRun(null);
    const origin = this.polarOrigin;
    this.run = emptyRun(design, tier ?? this.tierSel.value, scale, origin);
    // Ignore late events or a pending submission superseded by another run.
    const run = this.run;
    const receive = (e: JobEvent) => { if (this.run === run) this.onEvent(e); };
    this.run.browser = this.isBrowser();
    this.syncInput();
    this.renderMeshResolution();
    this.polarFreqIdx = -1;
    this.setProgress(0, "Submitting…");
    this.bar.classList.add("busy");
    this.cancelBtn.disabled = false;
    this.renderAll();
    if (this.isBrowser()) {
      this.jobId = null;
      this.stop = runLocalJob(design, run.tier, receive, scale, origin);
      return;
    }
    try {
      const job = await api<any>("/api/jobs", { json: { design, tier: run.tier, backend: this.backendSel.value, mesh_scale: scale, polar_origin: origin } });
      if (this.run !== run) return;
      this.jobId = job.id;
      this.stop = followJob(job.id, receive);
    } catch (e: any) {
      if (this.run !== run) return;
      this.setProgress(0, `Error: ${e.message}`);
      this.bar.classList.remove("busy");
      this.cancelBtn.disabled = true;
    }
  }

  async cancel() {
    if (this.jobId) await api(`/api/jobs/${this.jobId}`, { method: "DELETE" }).catch(() => {});
    else if (this.stop) {
      this.stop();
      this.stop = null;
      this.onEvent({ type: "cancelled", seq: -1 });
    }
  }

  private onEvent(e: JobEvent) {
    if (["analysis", "error", "cancelled", "done"].includes(e.type)) this.bar.classList.remove("busy");
    switch (e.type) {
      case "progress": {
        const s = e as unknown as SweepState;
        this.setProgress(s.frac, sweepMessage(s, fmtHz));
        break;
      }
      case "status":
        this.setProgress(null, e.message);
        break;
      case "mesh":
        this.run.meshSummary = e.summary;
        this.syncInput();
        if (e.summary) this.meshNote.textContent = `${e.summary.triangles} triangles · symmetry ${e.summary.symmetry}`;
        this.renderMeshResolution();
        break;
      case "freq": {
        if (!this.run.angles.length) this.run.angles = Array.from({ length: e.spl_h.length }, (_, i) => -180 + (360 * i) / (e.spl_h.length - 1));
        this.run.rows.push({ freq: e.freq, spl_h: e.spl_h, spl_v: e.spl_v, z_norm: e.z_norm, p_h: e.p_h, p_v: e.p_v });
        // Browser runs report through `progress`, which also covers the time between results.
        if (!this.run.browser) {
          const eta = e.done < e.total && e.elapsed_s > 0 ? ` · ~${fmtDuration((e.elapsed_s / e.done) * (e.total - e.done))} left` : "";
          this.setProgress(e.done / e.total, `${e.done}/${e.total} frequencies · ${fmtHz(e.freq)} Hz${eta}`);
        }
        this.renderResults();
        break;
      }
      case "analysis":
        this.run.analysis = e.analysis;
        this.setProgress(1, `Done${e.cached ? " (cached)" : e.solve_s ? ` in ${e.solve_s < 60 ? `${e.solve_s} s` : fmtDuration(e.solve_s)}` : ""}`);
        this.renderResults();
        this.renderScore();
        break;
      case "error":
        this.setProgress(0, `Error: ${e.message}`);
        this.cancelBtn.disabled = true;
        break;
      case "cancelled":
        this.setProgress(null, "Cancelled");
        this.cancelBtn.disabled = true;
        break;
      case "done":
        this.cancelBtn.disabled = true;
        if (this.run.analysis && this.run !== this.lastDone) {
          this.prevRun = this.lastDone;
          this.lastDone = this.run;
          // The 3D pressure view draws the arcs about the mouth.
          if (this.run.origin === "mouth") this.pressure.setRun(this.run.design, this.sortedRows(this.run.rows), this.run.angles);
          this.syncAcousticRun();
          this.renderConvergence();
        }
        break;
    }
  }

  private syncAcousticRun() {
    const run = this.lastDone;
    this.acousticField?.setRun(run?.browser && run.design && !run.design.reference ? {
      design: run.design, tier: run.tier, meshScale: run.meshScale,
      frequencies: run.rows.map((r) => r.freq).sort((a, b) => a - b),
    } : null);
  }

  private setProgress(frac: number | null, text: string) {
    if (frac !== null) (this.bar.firstChild as HTMLElement).style.width = `${(frac * 100).toFixed(1)}%`;
    this.msg.textContent = text;
  }

  private renderMeshResolution() {
    const b = this.meshResolution;
    b.replaceChildren();
    const r = this.run.meshSummary?.resolution;
    if (!r) return;
    if (r.warning) {
      const notes = h("ul", "notes");
      const li = h("li");
      li.setAttribute("role", "alert");
      li.append(h("span", "icon-warn", "!"), h("span", "", r.warning));
      notes.appendChild(li);
      b.appendChild(notes);
    }
    const details = h("details");
    details.appendChild(h("summary", "muted", `Mesh resolution at ${fmtHz(r.max_frequency_hz)} Hz`));
    for (const t of r.tags) {
      details.appendChild(h("p", "muted", `${t.name}: longest edge ${fmtLen(t.max_edge_mm, 2)}; ${t.elements_per_wavelength.toFixed(2)} elements/wavelength; kh ${t.kh.toFixed(2)}; 6 elements/wavelength guideline at ${fmtHz(t.guideline_frequency_hz)} Hz.`));
    }
    details.appendChild(h("p", "muted", "Conservative guideline only, not a validated accuracy ceiling. Meeting it does not establish mesh convergence. Quadrature accuracy is not discretization accuracy."));
    b.appendChild(details);
  }

  // -------------------------------------------------------- instant checks
  renderChecks(rep: any | null, err?: string) {
    const b = this.checksBody;
    b.replaceChildren();
    if (err) {
      b.appendChild(h("div", "", err));
      return;
    }
    if (!rep) return;
    const kv = h("div", "kv");
    const add = (k: string, v: string, title?: string) => {
      const ks = h("span", "", k);
      if (title) ks.title = title;
      kv.append(ks, h("b", "", v));
    };
    add("Nominal coverage H × V", `${rep.coverage_deg[0].toFixed(0)}° × ${rep.coverage_deg[1].toFixed(0)}°`, "Twice the OS-SE asymptotic angle including creases. The BEM result is the real answer.");
    const [vu, vd] = rep.coverage_v_up_down_deg ?? [0, 0];
    const [hb, ht] = rep.coverage_h_bottom_top_deg ?? [0, 0];
    if (Math.abs(vu - vd) > 0.5 || Math.abs(hb - ht) > 0.5) {
      add("Defined coverage", `V ${vu.toFixed(0)}° up / ${vd.toFixed(0)}° down · H ${hb.toFixed(0)}° bottom → ${ht.toFixed(0)}° top`, "Keele-style asymmetric horn: vertical half-angles from the axis, and horizontal coverage at the bottom and top of the pattern. Compare with the BEM vertical polar.");
    }
    add("Pattern control from (Keele)", `${fmtHz(rep.pattern_control_hz[0])} / ${fmtHz(rep.pattern_control_hz[1])} Hz`, "Rule of thumb from mouth size and coverage: horizontal / vertical");
    add("Wall angle at rim", `${rep.min_mouth_wall_angle_deg.toFixed(0)}°`, "90° = tangent to the baffle (smooth). Below ~60° expect mouth diffraction.");
    add("Sharpest crease radius", fmtLen(rep.min_crease_radius_mm, 1), "Cross-section curvature at 80% depth");
    add("Symmetry", `${rep.symmetry === "xy" ? "quarter" : rep.symmetry === "x" ? "half" : "none"} · ${rep.solve_cost_factor}× cost`, "Mirror symmetry lets the solver simulate a quarter or half model");
    add(rep.front_style === "roundover" ? "Outer size" : "Plate size", fmtSize([rep.plate_size_mm[0], rep.plate_size_mm[1], rep.overall_depth_mm]));
    b.appendChild(kv);
    const ul = h("ul", "notes findings");
    for (const f of rep.findings) {
      if (f.code === "keele") continue;
      const li = h("li");
      const icon = f.level === "error" ? "✕" : f.level === "warn" ? "!" : "i";
      li.append(h("span", f.level === "error" ? "icon-bad" : f.level === "warn" ? "icon-warn" : "icon-info", icon), h("span", "", f.message));
      ul.appendChild(li);
    }
    if (ul.children.length) b.appendChild(ul);
  }

  renderPrint(rep: any | null, bracketSvg?: string) {
    const b = this.printBody;
    b.replaceChildren();
    if (!rep) return;
    const kv = h("div", "kv");
    const add = (k: string, v: string) => kv.append(h("span", "", k), h("b", "", v));
    add("Size", fmtSize(rep.size_mm));
    add("Fits build volume", rep.fits_bed ? "yes" : "no");
    add("Filament (20% infill est.)", `${rep.est_grams.toFixed(0)} g`);
    add("Overhang >45°, horn surface", fmtArea(rep.horn_overhang_area_cm2, 1));
    add("Overhang >45°, other", fmtArea(rep.overhang_area_cm2 - rep.horn_overhang_area_cm2, 1));
    add("Watertight", rep.watertight ? "yes" : "no");
    if (rep.axis_height_mm != null) add("Horn axis above cabinet", fmtLen(rep.axis_height_mm, 1));
    b.appendChild(kv);
    if (bracketSvg) {
      const img = h("img", "bracket-drawing");
      img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(bracketSvg)}`;
      img.alt = "Steel bracket flat patterns";
      img.style.cssText = "width: 100%; background: #fff; border-radius: 4px; margin-top: 8px";
      b.appendChild(img);
    }
    if (rep.notes?.length) {
      const ul = h("ul", "notes");
      for (const n of rep.notes) {
        const li = h("li");
        li.append(h("span", "icon-warn", "!"), h("span", "", n));
        ul.appendChild(li);
      }
      b.appendChild(ul);
    }
  }

  // -------------------------------------------------------------- explore
  private async startExplore() {
    if (typeof this.getDesign().reference === "string") {
      this.toast("Reference horns are fixed geometry; nothing to tweak.");
      return;
    }
    const backend = this.backendSel.value;
    if (this.isBrowser()) {
      this.localExplore?.cancel();
      this.exploreId = null;
      clearInterval(this.exploreTimer);
      try {
        const ex: LocalExploration = new LocalExploration(structuredClone(this.getDesign()), 2, this.varyThroat.checked, () => {
          if (this.localExplore === ex) this.renderExplore(ex.summary());
        });
        this.localExplore = ex;
        ex.start();
      } catch (e: any) {
        this.toast(e.message);
      }
      return;
    }
    this.localExplore?.cancel();
    this.localExplore = null;
    try {
      const r = await api<any>("/api/explore", { json: { design: structuredClone(this.getDesign()), backend, rounds: 2, vary_throat: this.varyThroat.checked } });
      this.exploreId = r.id;
      this.renderExplore(r);
      clearInterval(this.exploreTimer);
      this.exploreTimer = window.setInterval(() => this.pollExplore(), 1500);
    } catch (e: any) {
      this.toast(e.message);
    }
  }

  private async pollExplore() {
    if (!this.exploreId) return;
    try {
      const r = await api<any>(`/api/explore/${this.exploreId}`);
      this.renderExplore(r);
      if (r.state !== "running") clearInterval(this.exploreTimer);
    } catch {
      clearInterval(this.exploreTimer);
    }
  }

  private renderExplore(r: any | null) {
    const b = this.exploreBody;
    b.replaceChildren();
    const row = h("div", "run-row");
    const go = h("button", "", r?.state === "running" ? "Searching…" : "Suggest tweaks");
    go.disabled = r?.state === "running";
    const be = this.backends.find((x) => x.name === this.backendSel.value);
    go.title = "Runs about 25 Quick simulations around this design and lists better-scoring variants. Seconds each on the GPU, tens of seconds each on CPU or in the browser.";
    go.addEventListener("click", () => this.startExplore());
    row.appendChild(go);
    if (r?.state === "running") {
      const stop = h("button", "", "Stop");
      stop.addEventListener("click", () => (this.localExplore ? this.localExplore.cancel() : api(`/api/explore/${this.exploreId}`, { method: "DELETE" })));
      row.appendChild(stop);
    }
    if (be && be.kind !== "cloud" && !r && isServerAvailable()) row.appendChild(h("span", "muted", "Tip: on the RunPod GPU this takes about a minute."));
    else if (be?.name === BROWSER_BACKEND.name && !r) row.appendChild(h("span", "muted", "Runs in this browser; keep the tab open."));
    b.appendChild(row);
    const vt = h("label", "chk");
    this.varyThroat.type = "checkbox";
    vt.title = "The throat angle must match your compression driver's exit angle; only allow changes if you can choose the driver accordingly";
    vt.append(this.varyThroat, document.createTextNode(" Also vary the throat exit angle (driver-dependent)"));
    b.appendChild(vt);
    if (!r) return;
    const prog = h("div", "progress");
    const bar = h("div");
    bar.style.width = `${Math.round((100 * r.evaluated) / Math.max(1, r.budget))}%`;
    prog.appendChild(bar);
    b.append(prog, h("div", "muted", `${r.message} · ${r.evaluated}/${r.budget} · ${r.elapsed_s} s`));
    const better = (r.top as any[]).filter((c) => r.base_score != null && c.score > r.base_score + 0.5);
    if (r.top?.length && !better.length && r.state !== "running") b.appendChild(h("div", "muted", "No better variant found nearby; the current profile is a local optimum for the score."));
    for (const c of better) {
      const line = h("div", "compare-row");
      const full = c.full_score != null && r.base_full != null ? ` · full ${c.full_score.toFixed(0)} (${c.full_score - r.base_full >= 0 ? "+" : ""}${(c.full_score - r.base_full).toFixed(0)})` : "";
      const sc = h("b", "", `${c.score.toFixed(0)}`);
      sc.title = "Quick-tier score; the Full-tier confirmation follows";
      const delta = h("span", "icon-good", `+${(c.score - r.base_score).toFixed(0)}${full}`);
      const ch = h("span", "", c.changes.join(", "));
      ch.style.flex = "1";
      const apply = h("button", "small-btn", "Apply");
      apply.title = "Use this variant (undo with Ctrl+Z)";
      apply.addEventListener("click", () => this.applyDesign(structuredClone(c.design)));
      line.append(sc, delta, ch, apply);
      b.appendChild(line);
    }
  }

  // ---------------------------------------------------------------- plots
  private renderAll() {
    this.renderScore();
    this.renderResults();
    this.renderConvergence();
  }

  /** How far the results moved from the previous finished run of the same design at another mesh. */
  private renderConvergence() {
    const prev = this.prevRun;
    const cur = this.run;
    const show = !!prev && cur === this.lastDone && JSON.stringify(prev.design) === JSON.stringify(cur.design) && prev.origin === cur.origin && (prev.tier !== cur.tier || prev.meshScale !== cur.meshScale);
    this.convCard.hidden = !show;
    if (!show || !prev) return;
    const b = this.convBody;
    b.replaceChildren();
    const ds = cur.analysis.score - prev.analysis.score;
    b.appendChild(h("div", "", `${meshLabel(prev)} → ${meshLabel(cur)} · score ${prev.analysis.score.toFixed(1)} → ${cur.analysis.score.toFixed(1)} (${ds >= 0 ? "+" : ""}${ds.toFixed(1)})`));
    const d = prev.angles.length === cur.angles.length ? meshDelta(prev.rows, cur.rows, cur.angles) : null;
    if (!d) {
      b.appendChild(h("div", "empty", "No shared frequencies or angles: compare two runs of the same tier."));
    } else {
      const bw = Number.isNaN(d.median_bw) ? "Beamwidth undefined (never −6 dB)" : `Beamwidth change: median ${d.median_bw.toFixed(1)}°, max ${d.max_bw.toFixed(1)}°`;
      b.appendChild(h("div", "muted", `${bw} · polar RMS change up to ${d.max_rms.toFixed(2)} dB at ${fmtHz(d.max_rms_freq)} Hz. Small changes suggest the coarser mesh was already adequate.`));
      const chart = h("div");
      b.appendChild(chart);
      const pts = (k: "bw_h" | "bw_v" | "rms_h" | "rms_v"): [number, number][] => d.rows.map((r) => [r.freq, r[k]]);
      lineChart(chart, [
        { name: "Δ beamwidth H", color: C.s1, points: pts("bw_h") },
        { name: "Δ beamwidth V", color: C.s2, points: pts("bw_v") },
      ], {
        yLabel: "Δ degrees",
        yUnit: "°",
        yDigits: 1,
        xDomain: [d.rows[0].freq, d.rows[d.rows.length - 1].freq],
        y2: { label: "polar RMS Δ, dB", unit: " dB", digits: 2, series: [
          { name: "Polar RMS H", color: C.s1, points: pts("rms_h"), dash: "4 3" },
          { name: "Polar RMS V", color: C.s2, points: pts("rms_v"), dash: "4 3" },
        ] },
      });
      const z = d.rows.filter((r) => r.z_rel !== null).map((r) => r.z_rel!);
      if (z.length) b.appendChild(h("div", "muted", `Throat impedance |ΔZ|/|Z|: up to ${(100 * Math.max(...z)).toFixed(1)}%.`));
    }
    const row = h("div", "compare-row");
    const clr = h("button", "small-btn", "Clear");
    clr.addEventListener("click", () => {
      this.prevRun = null;
      this.renderConvergence();
    });
    row.appendChild(clr);
    b.appendChild(row);
  }

  private renderScore() {
    const b = this.scoreBody;
    b.replaceChildren();
    const a = this.run.analysis;
    if (!a) {
      b.appendChild(h("div", "empty", this.run.rows.length ? "Scoring when all frequencies are in…" : "Select Simulate to see the score, directivity and response curves."));
      return;
    }
    const s = h("div", "score");
    const hero = h("div", "hero", a.score.toFixed(0));
    hero.title = "0–100 screening score (heuristic weights)";
    const verdict = h("div", "verdict");
    const good = a.score >= 65;
    const icon = h("span", good ? "icon-good" : a.score >= 50 ? "icon-warn" : "icon-bad", good ? "✓" : a.score >= 50 ? "!" : "✕");
    verdict.append(icon, document.createTextNode(`${a.verdict}${good ? ": likely to sound good" : a.score >= 50 ? ": usable, with caveats" : ": expect audible problems"}`));
    const [vDown, vUp] = a.median_beam_edges_v ?? [0, 0];
    const aim = 0.5 * (vDown + vUp);
    const aimText = Math.abs(aim) >= 2 ? ` · V aims ${Math.abs(aim).toFixed(0)}° ${aim < 0 ? "down" : "up"} (${vUp.toFixed(0)}° up, ${(-vDown).toFixed(0)}° down)` : "";
    const sub = h("div", "muted", `Coverage ≈ ${a.median_beamwidth[0].toFixed(0)}° H × ${a.median_beamwidth[1].toFixed(0)}° V${aimText} · control from ${fmtHz(Math.min(...a.pattern_control_hz))} Hz`);
    s.append(hero, verdict, sub);
    b.appendChild(s);
    const meters = h("div", "meters");
    const names: Record<string, string> = { pattern_control: "Pattern control", constant_directivity: "Constant beamwidth", lobing: "Clean polars (no lobing)", di_smoothness: "Smooth DI", impedance: "Smooth throat load" };
    for (const k of Object.keys(names)) {
      const v = a.subscores[k] ?? 0;
      const m = h("div", "meter");
      const f = h("div");
      f.style.width = `${Math.round(v * 100)}%`;
      m.appendChild(f);
      const lab = h("span", "", names[k]);
      lab.title = `weight ${a.weights[k]} points`;
      meters.append(lab, m, h("span", "val", `${Math.round(v * a.weights[k])}`));
    }
    b.appendChild(meters);
    const ul = h("ul", "notes");
    for (const n of a.notes_good) {
      const li = h("li");
      li.append(h("span", "icon-good", "✓"), h("span", "", n));
      ul.appendChild(li);
    }
    for (const n of a.notes_bad) {
      const li = h("li");
      li.append(h("span", "icon-bad", "!"), h("span", "", n));
      ul.appendChild(li);
    }
    b.appendChild(ul);
    const cmp = h("div", "compare-row");
    const pin = h("button", "small-btn", "Pin as reference");
    pin.title = "Keep this result to compare the next designs against (grey curves)";
    pin.addEventListener("click", () => {
      this.ref = { rows: structuredClone(this.run.rows), analysis: a, name: this.run.design?.name ?? "reference", mesh: meshLabel(this.run) };
      this.renderResults();
      this.renderScore();
    });
    cmp.appendChild(pin);
    if (this.ref) {
      cmp.appendChild(h("span", "", `Reference: ${this.ref.name} · ${this.ref.mesh}, score ${this.ref.analysis.score.toFixed(0)} (${a.score - this.ref.analysis.score >= 0 ? "+" : ""}${(a.score - this.ref.analysis.score).toFixed(0)})`));
      const clr = h("button", "small-btn", "Clear");
      clr.addEventListener("click", () => {
        this.ref = null;
        this.renderAll();
      });
      cmp.appendChild(clr);
    }
    b.appendChild(cmp);
  }

  /** Download both arcs as Boundary Lab / REW text files. */
  private polarExportButton(rows: FreqRow[], angles: number[]) {
    const run = this.run;
    const bt = h("button", "polar-export", "Export polars");
    bt.disabled = !run.analysis || !canExportPolars(rows);
    bt.title =
      `Zip of Boundary Lab polar files: one text file per angle ("H 10.txt", "V -20.txt") with frequency, ` +
      `SPL and phase relative to ${POLAR_REF_DEG}°. Also imports into REW and VituixCAD. Available when the run finishes.`;
    bt.addEventListener("click", () => {
      const name = (run.design?.name ?? "waveguide").replace(/[^\w-]+/g, "-").replace(/^-+|-+$/g, "") || "waveguide";
      const url = URL.createObjectURL(new Blob([polarZip(polarFiles(rows, angles)) as BlobPart], { type: "application/zip" }));
      const a = h("a");
      a.href = url;
      a.download = `${name}-${run.tier}-${run.origin}-polars.zip`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    return bt;
  }

  private sortedRows(rows: FreqRow[]) {
    return [...rows].sort((a, b) => a.freq - b.freq);
  }

  private renderResults() {
    const rows = this.sortedRows(this.run.rows);
    const ang = this.run.angles;
    const empty = (el: HTMLElement, s = "Results appear here while the solver runs.") => {
      el.replaceChildren(h("div", "empty", s));
    };
    const plots = [this.dirBody, this.bwBody, this.spinBody, this.diBody, this.zBody, this.polarBody];
    for (const el of plots) el.parentElement!.hidden = !rows.length;
    if (!rows.length) {
      for (const el of plots) el.replaceChildren();
      return;
    }
    const xd: [number, number] = [rows[0].freq, rows[rows.length - 1].freq];
    // Directivity heatmaps
    this.dirBody.replaceChildren();
    const tabs = h("div", "tabs");
    for (const [k, l] of [["h", "Horizontal"], ["v", "Vertical"]] as const) {
      const bt = h("button", this.dirTab === k ? "on" : "", l);
      bt.addEventListener("click", () => {
        this.dirTab = k;
        this.renderResults();
      });
      tabs.appendChild(bt);
    }
    const hm = h("div");
    const lg = h("div");
    this.dirBody.append(tabs, hm, lg);
    const norm = rows.map((r) => normalize(this.dirTab === "h" ? r.spl_h : r.spl_v, ang));
    if (rows.length >= 2) heatmap(hm, rows.map((r) => r.freq), ang, norm, { angleLimit: 180, xDomain: xd });
    else empty(hm, "Waiting for more frequencies…");
    heatLegend(lg);
    this.dirBody.appendChild(this.polarExportButton(rows, ang));
    // Beamwidth
    const bwH: [number, number][] = rows.map((r) => [r.freq, beamwidth(normalize(r.spl_h, ang), ang)]);
    const bwV: [number, number][] = rows.map((r) => [r.freq, beamwidth(normalize(r.spl_v, ang), ang)]);
    const bwSeries: Series[] = [
      { name: "Horizontal", color: C.s1, points: bwH },
      { name: "Vertical", color: C.s2, points: bwV },
    ];
    if (this.ref) {
      const rr = this.sortedRows(this.ref.rows);
      bwSeries.push({ name: `Ref H`, color: C.ref, points: rr.map((r) => [r.freq, beamwidth(normalize(r.spl_h, ang), ang)]), emphasis: "ref" });
      bwSeries.push({ name: `Ref V`, color: "#5c5b57", points: rr.map((r) => [r.freq, beamwidth(normalize(r.spl_v, ang), ang)]), emphasis: "ref" });
    }
    lineChart(this.bwBody, bwSeries, { yLabel: "degrees", yDomain: [0, 200], yUnit: "°", yDigits: 0, xDomain: xd });
    // Spinorama & DI (needs final analysis for consistent CTA curves)
    const a = this.run.analysis;
    if (a) {
      const f = a.freqs as number[];
      const sp = a.spin;
      const ref = (arr: number[]) => {
        const sel = f.map((x, i) => [x, arr[i]] as [number, number]).filter(([x]) => x >= 1000 && x <= 10000);
        return sel.reduce((s, q) => s + q[1], 0) / Math.max(1, sel.length);
      };
      const off = ref(sp.listening_window);
      const mk = (arr: number[]): [number, number][] => f.map((x, i) => [x, arr[i] - off]);
      lineChart(this.spinBody, [
        { name: "On-axis", color: C.s1, points: mk(sp.on_axis) },
        { name: "Listening window", color: C.s2, points: mk(sp.listening_window) },
        { name: "Early reflections", color: C.s3, points: mk(sp.early_reflections) },
        { name: "Sound power", color: C.s4, points: mk(sp.sound_power) },
      ], { yLabel: "dB (LW 1–10 kHz = 0)", yUnit: " dB", xDomain: xd });
      lineChart(this.diBody, [
        { name: "Sound power DI", color: C.s1, points: f.map((x, i) => [x, sp.spdi[i]]) },
        { name: "Early reflections DI", color: C.s2, points: f.map((x, i) => [x, sp.erdi[i]]) },
      ], { yLabel: "dB", yUnit: " dB", xDomain: xd });
    } else {
      empty(this.spinBody, "Computed when the run completes.");
      empty(this.diBody, "Computed when the run completes.");
    }
    // Impedance
    const zr = rows.filter((r) => r.z_norm);
    if (zr.length) {
      lineChart(this.zBody, [
        { name: "Resistance (Re)", color: C.s1, points: zr.map((r) => [r.freq, r.z_norm![0]]) },
        { name: "Reactance (Im)", color: C.s2, points: zr.map((r) => [r.freq, r.z_norm![1]]) },
      ], { yLabel: "× ρc/S", yDigits: 2, xDomain: xd });
    }
    // Polar
    this.polarBody.replaceChildren();
    const sel = h("select");
    rows.forEach((r, i) => {
      const o = h("option", "", `${fmtHz(r.freq)} Hz`);
      o.value = String(i);
      sel.appendChild(o);
    });
    if (this.polarFreqIdx < 0 || this.polarFreqIdx >= rows.length) {
      let best = 0;
      rows.forEach((r, i) => {
        if (Math.abs(Math.log(r.freq / 4000)) < Math.abs(Math.log(rows[best].freq / 4000))) best = i;
      });
      this.polarFreqIdx = best;
    }
    sel.value = String(this.polarFreqIdx);
    sel.addEventListener("change", () => {
      this.polarFreqIdx = +sel.value;
      this.renderResults();
    });
    const pc = h("div");
    this.polarBody.append(sel, pc);
    const r = rows[this.polarFreqIdx];
    polarChart(pc, ang, [
      { name: "Horizontal", color: C.s1, points: ang.map((x, i) => [x, normalize(r.spl_h, ang)[i]]) },
      { name: "Vertical", color: C.s2, points: ang.map((x, i) => [x, normalize(r.spl_v, ang)[i]]) },
    ]);
  }
}
