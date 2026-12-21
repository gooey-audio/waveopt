// Run from web/ after the Vercel preview build. No Studio API or server needed.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({
  executablePath: process.env.CHROME,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route("https://preview.test/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.startsWith("/api/")) errors.push(path);
    return route.fulfill({ path: "dist" + path });
  });
  await page.goto("https://preview.test/exterior.html");
  await page.waitForSelector("#polar polyline");
  assert.equal(await page.locator("#freq option").count(), 9);
  assert.equal(await page.locator("#freq option:checked").textContent(), "2600 Hz");
  assert.equal(await page.isVisible("#run"), false);
  const map = page.locator("#coverage-map");
  assert.deepEqual(await map.evaluate((c) => [c.width, c.height]), [9, 91]);
  const box = await map.boundingBox();
  await map.click({ position: { x: box.width * 5.5 / 9, y: box.height / 2 } });
  assert.equal(await page.locator("#freq option:checked").textContent(), "4650 Hz");
  assert.match(await page.textContent("#map-readout"), /4650 Hz.*0°.*-9.37 dB/);
  await page.selectOption("#metric", { index: 1 });
  assert.match(await page.textContent("#map-readout"), /0°.*0.00 dB/);
  await page.selectOption("#plane", { index: 1 });
  assert.equal(await map.evaluate((c) => c.height), 61);
  await page.selectOption("#map-range", "180");
  assert.equal(await map.evaluate((c) => c.height), 361);
  await page.selectOption("#plane", { index: 0 });
  await page.selectOption("#metric", { index: 0 });
  await page.selectOption("#freq", "2600");
  const pixels = await map.evaluate((c) => c.toDataURL());
  const sum = await page.textContent("#stats");
  await page.getByRole("button", { name: "Difference" }).click();
  assert.notEqual(await page.textContent("#stats"), sum);
  assert.notEqual(await map.evaluate((c) => c.toDataURL()), pixels);
  await page.selectOption("#fixture", "full");
  assert.equal(await page.isVisible("#results"), false);
  await page.selectOption("#fixture", "smoke");
  assert.equal(await page.textContent("#stats"), sum);
  assert.deepEqual(errors, []);
  console.log("Recorded preview loaded, mixed and switched meshes without the native API.");
} finally {
  await browser.close();
}
