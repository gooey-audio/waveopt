// Exercise the same searchable chooser used for both design families.
export async function selectPreset(page, name) {
  await page.click("#preset");
  await page.fill("#preset-search", name);
  await page.locator("#preset-list").getByText(name, { exact: true }).click();
}
