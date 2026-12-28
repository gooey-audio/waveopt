// Run against Vite: CHROME=<path> node tests/pinch_smoke.mjs [http://127.0.0.1:5173/studio] [out dir]
// Throat pinch in the design view: preset, controls, and the fold reaching the BEM mesh.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

const url = process.argv[2] ?? "http://127.0.0.1:5173/studio";
const out = process.argv[3] ?? "../.context/pinch";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  await page.route("**/api/**", route => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify(route.request().url().endsWith("/health") ? { ok: true, hosted: true, features: [] } : []),
  }));
  await page.goto(url);
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"));
  const group = page.locator("details.group").filter({ has: page.locator("summary", { hasText: "Throat pinch" }) });
  const row = label => group.locator(".param").filter({ has: page.locator("label", { hasText: new RegExp(`^${label}$`) }) });
  const bem = () => page.evaluate(async () => {
    const wasm = await import("/src/pkg/horn_wasm.js");
    await wasm.default();
    const p = JSON.parse(wasm.bem_problem(JSON.stringify(window.__studio.design), "quick", 1));
    return { symmetry: p.mesh.symmetry, vertices: JSON.stringify(p.mesh.vertices) };
  });
  const shot = async name => {
    await page.evaluate(() => {
      const v = window.__studio.viewer;
      v.resetFrame();
      v.camera.position.copy(v.controls.target).add({ x: 110, y: 90, z: 520 });
      v.controls.update();
      v.refresh();
      const el = [...document.querySelectorAll("details.group")].find(e => e.querySelector("summary").textContent.includes("Throat pinch"));
      el.open = true;
      el.scrollIntoView();
    });
    await page.waitForTimeout(500);
    await page.screenshot({ path: `${out}/${name}.png` });
  };

  await page.selectOption("#preset", { label: "Round OS" });
  await page.waitForTimeout(500);
  assert.equal(await row("Side folds").isVisible(), false);
  assert.equal(await page.evaluate(() => "pinch" in window.__studio.design && window.__studio.design.pinch.enabled), false);

  await page.selectOption("#preset", { label: "Folded star · pinched throat 90×90" });
  await page.waitForTimeout(800);
  await shot("preset");
  assert.equal(await row("Side folds").isVisible(), true);
  const folded = await bem();
  assert.equal(folded.symmetry, "xy");

  await row("Fold the throat").locator("input").first().setChecked(false, { force: true });
  await page.waitForTimeout(800);
  assert.equal(await row("Side folds").isVisible(), false);
  assert.notEqual((await bem()).vertices, folded.vertices);
  await shot("folds-off");
  assert.deepEqual(errors, []);
  console.log("pinch smoke ok");
} finally {
  await browser.close();
}
