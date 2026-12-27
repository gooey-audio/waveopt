// The Sim mesh view's "BEM setup" rows, from the real horn-wasm payload.

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import initGeom, { bem_mesh, bem_problem, presets_json } from "../src/pkg/horn_wasm";
import { Solver } from "./bem_solver";
import { ARC_DISTANCE_M, bemProblem } from "../src/bem/pipeline";
import { bemSetup, driverSettings, type BemMeshInfo } from "../src/bem/setup";
import { fmtDist, setUnits } from "../src/units";

await initGeom({ module_or_path: readFileSync(new URL("../src/pkg/horn_wasm_bg.wasm", import.meta.url)) });
const presets: any[] = JSON.parse(presets_json());
setUnits("mm");

function setupFor(design: any, tier: string) {
  const m = bem_mesh(JSON.stringify(design), tier, 1);
  const info: BemMeshInfo = JSON.parse(m.info);
  m.free();
  const secs = bemSetup(design, info, tier);
  const rows = Object.fromEntries(secs.flatMap((s) => s.rows.map(([k, v]) => [k, v])));
  return { info, secs, rows };
}

describe("bemSetup", () => {
  it("describes a baffle mount with the box and the arcs", () => {
    const d = structuredClone(presets[0]);
    d.mount.mode = "baffle";
    const { info, rows } = setupFor(d, "quick");
    expect(info.depth).toBe(d.depth);
    expect(rows["Baffle"]).toBe(`${d.mount.baffle_width} × ${d.mount.baffle_height} mm`);
    expect(rows["Distance"]).toBe(fmtDist(ARC_DISTANCE_M));
    expect(rows["Distance"]).toBe("2.00 m");
    expect(rows["Horizontal arc"]).toContain("XZ plane");
    expect(rows["Points"]).toBe("146 (73 per arc)");
    expect(rows["Triangles"]).toContain(info.summary.triangles.toLocaleString());
  });

  it("reads the dome base and drive settings from the selected model and solver", () => {
    const d = presets.find(p => p.print.driver.kind === "dome_tweeter");
    const { info } = setupFor(d, "quick");
    const driver = Object.fromEntries(driverSettings(d, info));
    expect(driver.Source).toBe("Recessed dome");
    expect(driver.Diameter).toBe(`${d.print.tweeter.dome_diameter.toFixed(1)} mm`);
    expect(driver["Normal velocity"]).toBe("1 m/s");
  });

  it("drops the baffle rows when free and follows the tier", () => {
    const d = structuredClone(presets[0]);
    d.mount.mode = "free";
    const quick = setupFor(d, "quick");
    const full = setupFor(d, "full");
    expect(quick.rows["Mounting"]).toBe("Part alone (free)");
    expect(quick.rows["Baffle"]).toBeUndefined();
    expect(full.info.summary.triangles).toBeGreaterThan(quick.info.summary.triangles);
    expect(full.rows["Frequencies"]).toContain("32 log-spaced");
  });

  it("solves a free part with no flange (once \"triangle N is degenerate\")", () => {
    const d = structuredClone(presets.find((p) => p.name.startsWith("Round deep")));
    d.mount.mode = "free";
    d.faceplate.margin = 0;
    d.faceplate.hole_count = 0;
    for (const tier of ["quick", "full"]) {
      const bem = JSON.parse(bem_problem(JSON.stringify(d), tier, 1));
      const solver = new Solver(bemProblem(bem, 5));
      expect(solver.unknowns).toBe(bem.mesh.triangles.length);
      solver.free();
    }
  });
});
