// Style genome ↔ enclosure design, through the real wasm presets and sync.

import { readFileSync } from "node:fs";
import { beforeAll, describe, expect, it } from "vitest";
import initGeom, { driver_presets_json, enclosure_presets_json, enclosure_sync_json, lem_validate_json } from "../src/pkg/horn_wasm";
import { frameFromSd, fromEnclosure, toEnclosure, type Presets } from "../src/design/bridge";
import { ACOUSTIC_LOCK, getPath } from "../src/design/genome";
import { mutate, sample } from "../src/design/sample";
import { innerVolumeL } from "../src/design/shape";

let p: Presets;
const sync = (d: any) => JSON.parse(enclosure_sync_json(JSON.stringify(d)));
const validate = (d: any): string[] => JSON.parse(lem_validate_json(JSON.stringify(d)));

beforeAll(async () => {
  await initGeom({ module_or_path: readFileSync(new URL("../src/pkg/horn_wasm_bg.wasm", import.meta.url)) });
  const { drivers, radiators } = JSON.parse(driver_presets_json());
  p = { boxes: JSON.parse(enclosure_presets_json()), drivers, radiators };
});

describe("design ↔ enclosure", () => {
  it("an enclosure seeds a locked genome that maps back to the same cabinet", () => {
    const two = p.boxes.find((b) => b.drivers.length === 2)!;
    const g = fromEnclosure(two);
    expect(g.form.width).toBe(two.cabinet.width);
    expect(g.form.height).toBe(two.cabinet.height);
    expect(g.layout.woofer_count).toBe(2);
    for (const k of ACOUSTIC_LOCK) expect(g.locks).toContain(k);
    const { design } = toEnclosure(g, p, sync);
    expect(JSON.parse(lem_validate_json(JSON.stringify(design)))).toEqual([]);
    expect(design.cabinet.width).toBe(two.cabinet.width);
    expect(design.cabinet.height).toBe(two.cabinet.height);
    expect(design.cabinet.depth).toBe(two.cabinet.depth);
    expect(design.drivers.map((s: any) => [s.x, s.y])).toEqual(two.drivers.map((s: any) => [s.x, s.y]));
    expect(design.drivers[0].driver).toEqual(two.drivers[0].driver);
    expect(design.box.type).toBe(two.box.type);
    expect(Math.abs(design.box.vb - two.box.vb)).toBeLessThan(0.05 * two.box.vb);
  });

  it("the style survives sync and comes back, with the locked genes held through mutation", () => {
    const base = fromEnclosure(p.boxes[0]);
    const v = mutate(base, 77, 0.9, 1);
    for (const k of ["form.width", "form.height", "form.depth", "port.kind"]) expect(getPath(v, k)).toEqual(getPath(base, k));
    const { design } = toEnclosure(v, p, sync);
    expect(design.style.form).toEqual(v.form);
    expect(design.style.origin).toBeUndefined();
    const back = fromEnclosure(design);
    expect(back.form.archetype).toBe(v.form.archetype);
    expect(back.materials).toEqual(v.materials);
  });

  it("a raked or tapered form keeps its own size through the studio, and follows a resize", () => {
    for (let s = 1; s < 40; s++) {
      const g = sample(s * 7121, 0.6);
      if (!g.form.rake_deg && g.form.taper_d === 1 && !g.form.bow) continue;
      const { design } = toEnclosure(g, p, sync, validate);
      const back = fromEnclosure(design);
      expect([back.form.width, back.form.height, back.form.depth], `seed ${s * 7121}`).toEqual([g.form.width, g.form.height, g.form.depth]);
      design.cabinet.height = Math.round(design.cabinet.height * 1.2);
      expect(fromEnclosure(design).form.height).toBe(Math.round(g.form.height * 1.2));
    }
  });

  it("free genomes map to valid enclosures, with a non-box form's volume matched", () => {
    let curvy = 0;
    let invalid = 0;
    const smallest = Math.min(...p.drivers.map((d) => frameFromSd(d.driver.sd)));
    for (let s = 1; s < 120; s++) {
      const g = sample(s * 104729, 0.7);
      const { design, notes } = toEnclosure(g, p, sync, validate);
      const errs = validate(design);
      if (errs.length) {
        // Only a cabinet too narrow for every built-in driver may stay invalid, and it says so.
        invalid++;
        expect(design.cabinet.width - 2 * design.cabinet.wall, `seed ${s * 104729}: ${errs}`).toBeLessThan(smallest);
        expect(notes[0]).toMatch(/studio will flag/);
      }
      expect(design.style.seed).toBe(g.seed);
      if (["egg", "sphere", "cylinder", "lute", "pyramid"].includes(g.form.archetype) && design.box.type !== "infinite_baffle") {
        curvy++;
        // Net Vb ≈ the form's inside volume less ports and driver displacement (a few litres at most).
        const v = innerVolumeL(g, design.cabinet.wall);
        expect(design.box.vb, `seed ${s}`).toBeLessThanOrEqual(v * 1.02 + 0.2);
        expect(design.box.vb, `seed ${s}`).toBeGreaterThan(v * 0.6 - 2);
      }
    }
    expect(curvy).toBeGreaterThan(5);
    expect(invalid).toBeLessThan(6);
  });
});
