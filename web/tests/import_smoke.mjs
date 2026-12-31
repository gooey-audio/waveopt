// Mesh import of a real print file: against the local studio server, which
// exports the STL (source_smoke.mjs covers the import without a server):
// export the Cross Ribs Mini as one STL, import it through the dialog, view
// it, and (with --simulate) solve it.
//   node tests/import_smoke.mjs [http://127.0.0.1:8765/studio] [--simulate]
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

  await page.selectOption("#preset", { label: "C4 · Cross Ribs Mini" });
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

  const original = await page.evaluate(() => window.__studio.design);
  await page.click('#workspace [data-workspace="analysis"]');
  await page.click("#import-mesh");
  const bw = await page.evaluate(() => String(window.__studio.design.mount.baffle_width));
  assert.equal(await page.inputValue("#import-bw"), bw, "box prefilled from the design");
  await page.setInputFiles("#import-file", stl);
  await page.fill("#import-name", "Mini (printed STL)");
  await page.screenshot({ path: `${out}/02-dialog.png` });
  await page.click("#import-go");
  await page.waitForFunction(() => window.__studio.analysisInput.reference?.startsWith("import-") || !document.querySelector("#import-error").hidden, null, { timeout: 120000 });
  assert.equal(await page.isVisible("#import-error"), false, await page.textContent("#import-error"));
  await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
  console.log("import:", await page.locator("#toast").textContent());
  assert.ok(await page.locator('#preset optgroup[label="Imported meshes"] option', { hasText: "Mini (printed STL)" }).count());
  assert.equal(await page.isVisible("#params"), false);
  assert.equal(await page.isVisible("#scenario"), false);
  assert.equal(await page.isVisible(".mesh-scale"), false);
  assert.deepEqual(await page.evaluate(() => window.__studio.design), original);
  await page.waitForFunction(() => document.querySelector("#bem-setup-body")?.textContent.includes("Mini (printed STL)"), null, { timeout: 60000 });
  await page.screenshot({ path: `${out}/03-imported.png` });
  const id = await page.inputValue("#preset");
  await page.reload();
  await page.waitForFunction(() => window.__studio);
  assert.equal(await page.inputValue("#preset"), id);
  assert.deepEqual(await page.evaluate(() => window.__studio.design), original);

  if (args.includes("--simulate")) {
    await page.selectOption("#wave-run select[aria-label=Solver]", "browser");
    await page.click("#wave-run .run-row button.primary");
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

  await page.click('#workspace [data-workspace="design"]');
  assert.equal(await page.inputValue("#preset"), id);
  assert.equal(await page.isVisible("#fixed-model"), true);
  assert.equal(await page.isVisible("#export"), false);
  await page.click("#return-design");
  await page.fill("#design-name", "After import");
  await page.press("#design-name", "Tab");
  await page.click('#workspace [data-workspace="analysis"]');
  await page.waitForSelector("#scenario:visible");
  await page.selectOption("#preset", id);
  await page.click('#workspace [data-workspace="design"]');
  assert.equal(await page.inputValue("#preset"), id);
  await page.selectOption("#preset", "");
  assert.equal(await page.inputValue("#design-name"), "After import");
  assert.equal(await page.isVisible("#profile"), true);
  await page.click("#undo");
  assert.deepEqual(await page.evaluate(() => window.__studio.design), original);
  console.log("errors:", errors.length ? errors : "none");
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
