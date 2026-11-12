// Right-hand panel for ocarina mode: pitch per fingering with Auto-tune,
// printability checks, BEM verification and calibration from a test print.

import { ocarina_calibrate, ocarina_ream_advice, ocarina_tune } from "../pkg/horn_wasm.js";
import type { Design } from "../params";
import { fingeringDiagram, svg, type SketchData } from "./diagram";
import { MicTuner, type Reading } from "./tuner";
import { verifyFingering } from "./verify";
import { cents } from "./yin";

export interface NotePrediction {
  note: string;
  midi: number;
  target_hz: number;
  hz: number;
  cents: number;
  open: number[];
  bem_hz: number | null;
  measured_hz: number | null;
  warnings: string[];
}

export interface Prediction {
  notes: NotePrediction[];
  volume_cm3: number;
  window_conductance: number;
  hole_conductance: number[];
  f_mode1: number;
  speed_of_sound: number;
  max_error: number;
}

export interface Check {
  level: "ok" | "warn" | "error";
  code: string;
  message: string;
}

export interface PrintInfo {
  genus: number;
  expectedGenus: number;
  volume: number;
  size: [number, number, number];
  fitsBed: boolean;
}

interface Ctx {
  design: () => Design;
  sketch: () => SketchData | null;
  /** Replace the design (undoable). */
  apply: (d: Design) => void;
  toast: (msg: string, ms?: number) => void;
  exportStl: () => void;
}

const h = <K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text = "") => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
};

function card(title: string, sub?: string): [HTMLDivElement, HTMLDivElement] {
  const c = h("div", "card");
  const t = h("h3");
  t.append(document.createTextNode(title));
  t.appendChild(h("span", "sub", sub ?? ""));
  const body = h("div");
  c.append(t, body);
  return [c, body];
}

const fmtC = (c: number | null | undefined) => (c == null || !Number.isFinite(c) ? "–" : `${c >= 0 ? "+" : "−"}${Math.abs(c).toFixed(Math.abs(c) < 10 ? 1 : 0)}`);
const centsClass = (c: number | null | undefined) => (c == null || !Number.isFinite(c) ? "" : Math.abs(c) <= 5 ? "good" : Math.abs(c) <= 15 ? "fair" : "poor");
const PLA_G_CM3 = 1.24;

export class OcarinaPanel {
  private pred: Prediction | null = null;
  private notesBody!: HTMLDivElement;
  private chartBody!: HTMLDivElement;
  private checksBody!: HTMLDivElement;
  private printBody!: HTMLDivElement;
  private calBody!: HTMLDivElement;
  private tuneMsg = h("div", "muted");
  private bemMsg = h("div", "muted");
  private bemTier = h("select");
  private bemWhich = h("select");
  private bemRun = h("button", "primary", "Verify");
  private bemCancel = h("button", "", "Cancel");
  private bemAbort: AbortController | null = null;
  private tuner = new MicTuner();
  private live = h("div", "tuner-live");
  private armed: number | null = null;
  private calResult: any = null;
  /** Design JSON the tuner message describes (cleared when it changes). */
  private tunedJson = "";

  constructor(private el: HTMLElement, private ctx: Ctx) {
    this.build();
    this.tuner.onReading = (r) => this.onReading(r);
  }

