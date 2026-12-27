// Real browser solver and WebGL verification. Start `npm run dev` first.
// node tests/acoustic_browser_smoke.mjs [url] [--full]
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";
fs.mkdirSync("../.context", { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", `--use-angle=${process.env.ANGLE ?? "metal"}`, "--enable-unsafe-swiftshader", "--no-sandbox"] });
try {
  const page = await browser.newPage({ viewport: { width: 1680, height: 1100 } });
  await page.addInitScript(() => {
    window.__fieldSolves = 0;
    const post = Worker.prototype.postMessage;
    Worker.prototype.postMessage = function(message, ...rest) {
      if (message?.type === "solve") window.__fieldSolves++;
      return post.call(this, message, ...rest);
    };
  });
  // Test-only authenticated identity fixtures; no local feature override exists in production.
  await page.route("**/api/health", (r) => r.fulfill({ json: { ok: true, hosted: true, features: ["accounts"] } }));
  await page.route("**/api/me", (r) => r.fulfill({ json: { user: { email: "brian@brianhurlow.com", name: "Brian", picture: null }, flags: ["acoustic-field"] } }));
  await page.route("**/api/acoustic-field", (r) => r.fulfill({ json: { allowed: true } }));
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && /THREE|shader|WebGL/.test(m.text())) errors.push(m.text()); });
  await page.goto(process.argv.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:5173/studio");
  await page.waitForFunction(() => window.__studio);
  await page.click('#workspace [data-workspace="analysis"]');
  const tier = process.argv.includes("--full") ? "full" : "quick";
  await page.evaluate((tier) => {
    const r = window.__studio.results;
    r.backendSel.value = "browser"; r.tierSel.value = tier; r.submit();
  }, tier);
  const card = page.locator(".acoustic-card");
  const prepare = card.getByRole("button", { name: "Prepare animation", exact: true });
  await page.waitForFunction(() => !document.querySelector(".acoustic-card button").disabled, null, { timeout: 600000 });
  const score = await page.evaluate(() => window.__studio.results.run.analysis.score);
  await prepare.click();
  await card.getByRole("button", { name: "Cancel preparation" }).click();
  await card.getByText(/Animation preparation cancelled/).waitFor();
  assert.equal(await page.evaluate(() => window.__studio.results.run.analysis.score), score);
  const t0 = Date.now();
  await prepare.click();
  const timer = setInterval(async () => console.log(`${tier}: ${await card.locator('[role="status"]').innerText().catch(() => "closed")}`), 30000);
  try { await card.getByText(/Animation ready/).waitFor({ timeout: 3600000 }); }
  finally { clearInterval(timer); }
  console.log(`${tier} preparation wall time: ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  const solveCount = await page.evaluate(() => window.__fieldSolves);
  const view = card.locator(".acoustic-view");
  await view.scrollIntoViewIfNeeded();
  await page.waitForTimeout(300);
  const stage = view.locator(".acoustic-stage"), freq = view.getByLabel("Acoustic field frequency", { exact: true });
  await stage.screenshot({ path: `../.context/acoustic-${tier}-1000hz.png` });
  const initial = await freq.inputValue();
  await stage.click({ position: { x: 15, y: 200 } });
  await page.keyboard.press("ArrowRight"); assert.equal(+await freq.inputValue(), +initial + 1);
  await page.keyboard.press("ArrowLeft"); assert.equal(await freq.inputValue(), initial);
  await page.keyboard.press("Home"); assert.equal(await freq.inputValue(), "0");
  await page.keyboard.press("Shift+ArrowUp"); assert.equal(await freq.inputValue(), "5");
  await view.getByRole("button", { name: "Expand", exact: true }).click();
  await view.getByLabel("Phase", { exact: true }).fill("90");
  await page.screenshot({ path: `../.context/acoustic-${tier}-phase90.png` });
  const peak = await page.evaluate(() => window.__studio.results.acousticField.view.uniforms.peak.value);
  await view.getByRole("button", { name: "Play", exact: true }).click();
  await page.waitForTimeout(350);
  assert.notEqual(await view.getByLabel("Phase", { exact: true }).inputValue(), "90");
  assert.equal(await page.evaluate(() => window.__studio.results.acousticField.view.uniforms.peak.value), peak);
  await view.getByRole("button", { name: "Pause", exact: true }).click();
  await view.getByLabel("Slice plane").selectOption("yz");
  await view.getByLabel("Phase", { exact: true }).fill("180");
  await page.screenshot({ path: `../.context/acoustic-${tier}-vertical.png` });
  await stage.focus(); await page.keyboard.press("End");
  await view.getByLabel("Slice plane").selectOption("xz");
  await view.getByLabel("Phase", { exact: true }).fill("270");
  await page.screenshot({ path: `../.context/acoustic-${tier}-high-frequency.png` });
  await view.getByLabel("Pressure display").selectOption("level");
  assert.equal(await view.getByRole("button", { name: "Play", exact: true }).isDisabled(), true);
  await view.getByLabel("Pressure scale").selectOption("sweep");
  await view.getByLabel("Field display").selectOption("surface");
  await view.getByLabel("Cutaway", { exact: true }).uncheck();
  await page.screenshot({ path: `../.context/acoustic-${tier}-surface-level.png` });
  await view.getByLabel("Field display").selectOption("slice");
  const timing = await page.evaluate(async () => {
    const v = window.__studio.results.acousticField.view, samples = [];
    for (let i = 0; i < 12; i++) {
      const t = performance.now(); v.setIndex(i % (+v.frequency.max + 1));
      await new Promise(requestAnimationFrame); samples.push(performance.now() - t);
    }
    return { maxMs: Math.max(...samples), meanMs: samples.reduce((a,b) => a+b) / samples.length };
  });
  console.log("Cached frequency update:", timing);
  const details = await page.evaluate(() => {
    const v = window.__studio.results.acousticField.view, d = v.data;
    return { preparationMs: d.preparationMs, triangles: d.body.mesh.triangles.length, frequencies: d.frames.length,
      maxDisplayHz: d.maxDisplayHz, disabledFrequencies: d.frames.filter((f) => !f.supported).map((f) => f.frequency),
      slices: d.slices.map((s) => ({ plane: s.plane, width: s.width, height: s.height })), renderer: v.renderer.getContext().getParameter(v.renderer.getContext().getExtension("WEBGL_debug_renderer_info").UNMASKED_RENDERER_WEBGL) };
  });
  fs.writeFileSync(`../.context/acoustic-${tier}-benchmark.json`, JSON.stringify({ ...details, cachedUpdate: timing }, null, 2));
  assert.equal(await page.evaluate(() => window.__fieldSolves), solveCount, "frequency and phase playback do no solver work");
  await page.keyboard.press("Escape");
  assert.equal(await view.evaluate((e) => e.classList.contains("expanded")), false);
  await page.evaluate(() => { window.__studio.design.name += " edited"; window.__studio.results.designChanged(); });
  await card.getByText(/Current geometry has changed/).waitFor();
  await prepare.click();
  assert.equal(await page.evaluate(() => window.__fieldSolves), solveCount, "preparing the same analyzed run reuses the field");
  await view.getByLabel("Pressure display").selectOption("oscillating");
  await view.getByRole("button", { name: "Play", exact: true }).click();
  await card.evaluate((e) => { e.style.display = "none"; });
  await page.waitForTimeout(150);
  const hiddenPhase = await page.evaluate(() => window.__studio.results.acousticField.view.radians);
  await page.waitForTimeout(100);
  assert.equal(await page.evaluate(() => window.__studio.results.acousticField.view.frame), 0);
  assert.equal(await page.evaluate(() => window.__studio.results.acousticField.view.radians), hiddenPhase);
  await card.evaluate((e) => { e.style.display = ""; });
  await view.getByRole("button", { name: "Pause", exact: true }).click();
  await page.waitForTimeout(100);
  assert.equal(await page.evaluate(() => window.__studio.results.acousticField.view.frame), 0);
  await page.evaluate(() => window.__studio.results.acousticField.dispose());
  assert.equal(await view.count(), 0);
  assert.deepEqual(errors, []);
  assert.ok(timing.maxMs < 100, "cached frequency updates within 100 ms");
  console.log(`${tier}: cancel/retry, real sweep, keyboard, phase, modes, scale, stale label and cleanup passed.`);
} finally { await browser.close(); }
