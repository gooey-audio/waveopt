// BEM verification of one fingering in the browser: solve the drive-patch
// impedance at a few frequencies around the lumped prediction and locate
// the Helmholtz resonance (zero of Im 1/Z) with horn-ocarina's fit.

import { solveFrequencies } from "../bem/pool";
import { ocarina_bem_problem, ocarina_fit_resonance } from "../pkg/horn_wasm.js";
import type { Design } from "../params";

export interface Verified {
  open: number[];
  hz: number;
  bracketed: boolean;
  unknowns: number;
  solves: number;
  seconds: number;
}

interface Sample {
  f: number;
  re: number;
  im: number;
}

export async function verifyFingering(
  d: Design,
  open: number[],
  guess: number,
  tier: "quick" | "full",
  signal: AbortSignal,
  progress: (msg: string) => void,
): Promise<Verified> {
  const t0 = performance.now();
  const payload = JSON.parse(ocarina_bem_problem(JSON.stringify(d), JSON.stringify(open), tier));
  const problem = JSON.stringify(payload.problem);
  const unknowns: number = payload.summary.triangles;
  const samples: Sample[] = [];
  const solve = async (freqs: number[]) => {
    progress(`${unknowns.toLocaleString()} elements · solving ${freqs.map((f) => f.toFixed(0)).join(", ")} Hz`);
    await solveFrequencies({
      problem,
      unknowns,
      freqs,
      signal,
      onResult: (json) => {
        const r = JSON.parse(json);
        const z = r.impedance_by_tag["2"];
        samples.push({ f: r.frequency_hz, re: z[0], im: z[1] });
      },
    });
  };
  const fit = () => JSON.parse(ocarina_fit_resonance(JSON.stringify(samples))) as { f0: number; bracketed: boolean; uncertainty: number } | null;
  await solve([0.85, 0.95, 1.05, 1.15].map((k) => k * guess));
  let r = fit();
  for (let i = 0; i < 3 && r && !r.bracketed; i++) {
    await solve([0.97 * r.f0, 1.03 * r.f0]);
    r = fit();
  }
  if (!r) throw new Error("no usable BEM samples");
  if (r.bracketed) {
    await solve([0.993 * r.f0, 1.007 * r.f0]);
    r = fit() ?? r;
  }
  return { open, hz: r.f0, bracketed: r.bracketed, unknowns, solves: samples.length, seconds: (performance.now() - t0) / 1000 };
}
