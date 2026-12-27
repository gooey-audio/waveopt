// Verify visibility and lazy loading against a production preview, without solver work.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const browser = await chromium.launch({ executablePath: process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", args:["--use-angle=metal"] });
try {
  for (const role of ["anonymous","other","admin","offline"]) {
    const page = await browser.newPage();
    const chunks = [];
    page.on("request", r => { if (/assets\/acoustic_field-.*\.js/.test(r.url())) chunks.push(r.url()); });
    await page.route("**/api/health", r => r.fulfill({ json: { ok:true,hosted:true,features:["accounts"] } }));
    await page.route("**/api/me", r => role === "offline" ? r.abort() : r.fulfill({ json: {
      user: role === "anonymous" ? null : {email:role === "admin" ? "brian@brianhurlow.com" : "ann@example.com",name:null,picture:null},
      flags:role === "admin" ? ["acoustic-field"] : [],
    } }));
    await page.goto(process.argv[2] ?? "http://127.0.0.1:4174/");
    await page.waitForFunction(() => window.__studio);
    await page.click('#workspace [data-workspace="analysis"]');
    if (role === "admin") await page.locator(".acoustic-card").waitFor();
    else { await page.waitForTimeout(300); assert.equal(await page.locator(".acoustic-card").count(),0); }
    assert.equal(chunks.length > 0, role === "admin", `${role}: private code only loads for eligible identity`);
    if (role === "anonymous") await page.screenshot({ path: "../.context/acoustic-public-hidden.png" });
    console.log(`${role}: visibility and code loading passed`);
    await page.close();
  }
} finally { await browser.close(); }
