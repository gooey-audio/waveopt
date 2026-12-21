// Local Studio with the native CLI built. CHROME=... node tests/exterior_smoke.mjs [base URL]
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { chromium } from "playwright-core";
const browser = await chromium.launch({
  executablePath: process.env.CHROME,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1320, height: 1020 } });
  const errors = [];
  page.on("pageerror", (e) => {
    console.error(e);
    errors.push(String(e));
  });
  let solves = 0;
  page.on("request", (r) => {
    if (r.url().includes("/api/exterior/basis")) solves++;
  });
  await page.goto(new URL("/exterior.html", process.argv[2] ?? "http://127.0.0.1:8765").href);
  await page.waitForSelector("#drives tr");
  assert.equal(await page.locator("#view span").count(), 5);
  await page.fill("#hz", "500,2600");
  await page.click("#run");
  await page.waitForFunction(
    () => document.querySelector("#status").textContent.includes("2 of 2 frequencies ready"),
    null,
    { timeout: 120000 },
  );
  await page.selectOption("#freq", { index: 1 });
  await fs.mkdir("../.context", { recursive: true });
  await page.screenshot({ path: "../.context/exterior.png", fullPage: true });
  for (const text of ["HF left", "HF right", "Sum", "Difference", "Woofer", "Custom mix"])
    await page.getByRole("button", { name: text, exact: true }).click();
  await page.getByRole("button", { name: "Swap HF inputs" }).click();
  assert.equal(await page.getByLabel("HF left imaginary").inputValue(), "-0.3");
  const download = async (id) => {
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click(id)]);
    return await dl.path();
  };
  const file = await download("#save");
  const exported = JSON.parse(await fs.readFile(await download("#export"), "utf8"));
  assert.equal(exported.rows[1].mix_pa[0][0].length, 361);
  for (let index = 0; index < 6; index++) {
    await page.selectOption("#metric", {index});
    assert.equal(await page.locator("#polar polyline").count(), 1);
  }
  assert.equal(solves, 2);
  await page.selectOption("#fixture", "full");
  await page.waitForFunction(() => document.querySelector("#status").textContent.includes("Preview only"));
  assert(await page.isDisabled("#run"));
  await page.setInputFiles("#case", file);
  await page.waitForFunction(() => document.querySelector("#status").textContent.includes("Geometry verified"));
  assert.equal(await page.getByLabel("HF left imaginary").inputValue(), "-0.3");
  await page.setInputFiles("#files", ["../examples/framed/smoke/015cd-framed.stl", "../examples/framed/smoke/015cd-framed.sources.json"]);
  await page.waitForFunction(() => document.querySelector("#presets .active")?.textContent === "Sum");
  assert.deepEqual(errors, []);
  console.log("Preview, solve, mix, export, memory guard and reload passed");
} finally {
  await browser.close();
}
