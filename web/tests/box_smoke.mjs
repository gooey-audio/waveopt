// Headless smoke test of enclosure mode: switch mode, pick presets, drag
// the box volume, optionally run the BEM cabinet model and upload a
// cabinet, save screenshots.
//   node tests/box_smoke.mjs [url] [--simulate] [--upload] [--backend rust] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const simulate = args.includes("--simulate");
const doUpload = args.includes("--upload");
const beIdx = args.indexOf("--backend");
const backend = beIdx >= 0 ? args[beIdx + 1] : null;
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/shots";
fs.mkdirSync(out, { recursive: true });
const defaultChrome = process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "/usr/bin/google-chrome";

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? defaultChrome,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
const check = (ok, msg) => {
  if (!ok) {
    console.error("FAIL:", msg);
    process.exitCode = 1;
  } else console.log("ok:", msg);
};

await page.goto(url);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
await page.click('#kind-mode button[data-kind="enclosure"]');
await page.waitForFunction(() => window.__studio.lem?.derived, null, { timeout: 30000 });
await page.waitForTimeout(600);
check(await page.evaluate(() => window.__studio.design.kind === "enclosure"), "switched to enclosure mode");
await page.screenshot({ path: `${out}/box-01-vented.png` });

await page.selectOption("#preset", { label: "Closed 10 L" });
await page.waitForTimeout(500);
check(await page.evaluate(() => window.__studio.lem.derived.qtc > 0.5), "closed preset solved (Qtc)");
await page.selectOption("#preset", { label: "Vented 20 L" });
await page.waitForTimeout(500);

// Tune by port length, then drag the volume: Fb must follow.
const row = (label) => page.locator(".param", { has: page.locator(`label:text-is("${label}")`) }).first();
await row("Tune by").locator("select").selectOption("length");
await page.waitForTimeout(300);
const fb0 = await page.evaluate(() => window.__studio.lem.derived.fb);
const slider = row("Net volume").locator("input[type=range]");
const box = await slider.boundingBox();
await page.mouse.move(box.x + box.width * 0.55, box.y + box.height / 2);
await page.mouse.down();
for (let i = 0; i < 10; i++) await page.mouse.move(box.x + box.width * (0.55 + i * 0.008), box.y + box.height / 2);
await page.mouse.up();
await page.waitForTimeout(500);
const fb1 = await page.evaluate(() => window.__studio.lem.derived.fb);
const vb1 = await page.evaluate(() => window.__studio.design.box.vb);
console.log(`Vb → ${vb1} L: Fb ${fb0.toFixed(2)} → ${fb1.toFixed(2)} Hz`);
check(Math.abs(fb1 - fb0) > 0.5 && fb1 < fb0, "dragging Vb up lowers Fb");
const paths = await page.locator("#box-results .card").nth(2).locator("svg path").count();
check(paths >= 3, `SPL chart has ${paths} paths`);
await page.screenshot({ path: `${out}/box-02-dragged.png` });

// Drag the driver in the sketch.
const y0 = await page.evaluate(() => window.__studio.design.cabinet.driver_y);
const cone = page.locator(".box-sketch circle.handle").first();
const cb = await cone.boundingBox();
await page.mouse.move(cb.x + cb.width / 2, cb.y + cb.height / 2);
await page.mouse.down();
for (let i = 1; i <= 6; i++) await page.mouse.move(cb.x + cb.width / 2, cb.y + cb.height / 2 - i * 4);
await page.mouse.up();
await page.waitForTimeout(400);
const y1 = await page.evaluate(() => window.__studio.design.cabinet.driver_y);
check(y1 > y0, `sketch drag moved the driver up (${y0} → ${y1} mm)`);

await page.click('#view-mode button[data-mode="bem"]');
await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("cabinet BEM"), null, { timeout: 120000 });
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/box-03-bem-mesh.png` });
await page.click('#view-mode button[data-mode="print"]');

if (simulate) {
  if (backend) {
    await page.waitForFunction((b) => [...document.querySelectorAll("#box-results .run-row select option")].some((o) => o.value === b), backend, { timeout: 30000 });
    await page.selectOption("#box-results .run-row select:nth-of-type(2)", backend);
  }
  const t0 = Date.now();
  await page.getByRole("button", { name: "Simulate", exact: true }).click();
  await page.waitForFunction(() => window.__studio.lem?.spl_bem, null, { timeout: 900000 });
  await page.waitForTimeout(600);
  const step = await page.evaluate(() => window.__studio.boxResults.bemRun.analysis.baffle_step_db);
  console.log(`BEM run: ${((Date.now() - t0) / 1000).toFixed(1)} s, baffle step ${step} dB`);
  check(step > 4 && step < 9, "baffle step of roughly 6 dB");
  await page.screenshot({ path: `${out}/box-04-bem-results.png` });
  await page.locator("#box-results").evaluate((e) => (e.scrollTop = 700));
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${out}/box-05-bem-results-scrolled.png` });
  await page.locator("#box-results").evaluate((e) => (e.scrollTop = 0));
}

if (doUpload) {
  await page.locator("summary", { hasText: "Cabinet" }).click();
  await page.locator('#params select:has(option[value="upload"])').selectOption("upload");
  await page.setInputFiles(".dropzone input[type=file]", path.join(here, "fixtures", "box.stl"));
  await page.waitForFunction(() => document.querySelectorAll(".chip").length >= 2, null, { timeout: 120000 });
  // Larger opening = cone, smaller = port.
  await page.locator(".chip").nth(0).locator("button", { hasText: "cone" }).click();
  await page.locator(".chip").nth(1).locator("button", { hasText: "port" }).click();
  await page.waitForTimeout(800);
  const n = await page.evaluate(() => window.__studio.design.cabinet.radiators.length);
  check(n === 2, "placed cone and port from the suggestions");
  await page.locator("#params").evaluate((e) => (e.scrollTop = e.scrollHeight));
  await page.screenshot({ path: `${out}/box-06-upload.png` });
  if (simulate) {
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.waitForFunction(() => window.__studio.boxResults.bemRun?.analysis && window.__studio.lem?.spl_bem, null, { timeout: 900000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${out}/box-07-upload-bem.png` });
  }
}

// Waveguide mode is unchanged.
await page.click('#kind-mode button[data-kind="waveguide"]');
await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("tris") && window.__studio.design.kind !== "enclosure", null, { timeout: 30000 });
const back = await page.waitForFunction(() => document.querySelectorAll("#profile svg").length >= 2 && !document.querySelector("#profile .sketch-info"), null, { timeout: 15000 }).then(() => true, () => false);
check(back, "waveguide profile editor is back");
console.log("errors:", errors.length ? errors : "none");
if (errors.length) process.exitCode = 1;
await browser.close();