  private build() {
    const [notesCard, nb] = card("Notes", "lumped Helmholtz model · instant");
    this.notesBody = nb;
    const tuneRow = h("div", "run-row");
    const tuneBtn = h("button", "primary", "Auto-tune");
    tuneBtn.title = "Size the holes and the body so every fingering plays its note";
    tuneBtn.addEventListener("click", () => this.autoTune());
    const exportBtn = h("button", "", "Export STL");
    exportBtn.title = "Download the printable solid (on edge, ready for Bambu Studio)";
    exportBtn.addEventListener("click", () => this.ctx.exportStl());
    tuneRow.append(tuneBtn, exportBtn);
    const notesWrap = h("div");
    nb.append(tuneRow, this.tuneMsg, notesWrap);
    this.notesBody = notesWrap;

    const [chartCard, cb] = card("Tuning error", "cents vs target");
    this.chartBody = cb;
    const [checksCard, kb] = card("Checks", "printability");
    this.checksBody = kb;
    const [printCard, pb] = card("Print", "Bambu A1 · PLA");
    this.printBody = pb;

    const [bemCard, bb] = card("Verify with BEM", "3D exterior BEM in this browser");
    for (const [v, l] of [["quick", "Quick (~3k elements)"], ["full", "Full (~6k, slow)"]]) this.bemTier.append(Object.assign(h("option"), { value: v, textContent: l }));
    for (const [v, l] of [["ends", "Lowest + highest note"], ["all", "Every note"]]) this.bemWhich.append(Object.assign(h("option"), { value: v, textContent: l }));
    this.bemRun.addEventListener("click", () => this.verify());
    this.bemCancel.addEventListener("click", () => this.bemAbort?.abort());
    this.bemCancel.disabled = true;
    const brow = h("div", "run-row");
    brow.append(this.bemTier, this.bemWhich, this.bemRun, this.bemCancel);
    const fitBem = h("button", "small-btn", "Fit model to BEM");
    fitBem.title = "Fit the end-correction and window coefficients to the BEM resonances, and keep per-note offsets";
    fitBem.addEventListener("click", () => this.fit("bem"));
    bb.append(
      brow,
      this.bemMsg,
      h("p", "muted", "Solves the passive resonance of each fingering (no jet), with the windway closed. Fitting the model to it corrects the window and hole end corrections."),
      fitBem,
    );

    const [calCard, calb] = card("Calibrate from a test print", "microphone");
    this.calBody = calb;

    this.el.append(notesCard, chartCard, checksCard, printCard, calCard, bemCard);
    this.renderCalibration();
  }

  render(pred: Prediction | null, checks: Check[] | null, err?: string) {
    this.pred = pred;
    if (this.tunedJson && JSON.stringify(this.ctx.design()) !== this.tunedJson) {
      this.tunedJson = "";
      this.tuneMsg.textContent = "";
    }
    if (!pred) {
      this.notesBody.replaceChildren(h("div", "muted", err ?? "–"));
      return;
    }
    this.renderNotes(pred);
    this.renderChart(pred);
    this.renderChecks(checks ?? []);
    this.renderCalibration();
  }

  private renderNotes(p: Prediction) {
    const sk = this.ctx.sketch();
    const tbl = h("table", "data notes-table");
    const head = h("tr");
    for (const t of ["", "Note", "Target", "Model", "Δ c", "BEM", "Played"]) head.appendChild(h("th", "", t));
    tbl.appendChild(head);
    for (const n of p.notes) {
      const tr = h("tr");
      const dcell = h("td");
      if (sk) dcell.appendChild(fingeringDiagram(sk, n.open, 34));
      tr.append(dcell, h("td", "", n.note), h("td", "", n.target_hz.toFixed(1)), h("td", "", n.hz.toFixed(1)));
      const c = h("td", `cents ${centsClass(n.cents)}`, fmtC(n.cents));
      if (n.warnings.length) c.title = n.warnings.join("\n");
      tr.appendChild(c);
      const bc = n.bem_hz ? cents(n.bem_hz, n.target_hz) : null;
      const mc = n.measured_hz ? cents(n.measured_hz, n.target_hz) : null;
      tr.append(
        Object.assign(h("td", `cents ${centsClass(bc)}`, n.bem_hz ? `${n.bem_hz.toFixed(1)}` : "–"), { title: n.bem_hz ? `${fmtC(bc)} c (passive resonance, no jet)` : "" }),
        Object.assign(h("td", `cents ${centsClass(mc)}`, n.measured_hz ? `${n.measured_hz.toFixed(1)}` : "–"), { title: n.measured_hz ? `${fmtC(mc)} c` : "" }),
      );
      tbl.appendChild(tr);
    }
    const sum = h(
      "div",
      "muted",
      `worst ${fmtC(p.max_error)} c · cavity ${p.volume_cm3.toFixed(1)} cm³ · window G ${p.window_conductance.toFixed(2)} mm · c = ${p.speed_of_sound.toFixed(1)} m/s`,
    );
    const warn = p.notes.some((n) => n.warnings.length) ? h("div", "warn-note", "Top notes are near the first cavity mode: the lumped model drifts there. Verify with BEM.") : null;
    this.notesBody.replaceChildren(sum, tbl, ...(warn ? [warn] : []));
  }

