// Headless smoke test of /design: render a sheet, breed from two tiles,
// open the editor and change a gene, hand the design to the Enclosure
// modeller, and come back through "Style ↗" with the style and locks kept.
// Starts its own Vite server unless a URL is given.
//   node tests/design_smoke.mjs [http://127.0.0.1:5173] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : path.join(here, "../../.context/shots");
fs.mkdirSync(out, { recursive: true });
let base = args.find((a) => a.startsWith("http"));
let server = null;
if (!base) {
  const { createServer } = await import("vite");
  server = await createServer({ root: path.join(here, ".."), logLevel: "error", server: { port: 0, host: "127.0.0.1" } });
  await server.listen();
  base = server.resolvedUrls.local[0].replace(/\/$/, "");
}
const defaultChrome = process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "/usr/bin/google-chrome";
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? defaultChrome,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
// Without the studio server the /api probes fail through the Vite proxy.
page.on("console", (m) => m.type() === "error" && !m.text().startsWith("Failed to load resource") && errors.push(m.text()));
const check = (ok, msg) => {
  if (!ok) {
    console.error("FAIL:", msg);
    process.exitCode = 1;
  } else console.log("ok:", msg);
};
const rendered = () => page.waitForFunction(() => /designs ·/.test(document.querySelector("#sheet-status")?.textContent ?? ""), null, { timeout: 180000 });

try {
  await page.goto(`${base}/design#s=7&n=24&w=0.4`);
  await rendered();
  check((await page.locator("#grid .tile canvas").count()) === 24, "sheet renders 24 tiles");
  await page.screenshot({ path: `${out}/design-01-sheet.png` });

  const seeds = await page.evaluate(() => window.__design.sheet.map((g) => g.seed));
  await page.locator("#grid .tile").nth(0).click({ position: { x: 40, y: 40 } });
  await page.locator("#grid .tile").nth(3).click({ position: { x: 40, y: 40 } });
  check((await page.textContent("#breed")).includes("2"), "two tiles selected");
  await page.click("#breed");
  await rendered();
  const gen2 = await page.evaluate(() => window.__design.sheet.map((g) => g.seed));
  check(gen2[0] === seeds[0] && gen2[1] === seeds[3] && gen2.length === 24, "bred sheet keeps the parents first");
  check((await page.locator("#history button").count()) === 2, "history shows two generations");
  await page.screenshot({ path: `${out}/design-02-gen2.png` });

  await page.locator("#grid .tile").nth(5).dblclick({ position: { x: 40, y: 40 } });
  await page.waitForFunction(() => window.__design.editing && document.querySelector("#edit-viewport canvas"), null, { timeout: 30000 });
  const archetype = page.locator('#genes .gene:has(label:text-is("Form")) select');
  await archetype.selectOption({ label: "Lute" });
  await page.waitForTimeout(800);
  check(await page.evaluate(() => window.__design.editing.form.archetype === "lute"), "editor changes the form");
  await page.screenshot({ path: `${out}/design-03-editor.png` });
  const edited = await page.evaluate(() => window.__design.editing);

  await page.click("#to-studio");
  await page.waitForFunction(() => window.__studio?.design?.kind === "enclosure" && window.__studio.lem?.derived, null, { timeout: 60000 });
  await page.waitForTimeout(800);
  const st = await page.evaluate(() => window.__studio.design);
  check(st.style?.form?.archetype === "lute" && st.style.seed === edited.seed, "studio design carries the style");
  check(Math.abs(st.cabinet.height - edited.form.height) <= 1, `studio cabinet height ${st.cabinet.height} = form height ${edited.form.height}`);
  check(st.drivers.length >= 1 && st.box.vb > 0, `studio solved ${st.drivers.length} woofer(s) in ${st.box.vb.toFixed(1)} L`);
  await page.screenshot({ path: `${out}/design-04-studio.png` });

  await page.click("#style-design");
  await page.waitForFunction(() => window.__design?.editing, null, { timeout: 30000 });
  await rendered();
  const back = await page.evaluate(() => window.__design.editing);
  check(back.form.archetype === "lute" && back.materials.body === edited.materials.body, "style comes back from the studio");
  check(back.locks.includes("form.width") && back.locks.includes("layout.woofer_d"), "acoustic genes are locked");
  check(back.origin?.kind === "enclosure", "origin enclosure recorded");
  await page.screenshot({ path: `${out}/design-05-back.png` });
  await page.click('#view-tabs button[data-view="sheet"]');
  await page.waitForTimeout(500);
  const varied = await page.evaluate(() => window.__design.sheet);
  check(varied.every((g) => g.form.width === back.form.width && g.form.height === back.form.height), "variations keep the locked size");
  await page.screenshot({ path: `${out}/design-06-variations.png` });

  // Hosted, without the design flag: no links to the page, and the page itself sends you home.
  const hosted = await browser.newPage();
  const asAccount = (flags) =>
    hosted.route("**/api/**", (r) => {
      const u = new URL(r.request().url());
      if (u.pathname === "/api/health") return r.fulfill({ json: { ok: true, hosted: true, features: ["accounts", "designs", "export"] } });
      if (u.pathname === "/api/me") return r.fulfill({ json: { user: flags ? { email: "brian@brianhurlow.com", name: "Brian", picture: null } : null, flags: flags ?? [] } });
      return r.fulfill({ status: 404, json: {} });
    });
  await asAccount(null);
  await hosted.goto(`${base}/start`);
  await hosted.waitForTimeout(800);
  check(await hosted.evaluate(() => document.getElementById("design-link").hidden && document.getElementById("design-nav").hidden), "hosted, signed out: the picker hides the design links");
  await hosted.goto(`${base}/design#s=7`);
  await hosted.waitForURL((u) => u.pathname === "/", { timeout: 15000 });
  check(true, "hosted, no flag: /design goes back to the home page (the studio)");
  await hosted.unroute("**/api/**");
  await asAccount(["design", "enclosure"]);
  await hosted.goto(`${base}/start`);
  await hosted.waitForTimeout(800);
  check(await hosted.evaluate(() => !document.getElementById("design-link").hidden), "hosted, design flag: the picker shows the design link");
} finally {
  await browser.close();
  await server?.close();
}
if (errors.length) {
  console.error("page errors:\n" + errors.join("\n"));
  process.exitCode = 1;
}
