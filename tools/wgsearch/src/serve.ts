// Solve batches for a search written in another language: one JSON array of
// EvalRequest per stdin line, one JSON array of results (a record, or
// {"error"}) per stdout line, in the same order. The GPU sandboxes stay up
// between batches. Exits when stdin closes or the spend cap is passed; both
// close the sandboxes.
//   bun src/serve.ts [--cap 5] [--cache <dir>]
//
// After each batch stderr gets one line `[spend] {...}`: the sandbox-time cost of this process so far.

import { parseArgs } from "node:util";

import { Evaluator, isRecord } from "./evaluate.ts";
import { ModalGpuBackend } from "./modal-gpu.ts";
import { sourceInfo } from "./source.ts";
import type { EvalRequest } from "./types.ts";

const { values } = parseArgs({ options: { cap: { type: "string", default: process.env.WGS_MODAL_BUDGET_USD ?? "5" }, cache: { type: "string" } } });
const cap = Number(values.cap);
if (!(cap > 0)) throw new Error(`--cap must be positive dollars, not ${values.cap}`);

const gpu = await ModalGpuBackend.create({ source: sourceInfo() });
const ev = new Evaluator({ backend: gpu, cacheDir: values.cache });
let code = 0;
let closing: Promise<void> | undefined;
const close = () => (closing ??= ev.close());
const stop = (exit: number) => void close().finally(() => process.exit(exit));
process.on("SIGINT", () => stop(130));
process.on("SIGTERM", () => stop(130));
// The cap also holds within a batch: past it every sandbox is closed and the process ends.
const watch = setInterval(() => {
  if (closing || gpu.report().est_cost_usd <= cap) return;
  console.error(`[spend] cap of $${cap} passed, stopping: ${JSON.stringify(gpu.report())}`);
  stop(3);
}, 2000);

try {
  for await (const line of console) {
    if (!line.trim()) continue;
    const out = await ev.evaluate(JSON.parse(line) as EvalRequest[]);
    process.stdout.write(JSON.stringify(out.map((r) => (isRecord(r) ? r : { error: r.message }))) + "\n");
    console.error(`[spend] ${JSON.stringify(gpu.report())}`);
  }
} catch (e) {
  console.error(e);
  code = 1;
}
clearInterval(watch);
await close();
console.error(`[spend] final ${JSON.stringify(gpu.report())}`);
process.exit(code);
