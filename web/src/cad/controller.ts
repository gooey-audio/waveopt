// The experimental CAD view: one CAD document (exact script text plus the embedded WaveOpt
// design snapshot), its builds, and the panel that shows their state. See docs/cad.md.

import TEMPLATE_SOURCE from "../../../cad/templates/waveopt-round.js?raw";
import type { Viewer } from "../viewer";
import { requestBuild, type BuildResponse, type CadError } from "./client";
import { designToParams, paramsToDesign, PARAM_NAMES, pathsOf, TEMPLATE_ID, TEMPLATE_VERSION, unsupported, type Params, type Unsupported } from "./mapping";
import { base64Bytes, decodeStl, type CadMesh } from "./mesh";
import { paramValues, parseModule, readParams, readSnapshot, SNAPSHOT_FORMAT, SourceError, structureKey, writeParams, writeSnapshot } from "./source";

type Design = Record<string, any>;

export { TEMPLATE_SOURCE };

/** What the history keeps of the CAD document. */
export interface CadDocState {
  source: string;
  fileName: string;
}

interface CadDoc extends CadDocState {
  /** Source as last opened or downloaded. */
  savedSource: string;
}

interface Built {
  source: string;
  revision: number;
  mesh: CadMesh;
  stl: Uint8Array;
  step: Uint8Array | null;
  report: Record<string, any>;
  seconds: number;
  engine: string;
  adapter: string;
}

export interface CadHost {
  design(): Design;
  /** Replace the design after a script import: sync inputs, redraw and commit. */
  replaceDesign(d: Design): void;
  normalize(d: Design): Design;
  viewer(): Viewer;
  isCadView(): boolean;
  isDragging(): boolean;
  toast(msg: string, ms?: number, kind?: "info" | "busy" | "error"): void;
  /** Capabilities: any CAD builds, and builds of edited (custom) scripts. */
  available(): { ok: boolean; custom: boolean; note: string };
}

const RECOVER_KEY = "waveopt.cad.recover";
const DRAG_DEBOUNCE_MS = 450;
const CACHE = 6;

const templateKey = structureKey(TEMPLATE_SOURCE);
const keyCache = new Map<string, string | null>();
/** Generated from the pinned template (only parameter literals differ), by executable structure. */
export function isGenerated(source: string): boolean {
  if (!keyCache.has(source)) {
    let k: string | null = null;
    try {
      k = structureKey(source);
    } catch {
      k = null;
    }
    if (keyCache.size > 32) keyCache.clear();
    keyCache.set(source, k);
  }
  return keyCache.get(source) === templateKey;
}

const slug = (s: string) => (s || "waveguide").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "waveguide";

