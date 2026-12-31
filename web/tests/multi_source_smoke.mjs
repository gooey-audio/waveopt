// Run against a disposable local Studio server with a built horn-bem binary.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const browser = await chromium.launch({
  executablePath: process.env.CHROME,
  args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1366, height: 820 } });
  page.setDefaultTimeout(90000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let solves = 0;
  page.on("request", (r) => {
    if (r.url().includes("&hz=")) solves++;
  });
  await page.goto(process.argv[2] ?? "http://127.0.0.1:5173/");
  await page.click("#import-mesh");
  const base = fileURLToPath(new URL("../../python/tests/fixtures/msh/tagged_box", import.meta.url));
  await page.setInputFiles("#import-pair", [base + ".waveopt", base + ".msh"]);
  const panel = page.locator("#multi-source");
  await panel.locator("#drives tr").first().waitFor();
  assert.equal(await panel.locator("#drives tr").count(), 2);
  assert.equal(await panel.locator("#view span").count(), 3);
  await panel.locator("#hz").fill("500, 2600");
  await panel.locator("#solve").click();
  await panel.getByText(/2 frequencies ready/).waitFor();
  const stats = () => panel.locator("#stats").innerText();
  const initial = await stats();
  await panel.getByLabel("hf inverted").check();
  assert.notEqual(await stats(), initial);
  await panel.getByLabel("mid solo").check();
  await panel.getByLabel("mid gain").fill("6");
  await panel.locator("#freq").selectOption("2600");
  await panel.locator("#metric").selectOption({ index: 3 });
  await panel.locator("#coverage-map").click();
  await panel.locator("#drive-file").setInputFiles({
    name: "program.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ hf: { input: [0, 2] } })),
  });
  await panel.getByText("Loaded program.json").waitFor();
  assert.equal(await panel.getByLabel("hf phaseDeg").inputValue(), "90");
  assert.equal(await panel.getByLabel("mid muted").isChecked(), true);
  const pending = page.waitForEvent("download");
  await panel.locator("#fields").click();
  assert.equal((await pending).suggestedFilename(), "fields.json");
  await page.click('#workspace [data-workspace="design"]');
  assert.equal(await panel.isVisible(), false);
  await page.click('#workspace [data-workspace="analysis"]');
  assert.equal(await panel.getByLabel("mid muted").isChecked(), true);
  assert.equal(solves, 2);
  assert.deepEqual(errors, []);
  console.log("Labelled case, grouped surfaces, solve, remix, fields and workspace switch passed.");
} finally {
  await browser.close();
}
