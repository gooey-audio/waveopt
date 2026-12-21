// Headless smoke test of the hosted (Vercel) shape without Vercel: serves
// web/dist with a stand-in for the hosted /api (health + in-memory saved
// designs, /api/me, the contract of api/), then runs a Quick simulation and a
// few "Suggest tweaks" steps on the in-browser solver and saves / loads /
// deletes a design (signed in), or checks that a signed-out visitor sees no
// account features at all (--signed-out): no Save / Load / Delete and no sign-in
// button, while the studio, simulation and export still work. Enclosure
// modelling stays hidden unless the account has the enclosure flag (--enclosure).
//   npm run build && node tests/hosted_smoke.mjs [--no-designs] [--signed-out] [--enclosure] [--full-explore] [--out dir]
import { selectPreset } from "./select_preset.mjs";
import { chromium } from "playwright-core";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

const args = process.argv.slice(2);
const withDesigns = !args.includes("--no-designs");
const fullExplore = args.includes("--full-explore");
const signedIn = !args.includes("--signed-out");
const enclosure = signedIn && args.includes("--enclosure");
const USER = { email: "smoke@example.com", name: "Smoke Test", picture: null };
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/shots-hosted";
fs.mkdirSync(out, { recursive: true });
const dist = path.resolve("dist");
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".wasm": "application/wasm", ".svg": "image/svg+xml" };

const saved = new Map();
const json = (res, data, status = 200) => {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(data));
};
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname === "/api/health") {
    return json(
      res,
      withDesigns
        ? { ok: true, hosted: true, features: ["export", "accounts", "designs"] }
        : { ok: true, hosted: true, features: ["export", "accounts"], notes: { designs: "no Blob store connected to this deployment (BLOB_READ_WRITE_TOKEN is not set)" } },
    );
  }
  if (url.pathname === "/api/me") return json(res, signedIn ? { user: USER, flags: enclosure ? ["enclosure"] : [] } : { user: null, flags: [] });
  // Stand-in for api/export/stl.ts. Whole-body returns an STL; splits return a
  // small PK-prefixed body (the UI only downloads it, it never unzips) with a
  // report shaped like the real one, so the zip branch can be exercised.
  if (url.pathname === "/api/export/stl" && req.method === "POST") {
    const raw = url.searchParams.get("split") ?? "1";
    const split = raw === "mould" || raw === "mould4" ? raw : Number(raw);
    const stl = Buffer.alloc(84 + 50);
    stl.fill(0x20, 0, 80);
    stl.write("WaveOpt Studio waveguide (mm)", 0);
    stl.writeUInt32LE(1, 80);
    if (split === 1) {
      res.writeHead(200, { "content-type": "model/stl", "x-print-report": JSON.stringify({ size_mm: [10, 8, 6], holes: 2, est_grams: 12, fits_bed: true }) });
      return res.end(stl);
    }
    if (split === "mould" || split === "mould4") {
      // Halves: one part too big for the bed, so the toast points at quadrants.
      const quads = split === "mould4";
      const names = quads ? ["core-1", "core-2", "core-3", "core-4", "quad-1", "quad-2", "quad-3", "quad-4"] : ["core", "half-R", "half-L"];
      const report = {
        split: quads ? 4 : 2,
        seam: quads ? "xy" : "x",
        parts: Object.fromEntries(names.map((n) => [n, { size_mm: [5, 8, 6], fits_bed: quads || n !== "core", valid: true }])),
        release: quads
          ? Object.fromEntries(names.map((n) => [n, { locked: false, undercut_cm3_per_mm: 0 }]))
          : { core: { locked: false, undercut_cm3_per_mm: 0 }, "half-R": { locked: true, undercut_cm3_per_mm: 0.6 }, "half-L": { locked: true, undercut_cm3_per_mm: 0.6 } },
        concrete: { volume_cm3: 380, kg: 0.87 },
        tpu: { solid_cm3: 4000, est_grams: 1450 },
        bolts: { size: "M5", seam: { count: quads ? 8 : 4 }, base: { count: quads ? 8 : 4 } },
      };
      res.writeHead(200, { "content-type": "application/zip", "x-print-report": JSON.stringify(report) });
      return res.end(Buffer.concat([Buffer.from("PK\x03\x04", "latin1"), stl]));
    }
    const names = split === 2 ? ["half-R", "half-L"] : ["quarter-1", "quarter-2", "quarter-3", "quarter-4"];
    const report = {
      size_mm: [10, 8, 6],
      holes: 2,
      split,
      c4: split === 4,
      pins: { count: 4, diameter: 3.2, depth_each_side: 8 },
      parts: Object.fromEntries(names.map((n) => [n, { size_mm: [5, 8, 6], fits_bed: true, valid: true }])),
    };
    res.writeHead(200, { "content-type": "application/zip", "x-print-report": JSON.stringify(report) });
    return res.end(Buffer.concat([Buffer.from("PK\x03\x04", "latin1"), stl]));
  }
  if (url.pathname.startsWith("/api/designs") && !signedIn) return json(res, { detail: "sign in to save designs" }, 401);
  if (url.pathname === "/api/designs" && withDesigns) return json(res, [...saved].sort().map(([name, design]) => ({ name, design })));
  const m = url.pathname.match(/^\/api\/designs\/(.+)$/);
  if (m && withDesigns) {
    const name = decodeURIComponent(m[1]).replace(/[^A-Za-z0-9 _.-]+/g, "").trim();
    if (req.method === "DELETE") saved.delete(name);
    else {
      let body = "";
      for await (const c of req) body += c;
      saved.set(name, JSON.parse(body));
    }
    return json(res, { ok: true, name });
  }
  if (url.pathname.startsWith("/api/")) return json(res, { detail: "not found" }, 404);
  // vercel.json: the studio is the home page (index.html), /studio is its old URL, cleanUrls serve /start etc.
  const page = { "/": "index.html", "/studio": "index.html", "/start": "start.html" }[url.pathname];
  let file = path.join(dist, page ?? url.pathname);
  if (!file.startsWith(dist) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(dist, "index.html");
  res.writeHead(200, { "content-type": types[path.extname(file)] ?? "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
// The checks below type and read metric values; the studio defaults to inches.
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e.stack ?? e)));
page.on("console", (m) => m.type() === "error" && !m.text().includes("404") && errors.push(m.text()));
page.on("dialog", (d) => d.accept());
const check = (ok, msg) => ok || errors.push(msg);

