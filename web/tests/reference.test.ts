import { afterEach, expect, it, vi } from "vitest";
import { forgetReference, referenceBody } from "../src/bem/reference";
import { bemSetup, driverSettings, type BemMeshInfo } from "../src/bem/setup";
import { setUnits } from "../src/units";

const id = "import-test";
const info: BemMeshInfo = {
  depth: 92, throat_radius: 12.7,
  sizing: { uniform_edge: 6, far_edge: 20 },
  summary: {
    triangles: 320, vertices: 170, source_triangles: 10, symmetry: "x", mount: "baffle",
    max_edge_mm_by_tag: { 1: 6, 2: 4, 3: 20 },
  },
};

afterEach(() => {
  forgetReference(id);
  vi.unstubAllGlobals();
});

it("describes the fixed body's own mounting, source and sizing", () => {
  setUnits("mm");
  const sections = bemSetup({ reference: id, name: "My STL" }, info, "full");
  const rows = Object.fromEntries(sections.flatMap(s => s.rows));
  expect(rows.Body).toBe("My STL");
  expect(rows.Mounting).toBe("In a box baffle");
  expect(rows.Symmetry).toContain("Half model");
  expect(rows["Target edge"]).toContain("20.0 mm");
  const driver = Object.fromEntries(driverSettings({}, info));
  expect(driver.Diameter).toBe("25.4 mm");
  expect(driver["Normal velocity"]).toBe("1 m/s");
  expect(driver["Driven surface"]).toContain("Tag 2");
  expect(driver.Phase).toContain("0°");
  expect(rows.Tier).toContain("Full");
  expect(JSON.stringify(sections)).not.toMatch(/NaN|undefined/);
});

it("shares preparation between preview and solver by tier and retries after failure", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ detail: "unavailable" }, { status: 503 }))
    .mockImplementation(async () => Response.json(info));
  vi.stubGlobal("fetch", fetch);
  await expect(referenceBody(id, "quick")).rejects.toThrow("unavailable");
  const preview = referenceBody(id, "quick");
  expect(referenceBody(id, "quick")).toBe(preview);
  await preview;
  await referenceBody(id, "full");
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({ design: { reference: id }, tier: "full" });
  forgetReference(id);
  expect(referenceBody(id, "quick")).not.toBe(preview);
});
