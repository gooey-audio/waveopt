// Headless contact sheet of generated speaker designs. The /design page
// renders it (same code as the browser), driven here through Vite and
// playwright-core with Chrome's software WebGL.
//
//   node scripts/design/sheet.mjs [--n 48] [--seed 7] [--wildness 0.4] [--scale fit|true]
//        [--tile 320] [--cols 8] [--from design.json] [--tiles] [-o runs/design/s7]
//
// --from takes an enclosure design (variations with its size, woofers and
// port locked), a style genome (variations of it) or a designs.json from an
// earlier run / the page's JSON export (re-render those designs as they are).
// Writes sheet.png, designs.json and, with --tiles, tiles/<id>.png.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const web = path.join(root, "web");
const require = createRequire(path.join(web, "package.json"));
const { chromium } = require("playwright-core");

const argv = process.argv.slice(2);
const opt = (name, dflt) => {
  const i = argv.findIndex((a) => a === `--${name}` || (name === "out" && a === "-o"));
  return i >= 0 ? argv[i + 1] : dflt;
};
const flag = (name) => argv.includes(`--${name}`);
if (flag("help") || flag("h")) {
  console.log(fs.readFileSync(fileURLToPath(import.meta.url), "utf8").split("\n").slice(0, 12).join("\n"));
  process.exit(0);
}
const n = +opt("n", 48);
const seed = +opt("seed", 1);
const wildness = +opt("wildness", 0.4);
const scale = opt("scale", "fit");
const tile = +opt("tile", 320);
const cols = opt("cols");
const from = opt("from");
const out = path.resolve(opt("out", path.join(root, "runs", "design", `s${seed}`)));
fs.mkdirSync(out, { recursive: true });

let input = null;
if (from) {
  input = JSON.parse(fs.readFileSync(from, "utf8"));
  // A designs.json from this script: re-render its genomes.
  if (Array.isArray(input.designs) && input.designs[0]?.genome) input = { designs: input.designs.map((d) => d.genome) };
}

const vitePkg = require.resolve("vite/package.json");
const { createServer } = await import(pathToFileURL(path.join(path.dirname(vitePkg), "dist/node/index.js")).href);
const server = await createServer({ root: web, configFile: path.join(web, "vite.config.ts"), logLevel: "error", server: { port: 0, host: "127.0.0.1" } });
await server.listen();
const url = server.resolvedUrls.local[0].replace(/\/$/, "");

const defaultChrome = process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "/usr/bin/google-chrome";
const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? defaultChrome,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
if (input) await page.addInitScript((d) => (window.__designInput = d), input);
const q = new URLSearchParams({ headless: "1", n: String(n), seed: String(seed), w: String(wildness), scale, tile: String(tile) });
if (cols) q.set("cols", cols);
if (flag("tiles")) q.set("tiles", "1");
const t0 = Date.now();
try {
  await page.goto(`${url}/design?${q}`);
  await page.waitForFunction(() => window.__sheet, null, { timeout: 15 * 60 * 1000, polling: 500 });
  const sheet = await page.evaluate(() => window.__sheet);
  if (sheet.error) throw new Error(sheet.error);
  fs.writeFileSync(path.join(out, "sheet.png"), Buffer.from(sheet.png.split(",")[1], "base64"));
  fs.writeFileSync(path.join(out, "designs.json"), JSON.stringify({ seed, wildness, scale, designs: sheet.designs }, null, 1));
  if (sheet.tiles.length) {
    fs.mkdirSync(path.join(out, "tiles"), { recursive: true });
    sheet.tiles.forEach((d, i) => fs.writeFileSync(path.join(out, "tiles", `${sheet.designs[i].id}.png`), Buffer.from(d.split(",")[1], "base64")));
  }
  console.log(`wrote ${path.relative(process.cwd(), path.join(out, "sheet.png"))} (${sheet.designs.length} designs, ${((Date.now() - t0) / 1000).toFixed(1)} s)`);
} finally {
  await browser.close();
  await server.close();
}
if (errors.length) {
  console.error(errors.join("\n"));
  process.exitCode = 1;
}
