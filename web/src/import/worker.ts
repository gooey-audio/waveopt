// One task of a mesh import, off the page's thread.
import wasmUrl from "manifold-3d/manifold.wasm?url";
import { loadSolids } from "./solid";
import { tasks } from "./tasks";

self.onmessage = async (e: MessageEvent<{ task: keyof typeof tasks; args: unknown[] }>) => {
  try {
    await loadSolids(wasmUrl);
    postMessage({ result: (tasks[e.data.task] as (...a: unknown[]) => unknown)(...e.data.args) });
  } catch (err: any) {
    postMessage({ error: String(err?.message ?? err) });
  }
};
