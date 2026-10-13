// Screenshots of the C4 gallery: the page header and one per design card.
//   node scripts/dev/c4_shots.mjs [.context/c4] [--sel section.step]
import { createRequire } from "node:module";
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const { chromium } = createRequire(path.join(root, "web/package.json"))("playwright-core");
const args = process.argv.slice(2);
const selAt = args.indexOf("--sel");
const sel = selAt >= 0 ? args.splice(selAt, 2)[1] : "section.card";
const dir = path.resolve(args[0] ?? path.join(root, ".context/c4"));
const out = path.join(dir, "shots");
fs.mkdirSync(out, { recursive: true });

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/usr/bin/google-chrome",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1.5, colorScheme: "light" });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
await page.goto(pathToFileURL(path.join(dir, "index.html")).href);
await page.waitForFunction(() => window.__ready, null, { timeout: 60000 });
await page.locator("header").screenshot({ path: path.join(out, "00-overview.png") });
const cards = page.locator(sel);
const n = await cards.count();
for (let i = 0; i < n; i++) {
  const card = cards.nth(i);
  await card.scrollIntoViewIfNeeded();
  await page.waitForFunction(([s, k]) => document.querySelectorAll(s)[k].querySelector("canvas"), [sel, i], { timeout: 30000 });
  await page.waitForTimeout(1200);
  const id = (await card.getAttribute("id")) ?? "step";
  const file = path.join(out, `${String(i + 1).padStart(2, "0")}-${id}.png`);
  await card.screenshot({ path: file });
  console.log("wrote", file);
}
await browser.close();
if (errors.length) {
  console.error(errors.join("\n"));
  process.exit(1);
}
