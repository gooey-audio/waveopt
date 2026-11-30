// Headless smoke test of the experimental CAD view (docs/cad.md) against a running studio:
// Print vs CAD for the DE250 round fixture, a depth edit, the script round trip with a
// hand-added flange tab, undo/redo, STEP, a failing build, and a preset change.
//   node tests/cad_smoke.mjs [url] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:8765/studio";
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/cad-smoke";
fs.mkdirSync(out, { recursive: true });
const design = JSON.parse(fs.readFileSync(new URL("../../examples/designs/de250-validation-round130.json", import.meta.url), "utf8"));
const hash = Buffer.from(JSON.stringify(design)).toString("base64");

const browser = await chromium.launch({
  executablePath: process.env.CHROME,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
const log = (...a) => console.log(...a);
const check = (cond, msg) => {
  if (!cond) {
    console.error("FAIL:", msg);
    process.exitCode = 1;
  } else log("ok:", msg);
};

await page.goto(`${url}?mode=waveguide#d=${hash}`);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 90000 });
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/01-print.png` });

const status = () => page.evaluate(() => document.querySelector(".cad-panel .cad-status")?.textContent ?? "");
const source = () => page.evaluate(() => window.__studio.cad.doc?.source ?? "");
let seen = 0;
/** Wait for a successful build newer than the last one seen (`fresh`), or any shown build. */
async function waitBuilt(fresh = true, ms = 120000) {
  await page.waitForFunction(
    (after) => {
      const s = document.querySelector(".cad-panel .cad-status");
      return s?.classList.contains("ok") && +(s.textContent.match(/Revision (\d+)/)?.[1] ?? 0) > after;
    },
    fresh ? seen : -1,
    { timeout: ms },
  );
  const st = await status();
  seen = Math.max(seen, +(st.match(/Revision (\d+)/)?.[1] ?? 0));
  return st;
}
/** Set a numeric parameter by its row label, as typing in the number field does. */
async function setParam(label, value) {
  await page.evaluate(
    ([label, value]) => {
      const row = [...document.querySelectorAll("#params .param.range")].find((r) => r.querySelector("label")?.firstChild?.textContent?.trim() === label);
      if (!row) throw new Error(`no param row ${label}`);
      const num = row.querySelector("input[type=number]");
      num.value = String(value);
      num.dispatchEvent(new Event("change"));
    },
    [label, value],
  );
}

await page.click('#view-mode button[data-mode="cad"]');
const t0 = Date.now();
let st = await waitBuilt();
log("CAD build:", st, `(${Date.now() - t0} ms in the UI)`);
check(/160\.0 × 160\.0 × 54\.0 mm/.test(st), "CAD solid is 160 × 160 × 54 mm like the print body");
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/02-cad.png` });

