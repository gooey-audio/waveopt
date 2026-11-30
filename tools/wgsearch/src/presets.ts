// Built-in waveguide presets, from `horn-cli wg presets`.

import { ensureHornCli } from "./source.ts";
import type { Design } from "./types.ts";

let cache: Design[] | undefined;

export function presets(): Design[] {
  if (!cache) {
    const p = Bun.spawnSync([ensureHornCli(), "wg", "presets"], { stdout: "pipe", stderr: "pipe" });
    if (p.exitCode !== 0) throw new Error(p.stderr.toString());
    cache = JSON.parse(p.stdout.toString()) as Design[];
  }
  return structuredClone(cache);
}

export function preset(name: string): Design {
  const d = presets().find((p) => p.name === name);
  if (!d) throw new Error(`unknown preset ${name}`);
  return d;
}
