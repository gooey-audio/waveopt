// Headless smoke test of enclosure mode: switch mode, pick presets, drag
// the box size and check the linked volume / tuning / port fit,
// optionally run the BEM cabinet model and upload a cabinet, save
// screenshots. --no-server skips the server-side BEM mesh view (Vite dev).
//   node tests/box_smoke.mjs [url] [--simulate] [--upload] [--no-server] [--backend rust] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const simulate = args.includes("--simulate");
const doUpload = args.includes("--upload");
const server = !args.includes("--no-server");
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
// The checks below type and read metric values; the studio defaults to inches.
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
// Without the studio server the /api probes fail through the Vite proxy.
page.on("console", (m) => m.type() === "error" && !(!server && m.text().startsWith("Failed to load resource")) && errors.push(m.text()));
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

// The net volume follows the cabinet: drag the depth up, Vb grows and Fb drops.
const openGroups = () => page.evaluate(() => document.querySelectorAll("#params details").forEach((d) => (d.open = true)));
await openGroups();
const row = (label) => page.locator("#params .param:not([hidden])", { has: page.locator(`label:text-is("${label}")`) }).first();
const studio = (f) => page.evaluate(f);
const setNum = async (label, v) => {
  await row(label).scrollIntoViewIfNeeded();
  await row(label).locator("input[type=number]").fill(String(v));
  await row(label).locator("input[type=number]").press("Enter");
  await page.waitForTimeout(400);
};
check((await row("Net volume").locator("input").count()) === 0, "net volume is a read-only readout");
const fb0 = await studio(() => window.__studio.lem.derived.fb);
const vb0 = await studio(() => window.__studio.design.box.vb);
const slider = row("Depth").locator("input[type=range]");
await slider.scrollIntoViewIfNeeded();
const box = await slider.boundingBox();
const x0 = box.x + box.width * ((360 - 100) / 900);
await page.mouse.move(x0, box.y + box.height / 2);
await page.mouse.down();
for (let i = 0; i < 10; i++) await page.mouse.move(x0 + i * 6, box.y + box.height / 2);
await page.mouse.up();
await page.waitForTimeout(500);
const fb1 = await studio(() => window.__studio.lem.derived.fb);
const vb1 = await studio(() => window.__studio.design.box.vb);
console.log(`Vb ${vb0.toFixed(2)} → ${vb1.toFixed(2)} L: Fb ${fb0.toFixed(2)} → ${fb1.toFixed(2)} Hz`);
check(vb1 > vb0 + 0.5, "a deeper cabinet raises the net volume");
check(fb1 < fb0 - 0.5, "and lowers Fb");
check((await row("Net volume").locator("output").textContent()).startsWith(vb1.toFixed(1)), "readout shows the new net volume");

// Port size and tuning are linked.
const len0 = await studio(() => window.__studio.design.box.port.length);
await setNum("Diameter", 60);
const fb2 = await studio(() => window.__studio.lem.derived.fb);
check(fb2 > fb1 + 1 && (await studio(() => window.__studio.design.box.port.length)) === len0, `a wider port raises Fb (${fb1.toFixed(1)} → ${fb2.toFixed(1)} Hz)`);
await setNum("Fb", 35);
const fb3 = await studio(() => window.__studio.lem.derived.fb);
const len3 = await studio(() => window.__studio.design.box.port.length);
check(Math.abs(fb3 - 35) < 0.05 && len3 > len0, `setting Fb lengthens the port (${len0.toFixed(0)} → ${len3.toFixed(0)} mm, Fb ${fb3.toFixed(2)})`);

