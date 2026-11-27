import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import TEMPLATE from "../../cad/templates/waveopt-round.js?raw";
import { designToParams, paramsToDesign, unsupported } from "../src/cad/mapping";
import { paramValues, parseModule, readParams, readSnapshot, SNAPSHOT_FORMAT, SourceError, structureKey, writeParams, writeSnapshot } from "../src/cad/source";

const fixture = (name: string) => JSON.parse(readFileSync(new URL(`../../examples/designs/${name}.json`, import.meta.url), "utf8"));
const round = fixture("de250-validation-round130");
const snap = (design: any) => ({ format: SNAPSHOT_FORMAT, template: "waveopt-round", version: 1, design });

describe("CAD part script literals", () => {
  it("reads the template's literal defaults", () => {
    const v = paramValues(readParams(TEMPLATE));
    expect(v.depth).toBe(46);
    expect(v.throatDiameter).toBe(25.4);
    expect(v.ledgeChamfer).toBe(true);
    expect(readParams(TEMPLATE).sourceControlled).toEqual([]);
  });

  it("maps the DE250 round fixture onto the template defaults", () => {
    expect(unsupported(round)).toEqual([]);
    const p = designToParams(round);
    const defaults = paramValues(readParams(TEMPLATE));
    for (const [k, v] of Object.entries(p)) expect([k, v]).toEqual([k, defaults[k]]);
    expect(Object.keys(p).sort()).toEqual(Object.keys(defaults).sort());
  });

  it("is a byte-for-byte no-op when nothing changed", () => {
    expect(writeParams(TEMPLATE, designToParams(round)).source).toBe(TEMPLATE);
    const generated = writeSnapshot(TEMPLATE, snap(round));
    expect(writeSnapshot(generated, snap(round))).toBe(generated);
    expect(writeParams(generated, designToParams(round)).source).toBe(generated);
  });

  it("rewrites only the edited literal and keeps comments, features and formatting", () => {
    const edited = TEMPLATE.replace("export function main(replicad, p) {", "// my note\nexport function main(replicad, p) {  /* hand-made */");
    const out = writeParams(edited, { depth: 50 }).source;
    expect(out).toContain("  depth: 50,\n");
    expect(out).toContain("// my note");
    expect(out).toContain("/* hand-made */");
    expect(out.replace("depth: 50,", "depth: 46,")).toBe(edited);
  });

  it("writes negative numbers and booleans as literals", () => {
    const out = writeParams(TEMPLATE, { boltAngle: -30, ledgeChamfer: false }).source;
    expect(paramValues(readParams(out))).toMatchObject({ boltAngle: -30, ledgeChamfer: false });
    expect(structureKey(out)).toBe(structureKey(TEMPLATE));
  });

  it("leaves computed values alone and reports them as source-controlled", () => {
    const src = TEMPLATE.replace("  depth: 46,", "  depth: 40 + 6,");
    expect(readParams(src).sourceControlled).toEqual(["depth"]);
    const w = writeParams(src, { depth: 60, wall: 5 });
    expect(w.skipped).toEqual(["depth"]);
    expect(w.source).toContain("depth: 40 + 6,");
    expect(w.source).toContain("wall: 5,");
  });

  it("points at syntax errors", () => {
    const bad = TEMPLATE.replace("export function main(replicad, p) {", "export function main(replicad, p) {{");
    try {
      parseModule(bad);
      throw new Error("parsed");
    } catch (e) {
      expect(e).toBeInstanceOf(SourceError);
      expect((e as SourceError).detail.line).toBeGreaterThan(300);
    }
  });
});

describe("CAD provenance", () => {
  const key = structureKey(TEMPLATE);
  it("treats literal, comment and layout changes as the generated template", () => {
    expect(structureKey(writeParams(TEMPLATE, { depth: 50, coverageDeg: 70 }).source)).toBe(key);
    expect(structureKey(TEMPLATE.replace("// Frame:", "// Frame (my words):"))).toBe(key);
    expect(structureKey(writeSnapshot(TEMPLATE, snap(round)))).toBe(key);
  });

  it("treats a changed builder as custom CAD", () => {
    expect(structureKey(TEMPLATE.replace("return body;\n}", "return body.cut(replicad.makeBox([70, -5, 40], [90, 5, 50]));\n}"))).not.toBe(key);
    expect(structureKey(TEMPLATE.replace("const WALL_FIT_TOL = 0.002;", "const WALL_FIT_TOL = 0.2;"))).not.toBe(key);
    expect(structureKey(TEMPLATE.replace("  depth: 46,", "  depth: 46,\n  flangeTab: 10,"))).not.toBe(key);
  });
});

describe("CAD design snapshot", () => {
  it("round-trips the design as inert data", () => {
    const src = writeSnapshot(TEMPLATE, snap(round));
    expect(readSnapshot(src)?.design).toEqual(round);
    expect(readSnapshot(TEMPLATE)).toBeNull();
  });

  it("ignores a snapshot that is not plain data", () => {
    const src = `${TEMPLATE}\nexport const waveopt = { format: "${SNAPSHOT_FORMAT}", design: makeDesign() };\n`;
    expect(readSnapshot(src)).toBeNull();
  });
});

describe("CAD support by geometry", () => {
  it("rejects an unlinked oval mouth by field instead of substituting a circle", () => {
    const d = structuredClone(round);
    d.rim.height = 110;
    expect(unsupported(d).map((u) => u.field)).toEqual(["rim.height"]);
  });

  it("lists every C4 Square Twister feature still pending", () => {
    const fields = unsupported(fixture("c4-square-twister")).map((u) => u.field);
    expect(fields).toEqual(expect.arrayContaining(["rim.shape", "creases", "flutes"]));
  });

  it("follows coupled fields both ways", () => {
    const d = paramsToDesign({ mouthDiameter: 150, coverageDeg: 80, depth: 50, ledgeChamfer: false }, round);
    expect([d.rim.width, d.rim.height, d.profile.coverage_h_deg, d.profile.coverage_v_deg, d.depth, d.print.ledge]).toEqual([150, 150, 80, 80, 50, "flat"]);
    expect(d.print.seam).toEqual(round.print.seam);
    expect(unsupported(d)).toEqual([]);
  });
});
