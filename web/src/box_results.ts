// Results panel for enclosure designs: lumped-model figures and curves
// (instant, from wasm), plus the BEM cabinet radiation run (server).

import { api, followJob, type JobEvent } from "./api";
import { featureNote, isServerAvailable } from "./server";
import { fmtHz, lineChart, polarChart, type Series } from "./charts";
import { slot0Driver, slotKey } from "./box_params";
import type { LemResponse } from "./lem";
import type { Design } from "./params";
import { fmtArea, fmtDist, fmtLen, fmtVol } from "./units";
import { VibrationPanel } from "./vibration";

const C = { s1: "#3987e5", s2: "#d95926", s3: "#199e70", s4: "#c98500", ref: "#898781" };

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
  t.appendChild(h("span", "sub", sub ?? ""));
  const body = h("div");
  c.append(t, body);
  return [c, body];
}

const pts = (x: number[], y: (number | null)[]): [number, number][] => x.map((f, i) => [f, y[i] ?? NaN]);
const fmt = (v: number | null | undefined, unit = "", digits = 1) => (v == null || !Number.isFinite(v) ? "–" : `${v.toFixed(digits)}${unit}`);

/** Parts of the design the BEM radiation load depends on. */
export function radiationKey(d: Design): string {
  const b = d.box;
  return JSON.stringify([d.cabinet, slotKey(d), b.type, b.type === "vented" ? [b.port.count, b.port.shape, b.port.position] : null, b.type === "passive_radiator" ? [b.pr.count, b.pr.sp, b.port.position] : null, d.sim.distance]);
}

