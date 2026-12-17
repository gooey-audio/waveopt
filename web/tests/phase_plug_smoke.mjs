// Run against Vite: node tests/phase_plug_smoke.mjs [http://127.0.0.1:5173/studio]
// API discovery is stubbed; geometry, controls and saved links use real WASM/UI.
// Screenshots go to ../.context/phase-plug.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

const out = "../.context/phase-plug";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1560, height: 1050 } });
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  await page.route("**/api/**", route => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify(route.request().url().endsWith("/health") ? { ok: true, hosted: true, features: [] } : []),
  }));
  await page.goto(process.argv.find(a => a.startsWith("http")) ?? "http://127.0.0.1:5173/studio");
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"));
  const group = page.locator("details.group").filter({ has: page.locator("summary", { hasText: "Phase plug" }) });
  const row = label => group.locator(".param").filter({ has: page.locator("label", { hasText: new RegExp(`^${label}( ?(mm|in))?$`) }) });
  const capture = async name => {
    await page.waitForTimeout(300);
    await page.evaluate(() => {
      const v = window.__studio.viewer;
      v.resetFrame();
      v.refresh();
      // Look into the throat from slightly off axis.
      v.camera.position.copy(v.controls.target).add({ x: 70, y: 60, z: 260 });
      v.controls.update();
      v.refresh();
      document.querySelectorAll("details.group").forEach(el => { el.open = el.querySelector("summary").textContent.includes("Phase plug"); });
      document.querySelector("#params").scrollTop = 0;
    });
    await page.waitForTimeout(400);
    assert.equal(await page.locator("#view-error").isVisible(), false);
    await page.screenshot({ path: `${out}/${name}.png` });
  };
  const plugTriangles = () => page.evaluate(async () => {
    const wasm = await import("/src/pkg/horn_wasm.js");
    await wasm.default();
    const d = JSON.stringify(window.__studio.design);
    const info = JSON.parse(wasm.print_mesh(d, 2).info);
    const bem = JSON.parse(wasm.bem_problem(d, "quick", 1));
    return { plug: info.plug?.triangles.length ?? 0, sourceArea: bem.source_area, sourceRadius: bem.source_radius };
  });

  // Off by default: no plug fields, no plug in the JSON or the mesh.
  await page.selectOption("#preset", { label: "Round OS" });
  assert.equal(await row("Diameter").isVisible(), false);
  assert.equal(await page.evaluate(() => "phase_plug" in window.__studio.design), false);
  assert.equal((await plugTriangles()).plug, 0);

  // Switching it on fills in the defaults and adds the plug.
  await group.evaluate(el => { el.open = true; });
  await row("Phase plug").locator("input").check();
  assert.equal(await row("Diameter").isVisible(), true);
  const plug = await page.evaluate(() => window.__studio.design.phase_plug);
  assert.deepEqual(plug, { enabled: true, diameter: 12, length: 20, nose_length: 6, nose: "round" });
  const on = await plugTriangles();
  assert.ok(on.plug > 0);
  assert.ok(Math.abs(on.sourceArea - Math.PI * (on.sourceRadius ** 2 - 36)) < 1e-6);
  // Length and diameter are editable and reach the BEM body (tag 32 is the plug).
  for (const [label, v] of [["Diameter", "10"], ["Length", "15"]]) {
    await row(label).locator('input[type="number"]').fill(v);
    await row(label).locator('input[type="number"]').dispatchEvent("change");
  }
  const edited = await page.evaluate(async () => {
    const wasm = await import("/src/pkg/horn_wasm.js");
    await wasm.default();
    const bem = JSON.parse(wasm.bem_problem(JSON.stringify(window.__studio.design), "quick", 1));
    const plugZ = bem.mesh.triangles.flatMap((t, i) => (bem.mesh.tags[i] === 32 ? t.map(j => bem.mesh.vertices[j][2]) : []));
    const plugR = bem.mesh.triangles.flatMap((t, i) => (bem.mesh.tags[i] === 32 ? t.map(j => Math.hypot(bem.mesh.vertices[j][0], bem.mesh.vertices[j][1])) : []));
    return { pp: window.__studio.design.phase_plug, n: bem.summary.triangles_by_tag["32"], tip: Math.max(...plugZ), r: Math.max(...plugR) };
  });
  assert.equal(edited.pp.diameter, 10);
  assert.equal(edited.pp.length, 15);
  assert.ok(edited.n > 0);
  assert.ok(Math.abs(edited.tip - 15) < 1e-9 && Math.abs(edited.r - 5) < 1e-9, JSON.stringify(edited));
  await row("Nose shape").locator("select").selectOption("ogive");
  await row("Nose length").locator('input[type="number"]').fill("20");
  await row("Nose length").locator('input[type="number"]').dispatchEvent("change");
  assert.equal(await page.evaluate(() => window.__studio.design.phase_plug.nose), "ogive");
  await capture("round-os-ogive");
  await page.click('#view-mode button[data-mode="bem"]');
  await capture("round-os-ogive-bem");
  await page.click('#view-mode button[data-mode="print"]');

  // The dome preset with its plug, in both views.
  await page.selectOption("#preset", { label: "Dome tweeter round 150 · phase plug" });
  await capture("dome-plug");
  await page.click('#view-mode button[data-mode="bem"]');
  await capture("dome-plug-bem");
  await page.click('#view-mode button[data-mode="print"]');

  // Too big a plug is an error, not a broken mesh.
  await row("Diameter").locator('input[type="number"]').fill("31");
  await row("Diameter").locator('input[type="number"]').dispatchEvent("change");
  await page.waitForTimeout(300);
  assert.match(await page.locator("#view-error").textContent(), /phase_plug\.diameter/);

  // Off again hides the fields.
  await row("Phase plug").locator("input").uncheck();
  assert.equal(await row("Diameter").isVisible(), false);
  assert.deepEqual(errors, []);
  console.log("Phase plug UI: defaults, edits, print and BEM views, limits and visibility passed.");
} finally {
  await browser.close();
}