// The home page is the waveguide studio.
await page.goto(`${base}/`);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
check((await page.getAttribute("body", "data-kind")) === "waveguide", "home page is not the waveguide studio");
console.log("server note:", await page.textContent("#server-note"));
const account = (await page.textContent("#account")) ?? "";
console.log("account:", account);
if (signedIn) check(/Sign out/.test(account), `account control: ${account}`);
else check(!(await page.isVisible("#account")), `account control shown signed out: ${account}`);
check(await page.isVisible("#preset-scores"), "no link to the preset scores");
check(await page.isVisible("#share"), "no Copy link button");
check(!(await page.isVisible("#import-mesh")), "Import shown although the deployment has no imports");
const backends = await page.$$eval(".run-row select:nth-of-type(2) option", (os) => os.map((o) => o.value));
check(backends.join() === "browser", `backends: ${backends}`);

// The model has a dedicated viewport, including on narrow desktops.
await page.setViewportSize({ width: 1280, height: 800 });
const viewport = page.locator("#viewport");
const before = await viewport.boundingBox();
const toolbar = await page.locator(".view-toolbar").boundingBox();
check(toolbar.y + toolbar.height <= before.y + 1, "view options overlap the model");
await page.click("#profile-toggle");
check(!(await page.isVisible("#profile")) && (await viewport.boundingBox()).height > before.height, "collapsing profiles did not enlarge the viewport");
await page.click("#profile-toggle");
check(await page.isVisible("#profile svg"), "profiles did not return");
await page.click('[aria-controls="simulation-settings"]');
check(await page.isVisible("#simulation-settings select") && !(await page.isVisible("#model-settings")), "simulation settings not isolated");
await page.click('[aria-controls="model-settings"]');
await page.setViewportSize({ width: 1680, height: 1000 });

await page.click("#preset");
await page.waitForFunction(() => document.querySelector("#preset-list img")?.naturalWidth > 0);
check(/BEM [0-9]/.test(await page.locator(".preset-card").first().textContent()), "missing saved score");
await page.screenshot({ path: `${out}/00-presets.png` });
await page.fill("#preset-search", "no matches here");
check(!(await page.isVisible(".preset-card")), "preset search left unrelated results");
await page.fill("#preset-search", "lens demo");
check(await page.locator(".preset-card:visible").count() === 1 && /No saved BEM score/.test(await page.innerText(".preset-card:visible")), "unscored preset missing");
await page.click("#preset-close");

// Quick simulation in the browser.
let t0 = Date.now();
await page.click(".card .run-row button.primary");
await page.waitForFunction(() => document.querySelector(".score .hero"), null, { timeout: 300000 });
console.log("quick score:", await page.textContent(".score .hero"), "· wall", ((Date.now() - t0) / 1000).toFixed(1), "s");
await page.screenshot({ path: `${out}/01-quick-result.png` });

