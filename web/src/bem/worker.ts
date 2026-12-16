// One horn-bem solver per worker (wasm is single-threaded): build the
// prepared problem once per job, then solve the frequencies the pool hands out.

import init, { Solver } from "@gooey-audio/boundary-element-solver-web";
import wasmUrl from "@gooey-audio/boundary-element-solver-web/boundary_element_solver_bg.wasm?url";

type In = { type: "prepare"; job: number; problem: string } | { type: "solve"; job: number; freq: number };

let ready: Promise<unknown> | null = null;
let solver: { job: number; s: Solver } | null = null;

self.onmessage = async (ev: MessageEvent<In>) => {
  const m = ev.data;
  try {
    ready ??= init({ module_or_path: wasmUrl });
    await ready;
    if (m.type === "prepare") {
      solver?.s.free();
      solver = null;
      solver = { job: m.job, s: new Solver(m.problem) };
      postMessage({ type: "prepared", job: m.job, unknowns: solver.s.unknowns });
    } else {
      if (!solver || solver.job !== m.job) throw new Error("solver not prepared for this job");
      postMessage({ type: "result", job: m.job, freq: m.freq, json: solver.s.solve(m.freq) });
    }
  } catch (e: any) {
    postMessage({ type: "error", job: m.job, message: String(e?.message ?? e) });
  }
};
