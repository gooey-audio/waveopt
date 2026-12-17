import type { FreqRow } from "./bem/convergence";
import { ARC_DISTANCE_M } from "./bem/pipeline";
import type { Design } from "./params";
import { LEVELS, PressurePlot, pressureColor, pressureSlice, micDirection, micReading, directionalLevel, type Pattern } from "./pressure_plot";
import { fmtDist } from "./units";
import type { Viewer } from "./viewer";

const byId = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const designKey = (design: Design) => JSON.stringify({ ...design, name: undefined });
const signed = (n: number, digits = 0) => (n > 0 ? "+" : "") + n.toFixed(digits).replace("-", "−");
const nearest = (values: number[], x: number) =>
  values.reduce((best, v, i) => Math.abs(v - x) < Math.abs(values[best] - x) ? i : best, 0);

function readout(input: HTMLInputElement, text: string) {
  input.setAttribute("aria-valuetext", text);
  input.nextElementSibling!.textContent = text;
}

interface Sweep {
  key: string;
  rows: (Pattern & { freq: number })[];
}

/** The plot and its controls live in the main viewport, including when expanded. */
export class PressureView {
  readonly shortcut = document.createElement("button");
  private toggle = byId<HTMLButtonElement>("pressure-toggle");
  private reset = byId("pressure-reset");
  private controls = byId("pressure-controls");
  private frequency = byId<HTMLInputElement>("pressure-frequency");
  private azimuth = byId<HTMLInputElement>("pressure-azimuth");
  private elevation = byId<HTMLInputElement>("pressure-elevation");
  private plot: PressurePlot | null = null;
  private run: Sweep | null = null;
  private model: { key: string; depth: number } | null = null;

  constructor(private viewer: Viewer) {
    this.shortcut.className = "small-btn pressure-shortcut";
    this.shortcut.hidden = true;
    this.shortcut.onclick = this.toggle.onclick = () => this.show(!this.plot);
    this.frequency.oninput = () => this.draw();
    this.azimuth.oninput = this.elevation.oninput = () => this.moveMic();
    this.reset.onclick = () => {
      this.azimuth.value = this.elevation.value = "0";
      this.moveMic();
      this.viewer.showPressure(this.plot);
    };
    const key = byId("pressure-legend");
    key.style.backgroundImage = `linear-gradient(to right, ${LEVELS.map(pressureColor).join(",")})`;
    for (const db of LEVELS) {
      const tick = document.createElement("span");
      tick.textContent = signed(db) + (db === LEVELS.at(-1) ? " dB" : "");
      key.append(tick);
    }
  }

  setRun(design: Design | null, rows: FreqRow[] = [], angles: number[] = []) {
    this.show(false);
    this.run = null;
    if (design && rows.length && angles.length >= 3 && angles[(angles.length - 1) / 2] === 0 && rows.every(r => Number.isFinite(r.freq) &&
      [r.spl_h, r.spl_v].every(s => s.length === angles.length && s.every(Number.isFinite)))) {
      this.run = {
        key: designKey(design),
        rows: rows.map(r => ({ freq: r.freq, h: pressureSlice(r, angles, "h"), v: pressureSlice(r, angles, "v") })),
      };
      this.frequency.max = String(rows.length - 1);
      this.frequency.value = String(nearest(rows.map(r => r.freq), 4000));
      this.azimuth.value = "30";
      this.elevation.value = "0";
    }
    this.sync();
  }

  setModel(design: Design | null, depth = 0) {
    this.model = design && Number.isFinite(depth) ? { key: designKey(design), depth } : null;
    this.sync();
  }

  private sync() {
    const available = !!this.run && this.model?.key === this.run.key;
    if (!available) this.show(false);
    this.toggle.hidden = !available;
    this.shortcut.hidden = !this.run;
    this.shortcut.disabled = !available;
    if (!available) this.shortcut.textContent = "Simulate edits for 3D pressure";
    else if (!this.plot) this.shortcut.textContent = "Show 3D pressure";
    byId("pressure-distance").textContent = `Mic at ${fmtDist(ARC_DISTANCE_M)}`;
  }

  private show(on: boolean) {
    if (on === !!this.plot) return;
    if (on) {
      if (!this.model || !this.run || this.run.key !== this.model.key) return;
      this.plot = new PressurePlot(this.model.depth, byId("viewport"));
      this.draw();
    } else {
      this.plot?.dispose();
      this.plot = null;
    }
    this.toggle.closest(".viewport-wrap")!.classList.toggle("pressure-active", on);
    this.reset.hidden = this.controls.hidden = !on;
    this.toggle.setAttribute("aria-pressed", String(on));
    this.toggle.title = on ? "Return to the model" : "Show the simulated mic levels on the model";
    this.shortcut.textContent = on ? "Hide 3D pressure" : "Show 3D pressure";
    this.viewer.showPressure(this.plot);
  }

  private draw() {
    if (!this.run || !this.plot) return;
    const row = this.run.rows[+this.frequency.value];
    this.plot.draw(row);
    readout(this.frequency, Math.round(row.freq).toLocaleString() + " Hz");
    const edges = (pair: number[]) => pair.some(Number.isFinite)
      ? pair.map(a => Number.isFinite(a) ? signed(a, 1) + "°" : "none").join(" / ") : "No crossing";
    byId("pressure-edges").textContent = `H  ${edges(row.h.edges)}\nV  ${edges(row.v.edges)}`;
    this.moveMic();
  }

  private moveMic() {
    if (!this.run || !this.plot) return;
    const { rows } = this.run;
    const row = rows[+this.frequency.value];
    const az = +this.azimuth.value, el = +this.elevation.value;
    const direction = micDirection(az, el);
    const { db, spl, estimated } = micReading(row, direction);
    const prefix = estimated ? "≈ " : "";
    this.plot.setMic(direction);
    readout(this.azimuth, signed(az) + "°");
    readout(this.elevation, signed(el) + "°");
    const value = byId("pressure-relative");
    value.textContent = `${prefix}${signed(db, 1)} dB vs 0°`;
    value.style.setProperty("--mic-color", pressureColor(db));
    byId("pressure-spl").textContent = `${prefix}${spl.toFixed(1)} dB SPL`;
    const gradient = (input: HTMLInputElement, at: (degrees: number) => number) => {
      const colors = [];
      for (let a = +input.min; a <= +input.max; a += +input.step) colors.push(pressureColor(at(a)));
      input.style.backgroundImage = `linear-gradient(to right, ${colors.join(",")})`;
    };
    gradient(this.azimuth, a => directionalLevel(row, micDirection(a, el)));
    gradient(this.elevation, e => directionalLevel(row, micDirection(az, e)));
    // One swatch per solved frequency, centred on each slider stop.
    const step = 100 / Math.max(1, rows.length - 1);
    const track = rows.map((pattern, j) => {
      const color = pressureColor(directionalLevel(pattern, direction));
      return `${color} ${(j - .5) * step}% ${(j + .5) * step}%`;
    });
    this.frequency.style.backgroundImage = `linear-gradient(to right, ${track.join(",")})`;
    this.viewer.requestRender();
  }
}
