// Runs the steps of a mesh import in a worker. Each task gets its own, which
// also frees the memory of the solid modeller when it ends.

import type { Tasks } from "./tasks";

export function run<K extends keyof Tasks>(task: K, ...args: Parameters<Tasks[K]>): Promise<ReturnType<Tasks[K]>> {
  return new Promise((resolve, reject) => {
    const w = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
    const end = (f: () => void) => {
      w.terminate();
      f();
    };
    w.onmessage = (e) => end(() => (e.data.error === undefined ? resolve(e.data.result) : reject(new Error(e.data.error))));
    w.onerror = (e) => end(() => reject(new Error(e.message || "the mesh worker stopped (out of memory?)")));
    w.postMessage({ task, args });
  });
}
