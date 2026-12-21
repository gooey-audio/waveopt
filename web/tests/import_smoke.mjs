// Mesh import, end to end against the local studio server (needs "imports"):
// export the Cross Ribs Mini as one STL, import it through the dialog, view
// it, and (with --simulate) solve it.
//   node tests/import_smoke.mjs [http://127.0.0.1:8765/studio] [--simulate]
import { selectPreset } from "./select_preset.mjs";
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const out = "../.context/import";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
  // The checks below type and read metric values; the studio defaults to inches.
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(url);
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });

  await selectPreset(page, "C4 · Cross Ribs Mini");
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${out}/01-mini.png` });
  await page.click("#export");
  await page.check('#export-dialog input[name="export-kind"][value="1"]');
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 60000 }), page.click("#export-go")]);
  const stl = `${out}/mini.stl`;
  await dl.saveAs(stl);
  const toast = await page.locator("#toast").textContent();
  console.log("export:", toast);
  assert.doesNotMatch(toast, /too big/);

  await page.click("#import-mesh");
  const bw = await page.evaluate(() => String(window.__studio.design.mount.baffle_width));
  assert.equal(await page.inputValue("#import-bw"), bw, "box prefilled from the design");
  await page.setInputFiles("#import-file", stl);
  await page.fill("#import-name", "Mini (printed STL)");
  await page.screenshot({ path: `${out}/02-dialog.png` });
  await page.click("#import-go");
  await page.waitForFunction(() => window.__studio.design.reference?.startsWith("import-"), null, { timeout: 120000 });
  await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
  console.log("import:", await page.locator("#toast").textContent());
  await page.click("#preset");
  assert.ok(await page.getByRole("heading", { name: "Imported meshes" }).isVisible());
  assert.ok(await page.locator("#preset-list").getByText("Mini (printed STL)", { exact: true }).isVisible());
  await page.click("#preset-close");
  assert.match(await page.locator("#ref-banner").textContent(), /imported mesh/);
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/03-imported.png` });
  await page.click('#view-mode button[data-mode="bem"]');
  await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("quick BEM"), null, { timeout: 60000 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/04-imported-sim-mesh.png` });
  await page.click('#view-mode button[data-mode="print"]');

  if (args.includes("--simulate")) {
    await page.click(".card .run-row button.primary");
    await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 900000 });
    await page.waitForTimeout(500);
    console.log("score:", await page.textContent(".score .hero"));
    await page.screenshot({ path: `${out}/05-results.png` });
  }

  // A bad file is reported in the dialog, not thrown.
  await page.click("#import-mesh");
  await page.setInputFiles("#import-file", { name: "broken.stl", mimeType: "model/stl", buffer: Buffer.from("solid nothing\nendsolid\n") });
  await page.click("#import-go");
  await page.waitForSelector("#import-error:not([hidden])", { timeout: 30000 });
  console.log("bad file:", await page.locator("#import-error").textContent());
  await page.keyboard.press("Escape");

  console.log("errors:", errors.length ? errors : "none");
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