const warnings = page.locator("#results .card").first().locator(".warnings");
check(await warnings.isVisible() && !(await warnings.locator("ul").isVisible()), "expected collapsed simulation warnings");
await warnings.locator("summary").click();
check(await warnings.locator("li").filter({ hasText: "Mesh underresolved" }).count() === 1, "missing or repeated mesh warning");
check(await warnings.locator("ul").isVisible(), "simulation warnings failed to open");

// Second run of the same design comes from the in-memory cache.
await page.click(".card .run-row button.primary");
await page.waitForFunction(() => document.querySelector("#results .progress + .muted")?.textContent?.includes("cached"), null, { timeout: 30000 });

// Export: whole body, splits and the TPU mould all work on the hosted build,
// picked in the Export dialog.
check(!(await page.isDisabled("#export")), "export button disabled although /api/health advertises export");
const exportAs = async (kind) => {
  await page.click("#export");
  check(await page.isVisible("#export-dialog"), "export dialog did not open");
  await page.check(`#export-dialog input[name="export-kind"][value="${kind}"]`);
  await page.click("#export-go");
  check(!(await page.isVisible("#export-dialog")), "export dialog stayed open after Download");
};
await exportAs("1");
await page.waitForFunction(() => document.querySelector("#toast")?.textContent?.includes("STL ready"), null, { timeout: 30000 });
console.log("export toast:", await page.textContent("#toast"));

const halfZip = page.waitForEvent("download", { timeout: 30000 });
await exportAs("2");
console.log("split download:", (await halfZip).suggestedFilename());
await page.waitForFunction(() => document.querySelector("#toast")?.textContent?.includes("parts ready (zip"), null, { timeout: 30000 });
console.log("split toast:", await page.textContent("#toast"));
const mouldZip = page.waitForEvent("download", { timeout: 30000 });
await exportAs("mould");
const mouldName = (await mouldZip).suggestedFilename();
check(mouldName.endsWith("-tpu-mould.zip"), `mould download named ${mouldName}`);
await page.waitForFunction(() => document.querySelector("#toast")?.textContent?.includes("TPU mould ready"), null, { timeout: 30000 });
console.log("mould toast:", await page.textContent("#toast"));
check((await page.textContent("#toast")).includes("try TPU mould – quadrants"), "halves toast does not suggest quadrants for an oversized part");
const quadZip = page.waitForEvent("download", { timeout: 30000 });
await exportAs("mould4");
const quadName = (await quadZip).suggestedFilename();
check(quadName.endsWith("-tpu-mould-quadrants.zip"), `quadrant mould download named ${quadName}`);
await page.waitForFunction(() => document.querySelector("#toast")?.textContent?.includes("4 core quarters + 4 quadrants"), null, { timeout: 30000 });
console.log("quadrant mould toast:", await page.textContent("#toast"));
check(!(await page.textContent("#toast")).includes("too big"), "quadrant toast reports a bed misfit");
// The dialog remembers the last type; Cancel downloads nothing.
await page.click("#export");
check(await page.isChecked('#export-dialog input[value="mould4"]'), "export dialog forgot the last type");
await page.click('#export-dialog button[value="cancel"]');
check(!(await page.isVisible("#export-dialog")), "export dialog stayed open after Cancel");

// Suggest tweaks: wait for a few candidates, then stop.
t0 = Date.now();
await page.getByRole("button", { name: "Suggest tweaks" }).click();
await page.waitForFunction(() => +(/· (\d+)\/\d+ ·/.exec(document.body.innerText)?.[1] ?? 0) >= 3, null, { timeout: 300000 });
const exploreText = await page.evaluate(() => [...document.querySelectorAll(".card")].find((c) => c.textContent.includes("Suggest tweaks"))?.innerText);
console.log("explore after", ((Date.now() - t0) / 1000).toFixed(1), "s:", exploreText?.split("\n").slice(0, 4).join(" | "));
await page.screenshot({ path: `${out}/02-explore-running.png` });
if (fullExplore) {
  await page.waitForFunction(() => document.body.innerText.includes("Confirming") || /Best \d+ quick/.test(document.body.innerText), null, { timeout: 1800000 });
  await page.waitForFunction(() => /Best \d+ quick/.test(document.body.innerText), null, { timeout: 1800000 });
  console.log("explore done in", ((Date.now() - t0) / 1000).toFixed(1), "s:", (await page.evaluate(() => /Best \d+ quick[^\n]*/.exec(document.body.innerText)?.[0])));
  await page.screenshot({ path: `${out}/02-explore-done.png` });
} else {
  await page.getByRole("button", { name: "Stop" }).click();
  await page.waitForFunction(() => document.body.innerText.includes("Stopped"), null, { timeout: 120000 });
}

