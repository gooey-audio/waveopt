// Local studio UI verification. Saves reviewed screenshots under .context.
// node tests/vibration_smoke.mjs [http://127.0.0.1:8876/studio]
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";

fs.mkdirSync("../.context",{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args:["--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader","--no-sandbox"]});
try {
  const page=await browser.newPage({viewport:{width:1680,height:1100}});
  // The checks below type and read metric values; the studio defaults to inches.
  await page.addInitScript(() => localStorage.setItem("waveopt.units", "mm"));
  const errors=[];page.on("pageerror",e=>errors.push(String(e)));
  await page.goto(`${process.argv[2] ?? "http://127.0.0.1:8876/studio"}?mode=enclosure`);
  await page.waitForFunction(()=>window.__studio?.lem?.derived);
  await page.click('#workspace [data-workspace="analysis"]');
  const card=page.locator(".vibration-card");
  await card.getByRole("button",{name:"+ Add tie brace",exact:true}).click();
  await card.getByLabel("u position (%)",{exact:true}).fill("40");
  await card.getByLabel("u position (%)",{exact:true}).press("Tab");
  assert.equal(await page.evaluate(()=>window.__studio.design.structure.braces[0].u),.4);
  await card.getByText("Analysis settings",{exact:true}).click();
  await card.getByLabel("Internal pressure",{exact:true}).selectOption("coupled");
  await card.getByLabel("Calculate wall-only SPL with horn-bem (slower, local studio server only)",{exact:true}).check();
  await card.getByLabel("Frequency samples",{exact:true}).fill("24");
  await card.getByLabel("Frequency samples",{exact:true}).press("Tab");
  await card.getByRole("button",{name:"Analyze vibration",exact:true}).click();
  await card.getByText("Panel modes",{exact:true}).waitFor({timeout:60000});
  assert.equal(await card.locator(".vibration-mode-maps canvas").count(),6);
  assert.equal(await card.locator(".chart").count(),4); // 3 result charts + the 3D view's panel chart
  await card.getByLabel("Vibration mode",{exact:true}).selectOption("1");
  await card.getByLabel("Cabinet variant",{exact:true}).selectOption("unbraced");
  await card.getByLabel("Cabinet variant",{exact:true}).selectOption("braced");
  await card.getByText("Material, supports & braces",{exact:true}).click();
  await card.getByText("Analysis settings",{exact:true}).click();
  await card.scrollIntoViewIfNeeded();
  await page.screenshot({path:"../.context/vibration-overview.png"});
  // A tall viewport captures the entire card without its scroll parent's clipping.
  await page.setViewportSize({width:1680,height:2200});
  await card.scrollIntoViewIfNeeded();
  await card.screenshot({path:"../.context/vibration-results.png"});
  await page.setViewportSize({width:1680,height:1100});
  await card.locator(".vibration-mode-maps").scrollIntoViewIfNeeded();
  await page.screenshot({path:"../.context/vibration-modes.png"});
  // Editing invalidates results; undo restores the exact prior design/results.
  await card.getByText("Material, supports & braces",{exact:true}).click();
  await card.getByLabel("u position (%)",{exact:true}).fill("60");
  await card.getByLabel("u position (%)",{exact:true}).press("Tab");
  await card.getByText("Design changed. Analyze again to update the vibration comparison.",{exact:true}).waitFor();
  await page.locator("#undo").click();
  assert.equal(await page.evaluate(()=>window.__studio.design.structure.braces[0].u),.4);
  // Reloading a shareable design URL preserves structural settings.
  await page.waitForTimeout(600);
  await page.reload();
  await page.waitForFunction(()=>window.__studio?.design?.structure?.braces?.length===1);
  assert.equal(await page.evaluate(()=>window.__studio.design.structure.pressure),"coupled");
  assert.deepEqual(errors,[]);
  console.log("Vibration controls, coupled BEM solve, comparison, mode maps, invalidation, undo and URL persistence passed.");
} finally { await browser.close(); }
