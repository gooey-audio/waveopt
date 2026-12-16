import type { FreqRow } from "./bem/convergence";
import { ARC_DISTANCE_M } from "./bem/pipeline";
import type { Design } from "./params";
import { LEVELS, PressurePlot, pressureColor, pressureSlice, type Plane } from "./pressure_plot";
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

type Slice = ReturnType<typeof pressureSlice>;
interface Sweep {
  key: string;
  angles: number[];
  rows: { freq: number; h: Slice; v: Slice }[];
}

/** The plot and its controls live in the main viewport, including when expanded. */
export class PressureView {
  readonly shortcut = document.createElement("button");
  private toggle = byId<HTMLButtonElement>("pressure-toggle");
  private planes = byId("pressure-planes");
  private controls = byId("pressure-controls");
  private frequency = byId<HTMLInputElement>("pressure-frequency");
  private angle = byId<HTMLInputElement>("pressure-angle");
  private plane: Plane = "h";
  private plot: PressurePlot | null = null;
  private run: Sweep | null = null;
  private model: { key: string; depth: number } | null = null;

  constructor(private viewer: Viewer) {
    this.shortcut.className = "small-btn pressure-shortcut";
    this.shortcut.hidden = true;
    this.shortcut.onclick = this.toggle.onclick = () => this.show(!this.plot);
    this.frequency.oninput = () => this.draw();
    this.angle.oninput = () => this.moveMic();
    this.planes.querySelectorAll("button").forEach(button => {
      button.onclick = () => {
        this.plane = button.value as Plane;
        this.draw();
        this.viewer.showPressure(this.plot, this.plane);
      };
    });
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
    if (design && rows.length && angles.includes(0) && rows.every(r => Number.isFinite(r.freq) &&
      [r.spl_h, r.spl_v].every(s => s.length === angles.length && s.every(Number.isFinite)))) {
      this.run = {
        key: designKey(design), angles,
        rows: rows.map(r => ({ freq: r.freq, h: pressureSlice(r, angles, "h"), v: pressureSlice(r, angles, "v") })),
      };
      this.frequency.max = String(rows.length - 1);
      this.frequency.value = String(nearest(rows.map(r => r.freq), 4000));
      this.angle.max = String(angles.length - 1);
      this.angle.value = String(nearest(angles, 30));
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
      const { angles } = this.run;
      this.plot = new PressurePlot(this.model.depth, angle => {
        this.angle.value = String(nearest(angles, angle));
        this.moveMic();
      });
      this.draw();
    } else {
      this.plot?.dispose();
      this.plot = null;
    }
    this.toggle.closest(".viewport-wrap")!.classList.toggle("pressure-active", on);
    this.planes.hidden = this.controls.hidden = !on;
    this.toggle.setAttribute("aria-pressed", String(on));
    this.toggle.title = on ? "Return to the model" : "Show the simulated mic levels on the model";
    this.shortcut.textContent = on ? "Hide 3D pressure" : "Show 3D pressure";
    this.viewer.showPressure(this.plot, this.plane);
  }

  private draw() {
    if (!this.run || !this.plot) return;
    const { rows, angles } = this.run;
    const row = rows[+this.frequency.value];
    const slice = row[this.plane];
    this.plot.draw(this.plane, angles, slice);
    this.angle.style.backgroundImage = `linear-gradient(to right, ${slice.db.map(pressureColor).join(",")})`;
    this.planes.querySelectorAll("button").forEach(button => {
      button.classList.toggle("on", button.value === this.plane);
      button.setAttribute("aria-pressed", String(button.value === this.plane));
    });
    readout(this.frequency, Math.round(row.freq).toLocaleString() + " Hz");
    const [left, right] = slice.edges;
    const edge = (a: number) => Number.isFinite(a) ? signed(a, 1) + "°" : "none";
    byId("pressure-edges").textContent = slice.edges.some(Number.isFinite)
      ? `−6 dB at ${edge(left)} / ${edge(right)}` : "No −6 dB crossing";
    this.moveMic();
  }

  private moveMic() {
    if (!this.run || !this.plot) return;
    const { rows, angles } = this.run;
    const i = +this.angle.value;
    const index = +this.frequency.value;
    const slice = rows[index][this.plane];
    this.plot.setMic(angles[i]);
    readout(this.angle, signed(angles[i]) + "°");
    const value = byId("pressure-relative");
    value.textContent = `${signed(slice.db[i], 1)} dB vs 0°`;
    value.style.setProperty("--mic-color", pressureColor(slice.db[i]));
    byId("pressure-spl").textContent = `${slice.spl[i].toFixed(1)} dB SPL`;
    // One swatch per solved frequency, centred on each slider stop.
    const step = 100 / Math.max(1, rows.length - 1);
    const track = rows.map((row, j) => {
      const color = pressureColor(row[this.plane].db[i]);
      return `${color} ${(j - .5) * step}% ${(j + .5) * step}%`;
    });
    this.frequency.style.backgroundImage = `linear-gradient(to right, ${track.join(",")})`;
    this.viewer.requestRender();
  }
}
