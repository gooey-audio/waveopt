// Uploaded cabinet models: file drop, volume estimate, and radiator
// placement by clicking the baffle in the 3D view (enclosure mode).

import { api, upload } from "./api";
import { featureNote, hasFeature } from "./server";
import type { Design } from "./params";
import { dispDigits, fmtSize, fmtVol, fromDisp, toDisp, unitLabel } from "./units";
import type { Overlay, Viewer } from "./viewer";

interface Opts {
  design: () => Design;
  changed: (final: boolean) => void;
  viewer: () => Viewer;
  toast: (s: string) => void;
  driverDiameter: () => number;
}

export interface UploadMeta {
  id: string;
  name: string;
  triangles: number;
  bounds_mm: [number, number, number];
  shells: number;
  outer_volume_l: number;
  outer_area_m2: number;
  vb_measured_l: number | null;
  symmetry: "off" | "x" | "xy";
  suggestions: { centre: [number, number, number]; normal: [number, number, number]; equivalent_radius: number; circularity: number }[];
  warnings: string[];
}

function h<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, txt?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt !== undefined) e.textContent = txt;
  return e;
}

const COLORS: Record<string, number> = { cone: 0x3987e5, port: 0xd95926 };

export class CabinetUpload {
  private host: HTMLElement | null = null;
  private meta = new Map<string, UploadMeta>();
  private meshes = new Map<string, any>();
  private picking: "cone" | "port" | null = null;
  private lastKey = "";
  private putTimer = 0;
  private busy = false;

