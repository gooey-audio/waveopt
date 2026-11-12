// Import a waveguide mesh from other CAD (STL/3MF/OBJ/PLY). The server
// normalizes it into a reference horn (`import-…` id) that simulates, views
// and pins for A/B like the shared references.

import { upload } from "./api";
import type { Design } from "./params";
import { fromDisp, getUnits, toDisp, unitLabel } from "./units";

export interface ImportEntry {
  id: string;
  name: string;
  throat_radius: number;
  symmetry: "xy" | "x" | "off";
  size_mm: [number, number, number];
  source_plane_mm: number;
  mount: { mode: "baffle" | "free"; width?: number; height?: number; depth?: number };
  notes: string[];
}

interface Opts {
  /** The design on screen: its baffle box prefills the import's box. */
  design: () => Design;
  imported: (entry: ImportEntry) => Promise<void>;
}

const el = <T extends HTMLElement = HTMLInputElement>(id: string) => document.getElementById(id) as T;
const num = (id: string) => {
  const v = el(id).value.trim();
  return v === "" ? null : Number(v);
};
/** A length box in the display units, sent in mm. */
const len = (id: string) => {
  const v = num(id);
  return v === null ? null : fromDisp(v, "mm");
};

export function setupMeshImport(o: Opts): { open: () => void } {
  const dialog = el<HTMLDialogElement>("import-dialog");
  const fileInput = el("import-file");
  const drop = el<HTMLLabelElement>("import-drop");
  const go = el<HTMLButtonElement>("import-go");
  const errBox = el<HTMLDivElement>("import-error");
  let file: File | null = null;
  let typedIn = getUnits();

  const pick = (f: File | undefined | null) => {
    if (!f) return;
    file = f;
    el<HTMLSpanElement>("import-file-label").textContent = `${f.name} · ${(f.size / 1e6).toFixed(1)} MB`;
    const name = el("import-name");
    if (!name.value) name.value = f.name.replace(/\.[^.]+$/, "");
    go.disabled = false;
  };
  fileInput.addEventListener("change", () => pick(fileInput.files?.[0]));
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    pick(e.dataTransfer?.files?.[0]);
  });
  const syncMount = () => {
    const baffle = el<HTMLSelectElement>("import-mount").value === "baffle";
    for (const n of Array.from(dialog.querySelectorAll<HTMLElement>(".import-box"))) n.hidden = !baffle;
  };
  el("import-mount").addEventListener("change", syncMount);

  go.addEventListener("click", async () => {
    if (!file) return;
    const fields: Record<string, string> = {
      name: el("import-name").value,
      units: el<HTMLSelectElement>("import-units").value,
      mouth: el<HTMLSelectElement>("import-mouth").value,
      rotate: String(el("import-rotate").checked),
      mount: el<HTMLSelectElement>("import-mount").value,
    };
    const opt = { baffle_width: len("import-bw"), baffle_height: len("import-bh"), box_depth: len("import-bd"), throat_z: len("import-throat-z"), throat_d: len("import-throat-d") };
    for (const [k, v] of Object.entries(opt)) if (v !== null && Number.isFinite(v)) fields[k] = String(v);
    go.disabled = true;
    go.textContent = "Importing…";
    errBox.hidden = true;
    try {
      const entry = await upload<ImportEntry>("/api/imports", file, fields);
      dialog.close("import");
      await o.imported(entry);
    } catch (e: any) {
      errBox.textContent = `Import failed: ${e?.message ?? e}`;
      errBox.hidden = false;
    } finally {
      go.disabled = !file;
      go.textContent = "Import";
    }
  });

  return {
    open() {
      // Prefill the box from the design on screen so the import is simulated
      // in the same fixture as the parametric design it is compared with.
      const inch = getUnits() === "in";
      // Throat values typed in the other units no longer mean the same length.
      if (typedIn !== getUnits()) for (const id of ["import-throat-z", "import-throat-d"]) el(id).value = "";
      typedIn = getUnits();
      for (const id of ["import-bw", "import-bh", "import-bd"]) {
        el(id).min = inch ? "2" : "50";
        el(id).step = inch ? "0.05" : "1";
      }
      for (const id of ["import-throat-z", "import-throat-d"]) el(id).step = inch ? "0.005" : "0.1";
      el("import-throat-d").min = inch ? "0.04" : "1";
      for (const s of Array.from(dialog.querySelectorAll<HTMLElement>("[data-len-unit]"))) s.textContent = unitLabel("mm") + s.dataset.lenUnit;
      const m = o.design()?.mount;
      const show = (mm: number) => String(+toDisp(mm, "mm").toFixed(inch ? 2 : 1));
      if (m && m.mode === "baffle") {
        el("import-bw").value = show(m.baffle_width);
        el("import-bh").value = show(m.baffle_height);
        el("import-bd").value = show(m.box_depth);
      }
      errBox.hidden = true;
      syncMount();
      dialog.showModal();
    },
  };
}
