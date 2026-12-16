// Node has no browser asset loader. Initialize the same release as the worker
// directly from its installed bytes.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import init, { Solver } from "@gooey-audio/boundary-element-solver-web";

const require = createRequire(import.meta.url);
const wasm = require.resolve("@gooey-audio/boundary-element-solver-web/boundary_element_solver_bg.wasm");
await init({ module_or_path: readFileSync(wasm) });

export { Solver };
