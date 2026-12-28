// Mark the driven surface of an imported mesh in the browser, against the
// local studio server (needs "imports"). A solid horn's throat is clicked
// through its mouth, a surface is picked and unpicked, and the throat of an
// open sheet is marked from the list of holes. Screenshots: .context/source.
//   node tests/source_smoke.mjs [http://127.0.0.1:8765/studio] [--simulate]
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const out = "../.context/source";
fs.mkdirSync(out, { recursive: true });

/** ASCII STL of a surface of revolution; `profile` is [radius, z] pairs. */
function revolve(profile, closed, n = 72) {
  const at = ([r, z], i) => [r * Math.cos((2 * Math.PI * i) / n), r * Math.sin((2 * Math.PI * i) / n), z];
  const tris = [];
  for (let k = 0; k < profile.length - (closed ? 0 : 1); k++) {
    const p = profile[k], q = profile[(k + 1) % profile.length];
    for (let i = 0; i < n; i++) tris.push([at(p, i), at(q, i + 1), at(q, i)], [at(p, i), at(p, i + 1), at(q, i + 1)]);
  }
  const facets = tris.map((t) => `facet normal 0 0 0\nouter loop\n${t.map((v) => `vertex ${v.join(" ")}`).join("\n")}\nendloop\nendfacet`);
  return { mimeType: "model/stl", buffer: Buffer.from(`solid part\n${facets.join("\n")}\nendsolid part\n`) };
}
// Counter-clockwise in the (r, z) half-plane: normals out of the solid.
const solid = { name: "solid-horn.stl", ...revolve([[12.7, 0], [40, 0], [80, 80], [72, 80]], true) };
const sheet = { name: "sheet-horn.stl", ...revolve([[72, 80], [12.7, 0]], false) };

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${url}?workspace=analysis`);
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
  const open = async (file) => {
    await page.click("#import-mesh");
    await page.setInputFiles("#import-file", file);
    await page.waitForFunction(() => window.__import.survey, null, { timeout: 60000 });
    await page.waitForTimeout(300);
  };
  const click = async (kind, id) => {
    const [x, y] = await page.evaluate((t) => window.__import.picker.screenPoint(t), { kind, id });
    await page.mouse.move(x, y);
    await page.waitForTimeout(150);
    await page.mouse.click(x, y);
  };
  const imported = async () => {
    const before = await page.evaluate(() => window.__studio.analysisInput.reference ?? "");
    await page.click("#import-go");
    await page.waitForFunction((b) => (window.__studio.analysisInput.reference ?? "") !== b || !document.querySelector("#import-error").hidden, before, { timeout: 120000 });
    assert.equal(await page.isVisible("#import-error"), false, await page.textContent("#import-error"));
    await page.waitForFunction(() => document.querySelector("#driver-values")?.textContent.includes("Marked on the mesh"), null, { timeout: 120000 });
  };

  // The solid horn: through the mouth, onto the throat.
  await open(solid);
  const holes = await page.evaluate(() => window.__import.survey.holes.map((h) => [h.kind, Math.round(h.diameter_mm), h.normal[2]]));
  const throat = holes.findIndex(([, d]) => d === 25);
  assert.deepEqual(holes.map(([k, d]) => [k, d]).sort(), [["bore", 144], ["bore", 25]]);
  assert.match(await page.textContent("#import-marks"), /automatic/);
  await page.screenshot({ path: `${out}/01-unmarked.png` });
  await click("hole", throat);
  assert.deepEqual(await page.evaluate(() => window.__import.marks), [{ kind: "hole", id: throat }]);
  assert.match(await page.textContent("#import-hover"), /Ø25/);
  assert.equal(await page.isVisible("#import-throat-z"), false, "the throat fields do not apply to a marked source");
  await page.screenshot({ path: `${out}/02-throat.png` });
  // From behind, the rear face is a surface; marking it again removes it.
  await page.click('[data-look="rear"]');
  await page.waitForTimeout(300);
  const box = await page.locator("#import-viewport").boundingBox();
  const wall = [box.x + box.width / 2, box.y + box.height * 0.36];
  await page.mouse.click(...wall);
  assert.equal(await page.evaluate(() => window.__import.marks[1]?.kind), "surface");
  await page.screenshot({ path: `${out}/03-surface.png` });
  await page.mouse.click(...wall);
  assert.equal(await page.evaluate(() => window.__import.marks.length), 1);
  await page.selectOption("#import-mount", "free");
  assert.equal(await page.isVisible("#import-close"), false, "a closed solid has nothing left to close");
  await page.locator("#import-marks button", { hasText: "Flip" }).click();
  await page.locator("#import-marks button", { hasText: "Flip" }).click();
  await imported();
  console.log("solid:", await page.textContent("#toast"), "|", await page.textContent("#mesh-info"));
  assert.match(await page.textContent("#driver-values"), /1 hole/);
  await page.screenshot({ path: `${out}/04-sim-mesh.png` });
  if (args.includes("--simulate")) {
    await page.selectOption("#wave-run select[aria-label=Solver]", "browser");
    await page.click("#wave-run .run-row button.primary");
    await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 900000 });
    console.log("score:", await page.textContent(".score .hero"));
    await page.screenshot({ path: `${out}/05-results.png` });
  }

  // The sheet: free-standing needs its mouth closed, a baffle does not.
  await open(sheet);
  assert.equal(await page.evaluate(() => window.__import.marks.length), 0, "marks belong to one file");
  assert.equal(await page.inputValue("#import-name"), "sheet-horn");
  await page.locator("#import-holes button", { hasText: "25." }).click();
  assert.equal(await page.isVisible("#import-close"), true);
  await page.click("#import-go");
  await page.waitForSelector("#import-error:not([hidden])", { timeout: 60000 });
  assert.match(await page.textContent("#import-error"), /still open/);
  await page.screenshot({ path: `${out}/06-open-sheet.png` });
  await page.selectOption("#import-mount", "baffle");
  await imported();
  console.log("sheet:", await page.textContent("#toast"), "|", await page.textContent("#mesh-info"));
  await page.screenshot({ path: `${out}/07-sheet-in-baffle.png` });
  assert.deepEqual(errors, []);
  console.log("ok");
} finally {
  await browser.close();
}