await setParam("Depth", 50);
st = await waitBuilt();
log("after depth 50:", st);
check(/× 58\.0 mm/.test(st), "depth 50 rebuilds to 58 mm overall");
check((await source()).includes("  depth: 50,\n"), "script literal follows the depth edit");
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/03-cad-depth50.png` });

// Download the script.
const [dl] = await Promise.all([page.waitForEvent("download"), page.click(".cad-actions button:text('Download script')")]);
const scriptPath = `${out}/${dl.suggestedFilename()}`;
await dl.saveAs(scriptPath);
const downloaded = fs.readFileSync(scriptPath, "utf8");
check(downloaded.includes("export const waveopt = {") && downloaded.includes('"depth": 50'), "downloaded script carries the design snapshot");

// "Gooey Studio" edit: an asymmetric tab on the +X edge of the flange.
const tab = `  body = body.cut(replicad.makeBox([p.mouthDiameter / 2 + p.faceMargin - 6, -5, p.depth - 3], [p.mouthDiameter / 2 + p.faceMargin + 1, 5, p.depth + 1])); // hand-added notch\n  return body;\n}`;
const edited = downloaded.replace("  return body;\n}", tab);
check(edited !== downloaded, "manual feature added to the script");
fs.writeFileSync(`${out}/edited.js`, edited);
await page.setInputFiles("input[type=file][accept^='.js']", `${out}/edited.js`);
st = await waitBuilt();
const prov = await page.evaluate(() => document.querySelector(".cad-panel .cad-prov")?.textContent ?? "");
log("edited script:", st, "|", prov);
check(prov.startsWith("Custom CAD"), "edited builder is identified as custom CAD");
const faces1 = +st.match(/(\d+) faces/)[1];
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/04-custom-notch.png` });

await setParam("Depth", 52);
st = await waitBuilt();
log("custom + depth 52:", st);
const src52 = await source();
check(src52.includes("  depth: 52,\n") && src52.includes("// hand-added notch"), "depth edit keeps the hand-added feature in the source");
check(+st.match(/(\d+) faces/)[1] === faces1, "rebuilt custom solid keeps its extra faces");
check(/× 60\.0 mm/.test(st), "custom part rebuilt at depth 52");
await page.screenshot({ path: `${out}/05-custom-depth52.png` });

// Undo / redo restore the design and the script together.
await page.click("#undo");
await page.waitForTimeout(300);
const undone = await page.evaluate(() => [window.__studio.design.depth, window.__studio.cad.doc?.source.includes("  depth: 50,\n")]);
check(undone[0] === 50 && undone[1], "undo restores depth 50 in design and script");
await waitBuilt(false);
await page.click("#redo");
await page.waitForTimeout(300);
const redone = await page.evaluate(() => [window.__studio.design.depth, window.__studio.cad.doc?.source.includes("// hand-added notch")]);
check(redone[0] === 52 && redone[1], "redo restores depth 52 and the custom script");
await waitBuilt(false);

// STEP of this revision.
const [stepDl] = await Promise.all([page.waitForEvent("download", { timeout: 120000 }), page.click(".cad-actions button:text('STEP')")]);
await stepDl.saveAs(`${out}/${stepDl.suggestedFilename()}`);
const stepText = fs.readFileSync(`${out}/${stepDl.suggestedFilename()}`, "utf8");
check(stepText.startsWith("ISO-10303-21"), `STEP downloaded (${(stepText.length / 1024).toFixed(0)} KB)`);
const [stlDl] = await Promise.all([page.waitForEvent("download"), page.click(".cad-actions button:text('STL')")]);
await stlDl.saveAs(`${out}/${stlDl.suggestedFilename()}`);

// A failing build keeps the last solid, marked stale.
const broken = edited.replace("  return body;\n}", "  throw new Error('deliberate failure');\n}");
fs.writeFileSync(`${out}/broken.js`, broken);
await page.setInputFiles("input[type=file][accept^='.js']", `${out}/broken.js`);
await page.waitForFunction(() => document.querySelector(".cad-panel .cad-status")?.classList.contains("err"), null, { timeout: 120000 });
st = await status();
log("failing build:", st);
check(/deliberate failure/.test(st) && /stale/.test(st), "failing build shows the error and the stale solid");
await page.screenshot({ path: `${out}/06-failed-stale.png` });

// A syntax error points at its line and keeps the text.
fs.writeFileSync(`${out}/syntax.js`, edited.replace("export function main(replicad, p) {", "export function main(replicad, p) {{"));
await page.setInputFiles("input[type=file][accept^='.js']", `${out}/syntax.js`);
await page.waitForTimeout(500);
st = await status();
log("syntax error:", st);
check(/syntax error \(line \d+:\d+\)/.test(st), "syntax error points at its location");

// Unlinking the mouth: oval is reported by field, never replaced by a circle.
await page.setInputFiles("input[type=file][accept^='.js']", `${out}/edited.js`);
await waitBuilt(false); // a cache hit: shows the earlier revision of edited.js
await page.evaluate(() => {
  const s = window.__studio;
  s.design.rim.height = 110;
});
await page.click("#view-mode button[data-mode='print']");
await page.click("#view-mode button[data-mode='cad']");
await page.waitForTimeout(800);
const warn = await page.evaluate(() => document.querySelector(".cad-panel .cad-status.warn")?.textContent ?? "");
log("oval:", warn);
check(/rim\.height/.test(warn), "unequal mouth width/height is reported by field");
await page.evaluate(() => (window.__studio.design.rim.height = 130));

// Preset change: the custom script is set aside, not attached to the preset.
await page.selectOption("#preset", { index: 1 });
await page.waitForTimeout(800);
const after = await page.evaluate(() => ({ doc: window.__studio.cad.doc?.source.includes("hand-added") ?? false, recover: !!localStorage.getItem("waveopt.cad.recover") }));
check(!after.doc && after.recover, "preset change sets the custom script aside (recoverable)");
await page.screenshot({ path: `${out}/07-preset.png` });

check(errors.length === 0, `no page errors${errors.length ? `: ${errors.join(" | ")}` : ""}`);
await browser.close();
