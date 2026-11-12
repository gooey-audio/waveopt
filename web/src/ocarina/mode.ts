// Ocarina mode controller: preview mesh, pitch prediction, sketch, the
// manifold print solid and STL export. main.ts owns the design state and
// calls `render` on every change.

import { ocarina_bem_problem, ocarina_predict, ocarina_preview, ocarina_print_recipe, ocarina_sketch_json, ocarina_validate_json } from "../pkg/horn_wasm.js";
import type { Design } from "../params";
import type { ViewMode, Viewer } from "../viewer";
import { buildPrintSolid, stlBytes, type PrintSolid, type Recipe } from "./csg";
import type { SketchData } from "./diagram";
import { OcarinaPanel } from "./results";
import { OcarinaSketch } from "./sketch";

interface Deps {
  viewer: Viewer;
  design: () => Design;
  /** Replace the design; `final` commits an undo step. */
  setDesign: (d: Design, final: boolean) => void;
  viewMode: () => ViewMode;
  toast: (msg: string, ms?: number) => void;
  dragging: () => boolean;
}

const $ = (id: string) => document.getElementById(id) as HTMLElement;

/** Body frame → bed frame as in `print_recipe` (edge: outline stands up), centred. */
function orient(pos: Float32Array, d: Design, sk: SketchData, scale = 1): Float32Array {
  const out = new Float32Array(pos.length);
  const th = d.body.thickness;
  const side = d.voicing.window_face === "back" ? -1 : 1;
  const yMin = Math.min(...sk.outer.map((p) => p[1]));
  const edge = d.print.orientation !== "flat";
  for (let i = 0; i < pos.length; i += 3) {
    const x = pos[i] * scale, y = pos[i + 1] * scale, z = pos[i + 2] * scale;
    if (edge) {
      out[i] = x;
      out[i + 1] = -z;
      out[i + 2] = y - yMin;
    } else {
      out[i] = x;
      out[i + 1] = -side * y;
      out[i + 2] = -side * z + th / 2;
    }
  }
  // Centre in x/y like the exported solid.
  let lx = Infinity, hx = -Infinity, ly = Infinity, hy = -Infinity;
  for (let i = 0; i < out.length; i += 3) {
    lx = Math.min(lx, out[i]);
    hx = Math.max(hx, out[i]);
    ly = Math.min(ly, out[i + 1]);
    hy = Math.max(hy, out[i + 1]);
  }
  for (let i = 0; i < out.length; i += 3) {
    out[i] -= (lx + hx) / 2;
    out[i + 1] -= (ly + hy) / 2;
  }
  return out;
}

export class OcarinaMode {
  readonly panel: OcarinaPanel;
  readonly sketch: OcarinaSketch;
  private sk: SketchData | null = null;
  private solidKey = "";
  private solid: PrintSolid | null = null;
  private solidSeq = 0;
  private fineTimer = 0;

  constructor(private deps: Deps) {
    this.panel = new OcarinaPanel($("ocarina-results"), {
      design: () => deps.design(),
      sketch: () => this.sk,
      apply: (d) => deps.setDesign(d, true),
      toast: deps.toast,
      exportStl: () => void this.exportStl(),
    });
    this.sketch = new OcarinaSketch((mutate, final) => {
      const d = structuredClone(deps.design());
      mutate(d);
      deps.setDesign(d, final);
    });
  }

  /** Last resolved sketch data (for tests and the panel). */
  get sketchData() {
    return this.sk;
  }

