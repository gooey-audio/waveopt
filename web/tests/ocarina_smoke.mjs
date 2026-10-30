// Headless smoke test of ocarina mode: presets, Auto-tune, hole count,
// the manifold print solid and STL export, and mic calibration with a fake
// oscillator microphone. --simulate also runs a quick BEM verification.
//   node tests/ocarina_smoke.mjs [url] [--simulate] [--out dir]
import { chromium } from "playwright-core";
import fs from "node:fs";

const args = process.argv.slice(2);
const url = args.find((a) => a.startsWith("http")) ?? "http://127.0.0.1:5173/studio?mode=ocarina";
const simulate = args.includes("--simulate");
const outIdx = args.indexOf("--out");
const out = outIdx >= 0 ? args[outIdx + 1] : "../.context/shots";
fs.mkdirSync(out, { recursive: true });
const defaultChrome = process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "/usr/bin/google-chrome";

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? defaultChrome,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox", "--autoplay-policy=no-user-gesture-required"],
});
const ctx = await browser.newContext({ viewport: { width: 1680, height: 1000 }, acceptDownloads: true });
// Fake microphone: an oscillator whose pitch the test sets via window.__fakeHz.
await ctx.addInitScript(() => {
  window.__fakeHz = 440;
  navigator.mediaDevices.getUserMedia = async () => {
    const ac = new AudioContext();
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    gain.gain.value = 0.3;
    osc.type = "triangle";
    osc.connect(gain);
    const dest = ac.createMediaStreamDestination();
    gain.connect(dest);
    osc.start();
    setInterval(() => osc.frequency.setValueAtTime(window.__fakeHz, ac.currentTime), 20);
    return dest.stream;
  };
});
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => m.type() === "error" && !m.text().startsWith("Failed to load resource") && errors.push(m.text()));
const check = (ok, msg) => {
  if (!ok) {
    console.error("FAIL:", msg);
    process.exitCode = 1;
  } else console.log("ok:", msg);
};
const studio = (f, a) => page.evaluate(f, a);
const pred = () => studio(() => window.__studio.ocarina.panel.pred);

await page.goto(url);
await page.waitForFunction(() => window.__studio && document.querySelector("#mesh-info")?.textContent?.includes("tris"), null, { timeout: 60000 });
check(await studio(() => window.__studio.design.kind === "ocarina"), "opened in ocarina mode");
await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("print solid"), null, { timeout: 30000 });
check(true, "print solid built with manifold");
await page.waitForTimeout(400);
await page.screenshot({ path: `${out}/ocarina-01-pendant.png` });
const p0 = await pred();
check(p0.notes.length === 8 && p0.notes[0].note === "C5", `English 4-hole preset: ${p0.notes.map((n) => n.note).join(" ")}`);
check(p0.max_error < 16, `preset arrives tuned (worst ${p0.max_error.toFixed(1)} c)`);

// Detune by growing the body, then Auto-tune it back.
await studio(() => document.querySelectorAll("#params details").forEach((d) => (d.open = true)));
const row = (label) => page.locator("#params .param:not([hidden])", { has: page.locator(`label:text-is("${label}")`) }).first();
const setNum = async (label, v) => {
  await row(label).scrollIntoViewIfNeeded();
  const inp = row(label).locator('input[type="number"]');
  await inp.fill(String(v));
  await inp.dispatchEvent("change");
  await page.waitForTimeout(150);
};
await setNum("Size", 1.3);
const p1 = await pred();
check(p1.notes[0].cents < -100, `bigger body plays flat (${p1.notes[0].cents.toFixed(0)} c)`);
await page.click("text=Auto-tune");
await page.waitForTimeout(300);
const p2 = await pred();
check(p2.max_error < 16, `Auto-tune restores pitch (worst ${p2.max_error.toFixed(1)} c)`);

// Modes: the English 4-hole chart follows the scale.
for (const [mode, note] of [["lydian", "F#5"], ["mixolydian", "Bb5"]]) {
  await row("Scale").locator("select").selectOption(mode);
  await page.click("text=Auto-tune");
  await page.waitForTimeout(300);
  const pm = await pred();
  check(pm.notes.some((n) => n.note === note) && pm.max_error < 16, `${mode}: ${pm.notes.map((n) => n.note).join(" ")} (worst ${pm.max_error.toFixed(1)} c)`);
  if (mode === "lydian") await page.screenshot({ path: `${out}/ocarina-01b-lydian.png` });
}
await row("Scale").locator("select").selectOption("major");