  private renderChart(p: Prediction) {
    const W = 460, H = 150, pad = 28;
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: "100%" });
    const lim = 50;
    const y = (c: number) => H / 2 - (Math.max(-lim, Math.min(lim, c)) / lim) * (H / 2 - 14);
    for (const g of [-50, -25, -5, 0, 5, 25, 50]) {
      svg("line", { x1: pad, x2: W - 4, y1: y(g), y2: y(g), stroke: g === 0 ? "#5a5a55" : "#383835", "stroke-dasharray": Math.abs(g) === 5 ? "3 3" : "" }, root);
      const t = svg("text", { x: pad - 4, y: y(g) + 3, fill: "#898781", "font-size": 9, "text-anchor": "end" }, root);
      t.textContent = String(g);
    }
    const n = p.notes.length;
    const bw = (W - pad - 8) / Math.max(1, n);
    p.notes.forEach((note, i) => {
      const x0 = pad + 4 + i * bw;
      const series: [number | null, string][] = [
        [note.cents, "#86b6ef"],
        [note.bem_hz ? cents(note.bem_hz, note.target_hz) : null, "#d95926"],
        [note.measured_hz ? cents(note.measured_hz, note.target_hz) : null, "#5bbf6a"],
      ];
      const w = (bw - 6) / 3;
      series.forEach(([c, col], k) => {
        if (c == null) return;
        const yy = y(c);
        svg("rect", { x: x0 + k * w, y: Math.min(yy, H / 2), width: w - 1, height: Math.max(1, Math.abs(yy - H / 2)), fill: col }, root);
      });
      const t = svg("text", { x: x0 + (bw - 6) / 2, y: H - 2, fill: "#898781", "font-size": 9, "text-anchor": "middle" }, root);
      t.textContent = note.note;
    });
    const legend = h("div", "muted", "");
    legend.innerHTML = `<span style="color:#86b6ef">■</span> model &nbsp; <span style="color:#d95926">■</span> BEM &nbsp; <span style="color:#5bbf6a">■</span> played · ±5 c dashed`;
    this.chartBody.replaceChildren(root, legend);
  }

  private renderChecks(checks: Check[]) {
    const ul = h("ul", "checks");
    for (const c of checks) {
      const li = h("li", `chk-${c.level}`, c.message);
      ul.appendChild(li);
    }
    this.checksBody.replaceChildren(ul);
  }

  /** Print-solid stats from manifold (or a pending note). */
  renderPrint(info: PrintInfo | null, note = "") {
    const tips = h("ul", "tips");
    for (const t of [
      "Print on edge, mouthpiece up, no supports. Add a brim for a tall body.",
      "0.12–0.16 mm layers keep the labium edge and windway clean.",
      "4+ wall loops so the shell is solid and airtight.",
      "Clear the windway with a feeler gauge or paper if it fuzzes.",
      "Play it, then calibrate below and print again: the second print lands within a few cents.",
    ])
      tips.appendChild(h("li", "", t));
    if (!info) {
      this.printBody.replaceChildren(h("div", "muted", note || "Building the print solid…"), tips);
      return;
    }
    const ok = info.genus === info.expectedGenus;
    const stats = h("div");
    stats.innerHTML = `<div><b>${info.size.map((v) => v.toFixed(0)).join(" × ")}</b> mm on the bed ${info.fitsBed ? "· fits" : "· <span class='bad'>too big</span>"}</div>
      <div>~${((info.volume / 1000) * PLA_G_CM3).toFixed(0)} g PLA (solid shell)</div>
      <div class="${ok ? "muted" : "bad"}">${ok ? `one body, ${info.genus + 1} openings into the cavity incl. windway` : `unexpected topology: genus ${info.genus}, expected ${info.expectedGenus} (a hole may break into the windway or the edge)`}</div>`;
    this.printBody.replaceChildren(stats, tips);
  }

  // -------------------------------------------------------------- actions
  private autoTune() {
    try {
      const r = JSON.parse(ocarina_tune(JSON.stringify(this.ctx.design())));
      this.ctx.apply(r.design);
      this.tunedJson = JSON.stringify(this.ctx.design());
      const rep = r.report;
      const lines = [`Tuned: worst ${fmtC(rep.max_error)} c, rms ${rep.rms.toFixed(1)} c`, ...rep.limits, ...rep.advice];
      this.tuneMsg.textContent = lines.join(" · ");
    } catch (e: any) {
      this.tuneMsg.textContent = `Auto-tune failed: ${e?.message ?? e}`;
    }
  }

  private async verify() {
    const p = this.pred;
    if (!p) return;
    const which = this.bemWhich.value === "all" ? p.notes.map((_, i) => i) : [0, p.notes.length - 1];
    const tier = this.bemTier.value as "quick" | "full";
    this.bemAbort = new AbortController();
    this.bemRun.disabled = true;
    this.bemCancel.disabled = false;
    const d = structuredClone(this.ctx.design());
    const found: { fingering: number; hz: number; open: number[] }[] = [];
    try {
      for (const k of which) {
        const n = p.notes[k];
        const r = await verifyFingering(d, n.open, n.hz, tier, this.bemAbort.signal, (m) => (this.bemMsg.textContent = `${n.note}: ${m}`));
        found.push({ fingering: k, hz: r.hz, open: n.open });
        this.bemMsg.textContent = `${n.note}: ${r.hz.toFixed(1)} Hz (model ${n.hz.toFixed(1)}, ${fmtC(cents(r.hz, n.hz))} c) · ${r.solves} solves in ${r.seconds.toFixed(0)} s${r.bracketed ? "" : " · not bracketed"}`;
      }
      const cur = structuredClone(this.ctx.design());
      const keep = (cur.calibration.bem ?? []).filter((m: any) => !found.some((f) => f.fingering === m.fingering));
      cur.calibration.bem = [...keep, ...found];
      this.ctx.apply(cur);
      const summary = found.map((f) => `${p.notes[f.fingering].note} ${f.hz.toFixed(0)} Hz (${fmtC(cents(f.hz, p.notes[f.fingering].hz))} c vs model)`).join(" · ");
      this.bemMsg.textContent = `BEM: ${summary}`;
    } catch (e: any) {
      this.bemMsg.textContent = e?.message === "cancelled" ? "Cancelled" : `BEM failed: ${e?.message ?? e}`;
    } finally {
      this.bemRun.disabled = false;
      this.bemCancel.disabled = true;
      this.bemAbort = null;
    }
  }

  private fit(source: "bem" | "played") {
    try {
      const r = JSON.parse(ocarina_calibrate(JSON.stringify(this.ctx.design()), source));
      if (source === "bem") {
        r.design.calibration.use_bem_offsets = true;
        this.ctx.apply(r.design);
        this.bemMsg.textContent = `Fitted ${r.params.map((q: any) => `${q.name} ${q.value.toFixed(3)}`).join(", ")} · rms ${r.rms_before.toFixed(1)} → ${r.rms_after.toFixed(1)} c. Run Auto-tune to apply.`;
      } else {
        this.calResult = r;
        this.renderCalibration();
      }
    } catch (e: any) {
      this.ctx.toast(`Fit failed: ${e?.message ?? e}`, 6000);
    }
  }

  // ---------------------------------------------------------- calibration
  private onReading(r: Reading) {
    const p = this.pred;
    if (r.hz && p) {
      const nearest = p.notes.reduce((a, n) => (Math.abs(cents(r.hz!, n.target_hz)) < Math.abs(cents(r.hz!, a.target_hz)) ? n : a));
      const target = this.armed !== null ? p.notes[this.armed] : nearest;
      const c = cents(r.hz, target.target_hz);
      this.live.innerHTML = `<b>${r.hz.toFixed(1)} Hz</b> · ${target.note} <span class="cents ${centsClass(c)}">${fmtC(c)} c</span>${r.steady ? " · steady" : ""}`;
    } else this.live.innerHTML = `<span class="muted">listening… ${r.level < 0.01 ? "(quiet)" : ""}</span>`;
    if (this.armed !== null && r.steady && p) {
      const k = this.armed;
      // Reject a capture more than a semitone and a half off the prediction: wrong fingering.
      if (Math.abs(cents(r.steady, p.notes[k].hz)) > 150) return;
      const d = structuredClone(this.ctx.design());
      d.calibration.measurements = [...(d.calibration.measurements ?? []).filter((m: any) => m.fingering !== k), { fingering: k, hz: r.steady, open: p.notes[k].open }];
      this.tuner.resetSteady();
      this.armed = k + 1 < p.notes.length ? k + 1 : null;
      this.ctx.apply(d);
    }
  }

  private renderCalibration() {
    const p = this.pred;
    const d = this.ctx.design();
    const body = this.calBody;
    if (!body) return;
    const row = h("div", "run-row");
    const mic = h("button", this.tuner.running ? "" : "primary", this.tuner.running ? "Stop mic" : "Start mic");
    mic.addEventListener("click", async () => {
      if (this.tuner.running) {
        this.tuner.stop();
        this.armed = null;
      } else {
        try {
          await this.tuner.start();
          this.armed = 0;
        } catch (e: any) {
          this.ctx.toast(`Microphone unavailable: ${e?.message ?? e}`, 6000);
        }
      }
      this.renderCalibration();
    });
    const fit = h("button", "", "Fit");
    fit.title = "Fit print hole bias, end corrections and jet offset to the played notes";
    fit.disabled = !(d.calibration?.measurements?.length >= 2);
    fit.addEventListener("click", () => this.fit("played"));
    const clear = h("button", "", "Clear");
    clear.disabled = !d.calibration?.measurements?.length;
    clear.addEventListener("click", () => {
      const nd = structuredClone(d);
      nd.calibration.measurements = [];
      this.calResult = null;
      this.ctx.apply(nd);
    });
    row.append(mic, fit, clear);
    const help = h(
      "p",
      "muted",
      "Print the current design, then play each fingering with a steady, comfortable breath. The highlighted row records itself when the note holds for 0.6 s, then moves on. Click a row to redo it.",
    );
    const parts: HTMLElement[] = [row, help];
    if (this.tuner.running) parts.push(this.live);
    if (p) {
      const sk = this.ctx.sketch();
      const tbl = h("table", "data notes-table");
      const head = h("tr");
      for (const t of ["", "Note", "Model", "Played", "Δ c"]) head.appendChild(h("th", "", t));
      tbl.appendChild(head);
      p.notes.forEach((n, k) => {
        const tr = h("tr", this.armed === k && this.tuner.running ? "armed" : "");
        tr.title = "Click to (re)record this note";
        tr.addEventListener("click", () => {
          this.armed = k;
          this.tuner.resetSteady();
          this.renderCalibration();
        });
        const dcell = h("td");
        if (sk) dcell.appendChild(fingeringDiagram(sk, n.open, 30));
        const m = n.measured_hz;
        const c = m ? cents(m, n.target_hz) : null;
        tr.append(dcell, h("td", "", n.note), h("td", "", n.hz.toFixed(1)), h("td", "", m ? m.toFixed(1) : "–"), h("td", `cents ${centsClass(c)}`, fmtC(c)));
        tbl.appendChild(tr);
      });
      parts.push(tbl);
    }
    const r = this.calResult;
    if (r) {
      const res = h("div", "cal-result");
      const params = r.params.map((q: any) => `${q.name} ${q.value.toFixed(q.name === "cents_offset" ? 0 : 3)} ± ${Number.isFinite(q.sigma) ? q.sigma.toFixed(q.name === "cents_offset" ? 0 : 3) : "?"}`).join(" · ");
      res.appendChild(h("div", "", `Fit: ${params}`));
      res.appendChild(h("div", "muted", `model error on the played notes: rms ${r.rms_before.toFixed(1)} → ${r.rms_after.toFixed(1)} c`));
      const btns = h("div", "run-row");
      const apply = h("button", "primary", "Apply & retune");
      apply.title = "Adopt the fitted coefficients, then re-size holes and body for the next print";
      apply.addEventListener("click", () => {
        try {
          const t = JSON.parse(ocarina_tune(JSON.stringify(r.design)));
          t.design.calibration.measurements = [];
          this.calResult = null;
          this.ctx.apply(t.design);
          this.ctx.toast(`Calibrated and retuned: worst ${fmtC(t.report.max_error)} c. Export and print again.`, 6000);
        } catch (e: any) {
          this.ctx.toast(`Retune failed: ${e?.message ?? e}`, 6000);
        }
      });
      const ream = h("button", "", "Fix this print");
      ream.title = "Drill sizes that bring flat notes of the current print up to pitch";
      const reamOut = h("div");
      ream.addEventListener("click", () => {
        const shift = r.params.find((q: any) => q.name === "d_bias")?.value ?? 0;
        const adv = JSON.parse(ocarina_ream_advice(JSON.stringify(r.design), shift));
        const tbl = h("table", "data");
        const hr = h("tr");
        for (const t of ["Hole", "Note", "Now", "Drill to"]) hr.appendChild(h("th", "", t));
        tbl.appendChild(hr);
        for (const a of adv) {
          const tr = h("tr");
          tr.append(
            h("td", "", `${a.hole + 1} ${a.finger}`),
            h("td", `cents ${centsClass(a.cents_now)}`, `${a.note} ${fmtC(a.cents_now)} c`),
            h("td", "", `⌀${a.current.toFixed(2)}`),
            h("td", "", a.drill_to ? `⌀${a.drill_to.toFixed(2)} mm` : "sharp: can't fix by drilling"),
          );
          tbl.appendChild(tr);
        }
        reamOut.replaceChildren(tbl, h("p", "muted", "Drill in order, testing after each: every hole changes the notes above it. The lowest note can only rise by enlarging the window."));
      });
      btns.append(apply, ream);
      res.append(btns, reamOut);
      parts.push(res);
    }
    body.replaceChildren(...parts);
  }
}
