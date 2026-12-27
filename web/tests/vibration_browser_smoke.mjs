// Cabinet vibration without the studio server (hosted / static preview):
// the solve runs in this browser via horn-fem-wasm. Saves screenshots under .context.
// npm run build && npm run preview -- --port 4173 &
// node tests/vibration_browser_smoke.mjs [http://127.0.0.1:4173/studio]
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

fs.mkdirSync("../.context", { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1680, height: 1100 } });
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${process.argv[2] ?? "http://127.0.0.1:4173/studio"}?mode=enclosure`);
  await page.waitForFunction(() => window.__studio?.lem?.derived);
  await page.click('#workspace [data-workspace="analysis"]');
  const card = page.locator(".vibration-card");
  const run = card.getByRole("button", { name: "Analyze vibration", exact: true });
  await run.waitFor();
  assert.equal(await run.isDisabled(), false, "Analyze is enabled without a server");
  assert.match(await run.getAttribute("title"), /this browser/);
  await card.getByRole("button", { name: "+ Add tie brace", exact: true }).click();
  await card.getByText("Analysis settings", { exact: true }).click();
  await card.getByLabel("Internal pressure", { exact: true }).selectOption("coupled");
  await card.getByLabel("Frequency samples", { exact: true }).fill("24");
  await card.getByLabel("Frequency samples", { exact: true }).press("Tab");
  const t0 = Date.now();
  await run.click();
  await card.getByText("Panel modes", { exact: true }).waitFor({ timeout: 120000 });
  const seconds = (Date.now() - t0) / 1000;
  assert.equal(await card.locator(".vibration-mode-maps canvas").count(), 6);
  assert.match(await card.innerText(), /this browser|complete/);
  // 3D view: arrow keys step the frequency, labels annotate each side.
  const view = card.locator(".vib3d");
  const stage = view.locator(".vib3d-stage");
  const freq = view.locator(".vib3d-freq");
  await stage.locator("canvas").waitFor();
  assert.ok((await view.locator(".vib3d-label:not([hidden])").count()) >= 3, "side labels visible");
  await stage.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "../.context/vibration-3d-inline.png" });
  const f0 = await freq.innerText();
  await stage.click({ position: { x: 20, y: 20 } });
  await page.keyboard.press("ArrowRight");
  const f1 = await freq.innerText();
  assert.notEqual(f1, f0, "→ steps the frequency");
  await page.keyboard.press("ArrowLeft");
  assert.equal(await freq.innerText(), f0, "← steps back");
  await page.keyboard.press("Home");
  assert.equal(await view.getByLabel("Frequency", { exact: true }).inputValue(), "0");
  await page.keyboard.press("Shift+ArrowUp");
  assert.equal(await view.getByLabel("Frequency", { exact: true }).inputValue(), "5");
  await view.getByLabel("Frequency steps", { exact: true }).selectOption("band");
  assert.match(await freq.innerText(), /band/);
  await view.getByLabel("Frequency steps", { exact: true }).selectOption("freq");
  await view.getByRole("button", { name: "Expand", exact: true }).click();
  await view.getByLabel("Frequency", { exact: true }).fill("17");
  await page.waitForTimeout(300);
  await page.screenshot({ path: "../.context/vibration-3d-contours.png" });
  await view.getByLabel("X-ray", { exact: true }).check();
  // Focus is on the checkbox now: arrows still step the frequency.
  const before = await freq.innerText();
  await page.keyboard.press("ArrowRight");
  assert.notEqual(await freq.innerText(), before, "arrows work from the toolbar");
  await page.keyboard.press("End");
  for (let i = 0; i < 6; i++) await page.keyboard.press("ArrowLeft");
  await page.waitForTimeout(300);
  await page.screenshot({ path: "../.context/vibration-3d-expanded.png" });
  await page.keyboard.press("Escape");
  assert.equal(await view.evaluate((e) => e.classList.contains("expanded")), false);
  await view.getByLabel("X-ray", { exact: true }).uncheck();
  await card.getByLabel("Cabinet variant", { exact: true }).selectOption("unbraced");
  await card.getByLabel("Cabinet variant", { exact: true }).selectOption("braced");
  await page.setViewportSize({ width: 1680, height: 2200 });
  await card.scrollIntoViewIfNeeded();
  await card.screenshot({ path: "../.context/vibration-browser.png" });
  // Cancel stops an in-flight browser solve.
  await card.getByLabel("Frequency samples", { exact: true }).fill("256");
  await card.getByLabel("Frequency samples", { exact: true }).press("Tab");
  await run.click();
  await card.getByRole("button", { name: "Cancel", exact: true }).click();
  await card.getByText("Analysis cancelled.", { exact: true }).waitFor();
  assert.deepEqual(errors, []);
  console.log(`In-browser vibration solve (${seconds.toFixed(1)} s), 3D view (arrow keys, bands, X-ray, expand), comparison, mode maps and cancel passed.`);
} finally {
  await browser.close();
}