/** Subscore labels of the enclosure scorers (python/waveopt_studio/enclosure_score.py). */
const SCORE_LABELS: Record<string, string> = {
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
const SCORER_NAMES: Record<string, string> = { flat: "Flat target", preference: "Preference proxy" };

interface BemRun {
  key: string;
  analysis: any;
  load: any;
  stages: Record<string, number>;
}

export class BoxResultsPanel {
  private lem: LemResponse | null = null;
  private bem: BemRun | null = null;
  private stop: (() => void) | null = null;
  private jobId: string | null = null;
  private backends: any[] = [];
  private tiers: Record<string, any> = {};
  private polarIdx = -1;
  private tierSel = h("select");
  private backendSel = h("select");
  private runBtn = h("button", "primary", "Simulate");
  private cancelBtn = h("button", "", "Cancel");
  private bar = h("div", "progress");
  private msg = h("div", "muted");
  private bemNote = h("div", "muted");
  private sumBody!: HTMLDivElement;
  private warnBody!: HTMLDivElement;
  private splBody!: HTMLDivElement;
  private maxBody!: HTMLDivElement;
  private zBody!: HTMLDivElement;
  private xBody!: HTMLDivElement;
  private vBody!: HTMLDivElement;
  private vCard!: HTMLDivElement;
  private gdBody!: HTMLDivElement;
  private pBody!: HTMLDivElement;
  private stepBody!: HTMLDivElement;
  private polarBody!: HTMLDivElement;
  private scoreBody!: HTMLDivElement;
  private scoreView = "";
  private bemCards: HTMLDivElement[] = [];
  private vibration: VibrationPanel;

  constructor(private el: HTMLElement, private getDesign: () => Design, private solveWithLoad: (load: any) => LemResponse | null, changed: () => void) {
    this.vibration = new VibrationPanel(getDesign, changed);
    this.build();
    this.refreshBackends();
    setInterval(() => {
      if (!this.el.hidden) this.refreshBackends();
    }, 3000);
  }

  get response(): LemResponse | null {
    return this.lem;
  }

  get bemRun(): BemRun | null {
    return this.bem;
  }

  private build() {
    const [runCard, runBody] = card("Cabinet radiation", "BEM, cone + port");
    const row = h("div", "run-row");
    this.tierSel.title = "Low-frequency tiers: the cabinet is meshed coarsely (no horn) and solved once per radiator";
    this.backendSel.title = "Where the BEM solve runs";
    this.runBtn.addEventListener("click", () => this.submit());
    this.cancelBtn.addEventListener("click", () => this.cancel());
    this.cancelBtn.disabled = true;
    row.append(this.tierSel, this.backendSel, this.runBtn, this.cancelBtn);
    this.bar.appendChild(h("div"));
    runBody.append(row, this.bar, this.msg, this.bemNote);
    const [sumCard, sb] = card("Box", "lumped model, instant");
    this.sumBody = sb;
    const [warnCard, wb] = card("Checks");
    this.warnBody = wb;
    const [splCard, splb] = card("SPL", "on axis");
    this.splBody = splb;
    const [maxCard, mb] = card("Maximum SPL", "Xmax and thermal limits");
    this.maxBody = mb;
    const [zCard, zb] = card("Impedance", "|Z| and phase");
    this.zBody = zb;
    const [xCard, xb] = card("Cone excursion", "peak");
    this.xBody = xb;
    const [vCard, vb] = card("Port air velocity", "peak");
    this.vBody = vb;
    this.vCard = vCard;
    const [gdCard, gb] = card("Group delay");
    this.gdBody = gb;
    const [pCard, pb] = card("Input power & current");
    this.pBody = pb;
    const [stepCard, stb] = card("Baffle step", "BEM − lumped");
    this.stepBody = stb;
    const [polarCard, plb] = card("LF directivity", "BEM, normalized");
    this.polarBody = plb;
    const [scoreCard, scb] = card("Score", "BEM run, both scorers");
    this.scoreBody = scb;
    this.bemCards = [scoreCard, stepCard, polarCard];
    document.getElementById("box-run")!.append(runCard);
    this.el.append(sumCard, warnCard, splCard);
    const analysis = h("div", "box-analysis");
    analysis.append(this.vibration.element, scoreCard, stepCard, zCard, xCard, vCard, maxCard, gdCard, polarCard, pCard);
    this.el.append(analysis);
  }

  // ------------------------------------------------------------- backends
  async refreshBackends() {
    this.vibration.refresh();
    try {
      this.backends = isServerAvailable() ? await api<any[]>("/api/backends") : [];
      if (this.backends.length && !Object.keys(this.tiers).length) this.tiers = await api<Record<string, any>>("/api/tiers");
    } catch {
      this.backends = [];
    }
    if (!this.tierSel.options.length) {
      for (const [k, t] of Object.entries(this.tiers)) {
        if (t.kind !== "enclosure") continue;
        const o = h("option", "", t.label);
        o.value = k;
        this.tierSel.appendChild(o);
      }
    }
    const cur = this.backendSel.value;
    this.backendSel.replaceChildren();
    for (const b of this.backends) {
      const o = h("option", "", `${b.label ?? b.name}${b.state !== "ready" ? ` (${b.state})` : ""}`);
      o.value = b.name;
      this.backendSel.appendChild(o);
    }
    if (cur && this.backends.some((b) => b.name === cur)) this.backendSel.value = cur;
    else {
      const ready = this.backends.find((b) => b.state === "ready");
      if (ready) this.backendSel.value = ready.name;
    }
    this.runBtn.disabled = !this.backends.length || !this.tierSel.options.length;
    if (!this.backends.length && !this.jobId) this.msg.textContent = `Cabinet BEM: ${featureNote("cabinet-bem")}. The lumped model works here.`;
  }

  // ------------------------------------------------------------------ run
  async submit() {
    const design = structuredClone(this.getDesign());
    this.stop?.();
    this.polarIdx = -1;
    const key = radiationKey(design);
    this.bem = { key, analysis: null, load: null, stages: {} };
    this.setProgress(0, "Submitting…");
    this.cancelBtn.disabled = false;
    try {
      const job = await api<any>("/api/jobs", { json: { design, tier: this.tierSel.value, backend: this.backendSel.value } });
      this.jobId = job.id;
      this.stop = followJob(job.id, (e) => this.onEvent(e, key));
    } catch (e: any) {
      this.setProgress(0, `Error: ${e.message}`);
      this.cancelBtn.disabled = true;
    }
  }

  async cancel() {
    if (this.jobId) await api(`/api/jobs/${this.jobId}`, { method: "DELETE" }).catch(() => {});
  }

  private onEvent(e: JobEvent, key: string) {
    const run = this.bem;
    if (!run || run.key !== key) return;
    switch (e.type) {
      case "status":
        this.setProgress(null, e.message);
        break;
      case "mesh":
        if (e.summary) this.bemNote.textContent = `${e.summary.triangles} triangles · symmetry ${e.summary.symmetry} · ${(e.radiators ?? []).map((r: any) => r.name).join(" + ")}`;
        break;
      case "freq":
        run.stages[e.stage] = (run.stages[e.stage] ?? 0) + 1;
        this.setProgress(e.done / e.total, `${e.stage}: ${e.done}/${e.total} solves · ${fmtHz(e.freq)} Hz`);
        break;
      case "analysis":
        run.analysis = e.analysis;
        run.load = e.analysis.load;
        this.setProgress(1, `Done${e.cached ? " (cached)" : e.solve_s ? ` in ${e.solve_s} s` : ""}`);
        this.render(this.lem);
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
        break;
    }
  }

  private setProgress(frac: number | null, text: string) {
    if (frac !== null) (this.bar.firstChild as HTMLElement).style.width = `${Math.round(frac * 100)}%`;
    this.msg.textContent = text;
  }

  // --------------------------------------------------------------- render
  /** Render a lumped response; re-solves with the BEM load when it still applies. */
  render(lem: LemResponse | null, err?: string) {
    this.vibration.refresh();
    if (err) {
      this.sumBody.replaceChildren(h("div", "", err));
      return;
    }
    if (!lem) return;
    const d = this.getDesign();
    const run = this.bem;
    const fresh = run?.load && run.key === radiationKey(d);
    if (fresh) lem = this.solveWithLoad(run!.load) ?? lem;
    this.lem = lem;
    if (run?.analysis && !fresh) this.bemNote.textContent = "Cabinet, radiators or distance changed since the BEM run: Simulate again for the baffle step.";
    else if (fresh) this.bemNote.textContent = `BEM load applied live (${run!.analysis.load.frequencies.length} frequencies); box and driver edits update instantly.`;
    for (const c of this.bemCards) c.hidden = !fresh;
    this.renderSummary(d, lem);
    this.renderWarnings(lem, fresh ? run!.analysis : null);
    this.renderCharts(d, lem, fresh ? run!.analysis : null);
  }

  private renderSummary(d: Design, r: LemResponse) {
    const x = r.derived;
    const b = this.sumBody;
    b.replaceChildren();
    const hero = h("div", "box-hero");
    const stat = (label: string, v: string, title: string) => {
      const s = h("div", "stat");
      s.title = title;
      s.append(h("b", "", v), h("span", "", label));
      hero.appendChild(s);
    };
    const type = d.box.type;
    if (x.fb != null) stat(type === "passive_radiator" ? "Fb (PR)" : "Fb", fmt(x.fb, " Hz"), "Box tuning frequency");
    if (x.fc != null) stat("Fc · Qtc", `${fmt(x.fc, "", 0)} · ${fmt(x.qtc, "", 2)}`, "Closed-box resonance and total Q");
    stat("F3", fmt(x.f3, " Hz"), "−3 dB point relative to the passband (lumped, half space)");
    stat("Sensitivity", fmt(x.sensitivity_2v83_db, " dB"), "2.83 V / 1 m, half space, from η0");
    stat("Max SPL", fmt(x.max_spl_passband_db, " dB", 0), `Passband average at the Xmax/thermal limit, ${fmtDist(d.sim.distance)}`);
    b.appendChild(hero);
    const kv = h("div", "kv");
    const add = (k: string, v: string, title?: string) => {
      const ks = h("span", "", k);
      if (title) ks.title = title;
      kv.append(ks, h("b", "", v));
    };
    add("Fs · Qts · Vas", `${fmt(x.fs, " Hz")} · ${fmt(x.qts, "", 3)} · ${fmt(x.vas, " L")}`);
    add("Qes · Qms · EBP", `${fmt(x.qes, "", 3)} · ${fmt(x.qms, "", 2)} · ${fmt(x.ebp, "", 0)}`, "EBP = Fs/Qes: > 100 suits vented boxes, < 50 closed");
    add("Bl · Mms · Cms", `${fmt(x.bl, " T·m", 2)} · ${fmt(x.mms, " g")} · ${fmt(x.cms, " mm/N", 3)}`);
    if (type !== "infinite_baffle") add("Vb effective · α", `${fmtVol(x.vb_eff)} · ${fmt(x.alpha, "", 2)}`, "α = Vas / Vb");
    if (x.port_length != null) add("Port length · area", `${fmtLen(x.port_length)} · ${fmtArea(x.sp)}`);
    if (x.fp != null) add("Radiator Fp", fmt(x.fp, " Hz"), "Free-air resonance of the passive radiator: the response notch");
    if (x.port_velocity_peak_ms != null) add("Peak port velocity", fmt(x.port_velocity_peak_ms, " m/s"));
    add("Peak excursion", fmt(x.excursion_peak_mm, " mm", 2), `at ${d.sim.voltage} V`);
    add("F6 · F10", `${fmt(x.f6, " Hz")} · ${fmt(x.f10, " Hz")}`);
    add("Minimum impedance", `${fmt(x.z_min, " Ω", 2)} at ${fmt(x.z_min_freq, " Hz", 0)}`);
    add("η0", fmt(x.eta0_pct, " %", 2));
    b.appendChild(kv);
    b.appendChild(h("p", "muted", x.alignment_hint));
  }

  private renderWarnings(r: LemResponse, a: any | null) {
    const b = this.warnBody;
    b.replaceChildren();
    const ul = h("ul", "notes findings");
    const item = (cls: string, icon: string, s: string) => {
      const li = h("li");
      li.append(h("span", cls, icon), h("span", "", s));
      ul.appendChild(li);
    };
    for (const w of r.warnings) item("icon-warn", "!", w);
    for (const n of r.notes) item("icon-info", "i", n);
    if (a) {
      // The BEM analysis repeats the lumped warnings of its own run.
      for (const n of a.notes_bad ?? []) if (!a.lem?.warnings?.includes(n)) item("icon-warn", "!", n);
      for (const n of a.notes_good ?? []) item("icon-good", "✓", n);
    }
    if (!ul.children.length) item("icon-good", "✓", "No excursion, port velocity or power problems at this drive level.");
    b.appendChild(ul);
  }

  private renderCharts(d: Design, r: LemResponse, a: any | null) {
    const f = r.freqs;
    const xd: [number, number] = [f[0], f[f.length - 1]];
    const type = d.box.type;
    const spl: Series[] = [{ name: "Total (lumped)", color: C.s1, points: pts(f, r.spl) }];
    if (type !== "closed" && type !== "infinite_baffle") {
      spl.push({ name: "Cone", color: C.s3, points: pts(f, r.spl_cone), dash: "4 3" });
      spl.push({ name: type === "passive_radiator" ? "Radiator" : "Port", color: C.s2, points: pts(f, r.spl_port), dash: "4 3" });
    }
    if (r.spl_bem) spl.push({ name: "Cabinet (BEM, 4π)", color: C.s4, points: pts(f, r.spl_bem) });
    const top = Math.max(...r.spl.filter(Number.isFinite), ...(r.spl_bem ?? []).filter((v): v is number => v != null));
    lineChart(this.splBody, spl, { yLabel: `dB SPL @ ${d.sim.voltage} V, ${fmtDist(d.sim.distance)}`, yDomain: [top - 45, top + 5], yUnit: " dB", xDomain: xd, height: 200 });
    lineChart(this.maxBody, [
      { name: "Max SPL", color: C.s1, points: pts(f, r.max_spl) },
      { name: "SPL at drive level", color: C.ref, points: pts(f, r.spl), emphasis: "ref" },
    ], { yLabel: "dB SPL", yUnit: " dB", xDomain: xd });
    lineChart(this.zBody, [{ name: "|Z|", color: C.s1, points: pts(f, r.z_mag) }], {
      yLabel: "Ω",
      yUnit: " Ω",
      yDigits: 2,
      xDomain: xd,
      yDomain: [0, Math.max(...r.z_mag) * 1.08],
      hlines: [{ y: r.driver_si.re, label: "Re" }],
      y2: { series: [{ name: "Phase", color: C.s2, points: pts(f, r.z_phase_deg), dash: "4 3" }], label: "phase °", domain: [-90, 90], unit: "°", digits: 0 },
    });
    const xs: Series[] = [{ name: "Cone", color: C.s1, points: pts(f, r.excursion_mm) }];
    if (r.pr_excursion_mm) xs.push({ name: "Radiator", color: C.s2, points: pts(f, r.pr_excursion_mm) });
    const hl = [{ y: slot0Driver(d)?.xmax ?? 0, label: "Xmax" }];
    if (r.pr_excursion_mm && d.box.pr?.xmax) hl.push({ y: d.box.pr.xmax, label: "PR Xmax" });
    lineChart(this.xBody, xs, { yLabel: `mm @ ${d.sim.voltage} V`, yUnit: " mm", yDigits: 2, xDomain: xd, hlines: hl, yDomain: [0, Math.max(...xs.flatMap((s) => s.points.map((p) => p[1])), ...hl.map((g) => g.y)) * 1.1] });
    this.vCard.hidden = !r.port_velocity_ms;
    if (r.port_velocity_ms) {
      const vmax = Math.max(...r.port_velocity_ms);
      lineChart(this.vBody, [{ name: "Port", color: C.s2, points: pts(f, r.port_velocity_ms) }], {
        yLabel: "m/s",
        yUnit: " m/s",
        xDomain: xd,
        yDomain: [0, Math.max(vmax, 12) * 1.1],
        hlines: [{ y: 10, label: "10 m/s" }, { y: 17, label: "17 m/s chuffing", color: "#ec835a" }],
      });
    }
    lineChart(this.gdBody, [{ name: "Group delay", color: C.s1, points: pts(f, r.group_delay_ms) }], { yLabel: "ms", yUnit: " ms", xDomain: xd, yDigits: 2 });
    lineChart(this.pBody, [{ name: "Power", color: C.s1, points: pts(f, r.power_w) }], {
      yLabel: "W",
      yUnit: " W",
      yDigits: 2,
      xDomain: xd,
      y2: { series: [{ name: "Current", color: C.s2, points: pts(f, r.current_a), dash: "4 3" }], label: "A", unit: " A", digits: 3 },
    });
    if (a && r.baffle_step_db) {
      const lo = a.load.frequencies[0], hi = a.load.frequencies[a.load.frequencies.length - 1];
      lineChart(this.stepBody, [{ name: "BEM − lumped", color: C.s4, points: pts(f, r.baffle_step_db) }], {
        yLabel: "dB",
        yUnit: " dB",
        xDomain: [lo, hi],
        hlines: [{ y: -6.02, label: "−6 dB (2π → 4π)" }, { y: 0, label: "" }],
      });
      this.renderPolar(a);
    }
    if (a) this.renderScore(a);
  }

  /** Headline score, verdict and subscore bars of the BEM analysis; the
   * selector switches between the two stored scorers. */
  private renderScore(a: any) {
    const b = this.scoreBody;
    b.replaceChildren();
    const scores: Record<string, any> | undefined = a.scores;
    if (!scores) {
      b.appendChild(h("div", "muted", "This run has no score: Simulate again."));
      return;
    }
    if (!scores[this.scoreView]) this.scoreView = a.scorer ?? "flat";
    const sel = h("select");
    for (const k of Object.keys(scores)) {
      const o = h("option", "", SCORER_NAMES[k] ?? k);
      o.value = k;
      sel.appendChild(o);
    }
    sel.value = this.scoreView;
    sel.addEventListener("change", () => {
      this.scoreView = sel.value;
      this.renderScore(a);
    });
    const s = scores[this.scoreView];
    const box = h("div", "score");
    const hero = h("div", "hero", s.score == null ? "–" : s.score.toFixed(0));
    hero.title = this.scoreView === "preference" ? "0–100 from Olive 2004 terms over 20 Hz–3 kHz (a preference proxy, not a rating)" : "0–100 against the target curve (heuristic weights)";
    const verdict = h("div", "verdict");
    const sc = s.score ?? 0;
    const icon = h("span", sc >= 65 ? "icon-good" : sc >= 50 ? "icon-warn" : "icon-bad", sc >= 65 ? "✓" : sc >= 50 ? "!" : "✕");
    verdict.append(icon, document.createTextNode(s.verdict ?? ""));
    const other = Object.keys(scores).filter((k) => k !== this.scoreView);
    const fg = a.figures ?? {};
    const parts = [
      ...other.map((k) => `${SCORER_NAMES[k] ?? k} ${fmt(scores[k].score, "", 0)}`),
      `target error ${fmt(fg.target_error_db, " dB")}`,
      `F3 ${fmt(fg.f3_hz, " Hz", 0)}`,
      fg.pref_proxy != null ? `Olive proxy ${fmt(fg.pref_proxy)}` : "",
    ].filter(Boolean);
    box.append(sel, hero, verdict, h("div", "muted", parts.join(" · ")));
    b.appendChild(box);
    const meters = h("div", "meters");
    for (const [k, w] of Object.entries<number>(s.weights ?? {})) {
      const v = s.subscores?.[k] ?? 0;
      const m = h("div", "meter");
      const f = h("div");
      f.style.width = `${Math.round(v * 100)}%`;
      m.appendChild(f);
      const lab = h("span", "", SCORE_LABELS[k] ?? k);
      lab.title = `weight ${w.toFixed(1)} of 100 points (renormalised over the terms this run has)`;
      meters.append(lab, m, h("span", "val", `${Math.round(v * w)}`));
    }
    b.appendChild(meters);
  }

  private renderPolar(a: any) {
    const p = a.polar;
    const b = this.polarBody;
    b.replaceChildren();
    if (!p?.freqs?.length) return;
    const sel = h("select");
    p.freqs.forEach((fq: number, i: number) => {
      const o = h("option", "", `${fmtHz(fq)} Hz`);
      o.value = String(i);
      sel.appendChild(o);
    });
    if (this.polarIdx < 0 || this.polarIdx >= p.freqs.length) {
      let best = 0;
      p.freqs.forEach((fq: number, i: number) => {
        if (Math.abs(Math.log(fq / 500)) < Math.abs(Math.log(p.freqs[best] / 500))) best = i;
      });
      this.polarIdx = best;
    }
    sel.value = String(this.polarIdx);
    sel.addEventListener("change", () => {
      this.polarIdx = +sel.value;
      this.renderPolar(a);
    });
    const pc = h("div");
    const di = h("div");
    b.append(sel, pc, di);
    const ang: number[] = p.angles;
    polarChart(pc, ang, [
      { name: "Horizontal", color: C.s1, points: ang.map((x, i) => [x, p.h_db[this.polarIdx][i]]) },
      { name: "Vertical", color: C.s2, points: ang.map((x, i) => [x, p.v_db[this.polarIdx][i]]) },
    ]);
    if (a.di) lineChart(di, [{ name: "DI (H/V orbits)", color: C.s1, points: a.di.freqs.map((fq: number, i: number) => [fq, a.di.di[i]]) }], { yLabel: "DI dB", yUnit: " dB", height: 140 });
  }
}
