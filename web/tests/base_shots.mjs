// Screenshots for the slim-mount / base / preset work (not part of CI).
//   node tests/base_shots.mjs [url] [--out dir] [--mounts]
// --mounts only shoots the cabinet mounts (stand, box, brackets).
import { selectPreset } from "./select_preset.mjs";
import { chromium } from "playwright-core";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/shots";
fs.mkdirSync(out, { recursive: true });

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/usr/bin/google-chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
// The checks below type and read metric values; the studio defaults to inches.
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(url);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });

const settle = () => page.waitForTimeout(1500);
async function preset(name) {
  await selectPreset(page, name);
  await settle();
}
async function select(label, value) {
  const row = page.locator(".param.select").filter({ has: page.locator("label", { hasText: new RegExp(`^${label}$`) }) }).first();
  await row.locator("select").selectOption(value);
  await settle();
}
async function range(label, value) {
  const row = page.locator(".param.range").filter({ has: page.locator("label", { hasText: new RegExp(`^${label}$`) }) }).first();
  const num = row.locator("input[type=number]");
  await num.fill(String(value));
  await num.press("Enter");
  await settle();
}
/** Camera direction from the part centre (x, y, z), then render. */
async function view(dir) {
  await page.evaluate((dir) => {
    const v = window.__studio.viewer;
    const t = v.controls.target;
    const r = v.camera.position.distanceTo(t);
    const n = Math.hypot(...dir);
    v.camera.position.set(t.x + (dir[0] / n) * r, t.y + (dir[1] / n) * r, t.z + (dir[2] / n) * r);
    v.controls.update();
    v.needsRender = true;
  }, dir);
  await page.waitForTimeout(600);
}
const shot = async (name) => {
  await page.locator("#viewport").screenshot({ path: `${out}/${name}.png` }).catch(() => page.screenshot({ path: `${out}/${name}.png` }));
};

await page.locator("details.group summary", { hasText: "Printing" }).click();
const side = [1, -0.35, -0.25];

/** Cradle stand, box block and steel brackets, each from the side and from behind. */
async function mounts() {
  const back = [0.8, 0.25, -1];
  await preset("Round deep · cradle stand");
  await view(side);
  await shot("mount-stand-side");
  await view(back);
  await shot("mount-stand-rear");
  await preset("Biradial · box");
  await view([0.6, 0.3, 1]);
  await shot("mount-box-front");
  await view(back);
  await shot("mount-box-rear");
  await preset("Tritonia-like · tuned");
  await select("Base", "brackets");
  await view(side);
  await shot("mount-brackets-side");
  await view(back);
  await shot("mount-brackets-rear");
  await page.locator(".bracket-drawing").screenshot({ path: `${out}/mount-brackets-drawing.png` });
  await page.screenshot({ path: `${out}/mount-brackets-panel.png` });
}
if (args.includes("--mounts")) {
  await mounts();
  console.log("errors:", errors.length ? errors : "none");
  await browser.close();
  process.exit(0);
}
const rear = [0.9, -0.5, -1];
await preset("Elliptical shallow · SEOS-like");
await range("Max overhang", 45);
await view(rear);
await shot("rear-45deg-old-body");
await range("Max overhang", 90);
await view(rear);
await shot("rear-90deg-slim-shell");
await page.screenshot({ path: `${out}/printing-panel.png` });

await preset("Tritonia-like · tuned");
for (const base of ["flat", "plinth", "legs"]) {
  await select("Base", base);
  await view(side);
  await shot(`base-${base}`);
}
await select("Base", "none");

for (const name of ["Biradial · flat bottom", "Round deep · JMLC-like", "Elliptical shallow · SEOS-like", "Narrow PA 60°×40°", "C4 · Square Twister", "C4 · Cross Ribs"]) {
  await preset(name);
  await view([0.35, 0.3, 1]);
  await shot(`preset-${name.replace(/[^A-Za-z0-9]+/g, "-").replace(/-+$/, "")}`);
}
await preset("Biradial · flat bottom");
await view(side);
await shot("preset-Biradial-flat-bottom-side");
await mounts();
console.log("errors:", errors.length ? errors : "none");
await browser.close();