// Six holes, two of them thumbs, one hole per note.
await row("Fingering").locator("select").selectOption("linear");
await setNum("Count", 6);
await setNum("Thumb holes", 2);
check(await studio(() => window.__studio.design.holes.length === 6 && window.__studio.design.holes.filter((h) => h.face === "back").length === 2), "6 holes, 2 on the back");
check((await page.locator('#params label:text-matches("^6 .*⌀")').count()) === 1, "panel shows a row per hole");
await page.click("text=Auto-tune");
await page.waitForTimeout(300);
const p3 = await pred();
const msg3 = await page.locator("#ocarina-results .card").first().locator(".muted").first().textContent();
check(p3.notes.length === 7 && p3.max_error < 10, `6-hole linear tuned (${p3.notes.length} notes, worst ${p3.max_error.toFixed(1)} c; ${msg3})`);

// Inline preset and export.
await page.selectOption("#preset", { label: "Inline 7-hole" });
await page.waitForFunction(() => document.querySelector("#mesh-info")?.textContent?.includes("print solid"), null, { timeout: 30000 });
await page.waitForTimeout(400);
await page.screenshot({ path: `${out}/ocarina-02-inline.png` });
const [download] = await Promise.all([page.waitForEvent("download"), page.click("#export")]);
const stl = `${out}/ocarina-inline.stl`;
await download.saveAs(stl);
const size = fs.statSync(stl).size;
const tris = new DataView(fs.readFileSync(stl).buffer).getUint32(80, true);
check(size === 84 + 50 * tris && tris > 1000, `STL exported (${tris} triangles)`);

// Calibrate: the "print" plays every note 30 cents sharp; fit and retune.
await page.click("text=Start mic");
const notes = (await pred()).notes;
for (let k = 0; k < notes.length; k++) {
  await studio((hz) => (window.__fakeHz = hz), notes[k].hz * 2 ** (30 / 1200));
  await page.waitForFunction((k) => window.__studio.design.calibration.measurements.some((m) => m.fingering === k), k, { timeout: 8000 }).catch(() => {});
}
const meas = await studio(() => window.__studio.design.calibration.measurements);
check(meas.length === notes.length, `captured ${meas.length}/${notes.length} notes from the mic`);
const errC = meas.map((m) => 1200 * Math.log2(m.hz / notes[m.fingering].hz) - 30);
check(errC.every((e) => Math.abs(e) < 3), `mic pitch within 3 c (${errC.map((e) => e.toFixed(1)).join(", ")})`);
await page.click("text=Stop mic");
await page.click('button:text-is("Fit")');
await page.waitForTimeout(200);
await page.screenshot({ path: `${out}/ocarina-03-calibrated.png` });
const cal = await studio(() => window.__studio.ocarina.panel.calResult);
check(cal.rms_before > 20 && cal.rms_after < 3, `fit explains the print: rms ${cal.rms_before.toFixed(1)} → ${cal.rms_after.toFixed(1)} c`);
await page.click("text=Apply & retune");
await page.waitForTimeout(300);
const p4 = await pred();
check(p4.max_error < 5 && (await studio(() => window.__studio.design.calibration.measurements.length)) === 0, `retuned with the fitted model (worst ${p4.max_error.toFixed(1)} c)`);

if (simulate) {
  await page.locator("select").filter({ has: page.locator('option[value="ends"]') }).selectOption("ends");
  await page.click('button:text-is("Verify")');
  await page.waitForFunction(() => /^BEM:/.test(document.querySelector("#ocarina-results")?.textContent?.match(/BEM: [^·]+/)?.[0] ?? ""), null, { timeout: 900000 });
  const bem = await studio(() => window.__studio.design.calibration.bem);
  check(bem.length === 2, `BEM verified ${bem.map((b) => b.hz.toFixed(0)).join(", ")} Hz`);
  await page.screenshot({ path: `${out}/ocarina-04-bem.png` });
}

check(errors.length === 0, `no page errors${errors.length ? ": " + errors.join(" | ") : ""}`);
await browser.close();
