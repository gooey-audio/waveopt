// The cabinet vibration solver (horn-fem-wasm) in a dedicated worker: one
// run at a time, progress posted per frequency. Cancelling terminates the
// worker (a wasm call cannot be interrupted).

import init, { Fem } from "../pkg-fem/horn_fem_wasm";

let ready: Promise<unknown> | null = null;

self.onmessage = async (ev: MessageEvent<{ input: string }>) => {
  try {
    ready ??= init();
    await ready;
    postMessage({ type: "status", message: "Solving driver circuit…" });
    const fem = new Fem(ev.data.input);
    try {
      const stages: string[] = JSON.parse(fem.stages());
      const freqs = fem.frequencies();
      const t0 = performance.now();
      for (let s = 0; s < stages.length; s++) {
        postMessage({ type: "status", message: `Assembling ${stages[s]} panel modes (${fem.dofs()} DOF)…` });
        fem.modes(s);
        for (let i = 0; i < freqs.length; i++) {
          fem.solve(i + 1);
          postMessage({ type: "freq", stage: stages[s], done: i + 1, total: freqs.length, freq: freqs[i] });
        }
        fem.finish_stage();
      }
      postMessage({ type: "result", json: fem.finish(), solve_s: Math.round((performance.now() - t0) / 100) / 10 });
    } finally {
      fem.free();
    }
  } catch (e: any) {
    postMessage({ type: "error", message: String(e?.message ?? e) });
  }
};