  render(fine: boolean) {
    const d = this.deps.design();
    const json = JSON.stringify(d);
    const errBox = $("view-error");
    const errs: string[] = JSON.parse(ocarina_validate_json(json));
    if (errs.length) {
      errBox.hidden = false;
      errBox.textContent = errs.join(" · ");
      this.panel.render(null, null, errs.join(" · "));
      return;
    }
    errBox.hidden = true;
    let info: any = {};
    try {
      this.sk = JSON.parse(ocarina_sketch_json(json));
      const t0 = performance.now();
      const view = this.deps.viewMode();
      if (view === "bem") {
        const p = JSON.parse(ocarina_bem_problem(json, "[]", "quick"));
        const m = p.problem.mesh;
        const pos = orient(new Float32Array(m.vertices.flat()), d, this.sk!, 1000);
        this.deps.viewer.setOverlays([]);
        this.deps.viewer.show({ positions: pos, indices: new Uint32Array(m.triangles.flat()), tags: new Uint8Array(m.tags) }, []);
        $("mesh-info").textContent = `quick BEM, all holes closed: ${p.summary.triangles.toLocaleString()} tris · drive patch in orange`;
        const pv = ocarina_preview(json, 2);
        info = JSON.parse(pv.info);
        pv.free();
      } else {
        const solidKey = JSON.stringify([d.body, d.voicing, d.holes, d.print, d.model.d_bias]);
        if (this.solid && solidKey === this.solidKey) {
          this.showSolid(this.solid, d);
          const pv = ocarina_preview(json, 2);
          info = JSON.parse(pv.info);
          pv.free();
        } else {
          const detail = fine && !this.deps.dragging() ? 1 : 2;
          const m = ocarina_preview(json, detail);
          info = JSON.parse(m.info);
          this.deps.viewer.setOverlays([]);
          this.deps.viewer.show({ positions: orient(m.positions, d, this.sk!), indices: m.indices, tags: m.tags }, []);
          $("mesh-info").textContent = `preview · ${(m.indices.length / 3).toLocaleString()} tris · ${(performance.now() - t0).toFixed(0)} ms · holes in blue`;
          m.free();
          // When the design settles, swap in the real print solid.
          clearTimeout(this.fineTimer);
          if (fine && !this.deps.dragging()) this.fineTimer = window.setTimeout(() => void this.buildSolid(solidKey), 250);
          else this.panel.renderPrint(null, "Print solid builds when you stop dragging.");
        }
      }
    } catch (e: any) {
      errBox.hidden = false;
      errBox.textContent = String(e?.message ?? e);
    }
    try {
      const r = JSON.parse(ocarina_predict(json));
      this.panel.render(r.prediction, r.checks);
      if (this.sk && !this.sketch.isDragging()) {
        const host = $("profile");
        host.dataset.view = "ocarina";
        const notes = r.prediction.notes;
        const range = notes.length ? `${notes[0].note}–${notes[notes.length - 1].note}, ${notes.length} notes` : "no notes";
        this.sketch.render(host, d, this.sk, { volume_cm3: r.prediction.volume_cm3, f_mode1: info.f_mode1 ?? r.prediction.f_mode1, notes: range });
      }
    } catch (e: any) {
      this.panel.render(null, null, String(e?.message ?? e));
    }
  }

  private showSolid(s: PrintSolid, d: Design) {
    this.deps.viewer.setOverlays([]);
    this.deps.viewer.show({ positions: s.positions, indices: s.indices, tags: new Uint8Array(s.indices.length / 3).fill(1) }, []);
    $("mesh-info").textContent = `print solid · ${(s.indices.length / 3).toLocaleString()} tris · ${s.size.map((v) => v.toFixed(0)).join("×")} mm · ${d.print.orientation === "flat" ? "flat" : "on edge"}`;
  }

  private async buildSolid(key: string) {
    const seq = ++this.solidSeq;
    const d = this.deps.design();
    try {
      const recipe: Recipe = JSON.parse(ocarina_print_recipe(JSON.stringify(d)));
      const s = await buildPrintSolid(recipe);
      if (seq !== this.solidSeq) return;
      this.solid = s;
      this.solidKey = key;
      this.panel.renderPrint(s);
      if (this.deps.viewMode() === "print" && JSON.stringify([d.body, d.voicing, d.holes, d.print, d.model.d_bias]) === key) this.showSolid(s, d);
    } catch (e: any) {
      if (seq === this.solidSeq) this.panel.renderPrint(null, `Print solid failed: ${e?.message ?? e}`);
    }
  }

  async exportStl() {
    const d = this.deps.design();
    try {
      const s = await buildPrintSolid(JSON.parse(ocarina_print_recipe(JSON.stringify(d))));
      if (s.genus !== s.expectedGenus) this.deps.toast(`Warning: unexpected topology (genus ${s.genus}, expected ${s.expectedGenus}). Check holes near the window.`, 8000);
      const blob = new Blob([stlBytes(s.positions, s.indices, `WaveOpt ocarina ${d.name ?? ""}`)], { type: "model/stl" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${(d.name || "ocarina").replace(/[^A-Za-z0-9_-]+/g, "-")}.stl`;
      a.click();
      URL.revokeObjectURL(a.href);
      this.deps.toast(`STL ready: ${s.size.map((v) => v.toFixed(0)).join(" × ")} mm · ~${((s.volume / 1000) * 1.24).toFixed(0)} g PLA · print on edge, no supports, 4+ walls${s.fitsBed ? "" : " · too big for the bed"}`, 7000);
    } catch (e: any) {
      this.deps.toast(`Export failed: ${e?.message ?? e}`, 6000);
    }
  }
}
