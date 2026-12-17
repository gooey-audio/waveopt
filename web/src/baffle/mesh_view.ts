import type { Viewer } from "../viewer";
import init from "../pkg/horn_wasm";
import { COLORS, meshInput, type Setup } from "./model";
import { cabinetMesh } from "./solver";

/** Lazily create the Studio viewer, then redraw only when geometry changes.
 * A delayed Wasm or WebGL load must never replace a more recent layout. */
export class MeshView {
  private viewer?: Viewer;
  private key = "";
  private timer = 0;
  constructor(private host: HTMLElement, private message: HTMLElement, private caption: HTMLElement) {}

  reset() {
    this.viewer?.resetFrame();
    this.viewer?.refresh();
  }

  update(s: Setup, error: string | null) {
    const key = JSON.stringify([meshInput(s), error]);
    if (key === this.key) return;
    this.key = key;
    window.clearTimeout(this.timer);
    this.caption.textContent = "";
    this.message.textContent = error ? "Check the layout to preview the mesh." : "Preparing mesh…";
    if (error) return;
    const layout = structuredClone(s);
    this.timer = window.setTimeout(async () => {
      try {
        const [{ Viewer }] = await Promise.all([import("../viewer"), init()]);
        if (key !== this.key || !this.host.clientWidth) return;
        const mesh = cabinetMesh(layout);
        this.viewer ??= new Viewer(this.host);
        this.viewer.mode = "bem";
        this.viewer.show({
          positions: new Float32Array(mesh.vertices.flat()),
          indices: new Uint32Array(mesh.triangles.flat()),
          tags: new Uint8Array(mesh.tags),
          tagColors: Object.fromEntries(mesh.radiators.map((r, i) => [r.tag, parseInt(COLORS[i].slice(1), 16)])),
        });
        this.message.textContent = "";
        this.caption.textContent = mesh.triangles.length.toLocaleString() + " triangles";
      } catch (e) {
        this.message.textContent = String(e instanceof Error ? e.message : e);
      }
    }, 70);
  }

  hide() {
    this.key = "";
    window.clearTimeout(this.timer);
  }
}
