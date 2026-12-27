// Run against Vite: node tests/organic_smoke.mjs [http://127.0.0.1:5173/studio] [--simulate]
// API discovery is stubbed; geometry, controls and saved links use real WASM/UI.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

const out = "../.context/organic";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1560, height: 1050 } });
  // The checks below type and read metric values; the studio defaults to inches.
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  await page.route("**/api/**", route => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify(route.request().url().endsWith("/health") ? { ok: true, hosted: true, features: [] } : []),
  }));
  await page.goto(process.argv.find(a => a.startsWith("http")) ?? "http://127.0.0.1:5173/studio");
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"));
  const organic = page.locator("details.group").filter({ has: page.locator("summary", { hasText: "Organic flow" }) });
  const row = label => organic.locator(".param").filter({ has: page.locator("label", { hasText: new RegExp(`^${label}$`) }) });
  const capture = async name => {
    await page.waitForTimeout(300);
    await page.evaluate(() => {
      const v = window.__studio.viewer;
      v.resetFrame();
      v.refresh();
      v.camera.position.copy(v.controls.target).add({ x: 65, y: 45, z: 420 });
      v.controls.update();
      v.refresh();
      document.querySelectorAll("details.group").forEach(el => { el.open = el.querySelector("summary").textContent.includes("Organic flow"); });
      document.querySelector("#designer").scrollTop = 0;
    });
    await page.waitForTimeout(400);
    assert.equal(await page.locator("#view-error").isVisible(), false);
    await page.screenshot({ path: `${out}/${name}.png` });
  };
  await page.selectOption("#preset", { label: "Round OS" });
  await capture("baseline");
  assert.equal(await row("Flow amount").isVisible(), false);
  for (const [name, label, symmetry] of [
    ["petal", "Petal · botanical swell", "xy"],
    ["current", "Current · mirrored flow", "xy"],
    ["shell", "Shell · spiral growth", "off"],
  ]) {
    await page.selectOption("#preset", { label });
    await capture(name);
    const report = await page.evaluate(async () => {
      const wasm = await import("/src/pkg/horn_wasm.js");
      await wasm.default();
      const d = JSON.stringify(window.__studio.design);
      const bem = JSON.parse(wasm.bem_problem(d, "quick", 1));
      const normalized = JSON.parse(wasm.normalize_json(d));
      return { symmetry: bem.mesh.symmetry, finite: bem.mesh.vertices.flat().every(Number.isFinite), organic: normalized.organic, original: window.__studio.design.organic };
    });
    assert.equal(report.symmetry, symmetry);
    assert.equal(report.finite, true);
    assert.deepEqual(report.organic, report.original);
    await page.click('#workspace [data-workspace="analysis"]');
    await page.waitForTimeout(300);
    assert.equal(await page.locator("#view-error").isVisible(), false);
    await page.click('#workspace [data-workspace="design"]');
  }
  await row("Flow symmetry").locator("select").selectOption("mirrored");
  await row("Flow curve").locator("select").selectOption("return");
  await row("Flow amount").locator('input[type="range"]').evaluate(el => {
    el.value = "-0.75";
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await row("Petal depth").locator('input[type="number"]').fill("4");
  await row("Petal depth").locator('input[type="number"]').dispatchEvent("change");
  assert.equal(await row("Petal count").isVisible(), true);
  await row("Petal count").locator("select").selectOption("8");
  const edited = await page.evaluate(() => window.__studio.design.organic);
  assert.equal(edited.flow, -0.75);
  assert.equal(edited.petal_count, 8);
  assert.equal(edited.symmetry, "mirrored");
  // Reload the real design URL written by commit(), proving persistence.
  await page.waitForFunction(() => {
    const encoded = location.hash.slice(3);
    return encoded && JSON.parse(decodeURIComponent(escape(atob(encoded)))).organic.petal_count === 8;
  });
  await page.reload();
  await page.waitForFunction(() => window.__studio);
  assert.deepEqual(await page.evaluate(() => window.__studio.design.organic), edited);
  await row("Enable shaping").locator("input").uncheck();
  assert.equal(await row("Flow amount").isVisible(), false);
  await row("Enable shaping").locator("input").check();
  assert.equal(await row("Flow amount").isVisible(), true);
  if (process.argv.includes("--simulate")) {
    await page.selectOption("#preset", { label: "Current · mirrored flow" });
    await page.click('#workspace [data-workspace="analysis"]');
    await page.click(".card .run-row button.primary");
    await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 120000 });
    console.log("Current Quick BEM completed; score:", await page.locator(".score .hero").textContent());
  }
  assert.deepEqual(errors, []);
  console.log("Organic UI: 3 presets, BEM meshes, edits, visibility, and URL round-trip passed.");
} finally {
  await browser.close();
}
