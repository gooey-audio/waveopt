// Cabinet vibration in the browser: horn-fem-wasm in a worker, emitting the
// same events as the studio server's vibration job (`status`, `freq`,
// `analysis`, `done` / `error` / `cancelled`) so the panel does not care
// where it ran.

import type { JobEvent } from "../api";
import { FEM_DOF_BUDGET, femDofs } from "./budget";

/** Finished runs by design: replayed instantly (the server caches on disk). */
const cache = new Map<string, any>();
const CACHE_MAX = 64;

let worker: Worker | null = null;

function spawn(): Worker {
  return new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
}

/** Run a vibration analysis; returns a stop function (emits `cancelled`). */
export function runLocalVibration(design: any, onEvent: (e: JobEvent) => void): () => void {
  let seq = 0;
  let finished = false;
  const emit = (type: string, payload: Record<string, unknown> = {}) => {
    if (!finished) onEvent({ ...payload, type, seq: seq++ } as JobEvent);
    if (["done", "error", "cancelled"].includes(type)) finished = true;
  };
  const key = JSON.stringify(design);
  const hit = cache.get(key);
  if (hit) {
    queueMicrotask(() => {
      emit("analysis", { analysis: hit, cached: true });
      emit("done");
    });
    return () => {};
  }
  const s = design.structure ?? {};
  if (s.radiation) {
    queueMicrotask(() => emit("error", { message: "wall-only SPL needs horn-bem on the local studio server; untick it to run in the browser" }));
    return () => {};
  }
  if (femDofs(s) > FEM_DOF_BUDGET) {
    queueMicrotask(() => emit("error", { message: `${femDofs(s)} structural DOF exceeds the browser budget of ${FEM_DOF_BUDGET}; use fewer elements per panel edge` }));
    return () => {};
  }
  // One run at a time: a new run replaces the previous worker.
  worker?.terminate();
  const w = (worker = spawn());
  const stop = (type: "cancelled" | "error", message?: string) => {
    w.terminate();
    if (worker === w) worker = null;
    emit(type, message ? { message } : {});
  };
  w.onerror = (e) => stop("error", e.message || "vibration worker crashed (out of memory?)");
  w.onmessage = (ev) => {
    const m = ev.data;
    if (m.type === "status") emit("status", { message: m.message });
    else if (m.type === "freq") emit("freq", m);
    else if (m.type === "error") stop("error", m.message);
    else if (m.type === "result") {
      const analysis = JSON.parse(m.json);
      if (cache.size >= CACHE_MAX) cache.delete(cache.keys().next().value!);
      cache.set(key, analysis);
      emit("analysis", { analysis, solve_s: m.solve_s });
      emit("done");
      w.terminate();
      if (worker === w) worker = null;
    }
  };
  emit("status", { stage: "queued", message: "Starting the in-browser structural solver…" });
  w.postMessage({ input: JSON.stringify(design) });
  return () => stop("cancelled");
}