  constructor(private o: Opts) {
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && this.picking) this.setPicking(null);
    });
  }

  private get d() {
    return this.o.design();
  }

  /** Mount the upload controls inside the cabinet parameter group. */
  mount(host: HTMLElement) {
    this.host = host;
    this.lastKey = "";
    this.renderPanel();
  }

  /** Estimated internal volume (L): measured inner shell, or outer volume minus walls. */
  volume(m: UploadMeta): { litres: number; measured: boolean } {
    if (m.vb_measured_l != null) return { litres: m.vb_measured_l, measured: true };
    const wall = (this.d.cabinet.wall ?? 18) / 1000;
    return { litres: Math.max(0, m.outer_volume_l - wall * m.outer_area_m2 * 1000), measured: false };
  }

  private async ensureMeta(id: string): Promise<UploadMeta | null> {
    if (this.meta.has(id)) return this.meta.get(id)!;
    try {
      const m = await api<UploadMeta>(`/api/uploads/${id}`);
      this.meta.set(id, m);
      return m;
    } catch (e: any) {
      this.o.toast(`Uploaded cabinet ${id} unavailable on this server: ${e.message}`);
      return null;
    }
  }

  renderPanel() {
    const host = this.host;
    if (!host) return;
    const c = this.d.cabinet;
    const key = JSON.stringify([c.source, c.upload, c.radiators, c.wall, this.picking, this.busy, c.upload ? this.meta.has(c.upload) : 0]);
    if (key === this.lastKey) return;
    this.lastKey = key;
    host.replaceChildren();
    if (c.source !== "upload") return;
    const box = h("div", "upload");
    host.appendChild(box);
    const id: string | null = c.upload ?? null;
    const m = id ? this.meta.get(id) : undefined;
    if (id && !m) {
      box.appendChild(h("div", "muted", "Loading uploaded cabinet…"));
      this.ensureMeta(id).then(() => {
        this.lastKey = "";
        this.renderPanel();
        this.o.changed(false);
      });
      return;
    }
    if (!hasFeature("uploads")) {
      box.appendChild(h("div", "muted", `Uploading a cabinet model: ${featureNote("uploads")}.`));
      return;
    }
    // Drop zone
    const drop = h("label", "dropzone");
    const input = h("input");
    input.type = "file";
    input.accept = ".stl,.obj,.3mf,.ply";
    input.hidden = true;
    drop.append(input, h("span", "", this.busy ? "Uploading and repairing…" : m ? `Replace: drop a new model or click` : "Drop a cabinet model (STL, OBJ, 3MF, PLY) or click to choose"));
    input.addEventListener("change", () => input.files?.[0] && this.send(input.files[0]));
    drop.addEventListener("dragover", (e) => {
      e.preventDefault();
      drop.classList.add("over");
    });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => {
      e.preventDefault();
      drop.classList.remove("over");
      const f = e.dataTransfer?.files?.[0];
      if (f) this.send(f);
    });
    box.appendChild(drop);
    if (!m) return;
    const kv = h("div", "kv");
    const add = (k: string, v: string, title = "") => {
      const s = h("span", "", k);
      s.title = title;
      kv.append(s, h("b", "", v));
    };
    add("Model", m.name);
    add("Size", fmtSize(m.bounds_mm), "Width × height × depth after orienting the baffle to +Z");
    const vol = this.volume(m);
    add(vol.measured ? "Inner volume (measured)" : "Inner volume (estimate)", fmtVol(vol.litres), vol.measured ? "From the inner shell of the model" : "Outer volume minus wall thickness × surface area");
    add("Symmetry", m.symmetry === "x" ? "left/right" : m.symmetry === "xy" ? "quarter" : "none");
    box.appendChild(kv);
    // The net volume follows the model's inner volume.
    const litres = +vol.litres.toFixed(2);
    if (this.d.cabinet.inner_volume !== litres) {
      this.d.cabinet.inner_volume = litres;
      queueMicrotask(() => this.o.changed(true));
    }
    for (const w of m.warnings) box.appendChild(h("p", "muted", `! ${w}`));
    // Radiators
    const list = h("div", "radiators");
    (c.radiators ?? []).forEach((r: any, i: number) => {
      const row = h("div", "rad-row");
      const role = h("select");
      for (const v of ["cone", "port"]) {
        const op = h("option", "", v);
        op.value = v;
        role.appendChild(op);
      }
      role.value = r.role;
      role.addEventListener("change", () => {
        r.role = role.value;
        this.save();
      });
      const dia = h("input");
      dia.type = "number";
      dia.step = unitLabel("mm") === "mm" ? "0.5" : "0.01";
      dia.min = String(+toDisp(5, "mm").toFixed(2));
      dia.value = r.diameter_mm == null ? "" : String(+toDisp(r.diameter_mm, "mm").toFixed(dispDigits("mm", 1)));
      dia.title = `Diameter (${unitLabel("mm")})`;
      dia.addEventListener("change", () => {
        r.diameter_mm = fromDisp(+dia.value, "mm");
        this.save();
      });
      const at = h("span", "muted", `(${r.centre_mm.map((v: number) => toDisp(v, "mm").toFixed(dispDigits("mm", 0))).join(", ")})`);
      const rm = h("button", "small-btn", "✕");
      rm.title = "Remove";
      rm.addEventListener("click", () => {
        c.radiators.splice(i, 1);
        this.save();
      });
      row.append(role, dia, h("span", "muted", unitLabel("mm")), at, rm);
      list.appendChild(row);
    });
    box.appendChild(list);
    const btns = h("div", "row-btns");
    for (const role of ["cone", "port"] as const) {
      const b = h("button", `small-btn${this.picking === role ? " on" : ""}`, this.picking === role ? `Click the baffle… (Esc)` : `+ ${role === "cone" ? "Cone" : "Port"}: click the model`);
      b.addEventListener("click", () => this.setPicking(this.picking === role ? null : role));
      btns.appendChild(b);
    }
    box.appendChild(btns);
    if (m.suggestions.length) {
      box.appendChild(h("div", "muted", "Openings found in the model:"));
      const chips = h("div", "chips");
      for (const s of m.suggestions) {
        const chip = h("span", "chip");
        chip.title = `circularity ${s.circularity.toFixed(2)}`;
        chip.appendChild(document.createTextNode(`Ø${fmtSize([2 * s.equivalent_radius], 0, "")} at (${[s.centre[0], s.centre[1]].map((v: number) => toDisp(v, "mm").toFixed(dispDigits("mm", 0))).join(", ")})`));
        for (const role of ["cone", "port"] as const) {
          const b = h("button", "small-btn", role);
          b.addEventListener("click", () => {
            this.add(role, s.centre, s.normal, 2 * s.equivalent_radius);
          });
          chip.appendChild(b);
        }
        chips.appendChild(chip);
      }
      box.appendChild(chips);
    }
    box.appendChild(h("p", "muted", "Uploaded models stay on this server: a saved design or link that references one only works here."));
  }

  private setPicking(role: "cone" | "port" | null) {
    this.picking = role;
    this.o.viewer().onPick(role ? (p) => this.add(role, p.point, p.normal) : null);
    this.lastKey = "";
    this.renderPanel();
  }

  private add(role: "cone" | "port", centre: number[], normal: number[], diameter?: number) {
    const c = this.d.cabinet;
    const portD = this.d.box?.port?.shape?.diameter ?? 50;
    c.radiators = [...(c.radiators ?? []), {
      role,
      centre_mm: centre.map((v) => +v.toFixed(2)),
      normal: normal.map((v) => +v.toFixed(4)),
      diameter_mm: +(diameter ?? (role === "cone" ? this.o.driverDiameter() : portD)).toFixed(1),
      driver_index: 0,
    }];
    if (this.picking) this.setPicking(null);
    this.save();
  }

  private save() {
    this.lastKey = "";
    this.renderPanel();
    this.o.changed(true);
    const c = this.d.cabinet;
    clearTimeout(this.putTimer);
    if (c.upload) this.putTimer = window.setTimeout(() => api(`/api/uploads/${c.upload}/radiators`, { method: "PUT", json: c.radiators }).catch(() => {}), 500);
  }

  private async send(file: File) {
    this.busy = true;
    this.lastKey = "";
    this.renderPanel();
    try {
      const m = await upload<UploadMeta>("/api/uploads", file, { wall: String(this.d.cabinet.wall ?? 18) });
      this.meta.set(m.id, m);
      const c = this.d.cabinet;
      c.upload = m.id;
      c.radiators = [];
      [c.width, c.height, c.depth] = m.bounds_mm.map((v) => Math.round(v));
      this.o.viewer().resetFrame();
      this.o.toast(`Uploaded ${m.name}: ${m.suggestions.length} opening(s) found. Click the baffle to place the cone and port.`);
    } catch (e: any) {
      this.o.toast(`Upload failed: ${e.message}`);
    } finally {
      this.busy = false;
      this.lastKey = "";
      this.renderPanel();
      this.o.changed(true);
    }
  }

  /** Show the uploaded body with radiator overlays. */
  async showMesh(viewer: Viewer) {
    const id = this.d.cabinet.upload;
    const overlays: Overlay[] = (this.d.cabinet.radiators ?? []).map((r: any) => ({ centre: r.centre_mm, normal: r.normal, diameter: r.diameter_mm ?? 50, color: COLORS[r.role] ?? 0xffffff }));
    if (!id) {
      viewer.setOverlays([]);
      viewer.show({ positions: new Float32Array(), indices: new Uint32Array(), tags: new Uint8Array() });
      document.getElementById("mesh-info")!.textContent = "upload a cabinet model";
      return;
    }
    let mesh = this.meshes.get(id);
    if (!mesh) {
      try {
        mesh = await api(`/api/uploads/${id}/mesh`);
        this.meshes.set(id, mesh);
      } catch (e: any) {
        document.getElementById("mesh-info")!.textContent = `upload unavailable: ${e.message}`;
        return;
      }
    }
    if (this.d.cabinet.upload !== id) return;
    viewer.setOverlays(overlays);
    viewer.show({ positions: new Float32Array(mesh.positions), indices: new Uint32Array(mesh.indices), tags: new Uint8Array(mesh.tags) });
    document.getElementById("mesh-info")!.textContent = `uploaded cabinet · ${(mesh.indices.length / 3).toLocaleString()} tris · ${overlays.length} radiator(s)`;
  }

  /** Bottom panel in upload mode: what is placed and what is missing. */
  renderSketch(host: HTMLElement) {
    this.renderPanel();
    host.replaceChildren();
    host.classList.add("box-sketch");
    const c = this.d.cabinet;
    const rads = c.radiators ?? [];
    const cones = rads.filter((r: any) => r.role === "cone").length;
    const portsN = rads.filter((r: any) => r.role === "port").length;
    const needPort = this.d.box.type === "vented" || this.d.box.type === "passive_radiator";
    const a = h("div", "sketch-info");
    a.append(h("div", "ptitle", "Uploaded cabinet"));
    const kv = h("div", "kv");
    const add = (k: string, v: string) => kv.append(h("span", "", k), h("b", "", v));
    const m = c.upload ? this.meta.get(c.upload) : undefined;
    add("Model", m?.name ?? (c.upload ? "loading…" : "none"));
    if (m) add("Inner volume", fmtVol(this.volume(m).litres));
    add("Cones placed", String(cones));
    add("Ports / radiators placed", String(portsN));
    a.appendChild(kv);
    const b = h("div", "sketch-info");
    b.append(h("div", "ptitle", "For the BEM run"));
    const ul = h("ul", "notes");
    const note = (ok: boolean, s: string) => {
      const li = h("li");
      li.append(h("span", ok ? "icon-good" : "icon-warn", ok ? "✓" : "!"), h("span", "", s));
      ul.appendChild(li);
    };
    note(!!m, m ? "Model uploaded and repaired" : "Upload a closed cabinet model in the Cabinet group");
    note(cones > 0, cones > 0 ? "Cone placed" : "Place the cone: + Cone, then click the baffle");
    if (needPort) note(portsN > 0, portsN > 0 ? "Port placed" : "Place the port: + Port, then click its opening");
    b.appendChild(ul);
    const c3 = h("div", "sketch-info");
    c3.append(h("div", "ptitle", "Tips"), h("p", "muted", "Orbit with drag, click without dragging to place. The cone disk is imprinted 1 mm into the surface and driven at unit velocity; the lumped model sets its real velocity."));
    host.append(a, b, c3);
  }
}
