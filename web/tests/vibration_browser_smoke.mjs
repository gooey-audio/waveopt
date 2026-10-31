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
  assert.equal(await card.locator("canvas").count(), 6);
  assert.match(await card.innerText(), /this browser|complete/);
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
  console.log(`In-browser vibration solve (${seconds.toFixed(1)} s), comparison, mode maps and cancel passed.`);
} finally {
  await browser.close();
}
