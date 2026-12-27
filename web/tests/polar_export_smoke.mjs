// Boundary Lab polar export, end to end against the local studio server:
// import a free-standing mesh, solve the Boundary Lab tier and save the zip.
//   node tests/polar_export_smoke.mjs <mesh.stl> [mouth|throat] [http://127.0.0.1:8765/studio]
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";
import { strFromU8, unzipSync } from "fflate";

const [mesh, origin = "mouth", url = "http://127.0.0.1:8765/studio"] = process.argv.slice(2);
assert.ok(mesh, "usage: node tests/polar_export_smoke.mjs <mesh.stl> [mouth|throat] [url]");
const out = "../.context/polar-export";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1400 }, acceptDownloads: true });
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(url);
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
  await page.click('#workspace [data-workspace="analysis"]');
  await page.click("#import-mesh");
  await page.setInputFiles("#import-file", mesh);
  await page.selectOption("#import-mount", "free");
  await page.click("#import-go");
  await page.waitForFunction(() => window.__studio.analysisInput.reference?.startsWith("import-"), null, { timeout: 120000 });

  const row = page.locator(".card .run-row").filter({ has: page.locator('option[value="blab"]') });
  await row.locator("select", { has: page.locator('option[value="blab"]') }).selectOption("blab");
  await row.locator("select", { has: page.locator('option[value="throat"]') }).selectOption(origin);
  await row.locator("button.primary").click();
  const save = page.locator("button.polar-export:enabled");
  await save.waitFor({ timeout: 900000 });
  await save.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${out}/${origin}.png` });
  const [dl] = await Promise.all([page.waitForEvent("download"), save.click()]);
  const zip = `${out}/${dl.suggestedFilename()}`;
  await dl.saveAs(zip);

  const files = unzipSync(fs.readFileSync(zip));
  const rows = strFromU8(files["H 0.txt"]).trim().split("\n").map((l) => l.split("\t").map(Number));
  assert.equal(rows.length, 41);
  assert.ok(rows.flat().every(Number.isFinite));
  // Levels and phases are relative to 10 degrees.
  for (const l of strFromU8(files["H 10.txt"]).trim().split("\n")) assert.deepEqual(l.split("\t").slice(1).map((v) => Math.abs(Number(v))), [0, 0]);
  console.log(zip, Object.keys(files).length, "files; errors:", errors.length ? errors : "none");
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
