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
  const angle = page.locator("#pressure-angle");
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
  const simulate = page.getByRole("button", { name: "Simulate", exact: true });
  await simulate.click();
  await toggle.waitFor({ timeout: 120000 });
  const original = await camera();
  await page.getByRole("button", { name: "Show 3D pressure" }).click();
  await shot("horizontal");
  assert.equal(await frequency.getAttribute("max"), "15");
  await checkMic("h", 30);
  await frequency.press("End");
  await angle.press("ArrowRight");
  await checkMic("h", 35);
  await shot("high");
  await page.locator("#pressure-planes button[value=v]").click();
  await checkMic("v", 35);
  await shot("vertical");
  await page.click('[data-units="mm"]');
  assert.equal(await page.textContent("#pressure-distance"), "Mic at 2.00 m");
  await page.click("#expand-view");
  await shot("expanded");
  // Project a point on the real -90° vertical arc and click it.
  const pos = await page.evaluate(() => {
    const { viewer, design } = window.__studio;
    const p = viewer.camera.position.clone().set(0, -1900, design.depth).project(viewer.camera);
    const r = document.querySelector("#viewport canvas").getBoundingClientRect();
    return { x: r.left + (1 + p.x) * r.width / 2, y: r.top + (1 - p.y) * r.height / 2 };
  });
  await page.mouse.click(pos.x, pos.y);
  await checkMic("v", -90);
  await page.keyboard.press("Escape");
  await toggle.click();
  (await camera()).forEach((n, i) => assert.ok(Math.abs(n - original[i]) < 1e-6));
  await page.setViewportSize({ width: 1100, height: 720 });
  await page.click('[data-mode="bem"]');
  await page.check("#mics");
  await toggle.click();
  await shot("narrow");
  await checkMic("v", -90);
  assert.equal(await page.isVisible("#bem-setup"), false);
  await toggle.click();
  assert.equal(await page.isVisible("#bem-setup"), true);
  assert.equal(await page.isChecked("#mics"), true);
  await toggle.click();
  await page.selectOption("#preset", { label: "Six-petal flower" });
  await toggle.waitFor({ state: "hidden" });
  assert.equal(await page.isVisible("#pressure-controls"), false);
  assert.equal(await page.isDisabled(".pressure-shortcut"), true);
  await page.click("#undo");
  await toggle.waitFor();
  await simulate.click();
  await toggle.waitFor();
  assert.match(await page.locator("#results .card").first().innerText(), /Done \(cached\)/);
  assert.deepEqual(errors, []);
  console.log("Pressure overlay passed for a Quick sweep and cached replay.");
} finally {
  await browser.close();
}