function download(bytes: Uint8Array | string, name: string, type: string) {
  const blob = new Blob([bytes as BlobPart], { type });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export class CadController {
  doc: CadDoc | null = null;
  /** Bumped on every change of the document's source: responses for older revisions are discarded. */
  private rev = 0;
  private built: Built | null = null;
  private cache = new Map<string, Built>();
  private error: CadError | null = null;
  private building = false;
  private again = false;
  private timer = 0;
  /** Revision of the last scheduled build, and whether that schedule is a drag debounce. */
  private scheduledRev = -1;
  private debouncing = false;
  private gaps: Unsupported[] = [];
  private panel: HTMLElement;
  private banner: HTMLElement;
  private fileInput: HTMLInputElement;
  private snapJson = "";

  constructor(private host: CadHost, wrap: HTMLElement, toolbar: HTMLElement) {
    this.panel = document.createElement("div");
    this.panel.className = "cad-panel";
    this.panel.hidden = true;
    wrap.appendChild(this.panel);
    this.banner = document.createElement("span");
    this.banner.className = "cad-banner";
    this.banner.hidden = true;
    toolbar.appendChild(this.banner);
    this.fileInput = Object.assign(document.createElement("input"), { type: "file", accept: ".js,.mjs,text/javascript", hidden: true });
    this.fileInput.addEventListener("change", () => {
      const f = this.fileInput.files?.[0];
      this.fileInput.value = "";
      if (f) void this.openFile(f);
    });
    document.body.appendChild(this.fileInput);
  }

  // ------------------------------------------------------------------ document

  get custom(): boolean {
    return !!this.doc && !isGenerated(this.doc.source);
  }

  serialize(): CadDocState | null {
    return this.doc ? { source: this.doc.source, fileName: this.doc.fileName } : null;
  }

  /** Undo/redo: the document comes back with its design. */
  restore(state: CadDocState | null) {
    if (state?.source === this.doc?.source && state?.fileName === this.doc?.fileName) return;
    this.doc = state ? { ...state, savedSource: this.doc?.savedSource ?? state.source } : null;
    this.snapJson = "";
    this.touch();
  }

  private touch() {
    this.rev++;
    this.error = null;
    if (this.host.isCadView()) this.schedule(0);
    this.paint();
  }

  /** A new generated document for the current design (template literals + snapshot). */
  private generate(d: Design): CadDoc {
    const source = this.withSnapshot(writeParams(TEMPLATE_SOURCE, designToParams(d)).source, d);
    return { source, fileName: `${slug(d.name)}.${TEMPLATE_ID}.js`, savedSource: source };
  }

  private withSnapshot(source: string, d: Design): string {
    const json = JSON.stringify(d);
    if (json === this.snapJson && this.doc?.source === source) return source;
    const current = (() => {
      try {
        return readSnapshot(source);
      } catch {
        return null;
      }
    })();
    if (current && JSON.stringify(current.design) === json) {
      this.snapJson = json;
      return source;
    }
    this.snapJson = json;
    return writeSnapshot(source, { format: SNAPSHOT_FORMAT, template: TEMPLATE_ID, version: TEMPLATE_VERSION, design: d });
  }

  /**
   * Bring the document in line with the design: rewrite the mapped literals (source-controlled
   * values are left alone) and the snapshot. No-op without a document, for an unsupported
   * design, or for a script that does not parse. Called before every history commit.
   */
  sync() {
    const d = this.host.design();
    this.gaps = unsupported(d);
    if (!this.doc) {
      if (this.host.isCadView() && !this.gaps.length && this.host.available().ok) {
        this.doc = this.generate(d);
        this.snapJson = JSON.stringify(d);
        this.touch();
      }
      return;
    }
    if (this.gaps.length) return;
    let next: string;
    try {
      next = this.withSnapshot(writeParams(this.doc.source, designToParams(d)).source, d);
    } catch (e) {
      if (e instanceof SourceError) return;
      throw e;
    }
    if (next !== this.doc.source) {
      this.doc.source = next;
      this.rev++;
      this.error = null;
    }
  }

  /** Every redraw of a waveguide: sync, then build the new revision (debounced while dragging). */
  designChanged(final: boolean) {
    this.sync();
    const now = final && !this.host.isDragging();
    if (this.host.isCadView() && this.doc && (this.rev !== this.scheduledRev || (now && this.debouncing))) {
      this.schedule(now ? 0 : DRAG_DEBOUNCE_MS);
    }
    this.paint();
  }

  /**
   * The design is being replaced (preset, saved design, kind switch, reference). A generated
   * document is dropped; an edited script is set aside (recoverable) rather than attached to
   * the next design.
   */
  detach() {
    if (!this.doc) return;
    if (this.custom) {
      try {
        localStorage.setItem(RECOVER_KEY, JSON.stringify({ source: this.doc.source, fileName: this.doc.fileName, at: Date.now() }));
      } catch {
        /* storage full */
      }
      this.host.toast(`Your edited CAD script “${this.doc.fileName}” was set aside: use Recover in the CAD view to reopen it.`, 8000);
    }
    this.doc = null;
    this.built = null;
    this.snapJson = "";
    this.touch();
  }

  /** Drop a custom script and go back to the parametric design (the script is set aside). */
  returnToParametric() {
    if (!this.doc) return;
    const d = this.host.design();
    this.detach();
    this.doc = this.generate(d);
    this.touch();
    this.host.replaceDesign(d);
  }

  // ------------------------------------------------------------------ files

  pickFile() {
    this.fileInput.click();
  }

  async openFile(file: File) {
    await this.openSource(await file.text(), file.name);
  }

  /** Open a script: its literals and snapshot become the WaveOpt design; its text is kept exactly. */
  async openSource(text: string, fileName: string) {
    let values: Record<string, unknown> = {};
    let snapDesign: Design | null = null;
    try {
      const ast = parseModule(text);
      values = paramValues(readParams(text, ast));
      const snap = readSnapshot(text, ast);
      if (snap && snap.template !== TEMPLATE_ID) this.host.toast(`The script's snapshot is for template “${snap.template}”; reading it as ${TEMPLATE_ID}.`, 6000);
      snapDesign = snap?.design ?? null;
    } catch (e) {
      if (!(e instanceof SourceError)) throw e;
      // Keep the text for correction; the design stays as it was.
      this.doc = { source: text, fileName, savedSource: text };
      this.rev++;
      this.error = { kind: "syntax", message: e.detail.message, line: e.detail.line, column: e.detail.column };
      this.paint();
      this.host.toast(`${fileName}: syntax error${e.detail.line ? ` at line ${e.detail.line}:${e.detail.column}` : ""}. Fix it in your editor and open it again.`, 0, "error");
      return;
    }
    // Only literals of the template's parameter types map back.
    const types = paramValues(readParams(TEMPLATE_SOURCE));
    const params: Params = {};
    for (const name of PARAM_NAMES) if (name in values && typeof values[name] === typeof types[name]) params[name] = values[name] as number | boolean;
    const base = snapDesign ?? this.host.design();
    const d = this.host.normalize(paramsToDesign(params, base));
    this.doc = { source: text, fileName, savedSource: text };
    this.snapJson = "";
    // Until the new script builds, the last solid stays up, marked stale.
    this.built = this.cache.get(text) ?? this.built;
    this.touch();
    this.host.replaceDesign(d);
    const kind = isGenerated(text) ? "generated from the WaveOpt template" : "custom CAD (edited builder)";
    this.host.toast(`Opened ${fileName}: ${kind}${snapDesign ? "" : " · no WaveOpt snapshot, unmapped fields kept from the current design"}`, 6000);
  }

  downloadScript() {
    if (!this.doc) return;
    download(this.doc.source, this.doc.fileName, "text/javascript");
    this.doc.savedSource = this.doc.source;
    this.paint();
  }

  recover() {
    const raw = localStorage.getItem(RECOVER_KEY);
    if (!raw) return;
    try {
      const r = JSON.parse(raw);
      localStorage.removeItem(RECOVER_KEY);
      void this.openSource(r.source, r.fileName);
    } catch {
      localStorage.removeItem(RECOVER_KEY);
    }
  }

  /** STL of the modelled solid, for the current revision only. */
  downloadStl() {
    const b = this.current();
    if (!b) return this.host.toast("The CAD solid is out of date: wait for the build of this revision.", 5000);
    download(b.stl, this.doc!.fileName.replace(/\.m?js$/, "") + ".stl", "model/stl");
  }

  /** STEP of the current revision, built on demand. */
  async downloadStep() {
    const doc = this.doc;
    if (!doc) return;
    let b = this.current();
    if (!b?.step) {
      const rev = this.rev;
      this.host.toast("Building STEP…", 0, "busy");
      const res = await requestBuild({ ...this.request(), step: true, revision: rev });
      if (rev !== this.rev || doc !== this.doc) return this.host.toast("The design changed while the STEP was building: download it again.", 6000);
      if (!res.ok || !res.step_b64) return this.host.toast(`STEP build failed: ${res.error?.message ?? "no STEP in the response"}`, 0, "error");
      b = this.accept(res, doc.source);
    }
    if (b?.step) {
      download(b.step, doc.fileName.replace(/\.m?js$/, "") + ".step", "model/step");
      this.host.toast(`STEP downloaded (${(b.step.byteLength / 1024).toFixed(0)} KB, revision ${b.revision})`);
    }
  }

  // ------------------------------------------------------------------ builds

  private current(): Built | null {
    return this.built && this.doc && this.built.source === this.doc.source ? this.built : null;
  }

  /** Local studio: the exact script. Hosted: the template id plus the script's literals. */
  private request(): { source?: string; template?: string; params?: Params } {
    const doc = this.doc!;
    if (this.host.available().custom) return { source: doc.source };
    const lits = paramValues(readParams(doc.source));
    const params: Params = {};
    for (const [k, v] of Object.entries(lits)) if (typeof v === "number" || typeof v === "boolean") params[k] = v;
    return { template: TEMPLATE_ID, params };
  }

  private schedule(ms: number) {
    clearTimeout(this.timer);
    this.scheduledRev = this.rev;
    this.debouncing = ms > 0;
    this.timer = window.setTimeout(() => {
      this.debouncing = false;
      void this.kick();
    }, ms);
  }

  private async kick() {
    const doc = this.doc;
    if (!doc || !this.host.isCadView() || this.gaps.length) return this.paint();
    if (this.building) {
      this.again = true;
      return;
    }
    const cached = this.cache.get(doc.source);
    if (cached) {
      this.built = cached;
      this.error = null;
      return this.paint(true);
    }
    const cap = this.host.available();
    if (!cap.ok) return this.paint();
    if (!cap.custom && !isGenerated(doc.source)) {
      this.error = { kind: "hosted", message: "This is an edited (custom) CAD script. The hosted studio only builds WaveOpt's own template, so it can't build edited scripts. Download the script and build it with the local studio (scripts/studio.sh) or the gooey-3d CLI." };
      return this.paint();
    }
    let req;
    try {
      req = this.request();
    } catch (e) {
      if (!(e instanceof SourceError)) throw e;
      this.error = { kind: "syntax", ...e.detail };
      return this.paint();
    }
    const rev = this.rev;
    const source = doc.source;
    this.building = true;
    this.paint();
    let res: BuildResponse;
    try {
      res = await requestBuild({ ...req, step: false, revision: rev });
    } finally {
      this.building = false;
    }
    if (res.ok) {
      const b = this.accept(res, source);
      if (rev === this.rev && b) this.built = b;
    }
    if (rev === this.rev) {
      // The newest revision: show it (a failure keeps the last solid, marked stale).
      this.error = res.ok ? null : (res.error ?? { kind: "worker", message: "build failed" });
      this.paint(res.ok);
    }
    if (this.again || rev !== this.rev) {
      this.again = false;
      this.schedule(this.host.isDragging() ? DRAG_DEBOUNCE_MS : 0);
    }
  }

  /** Cache a successful build for its exact source. */
  private accept(res: BuildResponse, source: string): Built | null {
    try {
      const stl = base64Bytes(res.stl_b64!);
      const prev = this.cache.get(source);
      const b: Built = {
        source,
        revision: res.revision ?? 0,
        mesh: decodeStl(stl, (res.report?.faces as any[]) ?? []),
        stl,
        step: res.step_b64 ? base64Bytes(res.step_b64) : (prev?.step ?? null),
        report: res.report ?? {},
        seconds: res.seconds ?? 0,
        engine: res.engine ?? versions(res.report) ?? res.pinned_engine ?? "unknown engine",
        adapter: res.adapter ?? "?",
      };
      this.cache.delete(source);
      this.cache.set(source, b);
      while (this.cache.size > CACHE) this.cache.delete(this.cache.keys().next().value!);
      if (this.built?.source === source) this.built = b;
      return b;
    } catch (e: any) {
      this.error = { kind: "mesh", message: `could not read the CAD mesh: ${e?.message ?? e}` };
      return null;
    }
  }

  // ------------------------------------------------------------------ view

  /** Draw the CAD view (main.ts calls this from render() in CAD mode). */
  render() {
    this.designChanged(!this.host.isDragging());
    this.paint(true);
  }

  private paint(show = false) {
    const inView = this.host.isCadView();
    this.panel.hidden = !inView;
    const custom = this.custom;
    this.banner.hidden = inView || !custom;
    this.banner.textContent = "Custom CAD script attached: this view, analyses, STL kits and links use the mapped WaveOpt parameters, not the script's extra features";
    if (!inView) return;
    if (show) {
      const v = this.host.viewer();
      if (this.built) v.showCad(this.built.mesh);
      else v.clear();
    }
    this.panel.replaceChildren(...this.panelContents());
  }

  private panelContents(): Node[] {
    const out: Node[] = [];
    const el = (tag: string, cls: string, text = "") => Object.assign(document.createElement(tag), { className: cls, textContent: text });
    const btn = (label: string, title: string, fn: () => void, disabled = false) => {
      const b = Object.assign(document.createElement("button"), { textContent: label, title, disabled });
      b.addEventListener("click", fn);
      return b;
    };
    const cap = this.host.available();
    const head = el("div", "cad-head");
    head.append(el("b", "", "CAD"), el("span", "cad-exp", "experimental · Replicad / OpenCascade"));
    out.push(head);
    if (!cap.ok) {
      out.push(el("div", "cad-status err", `CAD builds are unavailable: ${cap.note}`));
    }
    const doc = this.doc;
    const cur = this.current();
    if (this.gaps.length) {
      const box = el("div", "cad-status warn", doc ? "This design uses features the CAD part does not model yet; the solid shown is from the last supported revision (stale):" : "This design uses features the CAD part does not model yet:");
      const ul = document.createElement("ul");
      for (const g of this.gaps) ul.append(el("li", "", `${g.field}: ${g.reason}`));
      box.append(ul);
      out.push(box);
    }
    if (doc) {
      const prov = el("div", `cad-prov ${this.custom ? "custom" : ""}`);
      prov.textContent = this.custom
        ? `Custom CAD · ${doc.fileName} · the builder differs from template ${TEMPLATE_ID} v${TEMPLATE_VERSION}. Simulate, checks, STL kits, Save and Copy link use the mapped WaveOpt parameters only.`
        : `Generated · ${TEMPLATE_ID} v${TEMPLATE_VERSION} · ${doc.fileName}`;
      out.push(prov);
      const status = el("div", "cad-status");
      if (this.building) {
        status.classList.add("busy");
        status.textContent = `Building revision ${this.rev}…${this.built ? " (showing the last solid)" : ""}`;
      } else if (this.error) {
        status.classList.add("err");
        const where = this.error.line ? ` (line ${this.error.line}${this.error.column ? `:${this.error.column}` : ""})` : "";
        status.textContent = `${this.error.kind} error${where}: ${this.error.message}${this.built ? " · showing the last good solid (stale)" : ""}`;
      } else if (cur) {
        const r = cur.report;
        const size = (r.size_mm as number[] | undefined)?.map((x) => x.toFixed(1)).join(" × ");
        status.classList.add("ok");
        status.textContent = `Revision ${cur.revision} · ${size} mm · ${r.brep_faces ?? "?"} faces · ${r.pieces} piece${r.pieces === 1 ? "" : "s"}, genus ${r.genus} · ${cur.mesh.triangles.toLocaleString()} tris · ${cur.seconds.toFixed(2)} s (${cur.adapter}) · ${cur.engine}`;
      } else if (this.built) {
        status.classList.add("warn");
        status.textContent = "Showing an older revision (stale) · waiting to build";
      } else if (!this.gaps.length) status.textContent = "Waiting to build…";
      out.push(status);
      // Values set by expressions in the script: WaveOpt's controls don't change them.
      try {
        const sc = readParams(doc.source).sourceControlled.filter((n) => PARAM_NAMES.includes(n));
        if (sc.length) out.push(el("div", "cad-note", `Source-controlled (computed in the script, not changed by WaveOpt's controls): ${sc.map((n) => `${n} → ${pathsOf(n).join(", ")}`).join("; ")}`));
      } catch {
        /* syntax error shown above */
      }
    }
    const row = el("div", "cad-actions");
    row.append(
      btn("Open script…", "Open a CAD part script (.js) downloaded from WaveOpt, possibly edited in Gooey Studio or a text editor", () => this.pickFile()),
      btn("Download script", "Download this exact part script with the WaveOpt design embedded; it builds with gooey-3d and opens in Gooey Studio", () => this.downloadScript(), !doc),
      btn("STEP", "Download the STEP of this revision (built on demand)", () => void this.downloadStep(), !doc || !cap.ok || this.gaps.length > 0 || !!this.error),
      btn("STL", "Download the STL of the modelled solid (this revision)", () => this.downloadStl(), !cur),
    );
    if (this.custom) row.append(btn("Return to parametric", "Drop the custom script (it is set aside) and generate the part from the WaveOpt design again", () => this.returnToParametric()));
    if (localStorage.getItem(RECOVER_KEY)) row.append(btn("Recover", "Reopen the edited CAD script that was set aside when the design was replaced", () => this.recover()));
    out.push(row);
    return out;
  }
}

function versions(report: Record<string, any> | undefined): string | null {
  const v = report?.versions;
  if (!v) return null;
  if (typeof v === "string") return v;
  return Object.entries(v)
    .map(([k, x]) => `${k} ${x}`)
    .join(", ");
}
