// Import a waveguide mesh from other CAD (STL/3MF/OBJ/PLY). The server
// normalizes it into a reference horn (`import-…` id) that simulates, views
// and pins for A/B like the shared references. The driven surface is found by
// the server, or marked by hand on the mesh in the dialog (source_picker.ts).

import { hasFeature } from "./server";
import { upload } from "./api";
import type { Design } from "./params";
import { sourceField, toggle, type Mark, type MeshSurvey } from "./source_marks";
import { SourcePicker } from "./source_picker";
import { fmtLen, fromDisp, getUnits, toDisp, unitLabel } from "./units";

export interface ImportEntry {
  id: string;
  name: string;
  throat_radius: number;
  symmetry: "xy" | "x" | "off";
  size_mm: [number, number, number];
  source_plane_mm: number;
  /** Marked by hand. */
  source?: { area_mm2: number; independent?: boolean };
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
  let fileName = "";
  let typedIn = getUnits();
  let picker: SourcePicker | null = null;
  let survey: MeshSurvey | null = null;
  let marks: Mark[] = [];
  let independent = true;
  let surveySeq = 0;

  const mouth = () => el<HTMLSelectElement>("import-mouth").value;
  const baffle = () => el<HTMLSelectElement>("import-mount").value === "baffle";
  const button = (text: string, title: string, click: () => void) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "small-btn";
    b.textContent = text;
    b.title = title;
    b.addEventListener("click", click);
    return b;
  };
  const setMarks = (next: Mark[]) => {
    marks = next;
    picker?.setMarks(marks);
    renderSource();
  };
  const toggleMark = (t: Pick<Mark, "kind" | "id">) => setMarks(toggle(marks, t.kind, t.id));

  /** The marked source in words, the list of holes, and the fields that apply. */
  const renderSource = () => {
    errBox.hidden = true;
    picker?.place(mouth(), el("import-rotate").checked, baffle());
    const list = el<HTMLDivElement>("import-marks");
    list.replaceChildren();
    if (!marks.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "Source: automatic, the narrowest bore near the rear. To choose it yourself, click the surface that moves, or the hole where the driver sits.";
      list.append(p);
    }
    for (const m of marks) {
      const row = document.createElement("div");
      row.className = "import-mark";
      const name = document.createElement("span");
      name.textContent = (marks.length > 1 && independent && hasFeature("multi-source") ? `${m.kind}-${m.id} · ` : "") + picker!.describe(m);
      row.append(name);
      if (m.kind === "hole" && survey!.holes[m.id].kind === "bore" && !baffle())
        row.append(button("Flip", "Fire the other way through this hole", () => setMarks(marks.map((x) => (x === m ? { ...m, flipped: !m.flipped } : x)))));
      row.append(button("✕", "Remove this mark", () => toggleMark(m)));
      list.append(row);
    }
    if (marks.length > 1) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "Marked together: all move in phase at the same speed.";
      if (hasFeature("multi-source")) {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.id = "import-independent";
        box.checked = independent;
        box.onchange = () => { independent = box.checked; renderSource(); };
        label.append(box, " Drive each mark independently");
        list.append(label);
        if (independent) p.textContent = "Edit velocity, gain, delay and phase per mark in Analyze.";
      }
      list.append(p);
    }
    const holes = el<HTMLDivElement>("import-holes");
    holes.replaceChildren();
    for (const h of survey?.holes.slice(0, 8) ?? []) {
      const b = button(`Ø${fmtLen(h.diameter_mm, 1)}`, "Mark this hole as the source", () => toggleMark({ kind: "hole", id: h.id }));
      const on = marks.some((m) => m.kind === "hole" && m.id === h.id);
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
      b.addEventListener("pointerenter", () => picker?.setHover({ kind: "hole", id: h.id }));
      b.addEventListener("pointerleave", () => picker?.setHover(null));
      holes.append(b);
    }
    const all = (sel: string, hidden: boolean) => dialog.querySelectorAll<HTMLElement>(sel).forEach((n) => (n.hidden = hidden));
    all(".import-throat", marks.length > 0);
    all(".import-box", !baffle());
    all(".import-close", !marks.length || baffle() || survey!.closed);
  };

  /** Ask the server what can be marked in the file. */
  const inspect = async () => {
    if (!file) return;
    const seq = ++surveySeq;
    survey = null;
    marks = [];
    el<HTMLElement>("import-source").hidden = false;
    dialog.classList.add("import-wide");
    picker ??= new SourcePicker(el<HTMLDivElement>("import-viewport"), el<HTMLSpanElement>("import-hover"), toggleMark);
    picker.show(null);
    const busy = el<HTMLDivElement>("import-busy");
    busy.textContent = "Reading the mesh…";
    busy.hidden = false;
    renderSource();
    try {
      const s = await upload<MeshSurvey>("/api/imports/inspect", file, { units: el<HTMLSelectElement>("import-units").value, edge_angle: el<HTMLSelectElement>("import-angle").value });
      if (seq !== surveySeq) return;
      survey = s;
      picker.show(s);
      busy.hidden = true;
      renderSource();
    } catch (e: any) {
      if (seq === surveySeq) busy.textContent = `No preview: ${e?.message ?? e}`;
    }
  };

  const pick = (f: File | undefined | null) => {
    if (!f) return;
    file = f;
    el<HTMLSpanElement>("import-file-label").textContent = `${f.name} · ${(f.size / 1e6).toFixed(1)} MB`;
    const name = el("import-name");
    // Follow the file until a name is typed.
    if (!name.value || name.value === fileName) name.value = f.name.replace(/\.[^.]+$/, "");
    fileName = f.name.replace(/\.[^.]+$/, "");
    go.disabled = false;
    void inspect();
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
  for (const id of ["import-mount", "import-mouth", "import-rotate"]) el(id).addEventListener("change", renderSource);
  for (const id of ["import-units", "import-angle"]) el(id).addEventListener("change", () => void inspect());
  for (const b of dialog.querySelectorAll<HTMLButtonElement>("[data-look]")) b.addEventListener("click", () => picker?.look(b.dataset.look as "front" | "rear"));

  go.addEventListener("click", async () => {
    if (!file) return;
    const fields: Record<string, string> = {
      name: el("import-name").value,
      units: el<HTMLSelectElement>("import-units").value,
      mouth: el<HTMLSelectElement>("import-mouth").value,
      rotate: String(el("import-rotate").checked),
      mount: el<HTMLSelectElement>("import-mount").value,
    };
    const throat: Record<string, number | null> = marks.length ? {} : { throat_z: len("import-throat-z"), throat_d: len("import-throat-d") };
    if (marks.length) {
      fields.source = sourceField(survey!, marks, picker!.axes[2], picker!.middle, independent && hasFeature("multi-source"));
      fields.close_openings = String(!baffle() && el("import-close").checked);
    }
    const opt = { baffle_width: len("import-bw"), baffle_height: len("import-bh"), box_depth: len("import-bd"), ...throat };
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

  (window as any).__import = { get picker() { return picker; }, get survey() { return survey; }, get marks() { return marks; } };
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
      renderSource();
      dialog.showModal();
    },
  };
}
