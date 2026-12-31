// Import a mesh and mark its driven surface in the browser, on the built site
// (web/dist) with a stand-in for the hosted API: nothing may be uploaded, and
// no studio server is needed. A solid horn's throat is clicked through its
// mouth, a surface is picked and unpicked, and the throat of an open sheet is
// marked from the list of holes. Screenshots: .context/source.
//   npm run build && node tests/source_smoke.mjs [--simulate]
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { strToU8, zipSync } from "fflate";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

const args = process.argv.slice(2);
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".wasm": "application/wasm", ".svg": "image/svg+xml" };
const calls = [];
const server = http.createServer((req, res) => {
  const { pathname } = new URL(req.url, "http://x");
  if (pathname.startsWith("/api/")) {
    calls.push(`${req.method} ${pathname}`);
    const reply = { "/api/health": { ok: true, hosted: true, features: ["export", "accounts", "designs"], notes: {} }, "/api/me": { user: null, flags: [] } }[pathname];
    res.writeHead(reply ? 200 : 404, { "content-type": "application/json" });
    return res.end(JSON.stringify(reply ?? { detail: "not found" }));
  }
  const file = path.join("dist", pathname === "/" ? "index.html" : path.normalize(pathname));
  if (!fs.existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": types[path.extname(file)] ?? "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const url = `http://127.0.0.1:${server.address().port}/`;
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

/** The corners of an ASCII STL, and the same mesh in the other formats. */
const corners = solid.buffer.toString().match(/vertex .*/g).map((l) => l.slice(7).split(" ").map(Number));
const faces = Array.from({ length: corners.length / 3 }, (_, i) => [3 * i, 3 * i + 1, 3 * i + 2]);
const others = [
  { name: "horn.obj", mimeType: "text/plain", buffer: Buffer.from([...corners.map((c) => `v ${c.join(" ")}`), ...faces.map((f) => `f ${f.map((i) => i + 1).join(" ")}`)].join("\n")) },
  { name: "horn.ply", mimeType: "text/plain", buffer: Buffer.from(["ply", "format ascii 1.0", `element vertex ${corners.length}`, "property float x", "property float y", "property float z", `element face ${faces.length}`, "property list uchar int vertex_indices", "end_header", ...corners.map((c) => c.join(" ")), ...faces.map((f) => `3 ${f.join(" ")}`), ""].join("\n")) },
  {
    name: "horn.3mf",
    mimeType: "model/3mf",
    buffer: Buffer.from(
      zipSync({
        "[Content_Types].xml": strToU8('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'),
        "_rels/.rels": strToU8('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'),
        "3D/3dmodel.model": strToU8(`<?xml version="1.0"?><model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources><object id="1" type="model"><mesh><vertices>${corners.map(([x, y, z]) => `<vertex x="${x}" y="${y}" z="${z}"/>`).join("")}</vertices><triangles>${faces.map(([a, b, c]) => `<triangle v1="${a}" v2="${b}" v3="${c}"/>`).join("")}</triangles></mesh></object></resources><build><item objectid="1"/></build></model>`),
      }),
    ),
  },
];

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
  assert.ok(await page.locator("#import-mesh").isVisible(), "imports work without the studio server");
  const open = async (file) => {
    await page.click("#import-mesh");
    await page.setInputFiles("#import-file", file);
    await page.waitForFunction(() => window.__import.survey || document.querySelector("#import-busy").textContent.startsWith("No preview"), null, { timeout: 60000 });
    assert.ok(await page.evaluate(() => !!window.__import.survey), await page.textContent("#import-busy"));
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
  assert.equal(await page.locator('#preset optgroup[label="Imported meshes"] option').count(), 2);

  // The meshes are still here after a reload, and can be deleted.
  const id = await page.inputValue("#preset");
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#driver-values")?.textContent.includes("Marked on the mesh"), null, { timeout: 60000 });
  assert.equal(await page.inputValue("#preset"), id);
  page.on("dialog", (d) => d.accept());
  await page.click("#delete-import");
  await page.waitForFunction(() => document.querySelector("#toast")?.textContent.includes("Import deleted"));
  assert.equal(await page.locator('#preset optgroup[label="Imported meshes"] option').count(), 1);
  // A link to a mesh that is not here says so.
  await page.goto(`${url}?workspace=analysis#ref=${id.slice(4)}`);
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#view-error")?.textContent.includes("another browser"), null, { timeout: 30000 });
  await page.goto(url);
  await page.waitForFunction(() => window.__studio);

  // The other formats hold the same horn.
  for (const file of others) {
    await open(file);
    assert.deepEqual(await page.evaluate(() => window.__import.survey.holes.map((h) => Math.round(h.diameter_mm)).sort()), [144, 25], file.name);
    await page.keyboard.press("Escape");
  }
  assert.deepEqual([...new Set(calls)].sort(), ["GET /api/health", "GET /api/me"], "nothing is uploaded");
  assert.deepEqual(errors, []);
  console.log("ok");
} finally {
  await browser.close();
  server.close();
}