// Ports must fit on the baffle.
await setNum("Port height", -700);
const py = await studio(() => window.__studio.design.cabinet.port_y);
const pyMax = await studio(() => 0.5 * window.__studio.design.cabinet.height - window.__studio.design.cabinet.wall - 30);
check(Math.abs(py + pyMax) < 1e-6, `port height is kept inside the walls (${py.toFixed(0)} mm)`);
await setNum("Count", 6);
const err = await page.locator("#view-error").textContent();
check(!(await page.locator("#view-error").isHidden()) && err.includes("6 ports"), `six ports do not fit: "${err}"`);
await page.screenshot({ path: `${out}/box-02-ports-dont-fit.png` });
await setNum("Count", 1);
check(await page.locator("#view-error").isHidden(), "one port fits again");
await page.check("#clip");
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/box-02-section.png` });
await page.uncheck("#clip");

const paths = await page.locator("#box-results .card").nth(2).locator("svg path").count();
check(paths >= 3, `SPL chart has ${paths} paths`);
await page.screenshot({ path: `${out}/box-02-dragged.png` });

// Narrow window: the toolbar stays inside the viewport.
await page.setViewportSize({ width: 1150, height: 900 });
await page.waitForTimeout(500);
const [tb, vp] = await page.evaluate(() => [".view-toolbar", ".viewport-wrap"].map((s) => document.querySelector(s).getBoundingClientRect().right));
check(tb <= vp + 0.5, `toolbar right edge ${tb.toFixed(0)} within the viewport ${vp.toFixed(0)}`);
await page.screenshot({ path: `${out}/box-02-narrow.png` });
await page.setViewportSize({ width: 1680, height: 1000 });
await page.waitForTimeout(300);

// Drag the driver (slot 0) in the sketch; sync mirrors it into cabinet.driver_y.
const y0 = await page.evaluate(() => window.__studio.design.drivers[0].y);
const cone = page.locator(".box-sketch circle.handle").first();
const cb = await cone.boundingBox();
await page.mouse.move(cb.x + cb.width / 2, cb.y + cb.height / 2);
await page.mouse.down();
for (let i = 1; i <= 6; i++) await page.mouse.move(cb.x + cb.width / 2, cb.y + cb.height / 2 - i * 4);
await page.mouse.up();
await page.waitForTimeout(400);
const [y1, mirror] = await page.evaluate(() => [window.__studio.design.drivers[0].y, window.__studio.design.cabinet.driver_y]);
check(y1 > y0, `sketch drag moved the driver up (${y0} → ${y1} mm)`);
check(mirror === y1, `cabinet.driver_y mirrors slot 0 (${mirror} vs ${y1} mm)`);

if (server) {
  await page.click('#workspace [data-workspace="analysis"]');
  await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("cabinet BEM"), null, { timeout: 120000 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/box-03-bem-mesh.png` });
  await page.click('#workspace [data-workspace="design"]');
}

if (simulate) {
  await page.click('#workspace [data-workspace="analysis"]');
  if (backend) {
    await page.waitForFunction((b) => [...document.querySelectorAll("#box-run .run-row select option")].some((o) => o.value === b), backend, { timeout: 30000 });
    await page.selectOption("#box-run .run-row select:nth-of-type(2)", backend);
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
  await page.click('#workspace [data-workspace="design"]');
  await openGroups();
  await page.locator('#params select:has(option[value="upload"])').selectOption("upload");
  await page.setInputFiles(".dropzone input[type=file]", path.join(here, "fixtures", "box.stl"));
  await page.waitForFunction(() => document.querySelectorAll(".chip").length >= 2, null, { timeout: 120000 });
  // Larger opening = cone, smaller = port.
  await page.locator(".chip").nth(0).locator("button", { hasText: "cone" }).click();
  await page.locator(".chip").nth(1).locator("button", { hasText: "port" }).click();
  await page.waitForTimeout(800);
  const n = await page.evaluate(() => window.__studio.design.cabinet.radiators.length);
  check(n === 2, "placed cone and port from the suggestions");
  await page.locator("#designer").evaluate((e) => (e.scrollTop = e.scrollHeight));
  await page.screenshot({ path: `${out}/box-06-upload.png` });
  if (simulate) {
    await page.click('#workspace [data-workspace="analysis"]');
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.waitForFunction(() => window.__studio.boxResults.bemRun?.analysis && window.__studio.lem?.spl_bem, null, { timeout: 900000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${out}/box-07-upload-bem.png` });
  }
}

await page.click('#workspace [data-workspace="design"]');
await page.click('#kind-mode button[data-kind="waveguide"]');
await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("tris") && window.__studio.design.kind !== "enclosure", null, { timeout: 30000 });
const back = await page.waitForFunction(() => document.querySelectorAll("#profile svg").length >= 2 && !document.querySelector("#profile .sketch-info"), null, { timeout: 15000 }).then(() => true, () => false);
check(back, "waveguide profile editor is back");
console.log("errors:", errors.length ? errors : "none");
if (errors.length) process.exitCode = 1;
await browser.close();
