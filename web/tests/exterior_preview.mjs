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
  const sum = await page.textContent("#stats");
  await page.getByRole("button", { name: "Difference" }).click();
  assert.notEqual(await page.textContent("#stats"), sum);
  await page.selectOption("#fixture", "full");
  assert.equal(await page.isVisible("#results"), false);
  await page.selectOption("#fixture", "smoke");
  assert.equal(await page.textContent("#stats"), sum);
  assert.deepEqual(errors, []);
  console.log("Recorded preview loaded, mixed and switched meshes without the native API.");
} finally {
  await browser.close();
}
