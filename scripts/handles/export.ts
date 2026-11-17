// Re-make STLs from a designs JSON (a batch's designs.json, or examples/handles/*.json):
// the same parameters always give the same hold.
//
//   cd web && npx vite-node --root .. ../scripts/handles/export.ts ../examples/handles/smooth.json \
//       --pick 44,32,18 --cell 0.32 --out ../runs/handles/picks
//
// --pick takes indices (44) or slugs (44h-sloper); default all. --cell is the mesh cell in mm
// (0.5 for renders, 0.32 for casting moulds and prints, 1.1 for quick looks). --section also
// writes the half at x <= 0 (<slug>-section.stl) for cross-section views. --detail MM keeps
// surface detail (relief octaves and grain) above MM whatever the cell: a smooth part, finely
// meshed. The output folder gets a designs.json of the picks, so scripts/handles/contact_sheet.py can render it.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { cellFor, dropIslands, meshField, tighten, toStl } from "../../web/src/handles/mesh";
import { encodeParams, normalize } from "../../web/src/handles/params";
import { buildHandle } from "../../web/src/handles/sdf";

const argv = process.argv.slice(2).filter((a) => a !== "--");
const opt = (k: string, d: string) => {
  const i = argv.indexOf(`--${k}`);
  return i >= 0 ? argv[i + 1] : d;
};
const file = path.resolve(argv[0] ?? "");
const out = path.resolve(opt("out", "../runs/handles/export"));
const cell = +opt("cell", "0.5");
const budget = +opt("budget", cell < 0.4 ? "14000000" : "4000000");
const pick = opt("pick", "").split(",").filter(Boolean);
const section = argv.includes("--section");
/** --detail MM: smallest surface detail (relief and grain), independent of --cell. Default 2 cells
 * (at least 0.65 mm), so a finer mesh shows finer detail; set it (e.g. 1.8) for a smooth, fine mesh. */
const detail = opt("detail", "");

const all: { index: number; slug: string; params: unknown }[] = JSON.parse(readFileSync(file, "utf8")).designs;
const chosen = pick.length ? all.filter((d) => pick.some((k) => String(d.index) === k || d.slug === k || d.slug.startsWith(`${k}-`))) : all;
if (!chosen.length) throw new Error(`nothing matches --pick ${pick.join(",")} in ${file}`);
mkdirSync(out, { recursive: true });

const designs: unknown[] = [];
for (const d of chosen) {
  const t0 = performance.now();
  const p = normalize(d.params as never);
  const b = buildHandle(p, detail ? { minFeature: +detail, smoothGrain: true } : { minFeature: Math.max(0.65, cell * 2) });
  const [min, max] = tighten(b.outer, b.min, b.max, b.outerLipschitz);
  const m = meshField(b.field, { min, max, h: cellFor(min, max, cell, budget), lipschitz: b.lipschitz, slack: b.slack });
  dropIslands(m);
  writeFileSync(path.join(out, `${d.slug}.stl`), new Uint8Array(toStl(m, `${p.name} ${p.rock} ${p.archetype}`)));
  if (section) {
    const half = (x: number, y: number, z: number) => Math.max(b.field(x, y, z), x);
    const hm = meshField(half, { min, max: [Math.min(max[0], 2), max[1], max[2]], h: m.cell, lipschitz: b.lipschitz, slack: b.slack });
    dropIslands(hm);
    writeFileSync(path.join(out, `${d.slug}-section.stl`), new Uint8Array(toStl(hm, `${p.name} section`)));
  }
  designs.push({ ...d, link: `/handles#h=${encodeParams(p)}`, cell: +m.cell.toFixed(2), tris: m.indices.length / 3, volume_cm3: +(m.volume / 1000).toFixed(1), bolts: b.bolts, warnings: b.warnings, notes: b.notes, undercling: b.undercling });
  console.log(`${d.slug.padEnd(24)} ${(m.indices.length / 3 / 1000).toFixed(0)}k tris @ ${m.cell.toFixed(2)} mm  ${((performance.now() - t0) / 1000).toFixed(1)} s${b.warnings.length ? "  ⚠ " + b.warnings.join(" | ") : ""}`);
}
writeFileSync(path.join(out, "designs.json"), JSON.stringify({ from: path.basename(file), designs }, null, 1));
