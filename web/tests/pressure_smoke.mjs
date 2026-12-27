// Start the studio with npm run dev, then run node tests/pressure_smoke.mjs [url].
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { mkdirSync } from "node:fs";

mkdirSync("../.context", { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  await page.route("**/api/health", r => r.fulfill({ json: { ok: true, hosted: true, features: [] } }));
  await page.goto(process.argv[2] ?? "http://127.0.0.1:5173/");
  await page.waitForFunction(() => window.__studio);
  const toggle = page.locator("#pressure-toggle");
  const frequency = page.locator("#pressure-frequency");
  const azimuth = page.locator("#pressure-azimuth");
  const elevation = page.locator("#pressure-elevation");
  const view = page.locator(".viewport-wrap");
  const shot = async (name) => {
    await page.waitForTimeout(200);
    await view.screenshot({ path: `../.context/pressure-${name}.png` });
  };
  const camera = () => page.evaluate(() => window.__studio.viewer.camera.position.toArray());
  const checkMic = async (plane, deg) => {
    const { distance, point, spl, db } = await page.evaluate(({ plane, deg }) => {
      const { viewer, results, design } = window.__studio;
      const plot = viewer.pressure;
      const p = plot.mic.children[0].getWorldPosition(plot.position.clone());
      p.z -= design.depth;
      const rows = [...results.run.rows].sort((a, b) => a.freq - b.freq);
      const row = rows[+document.querySelector("#pressure-frequency").value]["spl_" + plane];
      const level = row[results.run.angles.indexOf(deg)];
      return { distance: p.length(), point: p.toArray(), spl: level, db: level - row[results.run.angles.indexOf(0)] };
    }, { plane, deg });
    assert.ok(Math.abs(distance - 2000) < 1e-6);
    const radians = deg * Math.PI / 180;
    assert.ok(Math.abs(point[plane === "h" ? 0 : 1] - 2000 * Math.sin(radians)) < 1e-6);
    assert.ok(Math.abs(point[2] - 2000 * Math.cos(radians)) < 1e-6);
    assert.equal(await page.textContent("#pressure-spl"), `${spl.toFixed(1)} dB SPL`);
    assert.equal(await page.textContent("#pressure-relative"), `${db > 0 ? "+" : ""}${db.toFixed(1).replace("-", "−")} dB vs 0°`);
  };
  assert.equal(await toggle.isVisible(), false);
  await page.selectOption("#preset", { label: "Biradial · box" });
  await page.click('#workspace [data-workspace="analysis"]');
  const simulate = page.getByRole("button", { name: "Simulate", exact: true });
  await simulate.click();
  await toggle.waitFor({ timeout: 120000 });
  const original = await camera();
  await page.getByRole("button", { name: "Show 3D pressure" }).click();
  await shot("balloon");
  const shape = await page.evaluate(() => {
    const { pressure, renderer } = window.__studio.viewer;
    const geo = pressure.surface;
    geo.computeBoundingBox();
    return { count: geo.getAttribute("position").count, size: geo.boundingBox.getSize(pressure.position.clone()).toArray(),
      dpr: renderer.getPixelRatio() };
  });
  assert.ok(shape.count > 30000 && shape.size.every(n => n > .1), "high resolution non-planar mesh");
  assert.equal(shape.dpr, 2);
  assert.equal(await frequency.getAttribute("max"), "15");
  await checkMic("h", 30);
  await frequency.press("End");
  await azimuth.press("ArrowRight");
  await checkMic("h", 35);
  await shot("high");
  await azimuth.fill("0");
  await elevation.fill("35");
  await checkMic("v", 35);
  await azimuth.fill("40");
  assert.match(await page.textContent("#pressure-relative"), /^≈/);
  assert.match(await page.textContent("#pressure-spl"), /^≈/);
  const mic = await page.evaluate(() => {
    const { viewer, design } = window.__studio;
    const p = viewer.pressure.mic.children[0].getWorldPosition(viewer.pressure.position.clone());
    p.z -= design.depth;
    return p.toArray();
  });
  assert.ok(mic.every(n => n > 0) && Math.abs(Math.hypot(...mic) - 2000) < 1e-6);
  await page.click('[data-units="mm"]');
  assert.equal(await page.textContent("#pressure-distance"), "Mic at 2.00 m");
  await page.click("#expand-view");
  await shot("expanded");
  const rect = await page.locator("#viewport canvas").boundingBox();
  const x = rect.x + rect.width / 2, y = rect.y + rect.height / 2;
  const initial = await camera();
  await page.mouse.click(x, y + 80);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 100, y - 60, { steps: 5 });
  await page.mouse.up();
  await shot("rotated");
  assert.notDeepEqual(await camera(), initial);
  assert.equal(await azimuth.inputValue(), "40");
  assert.equal(await elevation.inputValue(), "35");
  await page.click("#pressure-reset");
  await checkMic("h", 0);
  await elevation.fill("-90");
  await checkMic("v", -90);
  await page.keyboard.press("Escape");
  await toggle.click();
  assert.equal(await page.locator(".pressure-tick").count(), 0);
  assert.equal(await page.evaluate(() => window.__studio.viewer.renderer.getPixelRatio()), 1);
  (await camera()).forEach((n, i) => assert.ok(Math.abs(n - original[i]) < 1e-6));
  await page.setViewportSize({ width: 1100, height: 720 });
  await page.check("#mics");
  await toggle.click();
  await shot("narrow");
  await checkMic("v", -90);
  assert.equal(await page.isVisible("#bem-setup"), true);
  await toggle.click();
  assert.equal(await page.isVisible("#bem-setup"), true);
  assert.equal(await page.isChecked("#mics"), true);
  await toggle.click();
  await page.click('#workspace [data-workspace="design"]');
  await page.selectOption("#preset", { label: "Six-petal flower" });
  await page.click('#workspace [data-workspace="analysis"]');
  await toggle.waitFor({ state: "hidden" });
  assert.equal(await page.isVisible("#pressure-controls"), false);
  assert.equal(await page.isDisabled(".pressure-shortcut"), true);
  assert.match(await page.innerText(".run-label.stale"), /Biradial/);
  await page.click("#undo");
  await toggle.waitFor();
  assert.equal(await page.locator(".run-label.stale").count(), 0);
  await page.getByLabel("Polar origin").selectOption("throat");
  await page.waitForFunction(() => window.__studio.viewer.bemScene.depth === 0);
  assert.match(await page.textContent("#bem-setup-body"), /Throat-plane centre/);
  assert.equal(await page.isVisible(".run-label.stale"), true);
  await page.getByLabel("Polar origin").selectOption("mouth");
  await page.waitForFunction(() => window.__studio.viewer.bemScene.depth === window.__studio.design.depth);
  assert.equal(await page.locator(".run-label.stale").count(), 0);
  await page.selectOption("#wave-run select:first-of-type", "full");
  await page.waitForFunction(() => document.querySelector("#mesh-info").textContent.includes("full BEM"));
  assert.equal(await page.isVisible(".run-label.stale"), true);
  await page.selectOption("#wave-run select:first-of-type", "quick");
  await simulate.click();
  await toggle.waitFor();
  assert.match(await page.locator("#wave-run .card").first().innerText(), /Done \(cached\)/);
  assert.deepEqual(errors, []);
  console.log("Pressure overlay passed for a Quick sweep and cached replay.");
} finally {
  await browser.close();
}