// Saved designs.
await page.fill("#design-name", "Smoke test horn");
await page.press("#design-name", "Enter");
let toast = "";
if (!signedIn) {
  // Accounts are not public yet: no saved-design controls and no way to sign in from the studio.
  for (const id of ["save", "load", "delete-design"]) check(!(await page.isVisible(`#${id}`)), `#${id} shown while signed out`);
  const signInShown = await page.evaluate(() =>
    [...document.querySelectorAll("a, button")].filter((e) => /sign in|log in/i.test(e.textContent ?? "") && e.checkVisibility()).map((e) => e.textContent),
  );
  check(!signInShown.length, `sign-in prompts visible while signed out: ${signInShown}`);
  check(saved.size === 0, "saved while signed out");
  // The old /studio URL still opens the studio.
  await page.goto(`${base}/studio?mode=waveguide`);
  await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
} else {
  await page.click("#save");
  await page.waitForTimeout(500);
  toast = (await page.textContent("#toast")) ?? "";
  console.log("save toast:", toast);
}
if (signedIn && withDesigns) {
  check(saved.has("Smoke test horn"), "design not saved");
  const opts = await page.$$eval("#load option", (os) => os.map((o) => o.textContent));
  check(opts.includes("Smoke test horn"), `load options: ${opts}`);
  check(!(await page.isDisabled("#delete-design")), "delete disabled");
  await selectPreset(page, "Tritonia formula (Ath) 180×156");
  await page.waitForTimeout(400);
  await page.selectOption("#load", "Smoke test horn");
  await page.waitForTimeout(400);
  check((await page.inputValue("#design-name")) === "Smoke test horn", "load did not apply");
  await page.click("#delete-design");
  await page.waitForTimeout(500);
  check(!saved.has("Smoke test horn"), "design not deleted");
} else if (signedIn) {
  check(/unavailable/.test(toast) && /BLOB_READ_WRITE_TOKEN/.test(toast), `no-designs toast: ${toast}`);
}
await page.screenshot({ path: `${out}/03-saved.png` });

if (enclosure) {
  // Enclosure: cabinet BEM explains itself instead of failing.
  check(await page.isVisible("#kind-mode"), "design-family switch hidden with the enclosure flag");
  await page.click('#kind-mode button[data-kind="enclosure"]');
  await page.waitForTimeout(800);
  await selectPreset(page, "Closed 10 L");
  check((await page.inputValue("#design-name")) === "Closed 10 L", "did not load enclosure preset");
  console.log("box run note:", await page.evaluate(() => document.querySelector("#box-results .muted")?.textContent));
  await page.screenshot({ path: `${out}/04-enclosure.png` });
  check(await page.isDisabled("#export"), "export left enabled for an enclosure design");
} else {
  // Without the flag no way in: the switch is hidden, and ?mode= and design
  // links fall back to the waveguide modeller.
  check(!(await page.isVisible("#kind-mode")), "design-family switch shown without the enclosure flag");
  const box = await page.evaluate(() => btoa(JSON.stringify({ kind: "enclosure", name: "box" })));
  for (const url of [`${base}/?mode=enclosure`, `${base}/studio?mode=enclosure#d=${box}`]) {
    await page.goto(url);
    await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
    check((await page.getAttribute("body", "data-kind")) === "waveguide", `${url} opened ${await page.getAttribute("body", "data-kind")}`);
    check(/isn't available yet/.test((await page.textContent("#toast")) ?? ""), `no fallback toast for ${url}`);
  }
  await page.screenshot({ path: `${out}/04-enclosure-off.png` });
}

// The modeller picker (/start): the enclosure card only with the flag; the
// account control only when signed in.
await page.goto(`${base}/start`);
await page.waitForFunction(() => document.querySelector(".card")?.getAttribute("href") !== null, null, { timeout: 10000 });
await page.waitForTimeout(500);
check((await page.isVisible("#account")) === signedIn, `picker account control visible: ${await page.isVisible("#account")}`);
check((await page.isVisible("#enclosure-card")) === enclosure, `enclosure card visible: ${await page.isVisible("#enclosure-card")}`);
await page.screenshot({ path: `${out}/05-landing.png` });

console.log("errors:", errors.length ? errors : "none");
await browser.close();
server.close();
if (errors.length) process.exit(1);
