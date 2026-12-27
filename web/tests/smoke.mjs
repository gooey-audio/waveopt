// Headless smoke test: load the studio, drag a slider, switch views,
// optionally run a quick simulation, export an STL, save screenshots.
//   node tests/smoke.mjs [url] [--simulate] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const simulate = args.includes("--simulate");
const beIdx = args.indexOf("--backend");
const backend = beIdx >= 0 ? args[beIdx + 1] : null;
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/shots";
fs.mkdirSync(out, { recursive: true });

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/usr/bin/google-chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 }, acceptDownloads: true });
// The checks below type and read metric values; the studio defaults to inches.
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
await page.goto(url);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/01-studio.png` });

// Drag the "Depth" crease layer amplitude via its slider.
const slider = page.locator(".layer .param.range input[type=range]").nth(1);
const box = await slider.boundingBox();
await page.mouse.move(box.x + box.width * 0.5, box.y + box.height / 2);
await page.mouse.down();
for (let i = 0; i < 12; i++) await page.mouse.move(box.x + box.width * (0.5 + i * 0.03), box.y + box.height / 2);
await page.mouse.up();
await page.waitForTimeout(700);
const amp = await page.evaluate(() => window.__studio.design.creases[0].amplitude_deg);
console.log("crease amplitude after drag:", amp);
await page.screenshot({ path: `${out}/02-dragged.png` });

// Preset with sculpted creases
await page.selectOption("#preset", { label: "Six-petal flower" });
await page.waitForTimeout(800);
await page.locator("#clip").check();
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/03-flower-section.png` });
await page.locator("#clip").uncheck();

await page.click('#workspace [data-workspace="analysis"]');
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/04-bem-mesh.png` });
await page.click('#workspace [data-workspace="design"]');
await page.selectOption("#preset", { label: "Tritonia-like · tuned" });
await page.waitForTimeout(600);

// Export STL
await page.click("#export");
await page.check('#export-dialog input[name="export-kind"][value="1"]');
const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 60000 }), page.click("#export-go")]);
const stlPath = `${out}/export.stl`;
await dl.saveAs(stlPath);
console.log("STL bytes:", fs.statSync(stlPath).size);

// Finishes (view only) on the print part.
const finishes = await page.$$eval("#finish option", (os) => os.map((o) => o.value));
for (const f of finishes) {
  await page.selectOption("#finish", f);
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${out}/finish-${f}.png` });
}
await page.selectOption("#finish", "studio");

// Dome tweeter mount: pocket and screw holes on the back, dome in the sim mesh.
await page.selectOption("#preset", { label: "Dome tweeter round 150" });
await page.waitForTimeout(800);
const kind = await page.evaluate(() => window.__studio.design.print.driver.kind);
if (kind !== "dome_tweeter") errors.push(`dome preset driver kind is ${kind}`);
await page.evaluate(() => {
  const v = window.__studio.viewer;
  v.camera.position.set(170, -120, -260);
  v.controls.update();
  v.refresh();
});
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/dome-rear.png` });
await page.click('#workspace [data-workspace="analysis"]');
await page.waitForTimeout(800);
await page.evaluate(() => {
  const v = window.__studio.viewer;
  v.controls.target.set(10, 10, 0);
  v.camera.position.set(-55, 35, 40);
  v.controls.update();
  v.refresh();
});
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/dome-sim-throat.png` });
await page.click('#workspace [data-workspace="design"]');

if (simulate) {
  await page.click('#workspace [data-workspace="analysis"]');
  if (backend) {
    await page.waitForFunction((b) => [...document.querySelectorAll(".run-row select option")].some((o) => o.value === b), backend, { timeout: 30000 });
    await page.selectOption("#wave-run select[aria-label=Solver]", backend);
  }
  const t0 = Date.now();
  await page.click(".card .run-row button.primary");
  await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 900000 });
  await page.waitForTimeout(500);
  const score = await page.textContent(".score .hero");
  console.log("score:", score, "· wall time", ((Date.now() - t0) / 1000).toFixed(1), "s");
  await page.screenshot({ path: `${out}/05-results.png` });
  const res = page.locator("#results");
  await res.evaluate((e) => (e.scrollTop = 900));
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${out}/06-results-scrolled.png` });
}
console.log("errors:", errors.length ? errors : "none");
await browser.close();
if (errors.length) process.exit(1);
