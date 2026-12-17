// Initialize the same locally built module as the worker from its bytes in Node.
import { readFileSync } from "node:fs";
import init, { Solver } from "../src/pkg-bem/boundary_element_solver";

const wasm = new URL("../src/pkg-bem/boundary_element_solver_bg.wasm", import.meta.url);
await init({ module_or_path: readFileSync(wasm) });

export { Solver };
