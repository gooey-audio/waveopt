// Exercise shared model selection and display-only reflection with local API fixtures.
// CHROME=/path/to/chrome node tests/workspace_smoke.mjs [studio-url]
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright-core";
import init, { bem_problem } from "../src/pkg/horn_wasm.js";

await init({ module_or_path: readFileSync(new URL("../src/pkg/horn_wasm_bg.wasm", import.meta.url)) });
const { design } = JSON.parse(readFileSync(new URL("./fixtures/parity_quick.json", import.meta.url)));
const body = JSON.parse(bem_problem(JSON.stringify(design), "quick", 1));
const browser = await chromium.launch({
  executablePath: process.env.CHROME,
  args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1366, height: 820 } });
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  const routes = {
    health: { ok: true, features: ["imports", "designs"] },
    designs: [{ name: "Saved horn", design: { ...design, name: "Saved horn" } }],
    references: [{ available: true, imported: true, id: "import-test", name: "Fixture" }],
    "bem-mesh": body,
    "references/import-test/mesh": { positions: body.mesh.vertices.flat(), indices: body.mesh.triangles.flat(), tags: body.mesh.tags },
  };
  await page.route("**/api/**", r => r.fulfill({ json: routes[new URL(r.request().url()).pathname.slice(5)] ?? [] }));
  await page.goto(process.argv[2] ?? "http://127.0.0.1:5173/");
  await page.waitForFunction(() => window.__studio);
  const model = page.locator(".topbar #preset");
  const workspace = mode => page.click(`#workspace [data-workspace="${mode}"]`);
  const waitForBody = () => page.waitForFunction(() => document.querySelector("#mesh-info").textContent.includes("tris"));
  await waitForBody();
  await model.selectOption({ label: "Biradial · box" });
  await workspace("analysis");
  await page.waitForFunction(() => window.__studio.viewer.last.mirror === "xy");
  assert.match(await model.locator(":checked").innerText(), /Biradial/);
  assert.match(await page.innerText("#driver-settings"), /1 m\/s/);
  const before = await page.evaluate(() => window.__studio.design);
  assert.equal(await page.inputValue("#symmetry"), "xy");
  for (const [symmetry, count] of [["xy", 4], ["x", 2], ["off", 1]]) {
    await page.selectOption("#symmetry", symmetry);
    assert.equal(await page.evaluate(() => window.__studio.viewer.group.children.filter(m => m.isMesh && m.material.vertexColors).length), count);
    assert.deepEqual(await page.evaluate(() => window.__studio.design), before);
  }
  // An off-centre axis breaks Y symmetry. Only the X reflection is valid.
  await model.selectOption({ label: "Tritonia-like · tuned" });
  await page.click('[data-units="mm"]');
  const offset = page.locator("#scenario .param").filter({ hasText: "Axis above centre" }).locator('input[type="number"]');
  await offset.fill("10");
  await offset.press("Tab");
  await page.waitForFunction(() => window.__studio.viewer.last.mirror === "x");
  assert.equal(await page.inputValue("#symmetry"), "x");
  assert.equal(await page.locator('#symmetry option[value="xy"]').evaluate(option => option.disabled), true);
  await model.selectOption({ label: "Dome tweeter round 150" });
  await page.waitForFunction(() => document.querySelector("#driver-values").textContent.includes("Recessed dome"));
  await workspace("design");
  assert.equal(await page.inputValue("#design-name"), "Dome tweeter round 150");
  await model.selectOption("ref:import-test");
  await page.waitForFunction(() => document.querySelector("#mesh-info").textContent.includes("Original body"));
  assert.equal(await page.isVisible("#params"), false);
  assert.equal(await page.isVisible("#export"), false);
  await page.reload();
  await page.waitForFunction(() => window.__studio);
  assert.equal(await model.inputValue(), "ref:import-test");
  await workspace("analysis");
  await page.waitForFunction(() => document.querySelector("#bem-setup-body").textContent.includes("Fixture"));
  assert.equal(await model.inputValue(), "ref:import-test");
  await model.selectOption("");
  await page.waitForFunction(() => document.querySelector("#driver-values").textContent.includes("Recessed dome"));
  await model.selectOption("saved:Saved horn");
  await workspace("design");
  assert.equal(await page.inputValue("#design-name"), "Saved horn");
  await workspace("analysis");
  await page.click('#kind-mode [data-kind="enclosure"]');
  await page.waitForFunction(() => document.querySelector("#driver-values").textContent.includes("Total cone area"));
  assert.doesNotMatch(await page.innerText("#driver-settings"), /undefined|NaN/);
  assert.deepEqual(errors, []);
  console.log("Shared model, driver settings and mesh display passed.");
} finally {
  await browser.close();
}
