// Headless smoke test for acoustic lenses: load the lens presets, show the
// plates in the print and sim-mesh views, edit the lens, and run a
// lens-quick solve in the browser on the demo preset.
//   node tests/lens_smoke.mjs [url] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/lens-shots";
fs.mkdirSync(out, { recursive: true });

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/usr/bin/google-chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
await page.goto(url);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });

const openLensGroup = () => page.evaluate(() => {
  const g = [...document.querySelectorAll("#params details")].find((d) => d.querySelector("summary")?.textContent?.includes("Acoustic lens"));
  if (g) { g.open = true; g.scrollIntoView(); }
});

await page.selectOption("#preset", { label: "JBL HL91-style · slant-plate lens" });
await page.waitForTimeout(1500);
await openLensGroup();
await page.waitForTimeout(300);
await page.screenshot({ path: `${out}/01-hl91-print.png` });
await page.click('#workspace [data-workspace="analysis"]');
await page.waitForTimeout(1500);
console.log("HL91 sim mesh:", await page.textContent("#mesh-info"));
await page.screenshot({ path: `${out}/02-hl91-bem.png` });
await page.click('#workspace [data-workspace="design"]');

await page.selectOption("#preset", { label: "JBL HL89-style · serpentine lens" });
await page.waitForTimeout(1800);
await openLensGroup();
await page.screenshot({ path: `${out}/03-hl89-print.png` });

// Edit the lens: more spread on the demo preset, and the readouts follow.
await page.selectOption("#preset", { label: "Lens demo · compact slant" });
await page.waitForTimeout(1200);
await openLensGroup();
const before = await page.evaluate(() => window.__studio.design.lens.spread_deg);
const tier = await page.inputValue(".run-row select");
console.log("demo spread", before, "· tier", tier);
await page.screenshot({ path: `${out}/04-demo-params.png` });

await page.click('#workspace [data-workspace="analysis"]');
const t0 = Date.now();
await page.click(".card .run-row button.primary");
await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 600000 });
await page.waitForTimeout(800);
console.log("demo score:", await page.textContent(".score .hero"), "·", ((Date.now() - t0) / 1000).toFixed(1), "s");
await page.screenshot({ path: `${out}/05-demo-results.png` });
const res = page.locator("#results");
await res.evaluate((e) => (e.scrollTop = 700));
await page.waitForTimeout(400);
await page.screenshot({ path: `${out}/06-demo-results-scrolled.png` });
// Switching the lens on fills a lens sized to the current mouth.
await page.click('#workspace [data-workspace="design"]');
await page.selectOption("#preset", { label: "Round OS" });
await page.waitForTimeout(1000);
await openLensGroup();
await page.evaluate(() => {
  const row = [...document.querySelectorAll("#params .param")].find((r) => r.textContent?.includes("Enable lens"));
  row?.querySelector("input[type=checkbox]")?.click();
});
await page.waitForTimeout(1500);
const lens = await page.evaluate(() => window.__studio.design.lens);
console.log("Round OS + lens:", JSON.stringify(lens));
await page.screenshot({ path: `${out}/07-round-os-lens-on.png` });
console.log("errors:", errors.filter((e) => !e.includes("500")).length ? errors : "none (API proxy offline is expected without the server)");
await browser.close();
