// Import a waveguide mesh from other CAD (STL/3MF/OBJ/PLY). The server
// normalizes it into a reference horn (`import-…` id) that simulates, views
// and pins for A/B like the shared references.

import { upload } from "./api";
import type { Design } from "./params";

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

export function setupMeshImport(o: Opts): { open: () => void } {
  const dialog = el<HTMLDialogElement>("import-dialog");
  const fileInput = el("import-file");
  const drop = el<HTMLLabelElement>("import-drop");
  const go = el<HTMLButtonElement>("import-go");
  const errBox = el<HTMLDivElement>("import-error");
  let file: File | null = null;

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
    const opt = { baffle_width: num("import-bw"), baffle_height: num("import-bh"), box_depth: num("import-bd"), throat_z: num("import-throat-z"), throat_d: num("import-throat-d") };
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
      const m = o.design()?.mount;
      if (m && m.mode === "baffle") {
        el("import-bw").value = String(m.baffle_width);
        el("import-bh").value = String(m.baffle_height);
        el("import-bd").value = String(m.box_depth);
      }
      errBox.hidden = true;
      syncMount();
      dialog.showModal();
    },
  };
}
