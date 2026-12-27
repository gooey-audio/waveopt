import { chromium } from "playwright-core";
const browser = await chromium.launch({ executablePath: "/usr/bin/google-chrome", args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"] });
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
// The checks below type and read metric values; the studio defaults to inches.
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
await page.goto("http://127.0.0.1:8765/studio");
await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
await page.selectOption("#preset", { label: "Tritonia formula (Ath) 180×156" });
await page.click('#workspace [data-workspace="analysis"]');
await page.waitForFunction(() => [...document.querySelectorAll(".run-row select option")].some((o) => o.value === "beat-cloud"), null, { timeout: 30000 });
await page.selectOption("#wave-run select[aria-label=Solver]", "beat-cloud");
await page.click(".card .run-row button.primary");
await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 300000 });
const t0 = Date.now();
await page.click("text=Suggest tweaks >> nth=1");
await page.waitForFunction(() => [...document.querySelectorAll(".card .muted")].some((e) => /Best \d+ quick/.test(e.textContent)), null, { timeout: 900000 });
console.log("explore wall time", ((Date.now() - t0) / 1000).toFixed(0), "s");
await page.screenshot({ path: "../.context/shots-final/07-suggest-tweaks.png" });
const apply = page.locator(".compare-row button:has-text('Apply')").first();
if (await apply.count()) {
  await apply.click();
  await page.waitForTimeout(800);
  await page.click(".card .run-row button.primary");
  await page.waitForTimeout(6000);
  await page.screenshot({ path: "../.context/shots-final/08-applied.png" });
}
await browser.close();
